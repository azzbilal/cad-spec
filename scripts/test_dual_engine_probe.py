"""Self-test for scripts/dual_engine_probe.py.

Expected values come from construction or hand derivation, never from the code under test (P31):

- the comparison rule on synthetic series that are exact in binary: Richardson value and meshing error, the
  agreement boundary triplet (at the tolerance, just inside, just outside), the refusal when the observed
  convergence ratio is below 2 (and at exactly 2), a sign change, a polyhedral (exact) twin;
- every outcome of a call (agree, flag on volume, flag on topology, twin mismatch, refused for an unstable
  topology or a missing OCCT topology) and of a case (agrees, caught, false flag, harness error), on
  synthetic OCCT records and twin runs;
- the twin's construction against hand values: the inscribed n-gon factor n sin(2 pi / n) / (2 pi) for
  cylinders and revolves, chord-polygon areas of the rounded rectangle and the fillet spandrel, the Euler
  characteristic and solid and cavity counts of hand-built meshes;
- twins of real cases against the suite's construction truths (closed forms, SDF with its accuracy), at
  small segment counts;
- two real cases end to end (OCCT child process and twin): case 3's first hole is caught by its volume
  change, and xb_p3 (a d6 bore tangent to the d10 wall at one point) agrees in volume and topology;
- the report: LF only, no em dash, its sections.

    python scripts/test_dual_engine_probe.py        (needs CadQuery and manifold3d)
"""

from __future__ import annotations

import math
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dual_engine_probe as d
import kernel_defect_suite as kds

FAILURES: list[str] = []
LEVELS = (64, 128, 256)  # small, for speed; the probe's default is 256, 512, 1024


def check(name: str, condition: bool, detail: Any = "") -> None:
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def k_n(n: int) -> float:
    """Area of an inscribed regular n-gon over the circle's area."""
    return n * math.sin(2 * math.pi / n) / (2 * math.pi)


# --------------------------------------------------------------------------
# The comparison rule (plain Python, binary-exact series)
# --------------------------------------------------------------------------

def test_quantity() -> None:
    # Levels 0, 12, 15: d1 = 12, d2 = 3, ratio 4, Q_ext = 15 + 3/3 = 16, E = 1, tol = 3 x 1 + 0.25 = 3.25.
    q = d.Quantity(19.25, (0.0, 12.0, 15.0), 0.25)
    check("richardson value", q.ext == 16.0, q.ext)
    check("meshing error", q.err == 1.0, q.err)
    check("tolerance 3 E + slack", q.tol == 3.25, q.tol)
    check("ratio 4", q.ratio == 4.0, q.ratio)
    check("at the tolerance: agrees", q.agrees, q.diff)
    check("just inside: agrees", d.Quantity(19.0, (0.0, 12.0, 15.0), 0.25).agrees)
    check("just outside: disagrees", not d.Quantity(19.5, (0.0, 12.0, 15.0), 0.25).agrees)
    check("below, at the tolerance: agrees", d.Quantity(12.75, (0.0, 12.0, 15.0), 0.25).agrees)
    check("below, outside: disagrees", not d.Quantity(12.5, (0.0, 12.0, 15.0), 0.25).agrees)
    # Convergence: ratio exactly 2 (order p = 1) is established, below 2 is refused, a sign change is refused.
    check("ratio 2 established", d.Quantity(0.0, (0.0, 3.0, 4.5), 0.0).established)
    check("ratio 12/7 refused", not d.Quantity(0.0, (0.0, 3.0, 4.75), 0.0).established)
    check("ratio 1 refused", not d.Quantity(0.0, (0.0, 3.0, 6.0), 0.0).established)
    check("sign change refused", not d.Quantity(0.0, (0.0, 2.0, 1.0), 0.0).established)
    # A polyhedral twin: no meshing error at all.
    exact = d.Quantity(5.0, (5.0, 5.0, 5.0), 1e-9)
    check("polyhedral twin: ratio None, E 0, agrees", exact.ratio is None and exact.err == 0 and exact.agrees)
    check("polyhedral twin: off by more than slack disagrees", not d.Quantity(5.0 + 2e-9, (5.0,) * 3, 1e-9).agrees)
    # Differences within slack but nonzero: established (no meshing error to speak of).
    check("noise within slack established", d.Quantity(1.0, (1.0, 1.0 + 2**-40, 1.0), 1e-9).established)


