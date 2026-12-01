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


def _elliptic_ke(k_mod: float) -> tuple[float, float]:
    """Complete elliptic integrals K(k) and E(k) by the arithmetic-geometric mean (no quadrature)."""
    a, b, c = 1.0, math.sqrt(1.0 - k_mod * k_mod), k_mod
    total = 0.5 * c * c
    for n in range(1, 40):  # quadratic convergence: a handful of steps reach rounding
        a, b, c = (a + b) / 2, math.sqrt(a * b), (a - b) / 2
        total += 2 ** (n - 1) * c * c
        if abs(c) <= 1e-17 * a:
            break
    big_k = math.pi / (2 * a)
    return big_k, big_k * (1 - total)


def test_hunt_and_part_truth() -> None:
    # Pappus by edges against shapes whose volume is known by hand.
    check("revolved rectangle is a cylinder",
          math.isclose(k.revolved_volume([(0, 0), (3, 0), (3, 5), (0, 5)], 0.0, 100.0), math.pi * 9 * 5))
    check("revolved triangle is a cone",
          math.isclose(k.revolved_volume([(0, 0), (2, 0), (0, 6)], 0.0, 100.0), math.pi * 4 * 6 / 3))
    check("clipping keeps s >= 0 only",
          math.isclose(k.revolved_volume([(0, -2), (3, -2), (3, 5), (0, 5)], 0.0, 100.0), math.pi * 9 * 5))
    check("clipping keeps s <= s_max only",
          math.isclose(k.revolved_volume([(0, 0), (3, 0), (3, 51), (0, 51)], 0.0, 50.0), math.pi * 9 * 50))
    # A drilled port by hand: case 2's P (d10 x 34, spot face d18 x 2.5, 1 x 45 deg chamfer, 118 deg point).
    # Inside the block: chamfer frustum r 10 -> 9 over 1 mm, spot face r 9 from 1 to 2.5, bore r 5 from
    # 2.5 to 34, point cone r 5 of height 5 / tan 59.
    hand = (math.pi / 3 * 1 * (100 + 90 + 81) + math.pi * 81 * 1.5 + math.pi * 25 * 31.5
            + math.pi * 25 * (5 / math.tan(math.radians(59))) / 3)
    p_prof = k.parts.hunt_port_profile(10, 34, 18, 2.5, 1.0)
    check("P port by hand", math.isclose(k.revolved_volume(p_prof, 0.0, 50.0), hand, rel_tol=1e-12),
          (k.revolved_volume(p_prof, 0.0, 50.0), hand))
    check("drill point cone", math.isclose(k.drill_tip_cone(5.0), math.pi * 25 * (5 / math.tan(math.radians(59))) / 3))

    # Bicylinder against the closed form in elliptic integrals (AGM, no quadrature):
    # V(a, b) = 8a/3 [(a^2 + b^2) E(b/a) - (a^2 - b^2) K(b/a)], a >= b; Steinmetz 16 r^3 / 3 at a = b.
    check("Steinmetz solid", math.isclose(k.bicylinder(5.0, 5.0)[0], 16 * 125 / 3, rel_tol=1e-12))
    for a, b in ((5.0, 4.0), (5.0, 3.0), (8.0, 3.0), (5.0000005, 5.0)):
        big_k, big_e = _elliptic_ke(b / a)
        closed = 8 * a / 3 * ((a * a + b * b) * big_e - (a * a - b * b) * big_k)
        got, err = k.bicylinder(a, b)
        check(f"bicylinder {a}, {b}", math.isclose(got, closed, rel_tol=1e-10) and err < 1e-8, (got, closed, err))
    try:
        k.bicylinder(3.0, 5.0)
        check("bicylinder refuses the smaller radius first", False)
    except ValueError:
        pass
    # Offset axes (xb_p3) against a midpoint rule in z, a different variable and rule.
    n, lo, hi = 200000, -1.0, 5.0
    h = (hi - lo) / n
    mid = sum(4 * math.sqrt(max(25 - z * z, 0.0)) * math.sqrt(max(9 - (z - 2) ** 2, 0.0))
              for z in (lo + (i + 0.5) * h for i in range(n))) * h
    got, err = k.bicylinder(5.0, 3.0, 2.0)
    check("offset bicylinder", math.isclose(got, mid, rel_tol=1e-7), (got, mid, err))

    # Fillet spandrel (case 3): area r^2 (1 - pi/4) and centroid radius, against a midpoint rule in (rho, z).
    r, n = 4.0, 20000
    h = r / n
    area = moment = 0.0
    for i in range(n):
        x = (i + 0.5) * h          # distance from the body wall, 0..r
        height = r - math.sqrt(max(r * r - (r - x) ** 2, 0.0))  # spandrel height at x
        area += height * h
        moment += height * h * (45.0 + x)
    check("spandrel by Pappus", math.isclose(2 * math.pi * moment, k.hunt3_stock() - math.pi * 45**2 * 70
                                             - math.pi * (65**2 - 45**2) * 10, rel_tol=1e-6))

    # Closed forms against the copied independent truths (manifold3d), within the copied accuracy.
    for cid in ("hunt1_full", "hunt1_full_nom", "hunt2", "hunt2_nom", "hunt3_full", "hunt3_full_nom"):
        copied, acc, _ = k.COPIED_TRUTH[cid]
        got = k.truth_for(cid).volume
        check(f"{cid} closed form within the copied truth", abs(got - copied) <= acc, (got, copied, acc))
    copied, acc, _ = k.COPIED_TRUTH["hunt1_cartridge"]
    check("hunt1_cartridge closed form within the copied truth",
          abs(k.truth_for("hunt1_cartridge").volume - copied) <= acc)
    check("REPORT.md closed form of case 2 (233965.26)", round(k.hunt2_volume(10.0), 2) == 233965.26)
    check("case 2 overlap is half a Steinmetz solid plus the point (412.0 mm3, REPORT.md)",
          round(16 * 125 / 3 / 2 + k.drill_tip_cone(5.0), 1) == 412.0)
    check("case 3 hole holds 636.17 mm3 (README)", round(math.pi * 4.5**2 * 10, 2) == 636.17)

    # Cross-bore by hand: xb_p2 is the block minus two d10 x 60 bores plus the Steinmetz solid.
    check("xb_p2 by hand", math.isclose(k.truth_for("xb_p2").volume, 144000 - 2 * math.pi * 25 * 60 + 16 * 125 / 3))
    # xb_p5: d10 through z (40 long), d6 blind 30 mm to the axis, half the bicylinder shared.
    big_k, big_e = _elliptic_ke(3 / 5)
    v53 = 8 * 5 / 3 * ((25 + 9) * big_e - (25 - 9) * big_k)
    check("xb_p5 by hand", math.isclose(k.truth_for("xb_p5").volume,
                                        144000 - math.pi * 25 * 40 - math.pi * 9 * 30 + v53 / 2, rel_tol=1e-12))
    big_k, big_e = _elliptic_ke(4 / 5)
    v54 = 8 * 5 / 3 * ((25 + 16) * big_e - (25 - 16) * big_k)
    # xb_p1: d10 along x and d8 along y, both through the 60 mm block, perpendicular and intersecting.
    check("xb_p1 by hand", math.isclose(k.truth_for("xb_p1").volume,
                                        144000 - math.pi * 25 * 60 - math.pi * 16 * 60 + v54, rel_tol=1e-12))
    # xb_p4: d10 along z (40 long); d8 at 45 degrees leaves through top and bottom, so its length inside is
    # 40 / cos 45; the shared volume is the perpendicular one divided by sin 45.
    s45 = math.sqrt(0.5)
    check("xb_p4 by hand", math.isclose(k.truth_for("xb_p4").volume,
                                        144000 - math.pi * 25 * 40 - math.pi * 16 * 40 / s45 + v54 / s45,
                                        rel_tol=1e-12))
    # xb_p6: block 60 x 60 x 50; d10 along z (50 long); blind d6 from x = 30 at 30 degrees below horizontal to
    # the axis: axis length 30 / cos 30; angle to the d10 axis 60 degrees; half the shared volume.
    check("xb_p6 by hand", math.isclose(k.truth_for("xb_p6").volume,
                                        180000 - math.pi * 25 * 50 - math.pi * 9 * 30 / math.cos(math.radians(30))
                                        + v53 / 2 / math.sin(math.radians(60)), rel_tol=1e-12))
    # xb_p3: d6 along y, axis 2 above the d10 axis, both through 60 mm; shared volume from the midpoint rule above.
    check("xb_p3 by hand", math.isclose(k.truth_for("xb_p3").volume,
                                        144000 - math.pi * 25 * 60 - math.pi * 9 * 60 + mid, rel_tol=1e-10))
    for cid in ("part_manifold", "part_pump", "part_bracket"):
        t = k.truth_for(cid)
        check(f"{cid} truth is copied with its accuracy", t.accuracy > 0 and "occt-hunt" in t.source, t)
        check(f"{cid} slack is the copied accuracy", t.slack == t.accuracy)


