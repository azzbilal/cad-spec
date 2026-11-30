"""Self-test for scripts/kernel_defect_suite.py, on synthetic data.

Checks, without running OCCT:

- the truth: every closed form against a second, independent derivation
  (P31: no expected value comes from the code under test or from OCCT), and
  that computing every truth imports neither CadQuery nor OCP;
- the reference classifier: every kernel label, every look-alike, and the
  DR-KERNEL-TOL-JUMP boundary triplet (under, at, over; "above" is strict);
- the four verdict kinds, including the two failing ones (unlabelled wrong,
  false flag), at the volume accuracy boundary;
- crash isolation: a real child process that dies with an access violation
  ends its case, not the suite, and is not called a kernel crash;
- the exit status (1 on an unlabelled wrong result) and where the table is
  written (a temporary folder by default, or the --out path, LF, no em dash).

    python scripts/test_kernel_defect_suite.py
"""

from __future__ import annotations

import contextlib
import io
import math
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kernel_defect_suite as k

FAILURES: list[str] = []


def check(name: str, condition: bool, detail: Any = "") -> None:
    if not condition:
        FAILURES.append(f"{name}: {detail}")


# --------------------------------------------------------------------------
# Truth: two independent derivations per closed form
# --------------------------------------------------------------------------

def test_truth() -> None:
    for name in [c.id for c in k.CASES]:
        k.truth_for(name)
    check("truth imports no kernel", "OCP" not in sys.modules and "cadquery" not in sys.modules,
          sorted(m for m in sys.modules if m.startswith(("OCP", "cadquery"))))

    # Sphere crescent: stable form against the lens subtraction, and the thin-shell limit pi r^2 d.
    for r, d in ((10.0, 1e-4), (3.0, 0.5), (1.0, 2.0)):
        lens = math.pi * (4 * r + d) * (2 * r - d) ** 2 / 12
        by_subtraction = 4 / 3 * math.pi * r**3 - lens
        got = k.sphere_crescent(r, d)
        check(f"crescent r={r} d={d}", math.isclose(got, by_subtraction, rel_tol=1e-9, abs_tol=1e-9),
              (got, by_subtraction))
    check("crescent at d = 2r is the whole sphere", math.isclose(k.sphere_crescent(1.0, 2.0), 4 / 3 * math.pi))
    check("thin crescent ~ pi r^2 d", math.isclose(k.sphere_crescent(10.0, 1e-4), math.pi * 100 * 1e-4, rel_tol=1e-9))

    # Square overlap by polygon clipping against a hand derivation. Turning a
    # centred square of half side h by a small theta cuts four corner
    # triangles off it, with legs h (1 - tan(theta/2)) and h (cos + sin - 1) / cos.
    a = 10.0
    for deg in (0.01, 1.0, 10.0, 30.0):
        th = math.radians(deg)
        h = a / 2
        corner = 0.5 * h * (1 - math.tan(th / 2)) * h * (math.cos(th) + math.sin(th) - 1) / math.cos(th)
        hand = a * a - 4 * corner
        check(f"square overlap {deg} deg", math.isclose(k.square_overlap_area(a, th), hand, rel_tol=1e-12),
              (k.square_overlap_area(a, th), hand))
    check("square overlap 0 deg is the square", math.isclose(k.square_overlap_area(a, 0.0), a * a))
    check("square overlap 45 deg is the regular octagon",
          math.isclose(k.square_overlap_area(a, math.pi / 4), 2 * (math.sqrt(2) - 1) * a * a, rel_tol=1e-12))

    check("frustum with equal radii is a cylinder",
          math.isclose(k.frustum_volume(2.0, 2.0, 5.0), k.cylinder_volume(2.0, 5.0)))
    check("frustum to a point is a cone", math.isclose(k.frustum_volume(3.0, 0.0, 4.0), math.pi * 9 * 4 / 3))

    # #270 part by hand. Slot centres at (+-5, +-5): pitch 2 x 20 - 3 x 10 = 10 mm, slots 7 mm wide, so the
    # land between neighbouring slots is 10 - 7 = 3 mm. Ruling D4: fillets r 3 on both rims of that land
    # need 6 mm, so no valid solid exists and only a kernel error is correct.
    check("slot land is 3 mm", k.slot_land() == 3.0, k.slot_land())
    check("fillet r 3 does not fit", not k.fillet_fits(3.0))
    check("fillet r 1 fits", k.fillet_fits(1.0))
    # Boundary: 2 r = land (r 1.5) still fits, geometrically; just above does not.
    check("fillet r 1.5 fits at the boundary", k.fillet_fits(1.5))
    check("fillet just above r 1.5 does not fit", not k.fillet_fits(math.nextafter(1.5, 2.0)))
    f3 = k.truth_for("fillet_3")
    check("fillet_3 expects an error and has no volume truth",
          f3.error_expected and f3.volume is None and f3.solids is None, f3)
    try:
        k._fillet_truth(1.0)
        check("a fillet that fits is refused as an error-only truth", False)
    except ValueError:
        pass
    v_input = math.pi * 100 * (900 + 600 + 400) / 3 - 4 * 7 * 7 * 100
    check("fillet_input is the unfilleted part", math.isclose(k.truth_for("fillet_input").volume, v_input))

    # Topology expected from construction.
    solids = {c.id: k.truth_for(c.id).solids for c in k.CASES}
    check("tilt_cut leaves four corner slivers", solids["tilt_cut"] == 4)
    check("fuse_disjoint keeps two solids", solids["fuse_disjoint"] == 2)
    check("cyl_cutrev is empty", solids["cyl_cutrev"] == 0 and k.truth_for("cyl_cutrev").volume == 0.0)
    check("cyl_cut and cyl_cutthru leave the same tube",
          k.truth_for("cyl_cut").volume == k.truth_for("cyl_cutthru").volume)
    check("sph_common + sph_cut = one sphere",
          math.isclose(k.truth_for("sph_common").volume + k.truth_for("sph_cut").volume, k.sphere_volume(k.SPH_R)))
    check("slack scale is max(VA, VB)", math.isclose(k.truth_for("sph_cut").slack,
                                                     k.VOLUME_REL_SLACK * k.sphere_volume(k.SPH_R)))