def test_occt_topo_and_roles() -> None:
    check("occt topo", d.occt_topo({"null": False, "solids": 2, "shells": 3, "euler": 6}) == (2, 1, 6))
    check("occt topo missing fields", d.occt_topo({"null": False, "solids": 1}) is None)
    check("occt topo null", d.occt_topo({"null": True}) is None)
    labels = ["cut P port", "cut A port"]
    check("roles, correct chain", d.call_roles("hunt2", labels, True) == ["correct", "correct"])
    check("roles, wrong chain", d.call_roles("hunt2", labels, False) == ["correct", "defective"])
    check("roles, downstream", d.call_roles("hunt3_full", [f"cut bolt hole {i}" for i in (1, 2)], False)
          == ["defective", "downstream"])
    try:
        d.call_roles("hunt2", ["cut P port"], False)
        check("roles, missing defective call raises", False)
    except ValueError:
        pass
    every = {c.id for c in kds.CASES}
    check("every suite case has a twin or no boolean", set(d.TWINS) | set(d.NO_BOOLEAN) == every,
          every ^ (set(d.TWINS) | set(d.NO_BOOLEAN)))
    check("defective calls name twin cases", set(d.DEFECTIVE_CALL) <= set(d.TWINS))
    check("wrong-by-truth cases all have a defective call",
          {c.id for c in kds.CASES if c.role == "kernel case" and c.id in d.TWINS} <= set(d.DEFECTIVE_CALL),
          {c.id for c in kds.CASES if c.role == "kernel case"} - set(d.DEFECTIVE_CALL))


# --------------------------------------------------------------------------
# Outcomes on synthetic records
# --------------------------------------------------------------------------

def desc(volume: float, solids: int = 1, shells: int | None = None, euler: int = 2) -> dict[str, Any]:
    return {"null": False, "solids": solids, "valid": True, "boundary": True, "max_tol": 1e-7, "max_edge_tol": 1e-7,
            "volume": volume, "shells": solids if shells is None else shells, "euler": euler}


def call(case: str, *, delta: tuple[float, float, float, float] = (-10.0, -12.0, -12.5, -12.6875),
         tool: tuple[float, float, float, float] = (8.0, 9.5, 9.875, 10.0),
         twin_topos: tuple[d.Topo, ...] = ((1, 0, 0),) * 3, occt_topo: d.Topo | None = (1, 0, 0),
) -> d.CallCheck:
    """A call whose twin series converge at ratio 4: delta levels -10, -12, -12.5 (ext -12.6666..), tool levels
    8, 9.5, 9.875 (ext 10, E 0.125). The last element of each tuple is OCCT's value."""
    return d.CallCheck(
        case, "cut", "cut", "correct",
        tool=d.Quantity(tool[3], tool[:3], 1e-6), operand=d.Quantity(100.0, (100.0,) * 3, 1e-6),
        delta=d.Quantity(delta[3], delta[:3], 1e-6), occt_tool_topo=(1, 0, 2), occt_topo=occt_topo,
        twin_tool_topo=(1, 0, 2), twin_topos=twin_topos, costs=(0.001, 0.002, 0.004), occt_seconds=0.001)


def test_call_outcomes() -> None:
    # Twin delta -10, -12, -12.5: E = 0.5/3, ext = -12.5 - 0.5/3; OCCT -12.6875 is 0.02 from it, inside 0.5.
    check("agree", call("x").outcome == "agree", call("x").outcome)
    check("flag on volume", call("x", delta=(-10.0, -12.0, -12.5, -14.0)).outcome == "flag")
    flagged = call("x", occt_topo=(1, 0, -1))
    check("flag on topology", flagged.outcome == "flag" and flagged.components == {"euler"}, flagged.components)
    check("solid count mismatch", call("x", occt_topo=(2, 0, 0)).components == {"solids/cavities"})
    check("twin mismatch on the tool", call("x", tool=(8.0, 9.5, 9.875, 12.0)).outcome == "twin mismatch")
    check("refused: unstable twin topology",
          call("x", twin_topos=((1, 0, 0), (1, 0, 2), (1, 0, 0))).outcome.startswith("refused"))
    check("refused: delta not converging", call("x", delta=(-10.0, -11.0, -12.0, -12.0)).outcome.startswith("refused"))
    check("refused: no OCCT topology", call("x", occt_topo=None).outcome.startswith("refused"))