def test_case_table() -> None:
    ids = [c.id for c in k.CASES]
    check("case ids unique", len(ids) == len(set(ids)))
    for c in k.CASES:
        check(f"{c.id} role", c.role in ("kernel case", "look-alike", "control"), c.role)
        check(f"{c.id} tests a known class", c.tests in k.LABELS or c.tests == k.NO_CLASS, c.tests)
        if c.id.startswith(("hunt", "xb_", "part_")):
            check(f"{c.id} has a chain build", c.id in k.CHAIN_BUILDS)
        if c.known_miss:  # ruling D6: only a kernel case that no class names may be ruled a known miss
            check(f"{c.id} known miss only on a no-class kernel case",
                  c.role == "kernel case" and c.tests == k.NO_CLASS and not c.expected_labels)
        if c.role == "kernel case" and c.tests == k.NO_CLASS:
            # No class names it: it can only come out correct or unlabelled wrong (FP24: not hidden).
            check(f"{c.id} with no class expects no label", c.expected_labels == (), c.expected_labels)
            check(f"{c.id} has a look-alike", c.pair in k.CASE_BY_ID
                  and k.CASE_BY_ID[c.pair].role == "look-alike", c.pair)
        elif c.role == "kernel case":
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
    check("no absolute form left: the threshold applies to the increase only (ruling D5)",
          c(obs("common", [solid(1000.0, max_tol=5e-5), B], solid(999.0, boundary=False, max_tol=5e-5)))[0] is None)
    jump = 1e-5

    # Ruling D5 (30 November 2026): the rule reads the INCREASE over the largest operand tolerance. With
    # operand tolerances of 0 the increase is the result's tolerance itself, exactly, so the triplet is exact.
    zero = [solid(1000.0, max_tol=0.0), solid(1000.0, max_tol=0.0)]

    def tol(max_tol: float, **kw: Any) -> str | None:
        operands = kw.pop("operands", zero)
        return c(obs("common", operands, solid(999.0, boundary=False, max_tol=max_tol), **kw))[0]

    check("increase just under the jump", tol(math.nextafter(jump, 0.0)) is None)
    check("increase at the jump", tol(jump) is None)
    check("increase just over the jump", tol(math.nextafter(jump, 1.0)) == "kernel_tolerance_inconsistent")
    check("increase of the sphere booleans (9.168e-5 over 1e-7)", tol(9.168e-5, operands=[A, B])
          == "kernel_tolerance_inconsistent")
    check("increase of the correct B-spline part (9.0e-7 over 1e-7)", tol(9.0e-7, operands=[A, B]) is None)
    inherited = [solid(1000.0, max_tol=3.34e-5), B]
    check("an inherited tolerance is no increase (the nominal manifold flip)", tol(3.34e-5, operands=inherited)
          is None)
    check("a large absolute tolerance alone is not flagged", tol(1e-3, operands=[solid(1000.0, max_tol=1e-3), B])
          is None)
    check("an increase on top of an inherited tolerance is flagged",
          tol(3.34e-5 + 2e-5, operands=inherited) == "kernel_tolerance_inconsistent")
    check("increase is result minus the largest operand", k.tolerance_increase(
        obs("cut", [solid(1.0, max_tol=0.25), solid(1.0, max_tol=0.5)], solid(1.0, max_tol=0.75))) == 0.25)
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