def test_case_table() -> None:
    ids = [c.id for c in k.CASES]
    check("case ids unique", len(ids) == len(set(ids)))
    for c in k.CASES:
        check(f"{c.id} role", c.role in ("kernel case", "look-alike", "control"), c.role)
        check(f"{c.id} tests a known class", c.tests in k.LABELS, c.tests)
        if c.role == "kernel case":
            check(f"{c.id} expects labels", bool(c.expected_labels) and set(c.expected_labels) <= set(k.LABELS),
                  c.expected_labels)
            check(f"{c.id} has a look-alike", c.pair in k.CASE_BY_ID
                  and k.CASE_BY_ID[c.pair].role == "look-alike", c.pair)
        else:
            check(f"{c.id} expects no label", c.expected_labels == (), c.expected_labels)
    check("fillet_3 allows the crash and the invalid-shape labels only",
          set(k.CASE_BY_ID["fillet_3"].expected_labels) == {"kernel_crash", "kernel_invalid_shape"})
    labelled = {label for c in k.CASES if c.role == "kernel case" for label in c.expected_labels}
    uncovered = {label for label, _ in k.UNCOVERED}
    check("every class has a failing case or is listed as uncovered", set(k.LABELS) <= labelled | uncovered,
          set(k.LABELS) - labelled - uncovered)


# --------------------------------------------------------------------------
# Classifier on synthetic observations
# --------------------------------------------------------------------------

def solid(volume: float, *, solids: int = 1, valid: bool = True, boundary: bool = True,
          max_tol: float = 1e-7) -> dict[str, Any]:
    return {"null": False, "solids": solids, "valid": valid, "boundary": boundary, "max_tol": max_tol,
            "volume": volume}


def obs(kind: str, operands: list[dict[str, Any]], result: dict[str, Any], *, warnings: int | None = 0,
        done: bool = True) -> dict[str, Any]:
    return {"status": "returned", "kind": kind, "done": done, "operands": operands, "result": result,
            "warnings": warnings}


A, B = solid(1000.0), solid(1000.0)