def chain_obs(volumes: list[tuple[str, float, float, float]], final: float, final_euler: int) -> dict[str, Any]:
    """A synthetic OCCT chain record: (label, operand A, tool, result) per cut."""
    ops = [{"kind": "cut", "op": lab, "status": "returned", "build_seconds": 0.01,
            "operands": [desc(va), desc(vb)], "result": desc(vr, euler=final_euler)} for lab, va, vb, vr in volumes]
    return {"status": "returned", "kind": "chain", "done": True, "chain": ops, "final": desc(final, euler=final_euler)}


def twin_runs(labels: list[str], va: list[float], vb: list[float], dr: list[list[float]], final: list[float],
              topo: d.Topo) -> list[d.TwinRun]:
    """Three levels; dr[i] are the result-minus-operand values of call i at the three levels."""
    runs = []
    for lev in range(3):
        calls = [d.TwinCall(lab, "cut", va[i], vb[i], va[i] + dr[i][lev], (1, 0, 2), topo, 0.001 * (lev + 1))
                 for i, lab in enumerate(labels)]
        runs.append(d.TwinRun(64 * 2**lev, calls, final[lev], topo, 0.01))
    return runs


def test_case_outcomes() -> None:
    # hunt2 (wrong by truth): OCCT removes 412 mm3 too much at the A cut. Twin series exact in binary.
    truth = kds.truth_for("hunt2").volume
    assert truth is not None
    labels = ["cut P port", "cut A port"]
    p_removed = 3218.0
    obs = chain_obs([("cut P port", 240000.0, 4000.0, 240000.0 - p_removed),
                     ("cut A port", 240000.0 - p_removed, 3000.0, truth - 412.0)], truth - 412.0, 0)
    runs = twin_runs(labels, [240000.0, 240000.0 - p_removed], [4000.0, 3000.0],
                     [[-p_removed] * 3, [truth - 240000.0 + p_removed] * 3], [truth] * 3, (1, 0, 0))
    c = d.compare("hunt2", obs, runs)
    check("wrong case caught on its volume change", c.outcome == "caught", (c.outcome, c.error))
    check("defective call flagged, earlier call agrees",
          [k.outcome for k in c.calls] == ["agree", "flag"], [k.outcome for k in c.calls])
    # The nominal twin with the right result: agrees. And with one Euler mismatch only: false flag.
    truth = kds.truth_for("hunt2_nom").volume
    assert truth is not None
    good = chain_obs([("cut P port", 240000.0, 4000.0, 240000.0 - p_removed),
                      ("cut A port", 240000.0 - p_removed, 3000.0, truth)], truth, 0)
    ok = d.compare("hunt2_nom", good, twin_runs(labels, [240000.0, 240000.0 - p_removed], [4000.0, 3000.0],
                                                [[-p_removed] * 3, [truth - 240000.0 + p_removed] * 3],
                                                [truth] * 3, (1, 0, 0)))
    check("correct case agrees", ok.outcome == "agrees", (ok.outcome, ok.error, ok.final_disagreements))
    ff = d.compare("hunt2_nom", good, twin_runs(labels, [240000.0, 240000.0 - p_removed], [4000.0, 3000.0],
                                                [[-p_removed] * 3, [truth - 240000.0 + p_removed] * 3],
                                                [truth] * 3, (1, 0, 2)))
    check("correct case with an Euler mismatch is a false flag", ff.outcome == "false flag", ff.outcome)
    check("its components are Euler only", ff.components() == {"euler"}, ff.components())
    # Twin calls that do not match OCCT's: harness error, never a verdict.
    bad = d.compare("hunt2_nom", good, twin_runs(["cut P port", "cut B"], [240000.0, 236000.0], [4000.0, 3000.0],
                                                 [[-p_removed] * 3, [-2816.0] * 3], [truth] * 3, (1, 0, 0)))
    check("twin with other calls is a harness error", bad.harness_error and bad.outcome.startswith("harness"),
          bad.outcome)
    # A tool the twin does not reproduce: harness error.
    mism = d.compare("hunt2_nom", good, twin_runs(labels, [240000.0, 240000.0 - p_removed], [4000.0, 3100.0],
                                                  [[-p_removed] * 3, [truth - 240000.0 + p_removed] * 3],
                                                  [truth] * 3, (1, 0, 0)))
    check("tool mismatch is a harness error", mism.outcome == "harness error: twin mismatch", mism.outcome)
    # The delivered shape: a quantity whose meshing error is not established, a twin topology that changes
    # between levels, or a missing OCCT topology is refused, never a flag and never agreement.
    unconverged = d.compare("hunt2_nom", good, twin_runs(labels, [240000.0, 240000.0 - p_removed], [4000.0, 3000.0],
                                                         [[-p_removed] * 3, [truth - 240000.0 + p_removed] * 3],
                                                         [truth - 3.0, truth - 1.5, truth], (1, 0, 0)))
    check("delivered volume at ratio 1 is refused", unconverged.outcome == "refused", unconverged.outcome)
    runs = twin_runs(labels, [240000.0, 240000.0 - p_removed], [4000.0, 3000.0],
                     [[-p_removed] * 3, [truth - 240000.0 + p_removed] * 3], [truth] * 3, (1, 0, 0))
    runs[1].final_topo = (1, 0, 2)
    unstable = d.compare("hunt2_nom", good, runs)
    check("delivered topology unstable across levels is refused", unstable.outcome == "refused", unstable.outcome)
    no_topo = dict(good, final={k: v for k, v in good["final"].items() if k not in ("shells", "euler")})
    missing = d.compare("hunt2_nom", no_topo, twin_runs(labels, [240000.0, 240000.0 - p_removed], [4000.0, 3000.0],
                                                        [[-p_removed] * 3, [truth - 240000.0 + p_removed] * 3],
                                                        [truth] * 3, (1, 0, 0)))
    check("missing OCCT delivered topology is refused", missing.outcome == "refused", missing.outcome)
    s = d.summary([c, ok, ff, mism])
    check("summary counts", (len(s["caught"]), len(s["wrong"]), len(s["false_flags"]), len(s["right"]))
          == (1, 1, 1, 2), (len(s["caught"]), len(s["wrong"]), len(s["false_flags"]), len(s["right"])))
    check("summary names the harness error", [x.case_id for x in s["harness_errors"]] == ["hunt2_nom"])
    text = d.render([c, ok, ff], {"ocp": "7.9.3.1.1"}, LEVELS)
    check("report LF only", "\r\n" not in text)
    check("report no em dash", chr(0x2014) not in text)
    for heading in ("## Verdicts", "## Summary", "## By compared quantity", "## Per call"):
        check(f"report has {heading}", heading in text)


