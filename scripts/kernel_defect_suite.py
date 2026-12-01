"""Kernel defect suite: does OCCT give the correct result, or a named kernel failure?

Design: docs/design/trust-check.md, section 4 (PR 1 of section 7). Every
kernel case is paired with a correct look-alike that shows the same symptom.
Each case runs in its own child process, so a kernel crash ends that case and
not the suite.

Truth comes from construction parameters in plain Python (closed-form
volumes, polygon clipping, Pappus, bicylinder quadrature), never from OCCT.
Three occt-hunt parts have no closed form; their truth is occt-hunt's own SDF
integration (run at a finer leaf here) with its provenance and estimated accuracy. The child
process only observes what the kernel returned; the parent compares it with the
truth and applies a reference classifier that sees the observations only,
never the truth.

The occt-hunt cases and the part controls are chains: every kernel call of the
build is observed (operands before the call, result after it), as the
per-operation hooks of the design would see it, and the delivered shape is
compared with the truth. For every boolean the script also evaluates a
prototype, the volume bounds (see VOLUME_BOUND_REL_TOL), from the volumes it
already measured; it is reported and never part of a verdict. A kernel case that
no class names (tests "no class") can only come out correct or unlabelled wrong;
a case ruled a known miss (Case.known_miss) passes as "known miss" and is
printed in its own report section, so the gap stays visible.

Each case gets one of these verdicts:

- correct: the result matches the truth and carries no kernel label;
- named failure: the result is wrong and the classifier names the expected
  kernel failure;
- loud failure (kernel cases only): the kernel said "not done" (StdFail_NotDone,
  or a builder whose IsDone() is false), which is honest and stays a model
  failure in the scorer. Where construction proves that no valid result
  exists (fillet_3, ruling D4), that "not done" is the correct answer and
  any returned shape is kernel_invalid_shape. Any other exception is a
  harness error until it has been seen and ruled on;
- unlabelled wrong (FAILS): wrong result, no label. This is the outcome the
  suite exists to catch;
- false flag (FAILS): correct result with a kernel label;
- path mismatch (FAILS): the public CadQuery API, which the scorer uses,
  disagrees with the direct kernel call;
- wrong label, harness error (FAIL).

A case never asserts "OCCT fails". If a later kernel fixes a bug, the case
turns from "named failure" to "correct" and still passes. The report records
what the kernel did today next to the truth, so it documents current
behaviour instead of hiding it.

    python scripts/kernel_defect_suite.py                 # table to a temp folder
    python scripts/kernel_defect_suite.py --out FILE.md   # table to FILE.md
    python scripts/kernel_defect_suite.py --case sph_cut --case cyl_cutrev

Exit status 0 when every case passes, 1 otherwise. Needs only CadQuery (the
scorer's `cad_spec.measure` is imported from this checkout, not installed).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environments" / "cad_spec"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import kernel_suite_parts as parts  # noqa: E402  (plain Python at import: no kernel)

# Volume accuracy (design note 4.1): a result counts as correct when
# |V - V_true| <= VOLUME_REL_SLACK x max(VA, VB) mm3. This is numerical slack
# of the volume integral (BRepGProp at 1e-10), not a measurement quantity.
VOLUME_REL_SLACK = 1e-9
GPROP_EPS = 1e-10

# DR-KERNEL-TOL-JUMP (design note 2.1, O5): a boundary-inconsistent result is
# attributed to the kernel only when the call RAISED the largest stored
# tolerance by strictly more than this value over the largest operand
# tolerance, in mm. Kernel geometric tolerance, form decisions only.
# Ruling D5 (30 November 2026): the relative form replaces the absolute one
# (result max tolerance above the value), which flagged two correct parts
# through a 3.34e-5 mm vertex tolerance inherited from an earlier call
# (design note 8.7, 8.10). The value stays 1e-5 mm (ruling D3).
KERNEL_TOL_JUMP_MM = 1e-5
KERNEL_TOL_JUMP_RULE = "DR-KERNEL-TOL-JUMP"

LABELS = (
    "kernel_crash",
    "kernel_null_result",
    "kernel_empty_result",
    "kernel_invalid_shape",
    "kernel_solid_count",
    "kernel_tolerance_inconsistent",
)

CASE_TIMEOUT_S = 180.0
DEFAULT_JOBS = 4  # child processes at once; each one imports CadQuery
PASSING = ("correct", "named failure", "loud failure", "known miss")
FILLET_R = 3.0

# Exit codes of a process that crashed by itself. Anything else that ends a
# child abnormally (SIGKILL from the OOM killer, TerminateProcess, ...) says
# nothing about the kernel and is a harness error.
CRASH_SIGNALS = (-4, -5, -6, -7, -8, -11)  # POSIX: SIGILL, SIGTRAP, SIGABRT, SIGBUS, SIGFPE, SIGSEGV
CRASH_NTSTATUS = (
    0xC0000005,  # access violation
    0xC000001D,  # illegal instruction
    0xC000008E,  # floating-point divide by zero
    0xC0000090,  # floating-point invalid operation
    0xC0000091,  # floating-point overflow
    0xC0000094,  # integer divide by zero
    0xC0000096,  # privileged instruction
    0xC00000FD,  # stack overflow
    0xC0000374,  # heap corruption
    0xC0000409,  # stack buffer overrun (fail fast)
    0xC0000420,  # assertion failure
)
WINDOWS_ABORT = 3  # abort() in the Microsoft C runtime


# --------------------------------------------------------------------------
# Truth from construction (plain Python, no OCCT)
# --------------------------------------------------------------------------

# Construction parameters. They are the ones of the probes recorded in the
# design note appendix, so today's results can be compared with it.
CYL_R_SMALL, CYL_R_BIG, CYL_H = 1.0, 1.00001, 10.0
SPH_R, SPH_D = 10.0, 1e-4
BOX_A, TILT_DEG = 10.0, 0.01
DISJOINT_GAP = 10.0
LOFT_R0, LOFT_R1, LOFT_H = 30.0, 20.0, 100.0
SLOT, SLOT_INSET = 7.0, 10.0
SLOT_PITCH = 2 * LOFT_R1 - 3 * SLOT_INSET  # slot centres at the corners of this square


def cylinder_volume(r: float, h: float) -> float:
    return math.pi * r * r * h


def sphere_volume(r: float) -> float:
    return 4.0 / 3.0 * math.pi * r**3


def sphere_crescent(r: float, d: float) -> float:
    """Volume of one sphere minus an equal sphere whose centre is d away (d <= 2r).

    Lens of two equal spheres: pi (4r + d)(2r - d)^2 / 12, which expands to
    4/3 pi r^3 - pi r^2 d + pi d^3 / 12. So the crescent is pi d (r^2 - d^2 / 12),
    written without the cancellation of subtracting two volumes near 4189 mm3.
    """
    return math.pi * d * (r * r - d * d / 12.0)


def frustum_volume(r0: float, r1: float, h: float) -> float:
    return math.pi * h / 3.0 * (r0 * r0 + r0 * r1 + r1 * r1)


def polygon_area(p: list[tuple[float, float]]) -> float:
    n = len(p)
    return 0.5 * abs(sum(p[i][0] * p[(i + 1) % n][1] - p[(i + 1) % n][0] * p[i][1] for i in range(n)))


def clip_convex(subject: list[tuple[float, float]], clipper: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Sutherland-Hodgman clipping of a polygon by a convex counter-clockwise polygon."""
    out = list(subject)
    for i in range(len(clipper)):
        a, b = clipper[i], clipper[(i + 1) % len(clipper)]
        inp, out = out, []

        def inside(p: tuple[float, float], a: tuple[float, float] = a, b: tuple[float, float] = b) -> bool:
            return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= 0

        def cross(p: tuple[float, float], q: tuple[float, float],
                  a: tuple[float, float] = a, b: tuple[float, float] = b) -> tuple[float, float]:
            den = (p[0] - q[0]) * (a[1] - b[1]) - (p[1] - q[1]) * (a[0] - b[0])
            t = ((p[0] - a[0]) * (a[1] - b[1]) - (p[1] - a[1]) * (a[0] - b[0])) / den
            return (p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]))

        for j in range(len(inp)):
            p, q = inp[j], inp[(j + 1) % len(inp)]
            if inside(q):
                if not inside(p):
                    out.append(cross(p, q))
                out.append(q)
            elif inside(p):
                out.append(cross(p, q))
    return out


def centred_square(a: float, theta: float) -> list[tuple[float, float]]:
    c, s = math.cos(theta), math.sin(theta)
    pts = [(-a / 2, -a / 2), (a / 2, -a / 2), (a / 2, a / 2), (-a / 2, a / 2)]
    return [(x * c - y * s, x * s + y * c) for x, y in pts]


def square_overlap_area(a: float, theta: float) -> float:
    """Area shared by a centred square of side a and the same square turned by theta."""
    return polygon_area(clip_convex(centred_square(a, 0.0), centred_square(a, theta)))


def revolved_volume(profile: list[tuple[float, float]], s_min: float, s_max: float) -> float:
    """Volume of a (rho, s) polygon turned about the s axis, keeping s_min <= s <= s_max.

    Pappus by edges: each edge sweeps a frustum, pi/3 (s1 - s0)(r0^2 + r0 r1 + r1^2), and the
    signed sum over the closed polygon is the volume. The slab is the block between the entry
    face (s = 0) and the opposite face, so the part of the tool outside the stock is dropped.
    """
    slab = [(-1e9, s_min), (1e9, s_min), (1e9, s_max), (-1e9, s_max)]
    p = clip_convex(profile, slab)
    total = 0.0
    for i in range(len(p)):
        (r0, s0), (r1, s1) = p[i], p[(i + 1) % len(p)]
        total += (s1 - s0) * (r0 * r0 + r0 * r1 + r1 * r1)
    return math.pi / 3 * abs(total)


def _simpson(f: Callable[[float], float], a: float, b: float, n: int) -> float:
    h = (b - a) / n
    s = f(a) + f(b) + sum((4 if i % 2 else 2) * f(a + i * h) for i in range(1, n))
    return s * h / 3