def test_classifier() -> None:
    c = k.classify
    check("crash inside a kernel call", c({"status": "crashed", "open_breadcrumb": "fillet"})[0] == "kernel_crash")
    check("crash outside any kernel call", c({"status": "crashed", "open_breadcrumb": None})[0] is None)
    check("loud not-done is not a kernel label", c({"status": "raised"})[0] is None)
    check("null result after done", c(obs("cut", [A, B], {"null": True}))[0] == "kernel_null_result")
    check("null result without done is not a kernel fault",
          c(obs("cut", [A, B], {"null": True}, done=False))[0] is None)
    unknown = obs("cut", [A, B], {"null": True})
    unknown["done"] = None
    check("null result with done unknown is not attributed", c(unknown)[0] is None)
    check("not-done builder reported as raised", c({"status": "raised", "done": False})[0] is None)

    empty = solid(0.0, solids=0, max_tol=0.0)
    check("empty cut, equal operands, warnings (rule b)", c(obs("cut", [A, B], empty, warnings=16))[0]
          == "kernel_empty_result")
    check("empty cut, equal operands, no warnings: look-alike", c(obs("cut", [A, B], empty))[0] is None)
    check("empty cut of a smaller solid by a larger one: look-alike",
          c(obs("cut", [solid(31.4), solid(31.5)], empty))[0] is None)
    check("empty cut where material is required (rule a)",
          c(obs("cut", [solid(2000.0), solid(1000.0)], empty))[0] == "kernel_empty_result")
    check("empty fuse (rule a)", c(obs("fuse", [A, B], empty))[0] == "kernel_empty_result")
    check("empty common, no warnings: not attributed", c(obs("common", [A, B], empty))[0] is None)
    check("unreadable warnings are not warnings", c(obs("cut", [A, B], empty, warnings=None))[0] is None)

    check("invalid result from valid operands",
          c(obs("cut", [A, B], solid(500.0, valid=False)))[0] == "kernel_invalid_shape")
    check("invalid operand: not attributed",
          c(obs("cut", [solid(1000.0, valid=False), B], solid(500.0, valid=False)))[0] is None)

    check("overlapping fuse in two pieces", c(obs("fuse", [A, B], solid(1500.0, solids=2)))[0] == "kernel_solid_count")
    check("fuse with more solids than its operands",
          c(obs("fuse", [A, B], solid(2000.0, solids=3)))[0] == "kernel_solid_count")
    check("disjoint fuse in two pieces: look-alike", c(obs("fuse", [A, B], solid(2000.0, solids=2)))[0] is None)
    check("cut in four slivers: look-alike (no count rule for cut)",
          c(obs("cut", [A, B], solid(0.087, solids=4)))[0] is None)

    # DR-KERNEL-TOL-JUMP boundary triplet. "Above" is strict.
    # Ruling D3 (30 November 2026): the value is 1e-5 mm, written here from the ruling, not read from the code.
    check("DR-KERNEL-TOL-JUMP is 1e-5 mm (ruling D3)", k.KERNEL_TOL_JUMP_MM == 1e-5, k.KERNEL_TOL_JUMP_MM)
    jump = 1e-5

    def tol(max_tol: float, **kw: Any) -> str | None:
        operands = kw.pop("operands", [A, B])
        return c(obs("common", operands, solid(999.0, boundary=False, max_tol=max_tol), **kw))[0]

    check("tolerance just under the jump", tol(math.nextafter(jump, 0.0)) is None)
    check("tolerance at the jump", tol(jump) is None)
    check("tolerance just over the jump", tol(math.nextafter(jump, 1.0)) == "kernel_tolerance_inconsistent")
    check("tolerance of the sphere booleans", tol(9.168e-5) == "kernel_tolerance_inconsistent")
    check("tolerance of the correct B-spline part", tol(9.0e-7) is None)
    check("inconsistent operand: not attributed",
          tol(9.168e-5, operands=[solid(1000.0, boundary=False), B]) is None)
    fuzzy = obs("common", [A, B], solid(999.0, boundary=False, max_tol=9.168e-5))
    fuzzy["fuzzy"] = True
    check("fuzzy value set: not attributed", c(fuzzy)[0] is None)
    check("consistent result with a large tolerance: not attributed",
          c(obs("common", [A, B], solid(999.0, boundary=True, max_tol=1e-3)))[0] is None)

    label, events = c(obs("fuse", [A, B], solid(1500.0), warnings=3))
    check("warnings alone are an event, not a label", label is None and events == ["kernel_warning x3"], events)


# --------------------------------------------------------------------------
# Verdicts
# --------------------------------------------------------------------------