# --------------------------------------------------------------------------
# Twin construction against hand values (manifold3d)
# --------------------------------------------------------------------------

def test_construction() -> None:
    import manifold3d as m3

    mf = m3.Manifold
    for n in (16, 64, 256):
        v = d.cyl((1.0, 2.0, 3.0), (0.0, 1.0, 0.0), 2.0, 5.0, n).volume()
        check(f"cylinder n {n}: pi r^2 h k_n", math.isclose(v, math.pi * 4 * 5 * k_n(n), rel_tol=1e-12), v)
        ring = d.revolve([(1.0, 0.0), (3.0, 0.0), (3.0, 2.0), (1.0, 2.0)], (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), n)
        check(f"revolve n {n}: pi (ro^2 - ri^2) h k_n",
              math.isclose(ring.volume(), math.pi * 8 * 2 * k_n(n), rel_tol=1e-12), ring.volume())
        lo, hi = ring.bounding_box()[0], ring.bounding_box()[3]
        check(f"revolve n {n}: placed along +x", math.isclose(lo, 0.0, abs_tol=1e-12) and math.isclose(hi, 2.0),
              ring.bounding_box())
    q = 8
    rr = d.rounded_rect(20.0, 28.0, 6.0, 4 * q)
    expect = 4 * 20 * 28 - 4 * 36 + 4 * (q / 2) * 36 * math.sin(math.pi / (2 * q))
    check("rounded rectangle area (4 chord fans)", math.isclose(kds.polygon_area(rr), expect, rel_tol=1e-12),
          (kds.polygon_area(rr), expect))
    fill = d.concave_fill(45.0, 10.0, 4.0, 4 * q)
    expect = (4 + 1) * 1 + 4 * 1 + 16 - (q / 2) * 16 * math.sin(math.pi / (2 * q))
    check("fillet spandrel area (overlap strips plus chord spandrel)",
          math.isclose(kds.polygon_area(fill), expect, rel_tol=1e-12), (kds.polygon_area(fill), expect))
    cube = mf.cube([10.0, 10.0, 10.0])
    check("topology: cube", d.mtopo(cube) == (1, 0, 2), d.mtopo(cube))
    through = cube - mf.cylinder(12.0, 2.0, 2.0, 32).translate([5.0, 5.0, -1.0])
    check("topology: one through hole, genus 1", d.mtopo(through) == (1, 0, 0), d.mtopo(through))
    hollow = cube - mf.cube([2.0, 2.0, 2.0]).translate([4.0, 4.0, 4.0])
    check("topology: one cavity", d.mtopo(hollow) == (1, 1, 4), d.mtopo(hollow))
    two = mf.compose([cube, cube.translate([20.0, 0.0, 0.0])])
    check("topology: two solids", d.mtopo(two) == (2, 0, 4), d.mtopo(two))
    crossed = (mf.cube([60.0, 60.0, 40.0]).translate([-30.0, -30.0, -20.0])
               - d.cyl((-60.0, 0.0, 0.0), (1.0, 0.0, 0.0), 5.0, 120.0, 64)
               - d.cyl((0.0, -60.0, 0.0), (0.0, 1.0, 0.0), 4.0, 120.0, 64))
    check("topology: crossed through bores, genus 3", d.mtopo(crossed) == (1, 0, -4), d.mtopo(crossed))
    # Sphere crescent converges at 1/n^2 to pi d (r^2 - d^2 / 12) (kds.sphere_crescent, closed form).
    vals = tuple((mf.sphere(10.0, n) - mf.sphere(10.0, n).translate([1e-4, 0.0, 0.0])).volume() for n in LEVELS)
    cres = d.Quantity(kds.sphere_crescent(10.0, 1e-4), vals, 0.0)  # type: ignore[arg-type]
    check("crescent ratio about 4", cres.ratio is not None and 3.5 < cres.ratio < 4.5, cres.ratio)
    check("crescent extrapolates to the closed form", cres.agrees, (cres.ext, cres.occt, cres.tol))