def bicylinder(big_r: float, r: float, c: float = 0.0, n: int = 4000) -> tuple[float, float]:
    """Volume shared by two infinite cylinders with perpendicular axes, and its quadrature error estimate.

    Cylinder 1 (radius big_r) along x: y^2 + z^2 <= big_r^2. Cylinder 2 (radius r <= big_r) along y,
    its axis c above: x^2 + (z - c)^2 <= r^2. At height z the common part is a rectangle,
    2 sqrt(big_r^2 - z^2) by 2 sqrt(r^2 - (z - c)^2). With z = c + r sin(t) the integrand is smooth:
    V = integral over t in [-pi/2, pi/2] of 4 r^2 cos(t)^2 sqrt(big_r^2 - (c + r sin t)^2).
    Composite Simpson at n and n/2 intervals; the estimate is their difference. For c = 0 and
    big_r = r this is the Steinmetz solid, 16 r^3 / 3.
    """
    if r > big_r:
        raise ValueError("pass the larger radius first")

    def f(t: float) -> float:
        z = c + r * math.sin(t)
        return 4 * r * r * math.cos(t) ** 2 * math.sqrt(max(big_r * big_r - z * z, 0.0))

    fine, coarse = _simpson(f, -math.pi / 2, math.pi / 2, n), _simpson(f, -math.pi / 2, math.pi / 2, n // 2)
    return fine, abs(fine - coarse)


def drill_tip_cone(r: float) -> float:
    """Volume of a 118 degree drill point of radius r: a cone of height r / tan(59 deg)."""
    return math.pi * r * r * (r / parts.TAN59) / 3


@dataclass(frozen=True)
class Truth:
    volume: float | None   # None: no closed form exists for this result
    solids: int | None
    va: float | None = None  # operand volumes from construction, for the accuracy scale
    vb: float | None = None
    crash_expected: bool = False  # the look-alike whose correct outcome is a non-kernel crash
    error_expected: bool = False  # no valid result exists: the kernel's own "not done" is the correct outcome
    text: str = ""
    accuracy: float = 0.0  # stated accuracy of a copied or integrated truth, mm3 (0 for exact closed forms)
    source: str = ""       # where a copied truth comes from

    @property
    def slack(self) -> float:
        """Allowed |V - V_true|: the volume integral's numerical slack, or the truth's own accuracy if larger."""
        return max(VOLUME_REL_SLACK * max(self.va or 0.0, self.vb or 0.0), self.accuracy)


def slot_land() -> float:
    """Width of material between two adjacent slots of the #270 part, in mm.

    Slot centres sit at the corners of a square of side SLOT_PITCH, so neighbouring slots
    are SLOT_PITCH apart centre to centre and SLOT wide: the land between them is SLOT_PITCH - SLOT.
    """
    return SLOT_PITCH - SLOT


def fillet_fits(r: float) -> bool:
    """Can fillets of radius r on the slot rims of the #270 part exist as a valid solid?

    The selected edges include the rims of adjacent slots on the top and bottom faces. The
    fillets on the two rims either side of a land each take r of its width, so they need
    2 r <= land. Ruling D4 (30 November 2026): with r 3 on the 3 mm land no valid solid exists.
    """
    return 2 * r <= slot_land()


def _fillet_truth(r: float) -> Truth:
    if fillet_fits(r):
        raise ValueError(f"fillet r {r:g} fits the {slot_land():g} mm land: the case needs a closed-form truth")
    return Truth(volume=None, solids=None, error_expected=True,
                 text=f"no valid solid: fillets r {r:g} on both rims of the {slot_land():g} mm land need "
                      f"{2 * r:g} mm; the kernel's own not-done is correct")


def _boolean_truth(volume: float, solids: int, va: float, vb: float) -> Truth:
    return Truth(volume=volume, solids=solids, va=va, vb=vb, text=f"{volume:.10g} mm3, {solids} solid(s)")


# Hunt cases (occt-hunt, kernel_suite_parts.py). Every port is drilled into the 80 x 60 x 50 block; s runs
# from the entry face to the opposite face (50 mm for the top face, 60 for the front, 80 for the sides).
def hunt1_volume(t_cb_d: float, upto: str) -> float:
    """Case 1 by Pappus. P, T and R are disjoint: their chamfer outlines (r 10, r 12, r 10) have centres
    22 mm apart, tangent at nominal; the 0.75 nm overlap of the perturbed T leaves a lens below 1e-12 mm3.
    The crossover CR (d6 at z 40, drilled -x from x 40 to the R axis) runs through the T bore (a full
    bicylinder of radii 5 and 3) and ends at the R axis: half the bicylinder of radii 8 and 3 is inside
    the R cavity, and so is its whole drill point (x within 1.8 mm and radius 3, so x^2 + y^2 < 64).
    M3 (d6.6 through, d11 spot face) clears every other tool."""
    lx, ly, lz = parts.HUNT1_BLOCK
    v = lx * ly * lz
    depth = {"P port": lz, "T port": lz, "cartridge R": lz, "crossover CR": lx, "mount hole M3": lz}
    for name, _, _, profile in parts.hunt1_steps(t_cb_d):
        v -= revolved_volume(profile, 0.0, depth[name])
        if name == "crossover CR":
            v += bicylinder(5.0, 3.0)[0] + bicylinder(8.0, 3.0)[0] / 2 + drill_tip_cone(3.0)
        if name == upto:
            return v
    raise ValueError(upto)


def hunt2_volume(a_d: float) -> float:
    """Case 2: 240000 - P - A plus the part of A inside the P bore, which is half the bicylinder of the
    two bores (A stops at P's axis) and A's whole drill point (radius 5, height 3.0: rho^2 + t^2 <= 25
    on 0 <= t <= 4.4, so inside the r 5 bore). With A 1e-6 larger the point pokes out of P only for
    t < 2e-7 mm, a volume below 1e-12 mm3."""
    lx, ly, lz = parts.HUNT1_BLOCK
    (_, _, _, p_prof), (_, _, _, a_prof) = parts.hunt2_steps(a_d)
    big, small = max(5.0, a_d / 2), min(5.0, a_d / 2)
    return (lx * ly * lz - revolved_volume(p_prof, 0.0, lz) - revolved_volume(a_prof, 0.0, ly)
            + bicylinder(big, small)[0] / 2 + drill_tip_cone(a_d / 2))


def hunt3_stock() -> float:
    """Case 3 before the holes: body, flange ring outside it, and the R4 fillet spandrel by Pappus.
    The spandrel (square r x r minus a quarter disc) has area r^2 (1 - pi/4) and its centroid
    r (10 - 3 pi) / (12 - 3 pi) from the corner, so it sits at radius 45 + that."""
    r = parts.HUNT3_FILLET_R
    centroid = parts.HUNT3_BODY_R + r * (10 - 3 * math.pi) / (12 - 3 * math.pi)
    spandrel = r * r * (1 - math.pi / 4) * 2 * math.pi * centroid
    return (math.pi * parts.HUNT3_BODY_R**2 * parts.HUNT3_BODY_H
            + math.pi * (parts.HUNT3_RING_RO**2 - parts.HUNT3_BODY_R**2) * parts.HUNT3_RING_H + spandrel)


def hunt3_volume(holes: int) -> float:
    """Each d9 hole removes pi 4.5^2 x 10 from the flange. At PCD r 53.499 the hole edge enters the
    fillet foot by 1 um, where the fillet is (1e-3)^2 / 8 = 1.25e-7 mm high: under 1e-10 mm3 per hole."""
    return hunt3_stock() - holes * math.pi * parts.HUNT3_HOLE_R**2 * parts.HUNT3_RING_H


def cross_bore_volume(name: str) -> tuple[float, float, float]:
    """(volume, quadrature error estimate, block volume) of a cross-bore part, from construction.

    Through bores along a block axis remove pi r^2 times the block length. A bore crossing another at an
    angle theta shares with it the perpendicular bicylinder divided by sin(theta) (shear z' = z sin theta
    maps one onto the other). A through bore at 45 degrees leaves through the top and bottom faces, so
    it removes pi r^2 x 2 hz / cos 45. A blind bore with its flat end on the other bore's axis keeps half
    of the shared volume (point symmetry about the crossing), and its end disc lies inside the other bore.
    A blind bore at angle phi below horizontal from the face x = hx removes pi r^2 hx / cos(phi): the
    length of its axis, since its oblique end at the face does not change a cylinder's volume.
    """
    spec = parts.CROSS_BORE[name]
    hx, hy, hz = spec["half"]
    block = 8 * hx * hy * hz
    ra, rb = parts.CROSS_BORE_A_D / 2, spec["b_d"] / 2
    a_len = {"x": 2 * hx, "z": 2 * hz}[spec["a_axis"]]
    shared, err = bicylinder(ra, rb, spec["b_offset"])
    bx, _, bz = spec["b_axis"]
    if spec["a_axis"] == "x":   # B along y, through
        b_vol, sin_t = math.pi * rb * rb * 2 * hy, 1.0
    elif not spec["blind"]:     # B in the xz plane, through the top and bottom faces
        b_vol, sin_t = math.pi * rb * rb * 2 * hz / bz, bx
    else:                       # B blind from the face x = hx to A's axis
        b_vol, sin_t = math.pi * rb * rb * hx / bx, bx
        shared, err = shared / 2, err / 2
    shared, err = shared / sin_t, err / sin_t
    return block - math.pi * ra * ra * a_len - b_vol + shared, err, block


# Truths copied from occt-hunt (commit parts.HUNT_COMMIT), with their own accuracy:
# - manifold3d: verify/manifold3d_truth.py, a mesh boolean engine (no OCCT), Richardson-extrapolated over
#   512, 1024 and 2048 segments, meshing error in brackets; values as printed in README.md ("Numbers") and
#   REPORT.md (truth tables). The copy is rounded to 0.001 mm3, so 0.0005 is added to the stated error.
# - SDF: parts/<part>.py `sdf` integrated by parts/common.py `sdf_volume`. occt-hunt recorded only leaf 0.2 mm
#   (the nominal rows of results.csv, hunt.py H_MIN = 0.2) and no error for it. The truth below is leaf 0.05 mm,
#   computed on 30 November 2026 with that same code (read-only), paired with its own estimate |V(0.05) - V(0.1)|
#   (the error estimate of verify/sdf_truth.py, applied to the finer value). The series is not monotone
#   (manifold 208496.94, 208489.42, 208492.12 at 0.2, 0.1, 0.05), so this is an estimate, not a bound.
COPIED_TRUTH: dict[str, tuple[float, float, str]] = {
    "hunt1_cartridge": (225851.465, 0.022 + 0.0005, "manifold3d, T d18.0000015, after the cartridge cut"),
    "hunt1_full": (223026.616, 0.026 + 0.0005, "manifold3d, T d18.0000015, final part"),
    "hunt1_full_nom": (223026.616, 0.026 + 0.0005, "manifold3d, T d18.0, final part"),
    "hunt2": (233965.262, 0.009 + 0.0005, "manifold3d, A d10.000001"),
    "hunt2_nom": (233965.263, 0.009 + 0.0005, "manifold3d, A d10.0"),
    "hunt3_full": (511608.874, 0.80 + 0.0005, "manifold3d, PCD r53.499, six holes"),
    "hunt3_full_nom": (511608.874, 0.80 + 0.0005, "manifold3d, PCD r53.5, six holes"),
    "part_manifold": (208492.12032821384, 2.6978, "SDF leaf 0.05 mm (0.1: 208489.4226, 0.2: 208496.9399)"),
    "part_pump": (166871.61621857298, 5.3085, "SDF leaf 0.05 mm (0.1: 166866.30780007, 0.2: 166870.8107)"),
    "part_bracket": (61963.021086550616, 0.1994, "SDF leaf 0.05 mm (0.1: 61962.8217, 0.2: 61963.6552)"),
}


def _closed_truth(volume: float, stock: float, text: str, accuracy: float = 0.0) -> Truth:
    return Truth(volume=volume, solids=1, va=stock, accuracy=accuracy,
                 text=f"{volume:.10g} mm3, 1 solid ({text})", source="construction")


def _copied_truth(case_id: str) -> Truth:
    volume, accuracy, what = COPIED_TRUTH[case_id]
    return Truth(volume=volume, solids=1, accuracy=accuracy, source=f"occt-hunt {parts.HUNT_COMMIT[:7]}: {what}",
                 text=f"{volume:.10g} mm3 +- {accuracy:.3g}, 1 solid (occt-hunt: {what})")


def truth_for(case_id: str) -> Truth:
    v_small = cylinder_volume(CYL_R_SMALL, CYL_H)
    v_big = cylinder_volume(CYL_R_BIG, CYL_H)
    tube = math.pi * (CYL_R_BIG**2 - CYL_R_SMALL**2) * CYL_H
    v_sph = sphere_volume(SPH_R)
    crescent = sphere_crescent(SPH_R, SPH_D)
    v_box = BOX_A**3
    overlap = square_overlap_area(BOX_A, math.radians(TILT_DEG)) * BOX_A
    v_loft = frustum_volume(LOFT_R0, LOFT_R1, LOFT_H)
    v_slots = 4 * SLOT * SLOT * LOFT_H
    table: dict[str, Callable[[], Truth]] = {
        "cyl_cut": lambda: _boolean_truth(tube, 1, v_big, v_small),
        "cyl_cutrev": lambda: _boolean_truth(0.0, 0, v_small, v_big),
        "cyl_fuse": lambda: _boolean_truth(v_big, 1, v_small, v_big),
        "cyl_common": lambda: _boolean_truth(v_small, 1, v_small, v_big),
        "cyl_cutthru": lambda: _boolean_truth(tube, 1, v_big, cylinder_volume(CYL_R_SMALL, CYL_H + 2)),
        "sph_cut": lambda: _boolean_truth(crescent, 1, v_sph, v_sph),
        "sph_common": lambda: _boolean_truth(v_sph - crescent, 1, v_sph, v_sph),
        "sph_fuse": lambda: _boolean_truth(v_sph + crescent, 1, v_sph, v_sph),
        "tilt_fuse": lambda: _boolean_truth(2 * v_box - overlap, 1, v_box, v_box),
        "tilt_cut": lambda: _boolean_truth(v_box - overlap, 4, v_box, v_box),  # four corner slivers
        "tilt_common": lambda: _boolean_truth(overlap, 1, v_box, v_box),
        "fuse_disjoint": lambda: _boolean_truth(2 * v_box, 2, v_box, v_box),
        "fillet_input": lambda: _boolean_truth(v_loft - v_slots, 1, v_loft, v_slots),
        "fillet_3": lambda: _fillet_truth(FILLET_R),
        "crash_lookalike": lambda: Truth(volume=None, solids=None, crash_expected=True,
                                         text="process dies outside any kernel call: no kernel label"),
    }
    block = math.prod(parts.HUNT1_BLOCK)
    for cid, t_cb, upto in (("hunt1_cartridge", parts.HUNT1_T_CB_BAD, "cartridge R"),
                            ("hunt1_cartridge_nom", parts.HUNT1_T_CB_NOMINAL, "cartridge R"),
                            ("hunt1_full", parts.HUNT1_T_CB_BAD, "mount hole M3"),
                            ("hunt1_full_nom", parts.HUNT1_T_CB_NOMINAL, "mount hole M3")):
        table[cid] = lambda t_cb=t_cb, upto=upto: _closed_truth(hunt1_volume(t_cb, upto), block, "Pappus")
    for cid, a_d in (("hunt2", parts.HUNT2_A_BAD), ("hunt2_nom", parts.HUNT2_A_NOMINAL)):
        table[cid] = lambda a_d=a_d: _closed_truth(hunt2_volume(a_d), block, "Pappus and bicylinder")
    for cid, holes in (("hunt3_hole1", 1), ("hunt3_hole1_nom", 1), ("hunt3_full", 6), ("hunt3_full_nom", 6)):
        table[cid] = lambda holes=holes: _closed_truth(hunt3_volume(holes), hunt3_stock(), "Pappus")
    for cid in parts.CROSS_BORE:
        table[cid] = lambda cid=cid: _closed_truth(cross_bore_volume(cid)[0], cross_bore_volume(cid)[2],
                                                   "bicylinder quadrature", accuracy=cross_bore_volume(cid)[1])
    for cid in ("part_manifold", "part_pump", "part_bracket"):
        table[cid] = lambda cid=cid: _copied_truth(cid)
    return table[case_id]()


# --------------------------------------------------------------------------
# Cases
# --------------------------------------------------------------------------

HUNT3_MISS = ("Ruling D6 (30 November 2026): documented known miss. No class names it, and the volume bounds "
              "hold: the bolt-hole tool holds 127.2 mm3 outside the part, more than the 63.6 mm3 the cut removes "
              "in excess (margin +63.6 mm3). Pinned to the ruled observation (OCCT 7.9.3, identical on 8.0.1 "
              "per occt-hunt README): any other result is unlabelled wrong. Design note 8.10.")


@dataclass(frozen=True)
class Case:
    id: str
    role: str                  # "kernel case", "look-alike" (same symptom, correct) or "control"
    tests: str                 # the class it exercises
    pair: str                  # the case it is paired with
    expected_labels: tuple[str, ...]  # the named failures allowed for a kernel case; empty otherwise
    description: str
    crash_op: str = ""  # for an expected kernel_crash: the kernel call that must be the one open
    known_miss: str = ""  # ruled a documented known miss (why); see known_miss_volume
    # The ruled observation: only a returned result with the truth's solid count and THIS volume (within the
    # numerical slack) is the known miss; a crash or any other wrong result stays "unlabelled wrong".
    known_miss_volume: float | None = None


CASES: tuple[Case, ...] = (
    Case("sph_cut", "kernel case", "kernel_empty_result", "cyl_cutrev", ("kernel_empty_result",),
         f"sphere r {SPH_R:g} minus the same sphere moved {SPH_D:g} mm"),
    Case("cyl_cutrev", "look-alike", "kernel_empty_result", "sph_cut", (),
         f"cylinder r {CYL_R_SMALL:g} minus coaxial r {CYL_R_BIG:g}, h {CYL_H:g}: empty is correct"),
    Case("sph_common", "kernel case", "kernel_tolerance_inconsistent", "fillet_input",
         ("kernel_tolerance_inconsistent",), f"common of sphere r {SPH_R:g} and the same sphere moved {SPH_D:g} mm"),
    Case("sph_fuse", "kernel case", "kernel_tolerance_inconsistent", "fillet_input",
         ("kernel_tolerance_inconsistent",), f"fuse of sphere r {SPH_R:g} and the same sphere moved {SPH_D:g} mm"),
    Case("fillet_input", "look-alike", "kernel_tolerance_inconsistent", "sph_common, sph_fuse", (),
         "CQ-editor #270 part before its fillet (loft r 30 to r 20, four 7 mm slots cut through)"),
    Case("fillet_3", "kernel case", "kernel_crash", "crash_lookalike", ("kernel_crash", "kernel_invalid_shape"),
         f"CQ-editor #270 part, fillet r {FILLET_R:g} on the edges of its top and bottom faces: infeasible "
         f"(ruling D4), so a returned solid is kernel_invalid_shape", crash_op="fillet"),
    Case("crash_lookalike", "look-alike", "kernel_crash", "fillet_3", (),
         "process ends with an access violation while no kernel call is open"),
    Case("tilt_cut", "look-alike", "kernel_solid_count", "no failing case known", (),
         f"box {BOX_A:g} minus its copy turned {TILT_DEG:g} degree: 4 slivers are correct"),
    Case("fuse_disjoint", "look-alike", "kernel_solid_count", "no failing case known", (),
         f"fuse of two boxes {BOX_A:g} that are {DISJOINT_GAP:g} mm apart: 2 solids are correct"),
    Case("cyl_cut", "control", "kernel_empty_result", "", (),
         f"cylinder r {CYL_R_BIG:g} minus coaxial r {CYL_R_SMALL:g}, h {CYL_H:g}"),
    Case("cyl_fuse", "control", "kernel_solid_count", "", (), "fuse of the two near-equal cylinders"),
    Case("cyl_common", "control", "kernel_empty_result", "", (), "common of the two near-equal cylinders"),
    Case("cyl_cutthru", "control", "kernel_tolerance_inconsistent", "", (),
         "cut by a taller r 1 cylinder: only the side faces are near-coincident"),
    Case("tilt_fuse", "control", "kernel_solid_count", "", (),
         f"fuse of box {BOX_A:g} and its copy turned {TILT_DEG:g} degree"),
    Case("tilt_common", "control", "kernel_tolerance_inconsistent", "", (),
         f"common of box {BOX_A:g} and its copy turned {TILT_DEG:g} degree"),
    # occt-hunt cases (kernel_suite_parts.py). Each is a chain: every kernel call of the build is observed.
    Case("hunt1_cartridge", "kernel case", "kernel_invalid_shape", "hunt1_cartridge_nom", ("kernel_invalid_shape",),
         f"occt-hunt case 1: manifold block, T spot face d{parts.HUNT1_T_CB_BAD!r} (chamfer outlines overlap "
         "0.75 nm), up to the cartridge cut"),
    Case("hunt1_cartridge_nom", "look-alike", "kernel_invalid_shape", "hunt1_cartridge", (),
         f"nominal twin: same build with T spot face d{parts.HUNT1_T_CB_NOMINAL!r} (chamfer outlines tangent)"),
    Case("hunt1_full", "kernel case", "kernel_invalid_shape", "hunt1_full_nom", ("kernel_invalid_shape",),
         "occt-hunt case 1, all five cuts: the delivered part"),
    Case("hunt1_full_nom", "look-alike", "kernel_invalid_shape", "hunt1_full", (),
         "nominal twin of hunt1_full"),
    Case("hunt2", "kernel case", "kernel_tolerance_inconsistent", "hunt2_nom", ("kernel_tolerance_inconsistent",),
         f"occt-hunt case 2: d10 P from the top, A d{parts.HUNT2_A_BAD!r} from the front to P's axis"),
    Case("hunt2_nom", "look-alike", "kernel_tolerance_inconsistent", "hunt2", (),
         f"nominal twin: A d{parts.HUNT2_A_NOMINAL!r}, the same drill as P"),
    Case("hunt3_hole1", "kernel case", "no class", "hunt3_hole1_nom", (),
         f"occt-hunt case 3: flange with R4 corner fillet, first d9 bolt hole at PCD r {parts.HUNT3_PCD_BAD!r} "
         "(1 um into the fillet foot)", known_miss=HUNT3_MISS,
         known_miss_volume=514726.11897406663),
    Case("hunt3_hole1_nom", "look-alike", "no class", "hunt3_hole1", (),
         f"nominal twin: PCD r {parts.HUNT3_PCD_NOMINAL!r}, hole edge on the fillet foot"),
    Case("hunt3_full", "kernel case", "no class", "hunt3_full_nom", (),
         "occt-hunt case 3, all six bolt holes: the delivered part", known_miss=HUNT3_MISS,
         known_miss_volume=511227.170156131),
    Case("hunt3_full_nom", "look-alike", "no class", "hunt3_full", (), "nominal twin of hunt3_full"),
    # Correct parts that no class may ever flag.
    *(Case(cid, "control", "kernel_tolerance_inconsistent", "", (), f"cross-bore part: {spec['text']}")
      for cid, spec in parts.CROSS_BORE.items()),
    Case("part_manifold", "control", "kernel_tolerance_inconsistent", "", (),
         "occt-hunt nominal hydraulic manifold (17 cuts)"),
    Case("part_pump", "control", "kernel_tolerance_inconsistent", "", (),
         "occt-hunt nominal pump housing (fillets, shell, fuses, cuts)"),
    Case("part_bracket", "control", "kernel_tolerance_inconsistent", "", (),
         "occt-hunt nominal L bracket (fillets, pockets, holes)"),
)
CASE_BY_ID = {c.id: c for c in CASES}
NO_CLASS = "no class"  # a kernel case that no existing class names: it can only come out correct or unlabelled wrong

UNCOVERED = (
    ("kernel_null_result", "no reproduction: the only null seen came from memory pressure on 27 November 2026. "
     "The design note simulated it (null_bool, null_cast) by replacing CadQuery's own function, which tests a "
     "hook that does not exist yet, so that pair is not run here (design note 4.3)"),
    ("kernel_solid_count", "no known trigger on this kernel; its look-alikes tilt_cut and fuse_disjoint run"),
)


# --------------------------------------------------------------------------
# Reference classifier (design note 2.1). Sees observations only, never truth.
# --------------------------------------------------------------------------

def tolerance_increase(op: dict[str, Any]) -> float:
    """How much a call raised the largest stored tolerance: result minus the largest operand tolerance, mm."""
    return float(op["result"]["max_tol"]) - max(float(o["max_tol"]) for o in op["operands"])


def classify(obs: dict[str, Any]) -> tuple[str | None, list[str]]:
    """Return (kernel label or None, diagnostic events) for one observation record.

    A chain record (every kernel call of one build) is classified call by call, as the per-operation
    hooks would do it; its label is the first call's label, and every call's label is an event.
    """
    events: list[str] = []
    status = obs.get("status")
    if status in ("crashed", "timeout", "error"):
        for op in obs.get("calls_before") or []:  # calls of a chain that finished before the child died
            op_label, _ = classify(op)
            if op_label:
                events.append(f"{op.get('op')}: {op_label}")
    if status == "crashed":
        # A correct kernel never ends the process. Only a death while a kernel
        # call is open (breadcrumb O0) is the kernel's.
        return ("kernel_crash" if obs.get("open_breadcrumb") else None), events
    if obs.get("kind") == "chain":
        first: str | None = None
        for op in obs.get("chain", []):
            op_label, op_events = classify(op)
            events += [f"{op.get('op')}: {e}" for e in op_events]
            if op_label:
                events.append(f"{op.get('op')}: {op_label}")
                first = first or op_label
        return first, events
    if status != "returned":
        return None, events  # raised (loud "not done"), timeout or harness error: no kernel label
    warnings = obs.get("warnings")
    if warnings:
        events.append(f"kernel_warning x{warnings}")
    result = obs["result"]
    if result.get("null"):
        # Only a null after the builder said done. The child reports a not-done builder as "raised".
        return ("kernel_null_result" if obs.get("done") is True else None), events
    operands = obs.get("operands") or []
    vols = [o["volume"] for o in operands]
    slack = VOLUME_REL_SLACK * max(vols, default=0.0)
    kind = obs.get("kind")
    if result["solids"] == 0:
        material_required = False
        if kind == "fuse":
            material_required = any(v > slack for v in vols)
        elif kind == "cut" and len(vols) == 2:
            material_required = vols[0] - vols[1] > slack
        if material_required or (warnings or 0) > 0:
            return "kernel_empty_result", events
        return None, events
    if operands and all(o["valid"] for o in operands) and not result["valid"]:
        return "kernel_invalid_shape", events
    if kind == "fuse" and len(operands) == 2:
        counts = [o["solids"] for o in operands]
        overlapping = result["volume"] < sum(vols) - slack
        if (counts == [1, 1] and overlapping and result["solids"] > 1) or result["solids"] > sum(counts):
            return "kernel_solid_count", events
    if (operands and all(o["boundary"] for o in operands) and not result["boundary"]
            and not obs.get("fuzzy") and tolerance_increase(obs) > KERNEL_TOL_JUMP_MM):
        return "kernel_tolerance_inconsistent", events
    return None, events


# --------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------

def is_correct(obs: dict[str, Any], truth: Truth) -> bool | None:
    """True or False against the truth; None when no closed form decides it."""
    if truth.crash_expected:
        return obs.get("status") == "crashed"
    if obs.get("status") != "returned":
        return False
    result = final_result(obs)
    if result.get("null"):
        return False
    if truth.solids is not None and result["solids"] != truth.solids:
        return False
    if truth.solids and not result["valid"]:
        return False
    if truth.volume is None:
        return None
    return abs(result["volume"] - truth.volume) <= truth.slack


def final_result(obs: dict[str, Any]) -> dict[str, Any]:
    """The delivered shape: the result of a single call, or the final shape of a chain."""
    return obs["final"] if obs.get("kind") == "chain" else obs["result"]


def numeric_slack(obs: dict[str, Any], truth: Truth) -> float:
    """Numerical slack of a volume comparison between two kernel results of one call: scaled by its
    operands when they were observed, else by the construction volumes. Never a truth's accuracy."""
    vols = [o["volume"] for o in obs.get("operands") or [] if not o.get("null")]
    return VOLUME_REL_SLACK * max(vols or [truth.va or 0.0, truth.vb or 0.0])


def path_agrees(obs: dict[str, Any], truth: Truth) -> bool | None:
    """Does the public CadQuery API (the scorer's path) give the volume of the direct kernel call?"""
    if obs.get("kind") == "chain":
        votes = [path_agrees(op, truth) for op in obs.get("chain", [])]
        return False if False in votes else (True if True in votes else None)
    if "cadquery_volume" not in obs:
        return None  # no public-API run for this case
    if obs.get("result", {}).get("null", True):
        return None  # a null result has no volume to compare; it is judged as a null result
    if obs["cadquery_volume"] is None:
        return False  # the public call raised where the direct call returned
    return abs(obs["cadquery_volume"] - obs["result"]["volume"]) <= numeric_slack(obs, truth)


# Volume bounds (ruling D6, prototype, script side; never part of a verdict). Necessary conditions on the
# volume of any correct boolean, from its operands' own volumes only, no external truth:
#   cut:    vol(A) - vol(A - B) <= vol(B)         (a cut removes at most the tool)
#   common: vol(A and B) <= min(vol(A), vol(B))
#   fuse:   max(vol(A), vol(B)) <= vol(A or B) <= vol(A) + vol(B)
# Tolerance from the volume computation's own precision: every volume is BRepGProp at relative GPROP_EPS
# (1e-10); a bound compares at most three such volumes, so their error is a few 1e-10 of the largest. The
# suite's volume accuracy, VOLUME_REL_SLACK x max(VA, VB) = 1e-9 x max(VA, VB), is used. Holds at the limit.
# The margin is the signed distance to the nearest bound, mm3 (negative: violated). Cost: no kernel work,
# the three volumes are already measured (O2).
VOLUME_BOUND_REL_TOL = VOLUME_REL_SLACK
BOUND_TEXT = {"cut": "vol(A) - vol(A - B) <= vol(B)", "common": "vol(A and B) <= min(vol(A), vol(B))",
              "fuse": "max(vol(A), vol(B)) <= vol(A or B) <= vol(A) + vol(B)"}


def volume_bound_check(kind: str, va: float, vb: float, vr: float) -> tuple[float, float, bool]:
    """(margin, tolerance, holds) of the volume bounds for one boolean."""
    if kind == "cut":
        margin = vb - (va - vr)
    elif kind == "common":
        margin = min(va, vb) - vr
    elif kind == "fuse":
        margin = min(vr - max(va, vb), va + vb - vr)
    else:
        raise ValueError(kind)
    tol = VOLUME_BOUND_REL_TOL * max(va, vb)
    return margin, tol, margin >= -tol


def volume_bound_of(op: dict[str, Any]) -> tuple[float, float, bool] | None:
    """The bounds for one observed boolean, or None for a fillet, a shell, or a call without two volumes."""
    operands = op.get("operands") or []
    if op.get("kind") not in BOUND_TEXT or op.get("status") != "returned" or len(operands) != 2 \
            or op.get("result", {}).get("null") or any(o.get("null") for o in operands):
        return None
    return volume_bound_check(op["kind"], operands[0]["volume"], operands[1]["volume"], op["result"]["volume"])


def boolean_ops(obs: dict[str, Any]) -> list[dict[str, Any]]:
    """Every observed kernel call of a record: the calls of a chain, or the record itself."""
    if obs.get("kind") == "chain":
        return list(obs.get("chain", []))
    return [obs] if obs.get("status") in ("returned", "raised") and "operands" in obs else []


def honest_not_done(obs: dict[str, Any]) -> bool:
    """Is a "raised" record the kernel's own "not done" (StdFail_NotDone, or a builder whose IsDone() is false)?

    Checked here as well as in the child, so a record from any source is judged by the same rule.
    """
    text = str(obs.get("raised", ""))
    return obs.get("done") is False and (text.startswith("StdFail_NotDone") or text.endswith("IsDone() is false"))


def verdict(case: Case, obs: dict[str, Any], truth: Truth) -> tuple[str, str | None]:
    """Return (verdict, label). Passing verdicts are listed in PASSING."""
    status = obs.get("status")
    if status in ("timeout", "error"):
        return "harness error", None
    label, _ = classify(obs)
    if status == "raised" and path_agrees(obs, truth) is False:
        return "path mismatch", label  # an earlier call of the chain disagreed with the public path
    if any(path_agrees(op, truth) is False for op in obs.get("calls_before") or []):
        return "path mismatch", label  # a call finished before the child died and disagreed with the public path
    if status == "raised" and not truth.crash_expected:
        if not honest_not_done(obs):
            return "harness error", label  # an exception that is not the kernel's own "not done"
        if truth.error_expected:
            return "correct", label  # no valid result exists: the kernel's error is the right answer
        return ("loud failure" if case.role == "kernel case" else "wrong: raised"), label
    if truth.error_expected and status == "returned":
        # Ruling D4: construction proves no valid solid exists, so whatever the kernel returned
        # (a solid, or a null after done) is an invalid shape. Never judged by volume.
        label = "kernel_invalid_shape"
        return ("named failure" if label in case.expected_labels else "wrong label"), label
    if status == "returned" and path_agrees(obs, truth) is False:
        return "path mismatch", label
    correct = is_correct(obs, truth)
    if correct is None:
        return "harness error", label  # every returned result needs a closed-form truth
    if correct:
        return ("false flag" if label else "correct"), label
    if label is None:
        return ("known miss" if is_known_miss(case, obs, truth) else "unlabelled wrong"), label
    if label == "kernel_crash" and case.crash_op and obs.get("open_breadcrumb") != case.crash_op:
        return "wrong label", label  # a crash, but in another kernel call than the one the case tests
    if label in case.expected_labels:
        return "named failure", label
    return "wrong label", label


def is_known_miss(case: Case, obs: dict[str, Any], truth: Truth) -> bool:
    """Is this result the ruled known miss itself (blind review 2, finding 1)?"""
    if not case.known_miss or case.known_miss_volume is None or obs.get("status") != "returned":
        return False
    res = final_result(obs)
    return (not res.get("null") and res.get("solids") == truth.solids
            and abs(res["volume"] - case.known_miss_volume) <= VOLUME_REL_SLACK * max(truth.va or 0.0, truth.vb or 0.0))


def passed(verdict_text: str) -> bool:
    return verdict_text in PASSING


# --------------------------------------------------------------------------
# Child process: build one case and observe what the kernel returned
# --------------------------------------------------------------------------

def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def _crash_without_kernel_call() -> None:
    """End the process with an access violation outside any kernel call."""
    import ctypes

    victim = [0]
    ctypes.c_void_p.from_address(id(victim) + 8).value = 16  # type pointer of the list object
    repr(victim)


def child(case_id: str) -> None:
    if os.name == "nt":
        # A crashing child (deliberate, or in the kernel) must end silently: under the Codex sandbox
        # account Windows otherwise shows a hard-error dialog and blocks. Exit codes are unchanged.
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetErrorMode(kernel32.GetErrorMode() | 0x0001 | 0x0002)  # SEM_FAILCRITICALERRORS | NOGPFAULTERRORBOX
    if case_id == "crash_lookalike":
        _emit({"versions": {}})
        _crash_without_kernel_call()
        return

    import cadquery as cq
    from OCP.BOPAlgo import BOPAlgo_BOP, BOPAlgo_Operation, BOPAlgo_PaveFiller
    from OCP.BRep import BRep_Tool
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    from OCP.GeomAbs import GeomAbs_JoinType
    from OCP.GProp import GProp_GProps
    from OCP.Message import Message_Gravity
    from OCP.Precision import Precision
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_VERTEX, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer

    try:
        from OCP.TopTools import TopTools_ListOfShape
    except ImportError:  # OCP 8 moved the list type (CadQuery master imports it from here)
        from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape

    from cad_spec.measure import _boundary_consistent

    _emit({"versions": _versions()})

    def volume(s: Any) -> float:
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(s, g, GPROP_EPS)
        return float(g.Mass())

    def solids(s: Any) -> int:
        e, n = TopExp_Explorer(s, TopAbs_SOLID), 0
        while e.More():
            n += 1
            e.Next()
        return n

    def unique(s: Any, kind: Any) -> list[Any]:
        """Sub-shapes of one type, each once (the same edge with two orientations, a seam, counts once)."""
        e, seen, out = TopExp_Explorer(s, kind), set(), []
        while e.More():
            h = e.Current().__hash__()
            if h not in seen:
                seen.add(h)
                out.append(e.Current())
            e.Next()
        return out

    degenerated = getattr(BRep_Tool, "Degenerated_s", None) or BRep_Tool.Degenerated  # OCP 7.9 / OCP 8
    to_edge = parts._downcast("Edge")

    def boundary_loops(f: Any) -> int:
        """Connected boundary components of a face: its wires, with wires that share a vertex counted as one.
        Two hole loops tangent at a point bound ONE hole (the face is a disc minus one connected set), so
        counting them as two holes would lower the Euler characteristic by 1 per contact (blind review).
        Limit: exact when the wires sharing vertices form a tree (one contact between any two); two outlines
        tangent at two points, or three mutually tangent, would need more. No case of the suite has that."""
        wires = [{v.__hash__() for v in unique(w, TopAbs_VERTEX)} for w in unique(f, TopAbs_WIRE)]
        groups: list[set[int]] = []
        for verts in wires:
            touching = [g for g in groups if g & verts]
            merged = set(verts).union(*touching)
            groups = [g for g in groups if not g & verts] + [merged]
        return len(groups)

    def topology(s: Any) -> dict[str, int]:
        """Shell count and the Euler characteristic of the boundary, V - E + sum over faces of (2 - loops)
        (Euler-Poincare for a B-rep: each face's interior is a disc minus loops - 1 holes; degenerated edges
        such as sphere poles left out). It equals V - E + T of a triangle mesh of the same point set
        (scripts/dual_engine_probe.py). Record only: no verdict of this suite reads it."""
        faces = unique(s, TopAbs_FACE)
        edges = sum(1 for e in unique(s, TopAbs_EDGE) if not degenerated(to_edge(e)))
        loops = sum(boundary_loops(f) for f in faces)
        return {"shells": len(unique(s, TopAbs_SHELL)),
                "euler": len(unique(s, TopAbs_VERTEX)) - edges + 2 * len(faces) - loops}

    def describe(s: Any) -> dict[str, Any]:
        if s is None or s.IsNull():
            return {"null": True}
        return {"null": False, "solids": solids(s), "valid": bool(BRepCheck_Analyzer(s).IsValid()),
                "boundary": bool(_boundary_consistent(s)),
                "max_tol": float(ShapeAnalysis_ShapeTolerance().Tolerance(s, 1)),
                "max_edge_tol": float(ShapeAnalysis_ShapeTolerance().Tolerance(s, 1, TopAbs_EDGE)),
                "volume": volume(s), **topology(s)}

    def enter(op: str) -> None:
        _emit({"breadcrumb": "enter", "op": op})

    def leave(op: str) -> None:
        _emit({"breadcrumb": "exit", "op": op})

    def alert_names(algo: Any) -> list[str] | None:
        names: list[str] = []
        report = algo.GetReport()
        for gravity in (Message_Gravity.Message_Warning, Message_Gravity.Message_Fail):
            try:
                for alert in report.GetAlerts(gravity):
                    names.append(alert.DynamicType().Name())
            except TypeError:
                return None  # alerts list not iterable in this OCP build
        return names

    operation = {"cut": BOPAlgo_Operation.BOPAlgo_CUT, "fuse": BOPAlgo_Operation.BOPAlgo_FUSE,
                 "common": BOPAlgo_Operation.BOPAlgo_COMMON}

    def warning_rerun(kind: str, a: Any, b: Any) -> dict[str, Any]:
        """O6: the same boolean run again as PaveFiller + BOPAlgo_BOP, whose report is readable.

        BRepAlgoAPI does not expose its report in OCP 7.9.3 or 8.0.1, so this is
        a SECOND execution on the same inputs, not a reading of the first one.
        """
        enter("BOPAlgo_BOP re-run")
        pf = BOPAlgo_PaveFiller()
        args = TopTools_ListOfShape()
        args.Append(a)
        args.Append(b)
        pf.SetArguments(args)
        pf.SetRunParallel(True)
        pf.Perform()
        bop = BOPAlgo_BOP()
        bop.AddArgument(a)
        bop.AddTool(b)
        bop.SetOperation(operation[kind])
        bop.PerformWithFiller(pf)
        leave("BOPAlgo_BOP re-run")
        names_pf, names_bop = alert_names(pf), alert_names(bop)
        if names_pf is None or names_bop is None:
            return {"warnings": None, "warning_names": None}
        names = names_pf + names_bop
        return {"warnings": len(names), "warning_names": sorted(set(names))}

    def pristine(s: Any) -> Any:
        """Independent copy (new topology and geometry). Build() can raise the stored
        tolerances of its operands in place (seen: 1e-7 to 5e-5 mm on the sphere cut)."""
        return BRepBuilderAPI_Copy(s, True, False).Shape()

    def build_boolean(kind: str, a: Any, b: Any) -> Any:
        api = {"cut": BRepAlgoAPI_Cut, "fuse": BRepAlgoAPI_Fuse, "common": BRepAlgoAPI_Common}[kind]()
        la, lb = TopTools_ListOfShape(), TopTools_ListOfShape()
        la.Append(a)
        lb.Append(b)
        api.SetArguments(la)
        api.SetTools(lb)
        api.SetRunParallel(True)  # as CadQuery's Shape._bool_op does
        api.Build()
        return api

    def boolean(kind: str, a: Any, b: Any) -> tuple[dict[str, Any], Any]:
        """Run one boolean on TopoDS operands; return its observation record and the result shape."""
        # Operands are described, and copied for the re-run and the public call, BEFORE the build.
        operands = [describe(a), describe(b)]
        rerun_a, rerun_b = pristine(a), pristine(b)
        public_a, public_b = cq.Shape.cast(pristine(a)), cq.Shape.cast(pristine(b))
        enter(f"BRepAlgoAPI_{kind}")
        t0 = time.perf_counter()
        api = build_boolean(kind, a, b)
        build_seconds = time.perf_counter() - t0
        leave(f"BRepAlgoAPI_{kind}")
        if not api.IsDone():  # the kernel said "not done": honest and loud
            return {"status": "raised", "kind": kind, "done": False, "operands": operands,
                    "raised": f"BRepAlgoAPI_{kind}: IsDone() is false"}, None
        # "No fuzzy value set" (design 2.1) means none above OCCT's own default, Precision::Confusion
        # (1e-7 mm): every builder starts with that value, so FuzzyValue() is never 0.
        fuzzy_value, fuzzy_default = float(api.FuzzyValue()), float(Precision.Confusion_s())
        rec: dict[str, Any] = {"status": "returned", "kind": kind, "done": True, "operands": operands,
                               "fuzzy_value": fuzzy_value, "fuzzy": fuzzy_value > fuzzy_default,
                               "build_seconds": build_seconds}
        shape = api.Shape()
        enter(f"describe the BRepAlgoAPI_{kind} result")
        rec["result"] = describe(shape)
        leave(f"describe the BRepAlgoAPI_{kind} result")
        rec.update(warning_rerun(kind, rerun_a, rerun_b))
        # The scorer goes through the public CadQuery API: run the same boolean that way too.
        enter(f"cadquery {kind}")
        try:
            public = {"cut": public_a.cut, "fuse": public_a.fuse, "common": public_a.intersect}[kind](public_b)
            rec["cadquery_volume"] = volume(public.wrapped)
        except Exception as exc:  # recorded here, judged as "path mismatch" by the parent
            rec["cadquery_volume"] = None
            rec["cadquery_error"] = f"{type(exc).__name__}: {exc}"[:200]
        leave(f"cadquery {kind}")
        return rec, shape

    class ChainStopError(Exception):
        """A kernel call said "not done": the build stops there, as CadQuery would raise."""

    class Chain:
        """Runs a build one kernel call at a time and observes every call (the per-operation hooks)."""

        def __init__(self) -> None:
            self.ops: list[dict[str, Any]] = []

        def _keep(self, rec: dict[str, Any]) -> None:
            """Record a finished call and emit it at once, so a later crash keeps the observed prefix."""
            self.ops.append(rec)
            _emit({"call": rec})
            if rec["status"] != "returned" or rec["result"].get("null"):
                raise ChainStopError(rec["op"])  # not done, or a null result: nothing to build on

        def _boolean(self, kind: str, a: Any, b: Any, label: str) -> Any:
            rec, shape = boolean(kind, a, b)
            rec["op"] = label
            self._keep(rec)
            return cq.Shape.cast(shape).clean().wrapped  # Workplane.cut / union: the boolean, then clean()

        def cut(self, a: Any, b: Any, label: str) -> Any:
            return self._boolean("cut", a, b, label)

        def fuse(self, a: Any, b: Any, label: str) -> Any:
            return self._boolean("fuse", a, b, label)

        def _observe(self, kind: str, label: str, before: Any, make: Callable[[], Any], clean: bool) -> Any:
            """Run `make` (which creates the builder and does the kernel work) inside the breadcrumb."""
            rec: dict[str, Any] = {"kind": kind, "op": label, "operands": [describe(before)]}
            enter(label)
            t0 = time.perf_counter()
            builder = make()
            builder.Build()  # a no-op for builders whose construction already did the work (the shell)
            rec["build_seconds"] = time.perf_counter() - t0
            leave(label)
            if not builder.IsDone():
                rec.update(status="raised", done=False, raised=f"{label}: IsDone() is false")
                self._keep(rec)
            shape = builder.Shape()
            rec.update(status="returned", done=True, result=describe(shape))
            self._keep(rec)
            return cq.Shape.cast(shape).clean().wrapped if clean else shape

        def fillet(self, shape: Any, radius: float, edges: list[Any], label: str, clean: bool = False) -> Any:
            """BRepFilletAPI_MakeFillet as CadQuery's Mixin3D.fillet; `clean` as Workplane.fillet adds it."""
            if not edges:
                raise RuntimeError(f"{label}: no edges selected")

            def make() -> Any:
                fb = BRepFilletAPI_MakeFillet(shape)
                for e in edges:
                    fb.Add(radius, e)
                return fb

            return self._observe("fillet", label, shape, make, clean)

        def shell(self, shape: Any, faces: list[Any], thickness: float, label: str) -> Any:
            """MakeThickSolidByJoin as CadQuery's Mixin3D.shell with a face list (occt-hunt parts/common.py)."""
            lst = TopTools_ListOfShape()
            for f in faces:
                lst.Append(f)
            def make() -> Any:  # MakeThickSolidByJoin itself builds the shell (Codex review): observe that call
                sb = BRepOffsetAPI_MakeThickSolid()
                sb.MakeThickSolidByJoin(shape, lst, thickness, 1e-4, Intersection=True,
                                        Join=GeomAbs_JoinType.GeomAbs_Arc)
                return sb

            return self._observe("shell", label, shape, make, False)

    def chain_record(build: Callable[[Chain], Any]) -> dict[str, Any]:
        ch = Chain()
        try:
            final = build(ch)
        except ChainStopError:
            last = ch.ops[-1]
            if last["status"] == "returned":  # a null result after done: judged as a null result
                return {"status": "returned", "kind": "chain", "done": True, "chain": ch.ops, "final": {"null": True}}
            return {"status": "raised", "kind": "chain", "chain": ch.ops, "done": False, "raised": last["raised"]}
        enter("describe the final shape")
        rec = {"status": "returned", "kind": "chain", "done": True, "chain": ch.ops, "final": describe(final)}
        leave("describe the final shape")
        return rec

    def number_270_part() -> tuple[Any, Any, Any]:
        """CQ-editor issue #270 part: loft between two circles, four square slots cut through."""
        enter("loft")
        lofted = cq.Workplane("XY").circle(LOFT_R0).workplane(offset=LOFT_H).circle(LOFT_R1).loft(combine=True)
        leave("loft")
        loft_solid = cq.Shape.cast(pristine(lofted.val().wrapped))  # copy before the cut can touch it
        enter("cutThruAll")
        channeled = (lofted.faces(">Z").rect(SLOT_PITCH, SLOT_PITCH, forConstruction=True).vertices()
                     .rect(SLOT, SLOT).cutThruAll())
        leave("cutThruAll")
        h = SLOT_PITCH / 2
        slots = cq.Compound.makeCompound([
            cq.Solid.makeBox(SLOT, SLOT, LOFT_H, cq.Vector(x - SLOT / 2, y - SLOT / 2, 0))
            for x in (-h, h) for y in (-h, h)])
        return loft_solid, slots, channeled

    if case_id.startswith("cyl_"):
        small = cq.Solid.makeCylinder(CYL_R_SMALL, CYL_H)
        big = cq.Solid.makeCylinder(CYL_R_BIG, CYL_H)
        taller = cq.Solid.makeCylinder(CYL_R_SMALL, CYL_H + 2, cq.Vector(0, 0, -1))
        kind, a, b = {"cyl_cut": ("cut", big, small), "cyl_cutrev": ("cut", small, big),
                      "cyl_fuse": ("fuse", small, big), "cyl_common": ("common", small, big),
                      "cyl_cutthru": ("cut", big, taller)}[case_id]
        rec, _ = boolean(kind, a.wrapped, b.wrapped)
    elif case_id.startswith("sph_"):
        a = cq.Solid.makeSphere(SPH_R, angleDegrees1=-90, angleDegrees2=90)
        b = cq.Solid.makeSphere(SPH_R, cq.Vector(SPH_D, 0, 0), angleDegrees1=-90, angleDegrees2=90)
        rec, _ = boolean(case_id.split("_")[1], a.wrapped, b.wrapped)
    elif case_id.startswith("tilt_"):
        a = cq.Solid.makeBox(BOX_A, BOX_A, BOX_A, cq.Vector(-BOX_A / 2, -BOX_A / 2, 0))
        b = a.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), TILT_DEG)
        rec, _ = boolean(case_id.split("_")[1], a.wrapped, b.wrapped)
    elif case_id == "fuse_disjoint":
        a = cq.Solid.makeBox(BOX_A, BOX_A, BOX_A)
        b = cq.Solid.makeBox(BOX_A, BOX_A, BOX_A, cq.Vector(BOX_A + DISJOINT_GAP, 0, 0))
        rec, _ = boolean("fuse", a.wrapped, b.wrapped)
    elif case_id == "fillet_input":
        # cutThruAll runs inside CadQuery, which does not expose the builder, so "done" is unknown.
        # Operand B is the slot prisms rebuilt from construction; the re-run uses them.
        loft_solid, slots, channeled = number_270_part()
        rec = {"status": "returned", "kind": "cut", "done": None,
               "operands": [describe(loft_solid.wrapped), describe(slots.wrapped)],
               "result": describe(channeled.val().wrapped)}
        rec.update(warning_rerun("cut", pristine(loft_solid.wrapped), pristine(slots.wrapped)))
    elif case_id == "fillet_3":
        _, _, channeled = number_270_part()
        before = describe(channeled.val().wrapped)
        edges = channeled.faces("|Z").edges()  # selection outside the breadcrumb: not a kernel call
        enter("fillet")
        try:
            filleted = edges.fillet(FILLET_R).val()
        except Exception as exc:
            if type(exc).__name__ != "StdFail_NotDone":
                raise  # any other exception is a harness or API error: the child fails and so does the case
            leave("fillet")
            rec = {"status": "raised", "kind": "fillet", "done": False, "raised": f"{type(exc).__name__}: {exc}"[:200]}
        else:
            leave("fillet")
            enter("describe the fillet result")
            rec = {"status": "returned", "kind": "fillet", "done": True, "operands": [before],
                   "result": describe(filleted.wrapped)}
            leave("describe the fillet result")
    elif case_id in CHAIN_BUILDS:
        rec = chain_record(lambda ch: CHAIN_BUILDS[case_id](ch))
    else:
        raise SystemExit(f"unknown case {case_id!r}")
    _emit({"record": rec})