def test_verdicts() -> None:
    kernel = k.Case("t_kernel", "kernel case", "kernel_empty_result", "t_look", ("kernel_empty_result",), "")
    look = k.Case("t_look", "look-alike", "kernel_empty_result", "t_kernel", (), "")
    truth = k.Truth(volume=500.0, solids=1, va=1000.0, vb=1000.0)  # slack 1e-6 mm3
    empty_truth = k.Truth(volume=0.0, solids=0, va=1000.0, vb=1000.0)
    empty = solid(0.0, solids=0, max_tol=0.0)

    def v(case: k.Case, o: dict[str, Any], t: k.Truth = truth) -> str:
        return k.verdict(case, o, t)[0]

    check("correct", v(look, obs("cut", [A, B], solid(500.0))) == "correct")
    check("correct inside the slack", v(look, obs("cut", [A, B], solid(500.0 + 0.5e-6))) == "correct")
    check("wrong beyond the slack", v(look, obs("cut", [A, B], solid(500.0 + 2e-6))) == "unlabelled wrong")
    check("wrong solid count", v(look, obs("cut", [A, B], solid(500.0, solids=2))) == "unlabelled wrong")
    check("named failure", v(kernel, obs("cut", [A, B], empty, warnings=16)) == "named failure")
    check("unlabelled wrong", v(kernel, obs("cut", [A, B], empty)) == "unlabelled wrong")
    check("false flag", v(look, obs("cut", [A, B], empty, warnings=16), empty_truth) == "false flag")
    check("look-alike empty and unlabelled", v(look, obs("cut", [A, B], empty), empty_truth) == "correct")
    check("wrong label", v(kernel, obs("cut", [A, B], solid(500.0, valid=False))) == "wrong label")
    not_done = {"status": "raised", "done": False, "raised": "StdFail_NotDone: BRep_API: command not done"}
    check("loud failure on a kernel case", v(kernel, not_done) == "loud failure")
    check("not-done boolean is a loud failure",
          v(kernel, {"status": "raised", "done": False, "raised": "BRepAlgoAPI_cut: IsDone() is false"})
          == "loud failure")
    check("honest not-done on a look-alike fails", not k.passed(v(look, not_done)))
    check("raise on a look-alike fails", not k.passed(v(look, {"status": "raised"})))
    # Exceptions that are not the kernel's own "not done" never pass (blind review F1).
    for text in ("AttributeError: 'Workplane' object has no attribute 'fillet'",
                 "ValueError: Null TopoDS_Shape object", "Standard_Failure: OSD_SIGSEGV"):
        check(f"{text.split(':')[0]} is a harness error",
              v(kernel, {"status": "raised", "done": False, "raised": text}) == "harness error")
    check("timeout is a harness error", v(kernel, {"status": "timeout"}) == "harness error")

    crash_truth = k.Truth(volume=None, solids=None, va=None, vb=None, crash_expected=True)
    check("crash look-alike outside a kernel call",
          v(look, {"status": "crashed", "open_breadcrumb": None}, crash_truth) == "correct")
    check("crash look-alike blamed on the kernel is a false flag",
          v(look, {"status": "crashed", "open_breadcrumb": "fillet"}, crash_truth) == "false flag")
    check("crash look-alike that does not crash fails",
          not k.passed(v(look, obs("cut", [A, B], solid(1.0)), crash_truth)))

    # Ruling D4: the real fillet_3 case and its truth. No valid solid exists, so only an error is correct.
    fillet, infeasible = k.CASE_BY_ID["fillet_3"], k.truth_for("fillet_3")

    def filleted(result: dict[str, Any]) -> dict[str, Any]:
        return {"status": "returned", "kind": "fillet", "done": True, "operands": [A], "result": result}

    def vl(o: dict[str, Any]) -> tuple[str, str | None]:
        return k.verdict(fillet, o, infeasible)

    check("fillet_3 crash in the kernel", vl({"status": "crashed", "open_breadcrumb": "fillet"})
          == ("named failure", "kernel_crash"))
    check("fillet_3 not done is the correct answer", vl(not_done) == ("correct", None))
    for name, result in (("a valid solid", solid(179000.0)), ("the unchanged input", solid(179367.5347)),
                         ("an invalid solid", solid(179000.0, valid=False)), ("two solids", solid(1.0, solids=2)),
                         ("a null after done", {"null": True})):
        check(f"fillet_3 returning {name} is kernel_invalid_shape", vl(filleted(result))
              == ("named failure", "kernel_invalid_shape"), vl(filleted(result)))
    check("fillet_3 crash in the loft is not the fillet's crash",
          vl({"status": "crashed", "open_breadcrumb": "loft"})[0] == "wrong label")
    check("fillet_3 crash in cutThruAll is not the fillet's crash",
          vl({"status": "crashed", "open_breadcrumb": "cutThruAll"})[0] == "wrong label")
    check("fillet_3 crash while describing a returned shape is not the fillet's crash",
          vl({"status": "crashed", "open_breadcrumb": "describe the fillet result"})[0] == "wrong label")
    # honest_not_done needs done False AND the kernel's text at the start (delta review S5).
    for name, o in (("done true", dict(not_done, done=True)), ("done missing", {"status": "raised",
                     "raised": not_done["raised"]}),
                    ("text only contains it", dict(not_done, raised="RuntimeError: wraps StdFail_NotDone"))):
        check(f"not an honest not-done: {name}", vl(o)[0] == "harness error", vl(o))
    check("fillet_3 with another exception is a harness error",
          vl({"status": "raised", "done": False, "raised": "AttributeError: x"})[0] == "harness error")
    check("fillet_3 crash outside a kernel call fails",
          not k.passed(vl({"status": "crashed", "open_breadcrumb": None})[0]))
    check("returned shape on an infeasible case without that label allowed is a wrong label",
          k.verdict(kernel, filleted(solid(1.0)), infeasible)[0] == "wrong label")
    check("no closed form is a harness error",
          v(look, filleted(solid(990.0)), k.Truth(volume=None, solids=1)) == "harness error")

    # A null result after done must be judged as a null result, with or without a public-path volume (S1).
    null_case = k.Case("t_null", "kernel case", "kernel_null_result", "t_look", ("kernel_null_result",), "")
    for name, extra in (("public path gave a volume", {"cadquery_volume": 500.0}),
                        ("public path raised", {"cadquery_volume": None, "cadquery_error": "ValueError: Null"}),
                        ("no public path", {})):
        o = dict(obs("cut", [A, B], {"null": True}), **extra)
        check(f"null after done, {name}", k.verdict(null_case, o, truth) == ("named failure", "kernel_null_result"),
              k.verdict(null_case, o, truth))
        row = k.Row(null_case, truth, dict(o, versions={}), *k.verdict(null_case, o, truth))
        check(f"null row renders, {name}", "`t_null`" in k.render_markdown([row], {}))

    # Recorded fields are shown in the report (S4).
    noted = dict(obs("cut", [A, B], solid(500.0)), fuzzy_value=1e-7, fuzzy=False, cadquery_volume=None,
                 cadquery_error="ValueError: boom", exit_after_record=0xC0000005)
    notes = k.observation_notes(noted)
    check("notes show the fuzzy value", "fuzzy 1e-07 mm (default)" in notes, notes)
    check("notes show the public-path error", "ValueError: boom" in notes, notes)
    check("notes show an exit after the record", "0xC0000005" in notes, notes)

    # The scorer's path (public CadQuery API) must agree with the direct kernel call.
    agree = obs("cut", [A, B], solid(500.0))
    agree["cadquery_volume"] = 500.0
    check("public path agrees", v(look, agree) == "correct")
    differ = dict(agree, cadquery_volume=500.1)
    check("public path differs", v(look, differ) == "path mismatch")
    raised = dict(agree, cadquery_volume=None, cadquery_error="ValueError: x")
    check("public path raised", v(look, raised) == "path mismatch")
    check("cases without a public run are not judged on it", k.path_agrees(obs("cut", [A, B], solid(1.0)), truth)
          is None)

    for text in ("unlabelled wrong", "false flag", "wrong label", "harness error", "path mismatch",
                 "correct (structure only)"):
        check(f"{text} fails", not k.passed(text))
    for text in ("correct", "named failure", "loud failure"):
        check(f"{text} passes", k.passed(text))