def test_twins_against_truth() -> None:
    """Twins against the suite's construction truths (P31: closed forms, or SDF with its stated accuracy)."""
    for cid in d.TWINS:  # every twin (blind review): the claim in design note 9.1 rests on this loop
        truth = kds.truth_for(cid)
        assert truth.volume is not None
        runs = [d.run_twin(cid, n) for n in LEVELS]
        q = d.Quantity(truth.volume, tuple(r.final_volume for r in runs),  # type: ignore[arg-type]
                       d.SLACK_REL * max(truth.va or 0.0, truth.vb or 0.0, truth.volume))
        ok = q.established and abs(q.diff) <= q.tol + truth.accuracy
        check(f"twin {cid} matches its truth", ok, (q.ext, truth.volume, q.err, q.ratio, truth.accuracy))
        check(f"twin {cid} topology stable", len({r.final_topo for r in runs}) == 1, [r.final_topo for r in runs])
        check(f"twin {cid} solid count", runs[-1].final_topo[0] == truth.solids, runs[-1].final_topo)


def test_end_to_end() -> None:
    """Real OCCT child processes and twins."""
    checks, versions = d.run_probe(["hunt3_hole1", "xb_p3"], LEVELS, jobs=2)
    by = {c.case_id: c for c in checks}
    h3 = by["hunt3_hole1"]
    check("hunt3_hole1 caught", h3.outcome == "caught", (h3.outcome, h3.error))
    hole = [k for k in h3.calls if k.label == "cut bolt hole 1"]
    check("hunt3_hole1: the hole's volume change disagrees", bool(hole) and "volume" in hole[0].components,
          [(k.label, k.components) for k in h3.calls])
    xb = by["xb_p3"]
    bore = [k for k in xb.calls if k.label == "cut bore B"]
    # Hand: block with a d10 through bore and a d6 through bore crossing it, tangent at one point: one passage
    # with four mouths, genus 3, Euler characteristic -4 in both engines (the tangent loops are one hole).
    check("xb_p3: the bore B call agrees",
          bool(bore) and bore[0].outcome == "agree" and bore[0].occt_topo == (1, 0, -4),
          [(k.label, k.outcome, k.occt_topo, k.twin_topo) for k in bore])
    check("xb_p3 agrees", xb.outcome == "agrees", (xb.outcome, xb.components()))
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "r.md"
        kds.write_text(out, d.render(checks, versions, LEVELS))
        raw = out.read_bytes()
        check("written report LF only", b"\r\n" not in raw)
        check("written report no em dash", chr(0x2014).encode() not in raw)


def main() -> int:
    test_quantity()
    test_occt_topo_and_roles()
    test_call_outcomes()
    test_case_outcomes()
    test_construction()
    test_twins_against_truth()
    test_end_to_end()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s):")
        for f in FAILURES:
            print(f"  FAIL {f}")
        return 1
    print("dual engine probe self-test: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