def test_chains_and_volume_bounds() -> None:
    # Ruling D7: no additivity detector is left in the suite.
    check("additivity removed", not any(hasattr(k, n) for n in ("additivity_check", "additivity_of",
                                                                  "ADDITIVITY_REL_TOL", "PROTOTYPE_BREADCRUMB")))
    # Volume bounds (ruling D6) from hand numbers. A cut removes at most the tool; a common is no larger than
    # either operand; a fuse lies between the larger operand and the sum.
    check("volume-bound tolerance is the volume accuracy, fixed", k.VOLUME_BOUND_REL_TOL == 1e-9)
    check("cut within the bound", k.volume_bound_check("cut", 1000.0, 300.0, 800.0)[::2] == (100.0, True))
    check("cut removing more than the tool fails", not k.volume_bound_check("cut", 1000.0, 300.0, 600.0)[2])
    check("cut removing exactly the tool holds", k.volume_bound_check("cut", 1000.0, 300.0, 700.0)[2])
    check("common no larger than the smaller operand", k.volume_bound_check("common", 1000.0, 300.0, 300.0)[2])
    check("common larger than the smaller operand fails", not k.volume_bound_check("common", 1000.0, 300.0, 301.0)[2])
    check("fuse between max and sum", k.volume_bound_check("fuse", 1000.0, 300.0, 1150.0)[::2] == (150.0, True))
    check("fuse below the larger operand fails", not k.volume_bound_check("fuse", 1000.0, 300.0, 999.0)[2])
    check("fuse above the sum fails", not k.volume_bound_check("fuse", 1000.0, 300.0, 1301.0)[2])
    # Boundary triplet, exact in binary: common with VA = 0, VB = 1 has margin -vr and tolerance 1e-9 x 1.
    limit = k.VOLUME_BOUND_REL_TOL * 1.0
    at = k.volume_bound_check("common", 0.0, 1.0, limit)
    check("margin exactly at minus the tolerance", at[0] == -limit and at[1] == limit, at)
    check("at the limit holds", at[2])
    check("just inside the limit holds", k.volume_bound_check("common", 0.0, 1.0, math.nextafter(limit, 0.0))[2])
    check("just outside the limit fails", not k.volume_bound_check("common", 0.0, 1.0, math.nextafter(limit, 1.0))[2])
    try:
        k.volume_bound_check("fillet", 1.0, 1.0, 1.0)
        check("volume bounds refuse a fillet", False)
    except ValueError:
        pass
    check("a fillet call is not bounded", k.volume_bound_of(
        {"status": "returned", "kind": "fillet", "operands": [A], "result": solid(1.0)}) is None)
    check("a null operand is not bounded", k.volume_bound_of(obs("cut", [{"null": True}, B], solid(1.0))) is None)
    # Case 3 at its recorded volumes (hunt3_hole1, 30 November 2026): the bound holds, which is why it is a
    # known miss. Removed 515425.9087 - 514726.1190 = 699.79 mm3 <= tool 763.41 mm3.
    check("case 3 first hole satisfies the cut bound",
          k.volume_bound_check("cut", 515425.9087376538, 763.4070148223198, 514726.11897406663)[2])

    # Known miss (ruling D6): only an unlabelled wrong result of a case ruled a known miss passes.
    miss = k.Case("t_miss", "kernel case", k.NO_CLASS, "t_look", (), "", known_miss="ruled", known_miss_volume=400.0)
    plain = k.Case("t_plain", "kernel case", k.NO_CLASS, "t_look", (), "")
    t500 = k.Truth(volume=500.0, solids=1, va=1000.0, vb=1000.0)
    wrong_obs = obs("cut", [A, B], solid(400.0))
    check("known miss passes", k.verdict(miss, wrong_obs, t500)[0] == "known miss" and k.passed("known miss"))
    check("the same result without the ruling fails", k.verdict(plain, wrong_obs, t500)[0] == "unlabelled wrong")
    # Only the ruled observation itself is the known miss (blind review 2, finding 1).
    check("a different wrong volume on a known-miss case fails",
          k.verdict(miss, obs("cut", [A, B], solid(399.0)), t500)[0] == "unlabelled wrong")
    check("a wrong solid count on a known-miss case fails",
          k.verdict(miss, obs("cut", [A, B], solid(400.0, solids=2)), t500)[0] == "unlabelled wrong")
    check("a crash outside any kernel call on a known-miss case fails",
          not k.passed(k.verdict(miss, {"status": "crashed", "open_breadcrumb": None, "returncode": 0xC0000005},
                                 t500)[0]))
    check("a ruled volume within the numerical slack is the known miss",
          k.verdict(miss, obs("cut", [A, B], solid(400.0 + 0.5e-6)), t500)[0] == "known miss")
    check("a ruled volume just outside the slack is not",
          k.verdict(miss, obs("cut", [A, B], solid(400.0 + 2e-6)), t500)[0] == "unlabelled wrong")
    check("a known miss without a pinned volume never passes",
          k.verdict(k.Case("t_nopin", "kernel case", k.NO_CLASS, "t_look", (), "", known_miss="ruled"), wrong_obs,
                    t500)[0] == "unlabelled wrong")
    check("case 3 pins its ruled volumes", all(c.known_miss_volume for c in k.CASES if c.known_miss))
    check("a known-miss case that comes out right is correct", k.verdict(miss, obs("cut", [A, B], solid(500.0)),
                                                                         t500)[0] == "correct")
    check("a known-miss case with an unexpected label is a wrong label",
          k.verdict(miss, obs("cut", [A, B], solid(400.0, valid=False)), t500)[0] == "wrong label")
    check("case 3 is ruled a known miss, twice",
          [c.id for c in k.CASES if c.known_miss] == ["hunt3_hole1", "hunt3_full"])
    row = k.Row(miss, t500, dict(wrong_obs, versions={}), *k.verdict(miss, wrong_obs, t500))
    text = k.render_markdown([row], {})
    check("known misses are printed", "## Known misses" in text and "- `t_miss`:" in text, text[-400:])

    # A chain is classified call by call; its label is the first call's, its verdict uses the delivered shape.
    def call(name: str, result: dict[str, Any], operands: list[dict[str, Any]] | None = None,
             **extra: Any) -> dict[str, Any]:
        return dict(obs("cut", operands or [A, B], result), op=name, **extra)

    flip = solid(900.0, boundary=False, max_tol=9.168e-5)
    good_chain = {"status": "returned", "kind": "chain", "done": True,
                  "chain": [call("c1", solid(950.0)), call("c2", solid(900.0))], "final": solid(900.0)}
    bad_chain = dict(good_chain, chain=[call("c1", solid(950.0)), call("c2", flip),
                                        call("c3", solid(0.0, solids=0), operands=[flip, solid(100.0)])],
                     final=solid(0.0, solids=0))
    label, events = k.classify(bad_chain)
    check("chain label is the first call's label", label == "kernel_tolerance_inconsistent", label)
    check("every labelled call is an event", "c2: kernel_tolerance_inconsistent" in events
          and "c3: kernel_empty_result" in events, events)
    check("clean chain has no label", k.classify(good_chain)[0] is None)
    t900 = k.Truth(volume=900.0, solids=1, va=1000.0, vb=1000.0)
    case = k.Case("t_chain", "kernel case", "kernel_tolerance_inconsistent", "t_look",
                  ("kernel_tolerance_inconsistent",), "")
    look = k.Case("t_look", "control", "kernel_tolerance_inconsistent", "", (), "")
    check("clean chain with the right delivered shape is correct", k.verdict(look, good_chain, t900)[0] == "correct")
    check("labelled chain with a wrong delivered shape is a named failure",
          k.verdict(case, bad_chain, t900) == ("named failure", "kernel_tolerance_inconsistent"))
    check("labelled chain with the right delivered shape is a false flag",
          k.verdict(look, dict(good_chain, chain=[call("c1", flip)]), t900)[0] == "false flag")
    check("unlabelled chain with a wrong delivered shape", k.verdict(look, dict(good_chain, final=solid(800.0)),
                                                                    t900)[0] == "unlabelled wrong")
    mismatch = dict(good_chain, chain=[call("c1", solid(950.0), cadquery_volume=951.0), call("c2", solid(900.0))])
    check("a public-path mismatch on any call", k.verdict(look, mismatch, t900)[0] == "path mismatch")
    raised = {"status": "raised", "kind": "chain", "done": False, "raised": "BRepAlgoAPI_cut: IsDone() is false",
              "chain": [call("c1", solid(950.0))]}
    check("a not-done call in a kernel-case chain is a loud failure",
          k.verdict(case, raised, t900)[0] == "loud failure")
    check("a not-done call in a control chain fails", not k.passed(k.verdict(look, raised, t900)[0]))
    # Copied truth: its accuracy, not the integral's slack, decides; the path check keeps the numerical slack.
    copied = k.Truth(volume=900.0, solids=1, accuracy=0.5)
    check("inside the copied accuracy", k.verdict(look, dict(good_chain, final=solid(900.4)), copied)[0] == "correct")
    check("outside the copied accuracy", k.verdict(look, dict(good_chain, final=solid(900.6)), copied)[0]
          == "unlabelled wrong")
    loose = dict(good_chain, chain=[call("c1", solid(950.0), cadquery_volume=950.4), call("c2", solid(900.0))])
    check("path check is not loosened by a copied truth's accuracy",
          k.verdict(look, loose, copied)[0] == "path mismatch")

    # Review fixes (Codex and blind review, 30 November 2026).
    early_mismatch = dict(raised, chain=[call("c1", solid(950.0), cadquery_volume=951.0),
                                         {"status": "raised", "done": False, "op": "c2", "kind": "cut",
                                          "raised": "BRepAlgoAPI_cut: IsDone() is false", "operands": [A, B]}])
    check("an earlier path mismatch is not hidden by a later not-done call",
          k.verdict(case, early_mismatch, t900)[0] == "path mismatch")
    null_end = dict(good_chain, chain=[call("c1", solid(950.0)), call("c2", {"null": True})], final={"null": True})
    null_case = k.Case("t_null_chain", "kernel case", "kernel_null_result", "t_look", ("kernel_null_result",), "")
    check("a null result after done ends the chain as kernel_null_result",
          k.verdict(null_case, null_end, t900) == ("named failure", "kernel_null_result"))
    crashed_after = {"status": "crashed", "open_breadcrumb": "BRepAlgoAPI_cut", "returncode": 0xC0000005,
                     "calls_before": [call("c1", flip)]}
    label, events = k.classify(crashed_after)
    check("a path mismatch before a crash is not hidden",
          k.verdict(look, dict(crashed_after, calls_before=[call("c1", solid(950.0), cadquery_volume=951.0)]),
                    t900)[0] == "path mismatch")
    check("a crash keeps the labels of the calls before it as events",
          label == "kernel_crash" and "c1: kernel_tolerance_inconsistent" in events, (label, events))

    # The final layer and the flips table read the delivered shape and the boundary flip only.
    check("final layer: no solid", k.final_layer_text(solid(0.0, solids=0)) == "no solid (F2)")
    check("final layer: invalid first",
          k.final_layer_text(solid(1.0, valid=False, boundary=False)).startswith("invalid"))
    check("final layer: boundary", k.final_layer_text(solid(1.0, boundary=False)).startswith("boundary"))
    row = k.Row(case, t900, dict(bad_chain, versions={}), *k.verdict(case, bad_chain, t900))
    check("flips list only the boundary flip of consistent operands",
          [op["op"] for _, op in k.flips([row])] == ["c2"], [op["op"] for _, op in k.flips([row])])
    text = k.render_markdown([row], {})
    check("chain renders its walk", "| `t_chain` | 2 | c2 |" in text)
    check("chain renders a flip", "## Boundary flips" in text and "| `t_chain` | c2 | wrong |" in text)