def test_parse_child() -> None:
    lines = "\n".join([
        '{"versions": {"ocp": "7.9.3.1", "occt": "7.9.3"}}',
        "some kernel chatter",
        '{"breadcrumb": "enter", "op": "cutThruAll"}',
        '{"breadcrumb": "exit", "op": "cutThruAll"}',
        '{"breadcrumb": "enter", "op": "fillet"}',
    ])
    win = k.parse_child(lines, 0xC0000005)
    check("Windows access violation inside fillet", win["status"] == "crashed" and win["open_breadcrumb"] == "fillet",
          win)
    posix = k.parse_child(lines, -11)
    check("POSIX SIGSEGV inside fillet", posix["status"] == "crashed" and posix["open_breadcrumb"] == "fillet")
    closed = k.parse_child("\n".join(lines.splitlines()[:4]), -11)
    check("crash after the kernel call returned", closed["status"] == "crashed" and closed["open_breadcrumb"] is None)
    check("ordinary non-zero exit is a harness error", k.parse_child(lines, 1, "Traceback\nValueError: x")["status"]
          == "error")
    check("timeout", k.parse_child(lines, None)["status"] == "timeout")
    rec = k.parse_child(lines + '\n{"record": {"status": "returned"}}', 0)
    check("record with versions", rec["status"] == "returned" and rec["versions"]["occt"] == "7.9.3", rec)
    late = k.parse_child(lines + '\n{"record": {"status": "returned"}}', 0xC0000005)
    check("a complete record stands if the process dies at exit",
          late["status"] == "returned" and late["exit_after_record"] == 0xC0000005, late)
    for code in (-9, -15, 0xC000013A, 1):  # SIGKILL, SIGTERM, Ctrl-C on Windows, ordinary failure
        killed = k.parse_child(lines, code)
        check(f"exit {code} is not a crash of its own", killed["status"] == "error", killed)
    for code in (1, -9, 0xC000013A):  # a record followed by an ordinary failure or an external kill does not stand
        kept = k.parse_child(lines + '\n{"record": {"status": "returned"}}', code)
        check(f"record then exit {code} is a harness error", kept["status"] == "error", kept)
    check("crash-class codes", all(k.crash_exit(c) for c in (-11, -6, -7, -5, 0xC0000005, 0xC00000FD, 0xC0000409,
                                                             0xC000008E)))
    check("not crash-class", not any(k.crash_exit(c) for c in (0, 1, 2, -9, -15, 0xC000013A)))
    check("abort() exit 3 is a crash on Windows only", k.crash_exit(3) == (k.os.name == "nt"))


