"""Kernel defect suite: does OCCT give the correct result, or a named kernel failure?

Design: docs/design/trust-check.md, section 4 (PR 1 of section 7). Every
kernel case is paired with a correct look-alike that shows the same symptom.
Each case runs in its own child process, so a kernel crash ends that case and
not the suite.

Truth comes from construction parameters in plain Python (closed-form
volumes, polygon clipping), never from OCCT. The child process only observes
what the kernel returned; the parent compares it with the truth and applies a
reference classifier that sees the observations only, never the truth.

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
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "environments" / "cad_spec"))

# Volume accuracy (design note 4.1): a result counts as correct when
# |V - V_true| <= VOLUME_REL_SLACK x max(VA, VB) mm3. This is numerical slack
# of the volume integral (BRepGProp at 1e-10), not a measurement quantity.
VOLUME_REL_SLACK = 1e-9
GPROP_EPS = 1e-10

# DR-KERNEL-TOL-JUMP (design note 2.1): a boundary-inconsistent result is
# attributed to the kernel only when its max stored tolerance is strictly above
# this value, in mm. Kernel geometric tolerance, form decisions only.
# PROVISIONAL (ruling D3, 30 November 2026): kept at 1e-5 mm until PR 2's
# replay of saved answers; no score depends on it (rulings D1, D2). The only
# two data points so far: 9.0e-7 mm (correct B-spline part) and 9.17e-5 mm
# (wrong sphere booleans).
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
PASSING = ("correct", "named failure", "loud failure")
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


@dataclass(frozen=True)
class Truth:
    volume: float | None   # None: no closed form exists for this result
    solids: int | None
    va: float | None = None  # operand volumes from construction, for the accuracy scale
    vb: float | None = None
    crash_expected: bool = False  # the look-alike whose correct outcome is a non-kernel crash
    error_expected: bool = False  # no valid result exists: the kernel's own "not done" is the correct outcome
    text: str = ""

    @property
    def slack(self) -> float:
        return VOLUME_REL_SLACK * max(self.va or 0.0, self.vb or 0.0)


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
    return table[case_id]()


# --------------------------------------------------------------------------
# Cases
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Case:
    id: str
    role: str                  # "kernel case", "look-alike" (same symptom, correct) or "control"
    tests: str                 # the class it exercises
    pair: str                  # the case it is paired with
    expected_labels: tuple[str, ...]  # the named failures allowed for a kernel case; empty otherwise
    description: str
    crash_op: str = ""  # for an expected kernel_crash: the kernel call that must be the one open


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
)
CASE_BY_ID = {c.id: c for c in CASES}

UNCOVERED = (
    ("kernel_null_result", "no reproduction: the only null seen came from memory pressure on 27 November 2026. "
     "The design note simulated it (null_bool, null_cast) by replacing CadQuery's own function, which tests a "
     "hook that does not exist yet, so that pair is not run here (design note 4.3)"),
    ("kernel_invalid_shape", "no known trigger on this kernel: no probe produced an invalid result from valid "
     "operands. fillet_3 would get this label if a kernel returned a solid for it (ruling D4)"),
    ("kernel_solid_count", "no known trigger on this kernel; its look-alikes tilt_cut and fuse_disjoint run"),
)


# --------------------------------------------------------------------------
# Reference classifier (design note 2.1). Sees observations only, never truth.
# --------------------------------------------------------------------------

def classify(obs: dict[str, Any]) -> tuple[str | None, list[str]]:
    """Return (kernel label or None, diagnostic events) for one observation record."""
    events: list[str] = []
    status = obs.get("status")
    if status == "crashed":
        # A correct kernel never ends the process. Only a death while a kernel
        # call is open (breadcrumb O0) is the kernel's.
        return ("kernel_crash" if obs.get("open_breadcrumb") else None), events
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
            and not obs.get("fuzzy") and result["max_tol"] > KERNEL_TOL_JUMP_MM):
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
    result = obs["result"]
    if result.get("null"):
        return False
    if truth.solids is not None and result["solids"] != truth.solids:
        return False
    if truth.solids and not result["valid"]:
        return False
    if truth.volume is None:
        return None
    return abs(result["volume"] - truth.volume) <= truth.slack


def path_agrees(obs: dict[str, Any], truth: Truth) -> bool | None:
    """Does the public CadQuery API (the scorer's path) give the volume of the direct kernel call?"""
    if "cadquery_volume" not in obs:
        return None  # no public-API run for this case
    if obs.get("result", {}).get("null", True):
        return None  # a null result has no volume to compare; it is judged as a null result
    if obs["cadquery_volume"] is None:
        return False  # the public call raised where the direct call returned
    return abs(obs["cadquery_volume"] - obs["result"]["volume"]) <= truth.slack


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
        return "unlabelled wrong", label
    if label == "kernel_crash" and case.crash_op and obs.get("open_breadcrumb") != case.crash_op:
        return "wrong label", label  # a crash, but in another kernel call than the one the case tests
    if label in case.expected_labels:
        return "named failure", label
    return "wrong label", label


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
    if case_id == "crash_lookalike":
        _emit({"versions": {}})
        _crash_without_kernel_call()
        return

    import cadquery as cq
    from OCP.BOPAlgo import BOPAlgo_BOP, BOPAlgo_Operation, BOPAlgo_PaveFiller
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.Message import Message_Gravity
    from OCP.Precision import Precision
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    from OCP.TopAbs import TopAbs_SOLID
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

    def describe(s: Any) -> dict[str, Any]:
        if s is None or s.IsNull():
            return {"null": True}
        return {"null": False, "solids": solids(s), "valid": bool(BRepCheck_Analyzer(s).IsValid()),
                "boundary": bool(_boundary_consistent(s)),
                "max_tol": float(ShapeAnalysis_ShapeTolerance().Tolerance(s, 1)), "volume": volume(s)}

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

    def boolean(kind: str, a: Any, b: Any) -> dict[str, Any]:
        # Operands are described, and copied for the re-run and the public call, BEFORE the build.
        operands = [describe(a.wrapped), describe(b.wrapped)]
        rerun_a, rerun_b = pristine(a.wrapped), pristine(b.wrapped)
        public_a, public_b = cq.Shape.cast(pristine(a.wrapped)), cq.Shape.cast(pristine(b.wrapped))
        api = {"cut": BRepAlgoAPI_Cut, "fuse": BRepAlgoAPI_Fuse, "common": BRepAlgoAPI_Common}[kind]()
        la, lb = TopTools_ListOfShape(), TopTools_ListOfShape()
        la.Append(a.wrapped)
        lb.Append(b.wrapped)
        api.SetArguments(la)
        api.SetTools(lb)
        api.SetRunParallel(True)  # as CadQuery's Shape._bool_op does
        enter(f"BRepAlgoAPI_{kind}")
        api.Build()
        leave(f"BRepAlgoAPI_{kind}")
        if not api.IsDone():  # the kernel said "not done": honest and loud
            return {"status": "raised", "kind": kind, "done": False, "operands": operands,
                    "raised": f"BRepAlgoAPI_{kind}: IsDone() is false"}
        # "No fuzzy value set" (design 2.1) means none above OCCT's own default, Precision::Confusion
        # (1e-7 mm): every builder starts with that value, so FuzzyValue() is never 0.
        fuzzy_value, fuzzy_default = float(api.FuzzyValue()), float(Precision.Confusion_s())
        rec: dict[str, Any] = {"status": "returned", "kind": kind, "done": True, "operands": operands,
                               "fuzzy_value": fuzzy_value, "fuzzy": fuzzy_value > fuzzy_default}
        enter(f"describe the BRepAlgoAPI_{kind} result")
        rec["result"] = describe(api.Shape())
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
        rec = boolean(kind, a, b)
    elif case_id.startswith("sph_"):
        a = cq.Solid.makeSphere(SPH_R, angleDegrees1=-90, angleDegrees2=90)
        b = cq.Solid.makeSphere(SPH_R, cq.Vector(SPH_D, 0, 0), angleDegrees1=-90, angleDegrees2=90)
        rec = boolean(case_id.split("_")[1], a, b)
    elif case_id.startswith("tilt_"):
        a = cq.Solid.makeBox(BOX_A, BOX_A, BOX_A, cq.Vector(-BOX_A / 2, -BOX_A / 2, 0))
        b = a.rotate(cq.Vector(0, 0, 0), cq.Vector(0, 0, 1), TILT_DEG)
        rec = boolean(case_id.split("_")[1], a, b)
    elif case_id == "fuse_disjoint":
        a = cq.Solid.makeBox(BOX_A, BOX_A, BOX_A)
        b = cq.Solid.makeBox(BOX_A, BOX_A, BOX_A, cq.Vector(BOX_A + DISJOINT_GAP, 0, 0))
        rec = boolean("fuse", a, b)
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
    else:
        raise SystemExit(f"unknown case {case_id!r}")
    _emit({"record": rec})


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
        elif "record" in msg:
            record = msg["record"]
    if returncode is None:
        return {"status": "timeout", "open_breadcrumb": open_ops[-1] if open_ops else None, "versions": versions}
    if record is not None and (returncode == 0 or crash_exit(returncode)):
        # A complete record stands even if the process then died at exit (OCCT static destructors).
        record["versions"] = versions
        if returncode != 0:
            record["exit_after_record"] = returncode
        return record
    if crash_exit(returncode):
        return {"status": "crashed", "returncode": returncode, "open_breadcrumb": open_ops[-1] if open_ops else None,
                "versions": versions}
    tail = stderr.strip().splitlines()[-1:] if stderr.strip() else []
    detail = tail[0][:200] if tail else ""
    if returncode < 0 or returncode >= 0xC0000000:
        detail = f"killed from outside (exit {_fmt_exit(returncode)}), not a crash of its own"
    return {"status": "error", "returncode": returncode, "detail": detail, "versions": versions}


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
    result = obs["result"]
    if result.get("null"):
        return "null shape"
    return f"{result['volume']:.10g} mm3, {result['solids']} solid(s)"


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


def render_markdown(rows: list[Row], versions: dict[str, str]) -> str:
    failing = [r.case.id for r in rows if not r.ok]
    lines = [
        "# Kernel defect suite",
        "",
        "Generated by `scripts/kernel_defect_suite.py` (design: `docs/design/trust-check.md`, section 4).",
        "Truth comes from construction parameters (closed forms, polygon clipping in plain Python), never",
        "from OCCT. Each case ran in its own process. Passing verdicts: correct, named failure, loud failure",
        "(kernel cases only). Failing verdicts: unlabelled wrong, false flag, wrong label, path mismatch",
        "(the public CadQuery API disagrees with the direct kernel call), harness error.",
        "",
        f"- OCP {versions.get('ocp', '?')} (wraps OCCT {versions.get('occt', '?')}), cadquery-ocp "
        f"{versions.get('cadquery-ocp', '?')}, CadQuery {versions.get('cadquery', '?')}, Python "
        f"{versions.get('python', '?')}, {versions.get('platform', '?')}",
        f"- Volume accuracy: correct when abs(V - V_true) <= {VOLUME_REL_SLACK:g} x max(VA, VB) mm3, with VA and VB",
        f"  from construction; volumes by BRepGProp at {GPROP_EPS:g}.",
        f"- {KERNEL_TOL_JUMP_RULE} = {KERNEL_TOL_JUMP_MM:g} mm (provisional, ruling D3; flags strictly above).",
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
        res = r.obs.get("result") if r.obs.get("status") == "returned" else None
        notes = _md(observation_notes(r.obs))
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
    lines += ["", "## Cases", ""]
    for r in rows:
        lines.append(f"- `{r.case.id}` ({r.case.tests}): {r.case.description}.")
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
        f"- {KERNEL_TOL_JUMP_RULE} is provisional (ruling D3): kept at {KERNEL_TOL_JUMP_MM:g} mm until PR 2's",
        "  replay of saved answers; no score depends on it (D1, D2). The self-test pins the comparison (strictly",
        "  above). Only two data points exist (9.0e-7 mm on a correct part, 9.17e-5 mm on wrong ones).",
        "- The OCCT version is read from the OCP version string (OCP releases are numbered after the OCCT they wrap).",
        "- The classifier is a reference implementation inside this script. Nothing in the scorer uses it yet.",
        "- Passing this suite is evidence about these cases on this kernel, not about every kernel result.",
        "",
    ]
    return "\n".join(lines)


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