# Builds observed one kernel call at a time (kernel_suite_parts.py); each takes the child's Chain.
CHAIN_BUILDS: dict[str, Callable[[Any], Any]] = {
    "hunt1_cartridge": lambda ch: parts.build_hunt1(ch, parts.HUNT1_T_CB_BAD, "cartridge R"),
    "hunt1_cartridge_nom": lambda ch: parts.build_hunt1(ch, parts.HUNT1_T_CB_NOMINAL, "cartridge R"),
    "hunt1_full": lambda ch: parts.build_hunt1(ch, parts.HUNT1_T_CB_BAD, "mount hole M3"),
    "hunt1_full_nom": lambda ch: parts.build_hunt1(ch, parts.HUNT1_T_CB_NOMINAL, "mount hole M3"),
    "hunt2": lambda ch: parts.build_hunt2(ch, parts.HUNT2_A_BAD),
    "hunt2_nom": lambda ch: parts.build_hunt2(ch, parts.HUNT2_A_NOMINAL),
    "hunt3_hole1": lambda ch: parts.build_hunt3(ch, parts.HUNT3_PCD_BAD, 1),
    "hunt3_hole1_nom": lambda ch: parts.build_hunt3(ch, parts.HUNT3_PCD_NOMINAL, 1),
    "hunt3_full": lambda ch: parts.build_hunt3(ch, parts.HUNT3_PCD_BAD, 6),
    "hunt3_full_nom": lambda ch: parts.build_hunt3(ch, parts.HUNT3_PCD_NOMINAL, 6),
    **{cid: (lambda ch, cid=cid: parts.build_cross_bore(ch, cid)) for cid in parts.CROSS_BORE},
    "part_manifold": parts.build_manifold,
    "part_pump": parts.build_pump_housing,
    "part_bracket": parts.build_bracket,
}