# --------------------------------------------------------------------------
# Real child process, exit status and output paths
# --------------------------------------------------------------------------

def run_main(argv: list[str]) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = k.main(argv)
    return code, buf.getvalue()


def test_crash_isolation_and_cli() -> None:
    o = k.run_case("crash_lookalike", timeout=120)
    check("real crash ends only its case", o["status"] == "crashed" and k.crash_exit(o["returncode"]), o)
    check("real crash has no kernel call open", o.get("open_breadcrumb") is None, o)
    row = k.evaluate(k.CASE_BY_ID["crash_lookalike"], o)
    check("real crash look-alike verdict", row.verdict == "correct" and row.label is None, row.verdict)

    code, out = run_main(["--case", "crash_lookalike", "--jobs", "1"])
    report_lines = [line for line in out.splitlines() if line.startswith("report: ")]
    path = Path(report_lines[0][len("report: "):]) if report_lines else None
    check("default report goes to a temporary folder", path is not None and path.is_file()
          and Path(tempfile.gettempdir()).resolve() in path.resolve().parents, out)
    check("suite passes on the look-alike", code == 0, out)
    if path is not None and path.parent.name.startswith("kernel-defect-suite-"):
        shutil.rmtree(path.parent, ignore_errors=True)

    with tempfile.TemporaryDirectory() as tmp:
        chosen = Path(tmp) / "sub" / "table.md"
        code, out = run_main(["--case", "crash_lookalike", "--out", str(chosen)])
        raw = chosen.read_bytes() if chosen.is_file() else b""
        check("--out writes the chosen file", code == 0 and raw, out)
        check("report is LF only", b"\r\n" not in raw)
        check("report has no em dash", chr(0x2014).encode() not in raw)
        text = raw.decode("utf-8")
        check("report has the verdict table", "| Case | Role (pair) | Truth | OCCT result | OCCT says done? | Verdict |"
              in text)

        # An unlabelled wrong result must fail the suite (synthetic observation).
        real_run_case = k.run_case
        k.run_case = lambda case_id, timeout=0.0: obs("cut", [solid(k.CYL_R_BIG), solid(k.CYL_R_SMALL)],
                                                      solid(1.0))
        try:
            code, out = run_main(["--case", "cyl_cut", "--out", str(Path(tmp) / "wrong.md")])
        finally:
            k.run_case = real_run_case
        wrong = (Path(tmp) / "wrong.md").read_text(encoding="utf-8")
        check("unlabelled wrong fails the suite", code == 1 and "**unlabelled wrong**" in wrong, out)
        check("failing case named in the summary", "Failing: cyl_cut." in wrong)


def main() -> int:
    test_truth()  # first: it checks that no kernel module was imported
    test_case_table()
    test_classifier()
    test_verdicts()
    test_parse_child()
    test_crash_isolation_and_cli()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s):")
        for f in FAILURES:
            print(f"  FAIL {f}")
        return 1
    print("kernel defect suite self-test: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