def test_real_chains() -> None:
    """Every builder of kernel_suite_parts.py, end to end in child processes, on its correct configuration:
    every call returns, the delivered shape matches its truth, the volume bounds hold on every boolean, and
    since ruling D5 no call carries a kernel label."""
    from concurrent.futures import ThreadPoolExecutor

    ids = ["xb_p2", "xb_p4", "xb_p6", "hunt1_full_nom", "hunt2_nom", "hunt3_full_nom",
           "part_manifold", "part_pump", "part_bracket"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        observed = dict(zip(ids, pool.map(lambda cid: k.run_case(cid, timeout=180), ids), strict=True))
    for cid, o in observed.items():
        truth = k.truth_for(cid)
        calls = o.get("chain") or []
        check(f"real chain {cid}: returned", o.get("status") == "returned", (o.get("status"), o.get("detail")))
        check(f"real chain {cid}: every call returned a shape", bool(calls) and all(
            c.get("status") == "returned" and not c["result"].get("null") for c in calls))
        check(f"real chain {cid}: delivered shape matches its truth", k.is_correct(o, truth) is True,
              (k.final_result(o) if o.get("status") == "returned" else o, truth.volume, truth.slack))
        bounds = [k.volume_bound_of(c) for c in calls if c.get("kind") in k.BOUND_TEXT]
        check(f"real chain {cid}: volume bounds hold", bool(bounds) and all(b is not None and b[2] for b in bounds))
        check(f"real chain {cid}: no kernel label (ruling D5)", k.classify(o)[0] is None, k.classify(o))
    xb = observed["xb_p2"]
    row = k.evaluate(k.CASE_BY_ID["xb_p2"], xb)
    check("real chain: equal cross bores are correct", row.verdict == "correct" and row.label is None, row.verdict)
    check("real chain: both calls observed", [c.get("op") for c in xb.get("chain") or []]
          == ["cut bore A", "cut bore B"])
    check("real chain: max edge tolerance recorded", "max_edge_tol" in (xb.get("final") or {}))
    # Topology fields (record only), expected values by hand: two through bores that cross make one passage
    # with four mouths, genus 3, so V - E + 2F - L = 2 - 2 x 3 = -4; the block after bore A alone is genus 1
    # (0). hunt3_full_nom: six through holes, genus 6, so -10. Each hole edge is tangent to the fillet foot
    # circle on the flange top; the two loops sharing that vertex bound ONE hole of that face, so the
    # tangency does not change the count (a count of wires instead of connected loops gave -16; blind review).
    fin = xb.get("final") or {}
    check("real chain: topology of crossed bores (shells 1, Euler -4)",
          (fin.get("shells"), fin.get("euler")) == (1, -4), fin)
    check("real chain: topology after one through bore (Euler 0)",
          [c["result"].get("euler") for c in xb.get("chain") or []] == [0, -4], xb.get("chain"))
    h3 = k.final_result(observed["hunt3_full_nom"]) if observed["hunt3_full_nom"].get("status") == "returned" else {}
    check("real chain: six through holes, tangent to the fillet foot (Euler -10)", h3.get("euler") == -10, h3)
    shell = [c for c in observed["part_pump"].get("chain") or [] if c.get("op") == "shell"]
    # The shell is built by MakeThickSolidByJoin; timed at a later no-op Build() it would read about 0 ms.
    check("real chain: the shell is observed at the call that builds it",
          len(shell) == 1 and shell[0].get("build_seconds", 0.0) > 1e-4, shell)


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
    chain_lines = lines.replace('{"breadcrumb": "enter", "op": "fillet"}',
                                '{"call": {"op": "c1", "status": "returned"}}\n{"breadcrumb": "enter", "op": "fillet"}')
    died = k.parse_child(chain_lines, 0xC0000005)
    check("a crash keeps the chain calls emitted before it",
          died["status"] == "crashed" and [c["op"] for c in died.get("calls_before", [])] == ["c1"], died)
    check("a timeout keeps them too",
          k.parse_child(chain_lines, None).get("calls_before") == [{"op": "c1", "status": "returned"}])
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
    test_hunt_and_part_truth()
    test_case_table()
    test_classifier()
    test_verdicts()
    test_chains_and_volume_bounds()
    test_parse_child()
    test_crash_isolation_and_cli()
    test_real_chains()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s):")
        for f in FAILURES:
            print(f"  FAIL {f}")
        return 1
    print("kernel defect suite self-test: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