def _versions() -> dict[str, str]:
    from importlib.metadata import PackageNotFoundError, version

    out = {"python": platform.python_version(), "platform": platform.platform()}
    try:
        import OCP

        out["ocp"] = str(getattr(OCP, "__version__", "?"))
        # OCP releases are numbered after the OCCT release they wrap (7.9.3.x wraps 7.9.3).
        out["occt"] = ".".join(out["ocp"].split(".")[:3])
    except ImportError:
        pass
    for dist in ("cadquery", "cadquery-ocp"):
        try:
            out[dist] = version(dist)
        except PackageNotFoundError:
            out[dist] = "not installed"
    return out


# --------------------------------------------------------------------------
# Parent: run each case in its own process
# --------------------------------------------------------------------------

def crash_exit(returncode: int) -> bool:
    """Did the process crash by itself (fault, abort), as opposed to being killed or exiting?"""
    if returncode in CRASH_SIGNALS or returncode in CRASH_NTSTATUS:
        return True
    return os.name == "nt" and returncode == WINDOWS_ABORT


def parse_child(stdout: str, returncode: int | None, stderr: str = "") -> dict[str, Any]:
    """Turn a child's output into one observation record."""
    record: dict[str, Any] | None = None
    versions: dict[str, str] = {}
    open_ops: list[str] = []
    calls: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "versions" in msg:
            versions = msg["versions"]
        elif msg.get("breadcrumb") == "enter":
            open_ops.append(msg["op"])
        elif msg.get("breadcrumb") == "exit" and open_ops:
            open_ops.pop()
        elif "call" in msg:
            calls.append(msg["call"])
        elif "record" in msg:
            record = msg["record"]
    prefix = {"calls_before": calls} if calls else {}  # chain calls that finished before the child died
    if returncode is None:
        return {"status": "timeout", "open_breadcrumb": open_ops[-1] if open_ops else None, "versions": versions,
                **prefix}
    if record is not None and (returncode == 0 or crash_exit(returncode)):
        # A complete record stands even if the process then died at exit (OCCT static destructors).
        record["versions"] = versions
        if returncode != 0:
            record["exit_after_record"] = returncode
        return record
    if crash_exit(returncode):
        return {"status": "crashed", "returncode": returncode, "open_breadcrumb": open_ops[-1] if open_ops else None,
                "versions": versions, **prefix}
    tail = stderr.strip().splitlines()[-1:] if stderr.strip() else []
    detail = tail[0][:200] if tail else ""
    if returncode < 0 or returncode >= 0xC0000000:
        detail = f"killed from outside (exit {_fmt_exit(returncode)}), not a crash of its own"
    return {"status": "error", "returncode": returncode, "detail": detail, "versions": versions, **prefix}


def run_case(case_id: str, timeout: float = CASE_TIMEOUT_S) -> dict[str, Any]:
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    try:
        proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--child", case_id],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, env=env, check=False)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        return parse_child(out, None)
    return parse_child(proc.stdout, proc.returncode, proc.stderr)


@dataclass
class Row:
    case: Case
    truth: Truth
    obs: dict[str, Any]
    verdict: str = ""
    label: str | None = None
    events: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return passed(self.verdict)


def evaluate(case: Case, obs: dict[str, Any]) -> Row:
    truth = truth_for(case.id)
    v, label = verdict(case, obs, truth)
    _, events = classify(obs)
    return Row(case, truth, obs, v, label, events)


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def _fmt_exit(code: int) -> str:
    return f"0x{code:08X}" if code >= 0xC0000000 else str(code)


def occt_result_text(obs: dict[str, Any]) -> str:
    status = obs.get("status")
    if status == "crashed":
        where = f'while "{obs["open_breadcrumb"]}" was open' if obs.get("open_breadcrumb") else "no kernel call open"
        return f"process died, exit {_fmt_exit(obs['returncode'])}, {where}"
    if status == "raised":
        return f"raised {obs.get('raised', '')}"
    if status == "timeout":
        return "timed out"
    if status == "error":
        return f"harness error, exit {obs.get('returncode')}: {obs.get('detail', '')}"
    result = final_result(obs)
    calls = f" (after {len(obs['chain'])} observed calls)" if obs.get("kind") == "chain" else ""
    if result.get("null"):
        return f"null shape{calls}"
    return f"{result['volume']:.10g} mm3, {result['solids']} solid(s){calls}"


def done_text(obs: dict[str, Any]) -> str:
    status = obs.get("status")
    if status == "crashed":
        return "no answer (process died)"
    if status in ("timeout", "error"):
        return "no answer"
    if obs.get("done") is None:
        return "not exposed (CadQuery chain)"
    return "yes" if obs.get("done") else "no"


def _yes_no(value: Any) -> str:
    return "n/a" if value is None else ("yes" if value else "no")


def _md(text: str) -> str:
    return text.replace("|", "\\|")


def observation_notes(obs: dict[str, Any]) -> str:
    """Recorded fields that explain a verdict but have no column of their own."""
    notes = []
    if "fuzzy_value" in obs:
        notes.append(f"fuzzy {obs['fuzzy_value']:g} mm ({'set above default' if obs.get('fuzzy') else 'default'})")
    if obs.get("cadquery_error"):
        notes.append(f"public CadQuery path raised {obs['cadquery_error']}")
    elif "cadquery_volume" in obs and obs["cadquery_volume"] is not None:
        notes.append(f"CadQuery path volume {obs['cadquery_volume']!r}")
    if "exit_after_record" in obs:
        notes.append(f"process exit {_fmt_exit(obs['exit_after_record'])} after the record")
    if obs.get("open_breadcrumb"):
        notes.append(f"open kernel call: {obs['open_breadcrumb']}")
    return "; ".join(notes)


def final_layer_text(res: dict[str, Any] | None) -> str:
    """What the trusted final-shape checks (design note 1.1) say about a delivered shape, in their order."""
    if res is None:
        return "no shape"
    if res.get("null"):
        return "null shape (F1)"
    if res["solids"] == 0:
        return "no solid (F2)"
    if not res["valid"]:
        return "invalid (F4: gate clean_solid)"
    if not res["boundary"]:
        return "boundary inconsistent (F7: R9 fails)"
    return "passes F2, F4, F7"


def volume_bound_text(obs: dict[str, Any]) -> str:
    """The volume-bound prototype over every observed boolean of a record."""
    checked = [(op.get("op") or op["kind"], volume_bound_of(op)) for op in boolean_ops(obs)]
    done = [(name, b) for name, b in checked if b is not None]
    if not done:
        return "n/a"
    failed = [f"{name} ({b[0]:+.3g} mm3)" for name, b in done if not b[2]]
    return ("fails: " + ", ".join(failed)) if failed else f"holds on {len(done)} call(s)"


def flips(rows: list[Row]) -> list[tuple[Row, dict[str, Any]]]:
    """Calls whose operands were all boundary consistent and whose result is not: the only calls the
    DR-KERNEL-TOL-JUMP rule can flag."""
    out = []
    for r in rows:
        for op in boolean_ops(r.obs) or ([r.obs] if "operands" in r.obs else []):
            res, operands = op.get("result"), op.get("operands") or []
            if op.get("status") != "returned" or not res or res.get("null") or res["solids"] == 0:
                continue
            if operands and all(o.get("boundary") for o in operands) and not res["boundary"]:
                out.append((r, op))
    return out


def _ms(seconds: float | None) -> str:
    return "" if seconds is None else f"{1000 * seconds:.1f}"


def _g(value: float | None) -> str:
    return "" if value is None else f"{value:.3g}"


def render_markdown(rows: list[Row], versions: dict[str, str]) -> str:
    failing = [r.case.id for r in rows if not r.ok]
    lines = [
        "# Kernel defect suite",
        "",
        "Generated by `scripts/kernel_defect_suite.py` (design: `docs/design/trust-check.md`, section 4).",
        "Truth comes from construction parameters (closed forms, polygon clipping, Pappus, bicylinder quadrature",
        "in plain Python), never from OCCT; the three occt-hunt parts carry an SDF truth (occt-hunt's code, leaf",
        "0.05 mm) with its provenance and estimated accuracy. Each case ran in its own process. Passing verdicts:",
        "correct, named failure, loud failure (kernel cases only). Failing verdicts: unlabelled wrong, false flag,",
        "wrong label, path mismatch (the public CadQuery API disagrees with the direct kernel call), harness error.",
        "",
        f"- OCP {versions.get('ocp', '?')} (wraps OCCT {versions.get('occt', '?')}), cadquery-ocp "
        f"{versions.get('cadquery-ocp', '?')}, CadQuery {versions.get('cadquery', '?')}, Python "
        f"{versions.get('python', '?')}, {versions.get('platform', '?')}",
        f"- Volume accuracy: correct when abs(V - V_true) <= {VOLUME_REL_SLACK:g} x max(VA, VB) mm3, with VA and VB",
        "  from construction, or the truth's own stated accuracy when larger (copied truths, quadrature);",
        f"  volumes by BRepGProp at {GPROP_EPS:g}.",
        f"- {KERNEL_TOL_JUMP_RULE} = {KERNEL_TOL_JUMP_MM:g} mm over the largest operand tolerance (rulings D3, D5;",
        "  flags strictly above).",
        "  Boundary consistency is `cad_spec.measure._boundary_consistent` (tolerances forced to `FORM_LINEAR_TOL`).",
        f"- Result: {sum(r.ok for r in rows)} of {len(rows)} cases pass. Failing: {', '.join(failing) or 'none'}.",
        "",
        "## Verdicts",
        "",
        "| Case | Role (pair) | Truth | OCCT result | OCCT says done? | Verdict |",
        "|---|---|---|---|---|---|",
    ]
    for r in rows:
        pair = f" ({r.case.pair})" if r.case.pair else ""
        shown = f"{r.verdict}: `{r.label}`" if r.label else r.verdict
        if not r.ok:
            shown = f"**{shown}**"
        lines.append(f"| `{r.case.id}` | {r.case.role}{_md(pair)} | {_md(r.truth.text)} "
                     f"| {_md(occt_result_text(r.obs))} | {done_text(r.obs)} | {shown} |")
    lines += [
        "",
        "## Observations",
        "",
        "Warnings come from a second run of the same boolean (PaveFiller + BOPAlgo_BOP): BRepAlgoAPI does not",
        "expose its report in OCP (design note 1.3). They are recorded as events and never decide a verdict alone,",
        "except through rule (b) of `kernel_empty_result`.",
        "",
        "Operands are described before the build. The CadQuery column runs the same boolean through the public",
        "CadQuery API, on copies of the operands taken before the build.",
        "",
        "| Case | OCCT | Solids | Valid | Boundary consistent | Max tolerance (mm) | Warnings (re-run) "
        "| Volume (mm3) | CadQuery path agrees | Truth (mm3) | Error (mm3) | Notes |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        res = final_result(r.obs) if r.obs.get("status") == "returned" else None
        notes = _md(observation_notes(r.obs))
        if r.obs.get("kind") == "chain":
            notes = f"chain of {len(r.obs['chain'])} observed calls (walk below); delivered shape shown"
        if not res or res.get("null"):
            lines.append(f"| `{r.case.id}` | {r.obs.get('versions', {}).get('occt', '')} | | | | | | | | | | {notes} |")
            continue
        warn = r.obs.get("warnings")
        names = r.obs.get("warning_names") or []
        warn_text = "n/a" if warn is None and "warnings" not in r.obs else (
            "not readable" if warn is None else (f"{warn} ({', '.join(names)})" if warn else "0"))
        tv = r.truth.volume
        err = "" if tv is None else f"{res['volume'] - tv:+.3g}"
        occt = r.obs.get("versions", {}).get("occt", "")
        lines.append(f"| `{r.case.id}` | {occt} | {res['solids']} | {_yes_no(res['valid'])} "
                     f"| {_yes_no(res['boundary'])} | {res['max_tol']:.4g} | {warn_text} | {res['volume']!r} "
                     f"| {_yes_no(path_agrees(r.obs, r.truth))} | {'' if tv is None else repr(tv)} | {err} "
                     f"| {notes} |")
    lines += (render_scoring_time(rows) + render_walk(rows) + render_flips(rows) + render_volume_bounds(rows)
              + render_known_misses(rows))
    lines += ["", "## Cases", ""]
    for r in rows:
        source = f" Truth: {r.truth.source}." if r.truth.source not in ("", "construction") else ""
        lines.append(f"- `{r.case.id}` ({r.case.tests}): {r.case.description}.{source}")
    lines += ["", "## Classes with no failing case on this kernel", ""]
    for label, why in UNCOVERED:
        lines.append(f"- `{label}`: {why}.")
    lines += [
        "",
        "## Limits",
        "",
        f"- `fillet_3` is infeasible by construction (ruling D4): fillets r {FILLET_R:g} on both rims of the "
        f"{slot_land():g} mm",
        "  land between slots cannot exist. The kernel's own not-done (`StdFail_NotDone`) is the correct outcome,",
        "  a crash in the fillet is `kernel_crash`, any returned shape is `kernel_invalid_shape` (never judged by",
        "  volume), and any other exception is a harness error until it has been seen and ruled on.",
        f"- {KERNEL_TOL_JUMP_RULE}: {KERNEL_TOL_JUMP_MM:g} mm (ruling D3), measured as the increase over the",
        "  largest operand tolerance (ruling D5); no score depends on it (D1, D2). The self-test pins the",
        "  comparison (strictly above). Its data points are the calls listed under \"Boundary flips\" above.",
        "- The volume bounds are a prototype in this script, never part of a verdict (ruling D6). The additivity",
        "  identity was removed as a detector (ruling D7); its negative result is in design note 8.6.",
        "- The SDF truths of the three occt-hunt parts are as accurate as their stated error, an estimate from a",
        "  series that is not monotone, not a bound: they resolve errors of a few mm3, not nanometre effects.",
        "- The OCCT version is read from the OCP version string (OCP releases are numbered after the OCCT they wrap).",
        "- The classifier is a reference implementation inside this script. Nothing in the scorer uses it yet.",
        "- Passing this suite is evidence about these cases on this kernel, not about every kernel result.",
        "",
    ]
    return "\n".join(lines)


def _delivered(r: Row) -> dict[str, Any] | None:
    res = final_result(r.obs) if r.obs.get("status") == "returned" else None
    return None if res is None or res.get("null") else res


def render_scoring_time(rows: list[Row]) -> list[str]:
    lines = [
        "",
        "## Scoring-time view",
        "",
        "What each layer of the design (note section 1) says using only what a scorer has: the per-operation",
        "reference classifier (first labelled call), the trusted final-shape checks on the delivered shape, and the",
        "volume-bound prototype. No truth is used in these columns except the first.",
        "",
        "| Case | Delivered shape (truth) | Per-operation label | Final layer | Volume bounds "
        "| Max tolerance, delivered (mm) | Max edge tolerance, delivered (mm) "
        "| Largest result tolerance of any call (mm) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        correct = is_correct(r.obs, r.truth) if r.obs.get("status") == "returned" else None
        truth_text = {True: "correct", False: "wrong", None: "n/a"}[correct]
        res = _delivered(r)
        label, _ = classify(r.obs)
        tols = [op["result"]["max_tol"] for op in boolean_ops(r.obs) or ([r.obs] if "operands" in r.obs else [])
                if op.get("status") == "returned" and op.get("result") and "max_tol" in op["result"]]
        final_text = final_layer_text(final_result(r.obs) if r.obs.get("status") == "returned" else None)
        lines.append(
            f"| `{r.case.id}` | {truth_text} | {f'`{label}`' if label else 'none'} | {final_text} "
            f"| {_md(volume_bound_text(r.obs))} | {_g(res['max_tol'] if res else None)} "
            f"| {_g(res.get('max_edge_tol') if res else None)} | {_g(max(tols) if tols else None)} |")
    return lines


def render_walk(rows: list[Row]) -> list[str]:
    lines = [
        "",
        "## Per-call walk (chain cases)",
        "",
        "Every kernel call of each chain, in order. Operands are described before the call; the result is the raw",
        "kernel result before CadQuery's `clean()`. Tolerances in mm; bc = boundary consistent.",
        "",
        "| Case | # | Call | Operands valid/bc | Operand max tolerance | Result valid/bc | Result max tolerance "
        "| Result max edge tolerance | Label | Volume-bound margin (tolerance), mm3 | Build ms |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        calls = r.obs.get("chain") if r.obs.get("kind") == "chain" else r.obs.get("calls_before")
        for i, op in enumerate(calls or [], 1):
            operands = [o for o in op.get("operands") or [] if not o.get("null")]
            res = op.get("result") or {}
            name = _md(op.get("op", ""))
            if op.get("status") != "returned" or res.get("null") or not operands:
                lines.append(f"| `{r.case.id}` | {i} | {name} | | | {op.get('status')} | | | | | | |")
                continue
            label, _ = classify(op)
            bound = volume_bound_of(op)
            bound_text = "n/a" if bound is None else f"{bound[0]:+.4g} ({bound[1]:.3g}){'' if bound[2] else ' FAILS'}"
            states = ", ".join(f"{_yes_no(o['valid'])}/{_yes_no(o['boundary'])}" for o in operands)
            lines.append(
                f"| `{r.case.id}` | {i} | {name} | {states} | {_g(max(o['max_tol'] for o in operands))} "
                f"| {_yes_no(res['valid'])}/{_yes_no(res['boundary'])} | {_g(res['max_tol'])} "
                f"| {_g(res.get('max_edge_tol'))} | {f'`{label}`' if label else ''} | {bound_text} "
                f"| {_ms(op.get('build_seconds'))} |")
    return lines


def tol_jumps(op: dict[str, Any]) -> tuple[float, float] | None:
    """(whole-shape, edges-only) increase of the largest stored tolerance from the operands to the result."""
    res, operands = op.get("result") or {}, op.get("operands") or []
    if op.get("status") != "returned" or not operands or res.get("null") or "max_edge_tol" not in res \
            or any(o.get("null") or "max_edge_tol" not in o for o in operands):
        return None
    return (res["max_tol"] - max(o["max_tol"] for o in operands),
            res["max_edge_tol"] - max(o["max_edge_tol"] for o in operands))


def render_flips(rows: list[Row]) -> list[str]:
    lines = [
        "",
        "## Boundary flips",
        "",
        f"Calls whose operands were all boundary consistent and whose result is not: the only calls "
        f"{KERNEL_TOL_JUMP_RULE} can flag.",
        "The rule (ruling D5) compares the increase of the largest stored tolerance over the largest operand",
        f"tolerance with {KERNEL_TOL_JUMP_MM:g} mm. \"Delivered\" is the truth of the case's "
        "delivered shape; \"rule holds\" is the tolerance predicate alone, whatever label came first.",
        "",
        "| Case | Call | Delivered | Result max tolerance | Result max edge tolerance | Largest operand tolerance "
        f"| Increase | Fuzzy set | Rule holds at {KERNEL_TOL_JUMP_MM:g} mm | Label |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r, op in flips(rows):
        delivered = "correct" if is_correct(r.obs, r.truth) else "wrong"
        res = op["result"]
        label = classify(op)[0]
        lines.append(
            f"| `{r.case.id}` | {_md(op.get('op') or op.get('kind', ''))} | {delivered} | {_g(res['max_tol'])} "
            f"| {_g(res.get('max_edge_tol'))} | {_g(max(o['max_tol'] for o in op['operands']))} "
            f"| {_g(tolerance_increase(op))} | {_yes_no(op.get('fuzzy'))} "
            f"| {_yes_no(not op.get('fuzzy') and tolerance_increase(op) > KERNEL_TOL_JUMP_MM)} "
            f"| {f'`{label}`' if label else ''} |")
    lines += [
        "",
        "Largest tolerance increase from the operands to the result over every observed call of each case,",
        "whole shape and edges only, in mm (boundary flip or not). Data for the threshold, not a rule.",
        "",
        "| Case | Delivered | Largest increase, whole shape | Largest increase, edges only |",
        "|---|---|---|---|",
    ]
    for r in rows:
        jumps = [j for j in (tol_jumps(op) for op in boolean_ops(r.obs) or ([r.obs] if "operands" in r.obs else []))
                 if j is not None]
        if not jumps or r.obs.get("status") != "returned":
            continue
        delivered = "correct" if is_correct(r.obs, r.truth) else "wrong"
        lines.append(f"| `{r.case.id}` | {delivered} | {_g(max(j[0] for j in jumps))} "
                     f"| {_g(max(j[1] for j in jumps))} |")
    return lines


def render_volume_bounds(rows: list[Row]) -> list[str]:
    def checks(r: Row) -> list[tuple[str, str, tuple[float, float, bool]]]:
        out = []
        for op in boolean_ops(r.obs):
            b = volume_bound_of(op)
            if b is not None:
                out.append((op.get("op") or op["kind"], op["kind"], b))
        return out

    returned = [r for r in rows if r.obs.get("status") == "returned"]
    wrong = [r for r in returned if is_correct(r.obs, r.truth) is False]
    right = [r for r in returned if is_correct(r.obs, r.truth) is True]
    caught = [r for r in wrong if any(not b[2] for _, _, b in checks(r))]
    flagged = [r for r in right if any(not b[2] for _, _, b in checks(r))]
    right_calls = [b for r in right for _, _, b in checks(r)]
    lines = [
        "",
        "## Volume bounds (prototype)",
        "",
        f"Bounds from the operands' own volumes (ruling D6). Tolerance {VOLUME_BOUND_REL_TOL:g} x max(VA, VB):",
        f"each volume is BRepGProp at {GPROP_EPS:g} relative. Margin: signed distance to the nearest bound, mm3.",
        "Each row is the call of the case with the smallest margin.",
        "",
        "| Case | Delivered | Call | Bound | Margin (mm3) | Tolerance (mm3) | Verdict |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in returned:
        c = checks(r)
        if not c:
            continue
        name, kind, (margin, tol, holds) = min(c, key=lambda x: x[2][0])
        delivered = {True: "correct", False: "wrong", None: "n/a"}[is_correct(r.obs, r.truth)]
        lines.append(f"| `{r.case.id}` | {delivered} | {_md(name)} | {BOUND_TEXT[kind]} | {margin:+.6g} "
                     f"| {tol:.3g} | {'holds' if holds else '**fails**'} |")
    lines += [
        "",
        f"- Wrong delivered shapes caught: {len(caught)} of {len([r for r in wrong if checks(r)])} with a checked "
        f"call ({', '.join(f'`{r.case.id}`' for r in caught) or 'none'}).",
        f"- Correct delivered shapes flagged: {len(flagged)} of {len([r for r in right if checks(r)])} with a checked "
        f"call ({', '.join(f'`{r.case.id}`' for r in flagged) or 'none'}); calls on correct shapes flagged: "
        f"{sum(1 for b in right_calls if not b[2])} of {len(right_calls)}.",
    ]
    return lines


def render_known_misses(rows: list[Row]) -> list[str]:
    misses = [r for r in rows if r.verdict == "known miss"]
    lines = ["", "## Known misses", "",
             "Wrong results that no class names, ruled documented known misses. They pass so the suite can gate",
             "on everything else, and they are listed here on every run.", ""]
    if not misses:
        return [*lines, "- none on this run."]
    for r in misses:
        lines.append(f"- `{r.case.id}`: {occt_result_text(r.obs)} against a truth of {r.truth.text}. "
                     f"{r.case.known_miss}")
    return lines

def run_suite(case_ids: list[str] | None = None, timeout: float = CASE_TIMEOUT_S,
              jobs: int = DEFAULT_JOBS) -> tuple[list[Row], dict[str, str]]:
    cases = [c for c in CASES if not case_ids or c.id in case_ids]
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        observations = list(pool.map(lambda c: run_case(c.id, timeout), cases))
    versions: dict[str, str] = {}
    for obs in observations:
        if obs.get("versions", {}).get("ocp"):
            versions = obs["versions"]
    return [evaluate(c, o) for c, o in zip(cases, observations, strict=True)], versions


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, help="markdown report path (default: a new temporary folder)")
    ap.add_argument("--case", action="append", choices=[c.id for c in CASES], help="run only these cases")
    ap.add_argument("--timeout", type=float, default=CASE_TIMEOUT_S, help="seconds per case")
    ap.add_argument("--jobs", type=int, default=DEFAULT_JOBS, help="cases run at once, each in its own process")
    ap.add_argument("--child", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.child:
        child(args.child)
        return 0
    rows, versions = run_suite(args.case, args.timeout, args.jobs)
    out = args.out or Path(tempfile.mkdtemp(prefix="kernel-defect-suite-")) / "kernel-defect-suite.md"
    write_text(out, render_markdown(rows, versions))
    width = max(len(r.case.id) for r in rows)
    for r in rows:
        mark = "ok  " if r.ok else "FAIL"
        print(f"{mark} {r.case.id:<{width}}  {r.verdict}{f' ({r.label})' if r.label else ''}")
    print(f"OCP {versions.get('ocp', '?')} (OCCT {versions.get('occt', '?')}): "
          f"{sum(r.ok for r in rows)} of {len(rows)} cases pass")
    print(f"report: {out}")
    return 0 if all(r.ok for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
