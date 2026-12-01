"""Dual-engine probe: does an independent mesh engine agree with OCCT, boolean by boolean?

Prototype, script side only (design note docs/design/trust-check.md, section 9). For every boolean of the
kernel defect suite, the same operands are rebuilt in manifold3d (a mesh boolean engine with no OCCT code)
directly from the construction parameters, never from an OCCT tessellation; the same boolean is run; and
the change of volume the call made, the result's solid count, cavity count and Euler characteristic are
compared with what OCCT returned. OCCT's side is the suite's own child process
(`kernel_defect_suite.run_case`), so both engines see the suite's construction.

Meshing error. Circles become n-gons, so every manifold3d quantity Q is computed at n, 2n and 4n segments
(LEVELS). The inscribed-polygon error falls as 1/n^2, so Richardson extrapolation gives
Q_ext = Q(4n) + (Q(4n) - Q(2n)) / 3, and E = |Q(4n) - Q(2n)| / 3 estimates the error of Q(4n). OCCT agrees
when |Q_occt - Q_ext| <= MESH_ERROR_FACTOR x E + numerical slack. The factor 3 covers any convergence order
p >= 1 (for p = 1 the extrapolated value is still off by 2E); the observed order is checked: when the ratio
(Q(2n) - Q(n)) / (Q(4n) - Q(2n)) is below MIN_CONVERGENCE_RATIO (p < 1) the meshing error is not
established and the quantity is refused, never passed. The numerical slack is the suite's own volume
accuracy, `kernel_defect_suite.VOLUME_REL_SLACK` x the call's largest volume. E is a discretisation
error of the twin with a known sign before extrapolation, not a measurement quantity.

Per call, the compared quantities are the volume the call added or removed (result minus first operand:
the meshing error of untouched surfaces cancels) and the result's topology; the tool operand is compared
too, as a check of the twin itself (a twin that does not reproduce OCCT's tool is a harness error, not a
kernel finding). Per case, the delivered shape is compared in absolute volume and topology. Fillets and
shells are not booleans: the twin rebuilds their result from construction (revolved or extruded fillet
spandrels, the shell as a revolved wall) and nothing is compared at that step.

    python scripts/dual_engine_probe.py                     # report to a new temporary folder
    python scripts/dual_engine_probe.py --out FILE.md
    python scripts/dual_engine_probe.py --case hunt3_full --levels 128 256 512

Needs CadQuery and manifold3d (pip install manifold3d==3.5.5). Exit status 0 when every case ran and every
twin reproduced OCCT's tools; 1 on any harness error. Catches and false flags are measurements, not
pass/fail: they are in the report.
"""

from __future__ import annotations

import argparse
import math
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import kernel_defect_suite as kds
import kernel_suite_parts as parts

LEVELS = (256, 512, 1024)        # segments per full circle at the three levels (n, 2n, 4n)
MESH_ERROR_FACTOR = 3.0          # tolerance = 3 E + slack: covers convergence order p >= 1
MIN_CONVERGENCE_RATIO = 2.0      # d1 / d2 below 2 means p < 1: meshing error not established, refuse
SLACK_REL = kds.VOLUME_REL_SLACK  # numerical slack of the volume integrals, x the call's largest volume
BOOLEAN_KINDS = ("cut", "fuse", "common")

# The call where each wrong delivered shape first goes wrong, from the per-call record of the design note
# (sections 8.2 and 8.10, occt-hunt REPORT.md): calls before it are correct calls on correct operands, calls
# after it are downstream of a wrong result. A hand ruling, not computed by this script.
DEFECTIVE_CALL = {
    "sph_cut": "cut", "sph_common": "common", "sph_fuse": "fuse",
    "hunt1_cartridge": "cut cartridge R", "hunt1_full": "cut cartridge R", "hunt2": "cut A port",
    "hunt3_hole1": "cut bolt hole 1", "hunt3_full": "cut bolt hole 1",
}

Topo = tuple[int, int, int]  # (solids, cavities, Euler characteristic of the boundary)


# --------------------------------------------------------------------------
# Meshing error and comparison (plain Python)
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Quantity:
    """One number compared between OCCT and the extrapolated twin."""
    occt: float
    levels: tuple[float, float, float]  # the twin at n, 2n, 4n
    slack: float

    @property
    def d1(self) -> float:
        return self.levels[1] - self.levels[0]

    @property
    def d2(self) -> float:
        return self.levels[2] - self.levels[1]

    @property
    def ext(self) -> float:
        return self.levels[2] + self.d2 / 3.0

    @property
    def err(self) -> float:
        """E: estimated meshing error of the finest level, mm3."""
        return abs(self.d2) / 3.0

    @property
    def ratio(self) -> float | None:
        """Observed convergence ratio d1 / d2 (4 for 1/n^2); None when both differences are within slack."""
        if abs(self.d1) <= self.slack and abs(self.d2) <= self.slack:
            return None
        return math.inf if self.d2 == 0 else self.d1 / self.d2

    @property
    def established(self) -> bool:
        r = self.ratio
        return r is None or abs(self.d2) <= self.slack or r >= MIN_CONVERGENCE_RATIO

    @property
    def tol(self) -> float:
        return MESH_ERROR_FACTOR * self.err + self.slack

    @property
    def diff(self) -> float:
        return self.occt - self.ext

    @property
    def agrees(self) -> bool:
        return abs(self.diff) <= self.tol


def occt_topo(d: dict[str, Any]) -> Topo | None:
    """(solids, cavities, euler) of an OCCT describe record; None when it has no topology fields."""
    if d.get("null") or "shells" not in d or "euler" not in d:
        return None
    return int(d["solids"]), int(d["shells"]) - int(d["solids"]), int(d["euler"])


# --------------------------------------------------------------------------
# Twin construction (manifold3d)
# --------------------------------------------------------------------------

@dataclass
class TwinCall:
    label: str
    kind: str
    va: float
    vb: float
    vr: float
    topo_b: Topo
    topo_r: Topo
    seconds: float  # tool construction since the previous call, the boolean, the result's volume and topology


@dataclass
class TwinRun:
    level: int
    calls: list[TwinCall]
    final_volume: float
    final_topo: Topo
    seconds: float


def mtopo(m: Any) -> Topo:
    """(solids, cavities, euler) of a manifold: positive and negative components, V - E + T."""
    vols = [p.volume() for p in m.decompose()]
    return sum(v > 0 for v in vols), sum(v < 0 for v in vols), m.num_vert() - m.num_edge() + m.num_tri()


class Twin:
    """Runs a twin build and records every compared boolean, as the suite's Chain does for OCCT."""

    def __init__(self) -> None:
        self.calls: list[TwinCall] = []
        self.clock = time.perf_counter()

    def boolean(self, kind: str, a: Any, b: Any, label: str) -> Any:
        r = {"cut": lambda: a - b, "fuse": lambda: a + b, "common": lambda: a ^ b}[kind]()
        vr, topo_r = r.volume(), mtopo(r)
        seconds = time.perf_counter() - self.clock
        # Operand volumes and the tool's topology validate the twin; they are not part of the check's cost.
        self.calls.append(TwinCall(label, kind, a.volume(), b.volume(), vr, mtopo(b), topo_r, seconds))
        self.clock = time.perf_counter()
        return r

    def cut(self, a: Any, b: Any, label: str) -> Any:
        return self.boolean("cut", a, b, label)

    def fuse(self, a: Any, b: Any, label: str) -> Any:
        return self.boolean("fuse", a, b, label)

    def construct(self, make: Callable[[], Any]) -> Any:
        """A fillet or shell rebuilt from construction: not a compared call, not counted in any call's cost."""
        out = make()
        out.num_vert()  # manifold3d is lazy: force the construction here, not inside the next boolean
        self.clock = time.perf_counter()
        return out


def _m() -> Any:
    import manifold3d

    return manifold3d


def section(points: list[tuple[float, float]]) -> Any:
    m = _m()
    return m.CrossSection([[(float(x), float(y)) for x, y in points]], m.FillRule.NonZero)


def frame_matrix(origin: tuple[float, ...], u: tuple[float, ...], v: tuple[float, ...],
                 w: tuple[float, ...]) -> Any:
    import numpy as np

    return np.array([[u[i], v[i], w[i], float(origin[i])] for i in range(3)], dtype=float)


def place(shape: Any, origin: tuple[float, ...], axis: tuple[float, ...]) -> Any:
    """Local z onto `axis` through `origin`, local x onto the frame's u (OCCT's seam direction)."""
    u, v, w = parts._frame(axis)
    return shape.transform(frame_matrix(origin, u, v, w))


def cyl(origin: tuple[float, ...], axis: tuple[float, ...], r: float, length: float, n: int) -> Any:
    """`kernel_suite_parts.cylinder_occ`: vertex 0 on the frame's u, where OCCT puts the seam."""
    return place(_m().Manifold.cylinder(float(length), float(r), float(r), n), origin, axis)


def revolve(profile: list[tuple[float, float]], origin: tuple[float, ...], axis: tuple[float, ...], n: int,
            degrees: float = 360.0) -> Any:
    """A (rho, s) profile turned about `axis` through `origin`; s runs along the axis."""
    segs = n if degrees == 360.0 else max(1, round(n * degrees / 360.0))
    return place(_m().Manifold.revolve(section(profile), segs, degrees), origin, axis)


def revolve_z(profile: list[tuple[float, float]], n: int) -> Any:
    """About the global z axis, vertex 0 on +x (CadQuery Workplane circles and OCCT revolves start there)."""
    return _m().Manifold.revolve(section(profile), n)


def arc(cx: float, cy: float, r: float, a0: float, a1: float, segs: int) -> list[tuple[float, float]]:
    """Points on a circle from angle a0 to a1 (degrees), both ends included: segs chords."""
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / segs)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / segs))) for i in range(segs + 1)]


def quarter(n: int) -> int:
    """Chords on a quarter circle at the angular step of an n-gon."""
    return max(1, n // 4)


def box(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> Any:
    return _m().Manifold.cube([hi[i] - lo[i] for i in range(3)]).translate(list(lo))


def concave_fill(rho: float, z: float, r: float, n: int, up: bool = True) -> list[tuple[float, float]]:
    """(rho, z) profile of a concave fillet of radius r in the corner (rho, z) between a wall at rho (material
    below rho) and a floor at z (material below z when up), overlapping both by 1 mm so the union has no face
    to face seam (occt-hunt verify/manifold3d_truth.py, case 3)."""
    if not up:
        raise ValueError("only upward corners occur in the suite's parts")
    return [(rho + r, z - 1.0), *arc(rho + r, z + r, r, 270.0, 180.0, quarter(n)), (rho - 1.0, z + r),
            (rho - 1.0, z - 1.0)]


# Single-call cases ---------------------------------------------------------

def twin_cyl(t: Twin, n: int, case_id: str) -> Any:
    mf = _m().Manifold
    small = mf.cylinder(kds.CYL_H, kds.CYL_R_SMALL, kds.CYL_R_SMALL, n)
    big = mf.cylinder(kds.CYL_H, kds.CYL_R_BIG, kds.CYL_R_BIG, n)
    taller = mf.cylinder(kds.CYL_H + 2, kds.CYL_R_SMALL, kds.CYL_R_SMALL, n).translate([0, 0, -1])
    kind, a, b = {"cyl_cut": ("cut", big, small), "cyl_cutrev": ("cut", small, big),
                  "cyl_fuse": ("fuse", small, big), "cyl_common": ("common", small, big),
                  "cyl_cutthru": ("cut", big, taller)}[case_id]
    return t.boolean(kind, a, b, kind)


def twin_sph(t: Twin, n: int, case_id: str) -> Any:
    a = _m().Manifold.sphere(kds.SPH_R, n)
    kind = case_id.split("_")[1]
    return t.boolean(kind, a, a.translate([kds.SPH_D, 0, 0]), kind)


def twin_tilt(t: Twin, n: int, case_id: str) -> Any:
    a = box((-kds.BOX_A / 2, -kds.BOX_A / 2, 0.0), (kds.BOX_A / 2, kds.BOX_A / 2, kds.BOX_A))
    kind = case_id.split("_")[1]
    return t.boolean(kind, a, a.rotate([0.0, 0.0, kds.TILT_DEG]), kind)


def twin_disjoint(t: Twin, n: int, case_id: str) -> Any:
    a = box((0.0, 0.0, 0.0), (kds.BOX_A,) * 3)
    gap = kds.BOX_A + kds.DISJOINT_GAP
    return t.boolean("fuse", a, box((gap, 0.0, 0.0), (gap + kds.BOX_A, kds.BOX_A, kds.BOX_A)), "fuse")


def twin_fillet_input(t: Twin, n: int, case_id: str) -> Any:
    """The #270 loft (a frustum: a loft between two circles is a cone) minus its four slot prisms."""
    mf = _m().Manifold
    loft = mf.cylinder(kds.LOFT_H, kds.LOFT_R0, kds.LOFT_R1, n)
    h, s = kds.SLOT_PITCH / 2, kds.SLOT
    slots = mf.compose([box((x - s / 2, y - s / 2, 0.0), (x + s / 2, y + s / 2, kds.LOFT_H))
                       for x in (-h, h) for y in (-h, h)])  # disjoint prisms: no boolean
    return t.boolean("cut", loft, slots, "cut")


# occt-hunt cases -------------------------------------------------------------

def hunt_block() -> Any:
    lx, ly, lz = parts.HUNT1_BLOCK
    return box((-lx / 2, -ly / 2, 0.0), (lx / 2, ly / 2, lz))


def twin_hunt1(t: Twin, n: int, t_cb: float, upto: str) -> Any:
    shape = hunt_block()
    for name, origin, direction, profile in parts.hunt1_steps(t_cb):
        shape = t.cut(shape, revolve(profile, origin, direction, n), f"cut {name}")
        if name == upto:
            return shape
    raise ValueError(upto)


def twin_hunt2(t: Twin, n: int, a_d: float) -> Any:
    shape = hunt_block()
    for name, origin, direction, profile in parts.hunt2_steps(a_d):
        shape = t.cut(shape, revolve(profile, origin, direction, n), f"cut {name}")
    return shape


def twin_hunt3(t: Twin, n: int, pcd_r: float, holes: int) -> Any:
    mf = _m().Manifold
    body = mf.cylinder(parts.HUNT3_BODY_H, parts.HUNT3_BODY_R, parts.HUNT3_BODY_R, n)
    ring = revolve_z([(parts.HUNT3_RING_RI, 0.0), (parts.HUNT3_RING_RO, 0.0),
                      (parts.HUNT3_RING_RO, parts.HUNT3_RING_H), (parts.HUNT3_RING_RI, parts.HUNT3_RING_H)], n)
    part = t.fuse(body, ring, "union flange ring")
    fill = revolve_z(concave_fill(parts.HUNT3_BODY_R, parts.HUNT3_RING_H, parts.HUNT3_FILLET_R, n), n)
    part = t.construct(lambda: part + fill)  # fillet flange corner
    for k, (x, y) in enumerate(parts.hunt3_hole_centres(pcd_r, holes)):
        hole = mf.cylinder(parts.HUNT3_RING_H + 2, parts.HUNT3_HOLE_R, parts.HUNT3_HOLE_R, n).translate([x, y, -1.0])
        part = t.cut(part, hole, f"cut bolt hole {k + 1}")
    return part


# Correct controls ------------------------------------------------------------

def twin_cross_bore(t: Twin, n: int, name: str) -> Any:
    """`kernel_suite_parts.build_cross_bore` with the same tool placement."""
    spec = parts.CROSS_BORE[name]
    hx, hy, hz = spec["half"]
    shape = box((-hx, -hy, -hz), (hx, hy, hz))
    reach = 4 * max(hx, hy, hz)
    a_dir = {"x": (1.0, 0.0, 0.0), "z": (0.0, 0.0, 1.0)}[spec["a_axis"]]
    shape = t.cut(shape, cyl(tuple(-reach / 2 * c for c in a_dir), a_dir, parts.CROSS_BORE_A_D / 2, reach, n),
                  "cut bore A")
    b_dir, base = spec["b_axis"], (0.0, 0.0, spec["b_offset"])
    start = base if spec["blind"] else tuple(base[i] - reach / 2 * b_dir[i] for i in range(3))
    return t.cut(shape, cyl(start, b_dir, spec["b_d"] / 2, reach, n), "cut bore B")


def twin_manifold_part(t: Twin, n: int) -> Any:
    """`kernel_suite_parts.build_manifold`: the block, 16 revolved drillings and the B seat sphere."""
    p = parts.MANIFOLD_NOMINAL
    shape = box((-p["Lx"] / 2, -p["Ly"] / 2, 0.0), (p["Lx"] / 2, p["Ly"] / 2, p["Lz"]))
    for label, origin, axis, prof in parts._manifold_features(p):
        shape = t.cut(shape, revolve(prof, origin, axis, n), f"cut {label}")
    centre = (p["B_x"], -p["Ly"] / 2 + p["B_seat_depth"] + p["B_sph_off"], p["B_z"])
    return t.cut(shape, _m().Manifold.sphere(p["B_sph_r"], n).translate(list(centre)), "cut B seat sphere")


def twin_pump(t: Twin, n: int) -> Any:
    """`kernel_suite_parts.build_pump_housing`. The body, its R8 top-rim fillet and the 4 mm shell are one
    revolved wall (the shell of a fillet R8 offset 4 inward is a concentric R4); the concave fillets are
    revolved spandrels; the R1 fillet on the outlet boss end is a revolved ring removed from the rim."""
    p = parts.PUMP_NOMINAL
    big_r, h, t_wall, rt = p["R"], p["H"], p["t"], p["R_t"]
    q = quarter(n)

    def wall() -> Any:
        prof = [(big_r - t_wall, 0.0), (big_r, 0.0), *arc(big_r - rt, h - rt, rt, 0.0, 90.0, q),
                (0.0, h), (0.0, h - t_wall), *arc(big_r - rt, h - rt, rt - t_wall, 90.0, 0.0, q)]
        return revolve_z(prof, n)

    body = t.construct(wall)  # fillet top rim, then shell
    ring = revolve_z([(big_r - t_wall, 0.0), (p["Rf"], 0.0), (p["Rf"], p["hf"]), (big_r - t_wall, p["hf"])], n)
    body = t.fuse(body, ring, "fuse flange")
    body = t.construct(lambda: body + revolve_z(concave_fill(big_r, p["hf"], p["R_c"], n), n))  # fillet flange
    body = t.fuse(body, cyl((0, 0, h), (0, 0, 1), p["ib_r"], p["ib_h"], n), "fuse inlet boss")
    body = t.construct(lambda: body + revolve_z(concave_fill(p["ib_r"], h, p["R_bf"], n), n))  # boss foot
    ax = (1.0, 0.0, 0.0)
    body = t.fuse(body, cyl((p["ob_x0"], 0.0, p["ob_z"]), ax, p["ob_r"], p["ob_x1"] - p["ob_x0"], n),
                  "fuse outlet boss")
    top = h + p["ib_h"]
    body = t.cut(body, cyl((0, 0, top + 1), (0, 0, -1), p["ib_bore_d"] / 2, p["ib_h"] + t_wall + 3, n),
                 "cut inlet bore")
    body = t.cut(body, cyl((p["ob_x1"] + 1, 0.0, p["ob_z"]), (-1.0, 0.0, 0.0), p["ob_bore_d"] / 2,
                           p["ob_x1"] + 1 - (big_r - t_wall - 3), n), "cut outlet bore")
    # Convex R1 on the outlet boss rim: remove the corner square outside the arc, in (rho, x) about the x axis.
    r_ob, r_e, x1 = p["ob_r"], p["ob_end_r"], p["ob_x1"]
    rim = [(r_ob + 1.0, x1 - r_e), (r_ob + 1.0, x1 + 1.0), (r_ob - r_e, x1 + 1.0),
           *arc(r_ob - r_e, x1 - r_e, r_e, 90.0, 0.0, q)]
    body = t.construct(lambda: body - revolve(rim, (0.0, 0.0, p["ob_z"]), ax, n))  # fillet outlet boss end
    for i in range(int(p["bolt_n"])):
        a = math.radians(30 + 60 * i)
        x, y = p["bolt_pcd_r"] * math.cos(a), p["bolt_pcd_r"] * math.sin(a)
        body = t.cut(body, cyl((x, y, -1), (0, 0, 1), p["bolt_d"] / 2, p["hf"] + 2, n), f"cut bolt {i + 1}")
    return body


def _extrude(points: list[tuple[float, float]], height: float, u: tuple[float, ...], v: tuple[float, ...],
             w: tuple[float, ...], origin: tuple[float, ...]) -> Any:
    """Extrude a 2D outline in its (x, y) along z by `height`, then map local x, y, z onto u, v, w at `origin`."""
    return _m().Manifold.extrude(section(points), float(height)).transform(frame_matrix(origin, u, v, w))


def corner_cutter(cx: float, cy: float, r: float, sx: float, sy: float, n: int) -> list[tuple[float, float]]:
    """Outline removed by a convex 2D fillet of radius r centred (cx, cy), the sharp corner at
    (cx + sx r, cy + sy r): the corner square outside the arc, overshooting the outside by 1 mm."""
    pts = [(cx + r * sx * math.sin(a), cy + r * sy * math.cos(a))
           for a in (math.pi / 2 * i / quarter(n) for i in range(quarter(n) + 1))]
    return [*pts, (cx + sx * (r + 1), cy), (cx + sx * (r + 1), cy + sy * (r + 1)), (cx, cy + sy * (r + 1))]


def rounded_rect(hx: float, hy: float, rc: float, n: int) -> list[tuple[float, float]]:
    """CadQuery Sketch rect(2 hx, 2 hy).vertices().fillet(rc), counter-clockwise."""
    pts: list[tuple[float, float]] = []
    for k, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        pts += arc(sx * (hx - rc), sy * (hy - rc), rc, 90.0 * k, 90.0 * (k + 1), quarter(n))
    return pts


def pocket_floor_fillet(px: float, hx: float, hy: float, rc: float, zf: float, rf: float, n: int) -> list[Any]:
    """Concave fillet rf along the floor rim (z = zf) of a rounded-rectangle pocket centred (px, 0): the spandrel
    (d into the pocket, z) extruded along each straight wall and revolved a quarter turn at each corner arc.
    The profile overlaps the wall and the floor by 1 mm."""
    prof = [(-1.0, zf - 1.0), (rf, zf - 1.0), *arc(rf, zf + rf, rf, 270.0, 180.0, quarter(n)), (-1.0, zf + rf)]
    pieces = []
    ez = (0.0, 0.0, 1.0)
    # (start point on the wall, inward normal, length): the straight part of each side, between corner arcs
    sides = [((px + hx - rc, hy, zf), (0.0, -1.0, 0.0), 2 * (hx - rc)),
             ((px - hx, hy - rc, zf), (1.0, 0.0, 0.0), 2 * (hy - rc)),
             ((px - hx + rc, -hy, zf), (0.0, 1.0, 0.0), 2 * (hx - rc)),
             ((px + hx, -hy + rc, zf), (-1.0, 0.0, 0.0), 2 * (hy - rc))]
    for start, inward, length in sides:
        along = (inward[1] * ez[2] - inward[2] * ez[1], inward[2] * ez[0] - inward[0] * ez[2],
                 inward[0] * ez[1] - inward[1] * ez[0])  # inward x ez: (inward, ez, along) right-handed
        origin = (start[0], start[1], 0.0)
        pieces.append(_extrude(prof, length, inward, ez, along, origin))
    for k, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        corner = [(rc - d, z) for d, z in prof]
        piece = _m().Manifold.revolve(section(corner), quarter(n), 90.0).rotate([0.0, 0.0, 90.0 * k])
        pieces.append(piece.translate([px + sx * (hx - rc), sy * (hy - rc), 0.0]))
    return pieces


def twin_bracket(t: Twin, n: int) -> Any:
    """`kernel_suite_parts.build_bracket`: the L profile (bend arcs) extruded across the width, the R8 corner
    fillets as removed 2D corners, the pockets as extruded rounded rectangles, the R2 pocket floor fillets as
    spandrels, then the holes."""
    p = parts.BRACKET_NOMINAL
    big_w, big_t, big_l, rb = p["W"], p["T"], p["L"], p["Rb"]
    q = quarter(n)
    cz = rb + big_t
    top = cz + p["Hf"]
    outline = [(big_l, 0.0), *arc(0.0, cz, rb + big_t, -90.0, -180.0, q), (-(rb + big_t), top), (-rb, top),
               *arc(0.0, cz, rb, -180.0, -90.0, q)[:-1], (0.0, big_t), (big_l, big_t)]
    # local (x, y, z) -> (x, z, -y), shifted so y runs over [-W/2, W/2]
    s = _extrude(outline, big_w, (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0), (0.0, big_w / 2, 0.0))
    rpc = p["Rpc"]
    plate = [_extrude(corner_cutter(big_l - rpc, sy * (big_w / 2 - rpc), rpc, 1.0, sy, n), big_t + 2,
                      (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, -1.0)) for sy in (1.0, -1.0)]
    s = t.construct(lambda: s - plate[0] - plate[1])  # fillet plate corners
    # flange corners: outline in (y, z), extruded along x across the flange (x from -(Rb + T) to -Rb)
    flange = [_extrude(corner_cutter(sy * (big_w / 2 - rpc), top - rpc, rpc, sy, 1.0, n), big_t + 2,
                       (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (-(rb + big_t) - 1, 0.0, 0.0))
              for sy in (1.0, -1.0)]
    s = t.construct(lambda: s - flange[0] - flange[1])  # fillet flange corners
    z0 = big_t - p["dp"]
    for i, px in enumerate((p["pk1_x"], p["pk2_x"])):
        tool = _m().Manifold.extrude(section(rounded_rect(p["pk_hx"], p["pk_hy"], p["rc"], n)), p["dp"] + 1.0)
        s = t.cut(s, tool.translate([px, 0.0, z0]), f"cut pocket {i + 1}")
    fills = [piece for px in (p["pk1_x"], p["pk2_x"])
             for piece in pocket_floor_fillet(px, p["pk_hx"], p["pk_hy"], p["rc"], z0, p["rf"], n)]
    s = t.construct(lambda: _m().Manifold.batch_boolean([s, *fills], _m().OpType.Add))  # fillet pocket floors
    for i, px in enumerate((p["pk1_x"], p["pk2_x"])):
        s = t.cut(s, cyl((px, 0.0, -1.0), (0, 0, 1), p["lh_r"], big_t + 2, n), f"cut lightening hole {i + 1}")
    for i, (x, y) in enumerate(((p["mh_x1"], -p["mh_y"]), (p["mh_x1"], p["mh_y"]), (p["mh_x2"], -p["mh_y"]),
                                (p["mh_x2"], p["mh_y"]))):
        s = t.cut(s, cyl((x, y, -1), (0, 0, 1), p["mh_r"], big_t + 2, n), f"cut base hole {i + 1}")
    qx, qz = -(rb - 1.0), cz + p["fh_lambda"]  # at(Rb - 1, n) moved fh_lambda along the flange
    for i, y in enumerate((-p["fh_y"], p["fh_y"])):
        s = t.cut(s, cyl((qx, y, qz), (-1.0, 0.0, 0.0), p["fh_r"], big_t + 2, n), f"cut flange hole {i + 1}")
    return s


TWINS: dict[str, Callable[[Twin, int], Any]] = {
    **{cid: (lambda t, n, cid=cid: twin_cyl(t, n, cid))
       for cid in ("cyl_cut", "cyl_cutrev", "cyl_fuse", "cyl_common", "cyl_cutthru")},
    **{cid: (lambda t, n, cid=cid: twin_sph(t, n, cid)) for cid in ("sph_cut", "sph_common", "sph_fuse")},
    **{cid: (lambda t, n, cid=cid: twin_tilt(t, n, cid)) for cid in ("tilt_cut", "tilt_fuse", "tilt_common")},
    "fuse_disjoint": lambda t, n: twin_disjoint(t, n, "fuse_disjoint"),
    "fillet_input": lambda t, n: twin_fillet_input(t, n, "fillet_input"),
    "hunt1_cartridge": lambda t, n: twin_hunt1(t, n, parts.HUNT1_T_CB_BAD, "cartridge R"),
    "hunt1_cartridge_nom": lambda t, n: twin_hunt1(t, n, parts.HUNT1_T_CB_NOMINAL, "cartridge R"),
    "hunt1_full": lambda t, n: twin_hunt1(t, n, parts.HUNT1_T_CB_BAD, "mount hole M3"),
    "hunt1_full_nom": lambda t, n: twin_hunt1(t, n, parts.HUNT1_T_CB_NOMINAL, "mount hole M3"),
    "hunt2": lambda t, n: twin_hunt2(t, n, parts.HUNT2_A_BAD),
    "hunt2_nom": lambda t, n: twin_hunt2(t, n, parts.HUNT2_A_NOMINAL),
    "hunt3_hole1": lambda t, n: twin_hunt3(t, n, parts.HUNT3_PCD_BAD, 1),
    "hunt3_hole1_nom": lambda t, n: twin_hunt3(t, n, parts.HUNT3_PCD_NOMINAL, 1),
    "hunt3_full": lambda t, n: twin_hunt3(t, n, parts.HUNT3_PCD_BAD, 6),
    "hunt3_full_nom": lambda t, n: twin_hunt3(t, n, parts.HUNT3_PCD_NOMINAL, 6),
    **{cid: (lambda t, n, cid=cid: twin_cross_bore(t, n, cid)) for cid in parts.CROSS_BORE},
    "part_manifold": twin_manifold_part,
    "part_pump": twin_pump,
    "part_bracket": twin_bracket,
}
NO_BOOLEAN = {"fillet_3": "a fillet, no boolean", "crash_lookalike": "no kernel call"}


def run_twin(case_id: str, n: int) -> TwinRun:
    t = Twin()
    t0 = time.perf_counter()
    final = TWINS[case_id](t, n)
    seconds = time.perf_counter() - t0
    return TwinRun(n, t.calls, final.volume(), mtopo(final), seconds)


# --------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------

@dataclass
class CallCheck:
    case_id: str
    label: str
    kind: str
    role: str                    # "correct", "defective" or "downstream"
    tool: Quantity
    operand: Quantity
    delta: Quantity              # result volume minus first operand volume
    occt_tool_topo: Topo | None
    occt_topo: Topo | None
    twin_tool_topo: Topo
    twin_topos: tuple[Topo, ...]  # the result's topology at each level
    costs: tuple[float, ...]     # seconds at each level
    occt_seconds: float | None

    @property
    def twin_topo(self) -> Topo:
        return self.twin_topos[-1]

    @property
    def topo_stable(self) -> bool:
        return len(set(self.twin_topos)) == 1

    @property
    def outcome(self) -> str:
        if self.occt_topo is None:
            return "refused: no OCCT topology"
        if not (self.tool.established and self.delta.established and self.topo_stable):
            return "refused: meshing error not established"
        if not self.tool.agrees or self.occt_tool_topo != self.twin_tool_topo:
            return "twin mismatch"
        if not self.delta.agrees or self.occt_topo != self.twin_topo:
            return "flag"
        return "agree"

    @property
    def components(self) -> set[str]:
        """Which compared quantities disagree: "volume", "solids/cavities", "euler"."""
        out = set()
        if not self.delta.agrees:
            out.add("volume")
        if self.occt_topo is not None and self.occt_topo[:2] != self.twin_topo[:2]:
            out.add("solids/cavities")
        if self.occt_topo is not None and self.occt_topo[2] != self.twin_topo[2]:
            out.add("euler")
        return out

    @property
    def disagreements(self) -> list[str]:
        out = []
        if not self.delta.agrees:
            out.append(f"volume change {self.delta.occt:+.6g} vs {self.delta.ext:+.6g}")
        if self.occt_topo is not None and self.occt_topo != self.twin_topo:
            out.append(f"topology {self.occt_topo} vs {self.twin_topo}")
        return out


@dataclass
class CaseCheck:
    case_id: str
    obs: dict[str, Any]
    truth_correct: bool | None
    calls: list[CallCheck] = field(default_factory=list)
    final: Quantity | None = None
    occt_final_topo: Topo | None = None
    twin_final_topos: tuple[Topo, ...] = ()
    error: str = ""

    @property
    def final_volume_usable(self) -> bool:
        """The delivered volume is compared only when its meshing error is established."""
        return self.final is not None and self.final.established

    @property
    def final_topo_usable(self) -> bool:
        """The delivered topology is compared only when OCCT recorded it and the twin's is the same at every level."""
        return self.occt_final_topo is not None and len(set(self.twin_final_topos)) == 1

    def final_components(self) -> set[str]:
        """Disagreeing quantities of the delivered shape, among those that can be compared."""
        out: set[str] = set()
        if self.final_volume_usable and self.final is not None and not self.final.agrees:
            out.add("volume")
        if self.final_topo_usable and self.occt_final_topo is not None:
            twin = self.twin_final_topos[-1]
            if self.occt_final_topo[:2] != twin[:2]:
                out.add("solids/cavities")
            if self.occt_final_topo[2] != twin[2]:
                out.add("euler")
        return out

    @property
    def final_disagreements(self) -> list[str]:
        out = []
        comps = self.final_components()
        if "volume" in comps and self.final is not None:
            out.append(f"delivered volume {self.final.occt:.6f} vs {self.final.ext:.6f}")
        if comps & {"solids/cavities", "euler"}:
            out.append(f"delivered topology {self.occt_final_topo} vs {self.twin_final_topos[-1]}")
        return out

    def components(self) -> set[str]:
        """Disagreeing quantities over every flagged call and the delivered shape."""
        return {comp for c in self.calls if c.outcome == "flag" for comp in c.components} | self.final_components()

    @property
    def refused(self) -> bool:
        """Some quantity could not be compared (meshing error or topology not established): never agreement."""
        return (any(c.outcome.startswith("refused") for c in self.calls)
                or (self.final is not None and not (self.final_volume_usable and self.final_topo_usable)))

    @property
    def flagged(self) -> bool:
        return any(c.outcome == "flag" for c in self.calls) or bool(self.final_disagreements)

    @property
    def harness_error(self) -> bool:
        return bool(self.error) or any(c.outcome == "twin mismatch" for c in self.calls)

    @property
    def outcome(self) -> str:
        if self.error:
            return f"harness error: {self.error}"
        if self.case_id in NO_BOOLEAN:
            return f"no boolean ({NO_BOOLEAN[self.case_id]})"
        if self.harness_error:
            return "harness error: twin mismatch"
        if self.flagged:
            return {True: "false flag", False: "caught", None: "flag"}[self.truth_correct]
        if self.refused:
            return "refused"
        return {True: "agrees", False: "missed", None: "agrees"}[self.truth_correct]


def occt_calls(obs: dict[str, Any]) -> list[dict[str, Any]]:
    """OCCT's booleans of a record, in order: the calls of a chain, or the single call."""
    if obs.get("kind") == "chain":
        return [op for op in obs.get("chain", []) if op.get("kind") in BOOLEAN_KINDS]
    return [obs] if obs.get("kind") in BOOLEAN_KINDS and "operands" in obs else []


def label_of(op: dict[str, Any]) -> str:
    return op.get("op") or op["kind"]


def call_roles(case_id: str, labels: list[str], delivered_correct: bool | None) -> list[str]:
    if delivered_correct is not False:
        return ["correct"] * len(labels)
    bad = DEFECTIVE_CALL[case_id]
    if bad not in labels:
        raise ValueError(f"{case_id}: defective call {bad!r} not among {labels}")
    i = labels.index(bad)
    return ["correct"] * i + ["defective"] + ["downstream"] * (len(labels) - i - 1)


def compare(case_id: str, obs: dict[str, Any], runs: list[TwinRun]) -> CaseCheck:
    truth = kds.truth_for(case_id)
    returned = obs.get("status") == "returned"
    check = CaseCheck(case_id, obs, kds.is_correct(obs, truth) if returned else None)
    if case_id in NO_BOOLEAN:
        return check
    if not returned:
        check.error = f"OCCT record status {obs.get('status')}: {obs.get('detail') or obs.get('raised') or ''}"
        return check
    ops = occt_calls(obs)
    labels = [label_of(op) for op in ops]
    for run in runs:
        if [c.label for c in run.calls] != labels:
            check.error = f"twin calls {[c.label for c in run.calls]} differ from OCCT's {labels}"
            return check
    roles = call_roles(case_id, labels, check.truth_correct)
    for i, op in enumerate(ops):
        tw = [run.calls[i] for run in runs]
        a, b, r = op["operands"][0], op["operands"][1], op["result"]
        scale = SLACK_REL * max(a["volume"], b["volume"], 0.0 if r.get("null") else r["volume"])
        vr = 0.0 if r.get("null") else r["volume"]
        check.calls.append(CallCheck(
            case_id, labels[i], op["kind"], roles[i],
            tool=Quantity(b["volume"], tuple(c.vb for c in tw), scale),  # type: ignore[arg-type]
            operand=Quantity(a["volume"], tuple(c.va for c in tw), scale),  # type: ignore[arg-type]
            delta=Quantity(vr - a["volume"], tuple(c.vr - c.va for c in tw), scale),  # type: ignore[arg-type]
            occt_tool_topo=occt_topo(b), occt_topo=occt_topo(r) if not r.get("null") else (0, 0, 0),
            twin_tool_topo=tw[-1].topo_b, twin_topos=tuple(c.topo_r for c in tw),
            costs=tuple(c.seconds for c in tw), occt_seconds=op.get("build_seconds")))
    final = kds.final_result(obs)
    if not final.get("null"):
        scale = SLACK_REL * max([final["volume"]] + [o["volume"] for op in ops for o in op["operands"]])
        check.final = Quantity(final["volume"], tuple(run.final_volume for run in runs), scale)  # type: ignore[arg-type]
        check.occt_final_topo = occt_topo(final)
        check.twin_final_topos = tuple(run.final_topo for run in runs)
    return check


# --------------------------------------------------------------------------
# Run and report
# --------------------------------------------------------------------------

def run_probe(case_ids: list[str] | None, levels: tuple[int, int, int], jobs: int,
              timeout: float = kds.CASE_TIMEOUT_S) -> tuple[list[CaseCheck], dict[str, str]]:
    cases = [c.id for c in kds.CASES if not case_ids or c.id in case_ids]
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:  # OCCT first, each case in its own process
        observations = list(pool.map(lambda cid: kds.run_case(cid, timeout), cases))
    versions: dict[str, str] = {}
    for obs in observations:
        if obs.get("versions", {}).get("ocp"):
            versions = obs["versions"]
    checks = []
    for cid, obs in zip(cases, observations, strict=True):  # twins one at a time, so their timings are clean
        if cid in NO_BOOLEAN:
            checks.append(compare(cid, obs, []))
            continue
        try:
            runs = [run_twin(cid, n) for n in levels]
        except Exception as exc:  # a twin that cannot be built is a harness error of this script
            check = CaseCheck(cid, obs, None, error=f"twin raised {type(exc).__name__}: {exc}"[:200])
            checks.append(check)
            continue
        checks.append(compare(cid, obs, runs))
    return checks, versions


def _ms(s: float) -> str:
    return f"{1000 * s:.1f}"


def _g(x: float, d: int = 6) -> str:
    return f"{x:.{d}g}"


def _topo(t: Topo | None) -> str:
    return "n/a" if t is None else f"{t[0]} solid(s), {t[1]} cavity, chi {t[2]}"


def _ratio(q: Quantity) -> str:
    r = q.ratio
    return "exact" if r is None else ("inf" if math.isinf(r) else f"{r:.2f}")


COMPONENT_ROWS: tuple[tuple[str, set[str]], ...] = (
    ("volume change and delivered volume", {"volume"}),
    ("solid and cavity counts", {"solids/cavities"}),
    ("Euler characteristic", {"euler"}),
    ("volume, solids and cavities (no Euler characteristic)", {"volume", "solids/cavities"}),
    ("all (the measured rule)", {"volume", "solids/cavities", "euler"}),
)


def summary(checks: list[CaseCheck]) -> dict[str, Any]:
    ran = [c for c in checks if c.case_id not in NO_BOOLEAN and not c.harness_error]
    wrong = [c for c in ran if c.truth_correct is False]
    right = [c for c in ran if c.truth_correct is True]
    calls = [k for c in ran for k in c.calls]
    right_calls = [k for c in right for k in c.calls]
    pre_calls = [k for c in wrong for k in c.calls if k.role == "correct"]
    defective = [k for k in calls if k.role == "defective"]
    total = [sum(k.costs) for k in calls]
    finest = [k.costs[-1] for k in calls]
    occt = [k.occt_seconds for k in calls if k.occt_seconds is not None]
    return {
        "wrong": wrong, "right": right,
        "caught": [c for c in wrong if c.flagged], "false_flags": [c for c in right if c.flagged],
        "refused_cases": [c for c in ran if c.refused and not c.flagged],
        "right_calls": right_calls, "right_calls_flagged": [k for k in right_calls if k.outcome == "flag"],
        "pre_calls": pre_calls, "pre_calls_flagged": [k for k in pre_calls if k.outcome == "flag"],
        "defective": defective, "defective_caught": [k for k in defective if k.outcome == "flag"],
        "refused_calls": [k for k in calls if k.outcome.startswith("refused")],
        "cost_total": (statistics.median(total), max(total)) if total else (0.0, 0.0),
        "cost_finest": (statistics.median(finest), max(finest)) if finest else (0.0, 0.0),
        "cost_occt": (statistics.median(occt), max(occt)) if occt else (0.0, 0.0),
        "worst_call": max(calls, key=lambda k: sum(k.costs)) if calls else None,
        "harness_errors": [c for c in checks if c.harness_error],
    }


def render(checks: list[CaseCheck], versions: dict[str, str], levels: tuple[int, int, int]) -> str:
    from importlib.metadata import PackageNotFoundError, version

    try:
        m3d = version("manifold3d")
    except PackageNotFoundError:
        m3d = "?"
    s = summary(checks)
    ids = lambda xs: ", ".join(f"`{x.case_id}`" for x in xs) or "none"  # noqa: E731
    lines = [
        "# Dual-engine probe",
        "",
        "Generated by `scripts/dual_engine_probe.py` (design note `docs/design/trust-check.md`, section 9).",
        "Each boolean of the kernel defect suite, rebuilt in manifold3d from the construction parameters (never",
        "from an OCCT mesh), compared with what OCCT returned for the same call. Prototype: no verdict of the",
        "suite or the scorer reads it.",
        "",
        f"- OCCT: OCP {versions.get('ocp', '?')}, CadQuery {versions.get('cadquery', '?')}, "
        f"{versions.get('platform', '?')}. manifold3d {m3d}.",
        f"- Levels: {levels[0]}, {levels[1]}, {levels[2]} segments per full circle (quarter arcs at the same step).",
        f"- Agreement: |Q_occt - Q_ext| <= {MESH_ERROR_FACTOR:g} E + {SLACK_REL:g} x the call's largest volume, with "
        "Q_ext = Q(4n) + (Q(4n) - Q(2n))/3 and E = |Q(4n) - Q(2n)|/3 (Richardson, 1/n^2). Refused when the",
        f"  observed ratio (Q(2n) - Q(n))/(Q(4n) - Q(2n)) is below {MIN_CONVERGENCE_RATIO:g} or the twin's topology",
        "  changes between levels. Topology: solids, cavities and the Euler characteristic of the boundary must be",
        "  equal (OCCT: V - E + 2F - L without degenerated edges; manifold3d: V - E + T).",
        "",
        "## Verdicts",
        "",
        "| Case | Truth | OCCT, delivered | manifold3d, delivered (extrapolated, E) | Dual engine |",
        "|---|---|---|---|---|",
    ]
    for c in checks:
        truth = {True: "correct", False: "wrong", None: "n/a"}[c.truth_correct]
        if c.final is None:
            lines.append(f"| `{c.case_id}` | {truth} | {kds._md(kds.occt_result_text(c.obs))} | n/a | {c.outcome} |")
            continue
        flags = "; ".join([f"{k.label}: {', '.join(k.disagreements)}" for k in c.calls if k.outcome == "flag"]
                          + c.final_disagreements)
        shown = c.outcome + (f" ({flags})" if flags else "")
        if c.outcome in ("missed", "false flag") or c.harness_error:
            shown = f"**{shown}**"
        lines.append(f"| `{c.case_id}` | {truth} | {c.final.occt:.4f} mm3, {_topo(c.occt_final_topo)} "
                     f"| {c.final.ext:.4f} mm3 (E {_g(c.final.err, 3)}), {_topo(c.twin_final_topos[-1])} "
                     f"| {kds._md(shown)} |")
    (cmed, cmax), (fmed, fmax), (omed, omax) = s["cost_total"], s["cost_finest"], s["cost_occt"]
    worst = s["worst_call"]
    lines += [
        "",
        "## Summary",
        "",
        f"- Wrong delivered shapes caught: {len(s['caught'])} of {len(s['wrong'])} ({ids(s['caught'])}).",
        f"- Defective calls caught: {len(s['defective_caught'])} of {len(s['defective'])} "
        f"({', '.join(f'`{k.case_id}` {k.label}' for k in s['defective_caught']) or 'none'}).",
        f"- False flags: {len(s['false_flags'])} of {len(s['right'])} correct delivered shapes "
        f"({ids(s['false_flags'])}); "
        f"{len(s['right_calls_flagged'])} of {len(s['right_calls'])} calls on correct shapes; "
        f"{len(s['pre_calls_flagged'])} of {len(s['pre_calls'])} correct calls before the defect in wrong chains.",
        f"- Refused (meshing error or topology not established): {len(s['refused_calls'])} call(s)"
        f"{': ' + ', '.join(f'`{k.case_id}` {k.label}' for k in s['refused_calls']) if s['refused_calls'] else ''}.",
        f"- Cost per boolean, all three levels (tool construction, boolean, volume and topology): median "
        f"{_ms(cmed)} ms, worst {_ms(cmax)} ms"
        f"{f' (`{worst.case_id}` {worst.label})' if worst else ''}. Finest level alone: median {_ms(fmed)} ms, "
        f"worst {_ms(fmax)} ms. OCCT's own build of the same calls: median {_ms(omed)} ms, worst {_ms(omax)} ms.",
        f"- Harness errors: {ids(s['harness_errors'])}.",
        "",
        "## By compared quantity (decomposition after the run)",
        "",
        "The measured rule is the last row (any disagreement flags). The other rows count what each quantity alone",
        "would have flagged; they were derived after seeing this run, so they are hypotheses, not measured rules.",
        "",
        "| Quantities | Wrong shapes caught | Defective calls caught | False flags, correct shapes "
        "| False flags, calls on correct shapes |",
        "|---|---|---|---|---|",
    ]
    for name, comps in COMPONENT_ROWS:
        caught = [c for c in s["wrong"] if c.components() & comps]
        bad = [k for k in s["defective"] if k.outcome == "flag" and k.components & comps]
        ff = [c for c in s["right"] if c.components() & comps]
        ffc = [k for k in s["right_calls"] if k.outcome == "flag" and k.components & comps]
        lines.append(f"| {name} | {len(caught)} of {len(s['wrong'])} ({ids(caught)}) "
                     f"| {len(bad)} of {len(s['defective'])} | {len(ff)} of {len(s['right'])} "
                     f"| {len(ffc)} of {len(s['right_calls'])} |")
    lines += [
        "",
        "## Per call",
        "",
        "Volume change = result minus first operand (mm3). E is the twin's meshing error estimate, ratio the observed",
        "convergence ratio (4 for 1/n^2, 'exact' when the twin is polyhedral). Tool: the twin's tool against OCCT's.",
        "",
        "| Case | Call | Role | OCCT change | Twin change (ext) | E | Ratio | Tol | OCCT topology | Twin topology "
        "| Tool diff (tol) | Operand diff | Outcome | Cost ms (3 levels / finest) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for c in checks:
        for k in c.calls:
            outcome = k.outcome if k.outcome != "flag" else "**flag**"
            lines.append(
                f"| `{c.case_id}` | {kds._md(k.label)} | {k.role} | {k.delta.occt:+.6f} | {k.delta.ext:+.6f} "
                f"| {_g(k.delta.err, 3)} | {_ratio(k.delta)} | {_g(k.delta.tol, 3)} | {_topo(k.occt_topo)} "
                f"| {_topo(k.twin_topo)}{'' if k.topo_stable else ' (unstable: ' + str(k.twin_topos) + ')'} "
                f"| {k.tool.diff:+.3g} ({_g(k.tool.tol, 3)}) | {k.operand.diff:+.3g} | {outcome} "
                f"| {_ms(sum(k.costs))} / {_ms(k.costs[-1])} |")
    lines += [
        "",
        "## Limits",
        "",
        "- The twins are rebuilt from the construction parameters the suite's builders use; a scorer has only the",
        "  model's code (design note 9.3 to 9.6). Fillets and shells are rebuilt by hand here, not by a general",
        "  engine.",
        "- E is an estimate from three levels, not a bound; the factor and the refusal rule are stated above.",
        "- Topology equality is exact. OCCT's Euler characteristic counts a face's wires that share a vertex as one",
        "  boundary loop (two hole outlines tangent at a point bound one hole); the twin's inscribed n-gons never",
        "  touch there, and the counts agree on every tangent contact of this suite.",
        "- The role of each call (correct, defective, downstream) is the hand ruling in `DEFECTIVE_CALL`.",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, help="markdown report path (default: a new temporary folder)")
    ap.add_argument("--case", action="append", choices=[c.id for c in kds.CASES], help="run only these cases")
    ap.add_argument("--levels", type=int, nargs=3, default=list(LEVELS), metavar=("N", "2N", "4N"),
                    help="segments per full circle at the three levels")
    ap.add_argument("--jobs", type=int, default=kds.DEFAULT_JOBS, help="OCCT cases run at once")
    args = ap.parse_args(argv)
    levels = tuple(args.levels)
    if not (levels[1] == 2 * levels[0] and levels[2] == 2 * levels[1] and levels[0] >= 8):
        ap.error("levels must be n, 2n, 4n with n >= 8 (the Richardson step assumes a factor 2)")
    checks, versions = run_probe(args.case, levels, args.jobs)  # type: ignore[arg-type]
    out = args.out or Path(tempfile.mkdtemp(prefix="dual-engine-probe-")) / "dual-engine-probe.md"
    kds.write_text(out, render(checks, versions, levels))  # type: ignore[arg-type]
    width = max(len(c.case_id) for c in checks)
    for c in checks:
        print(f"{c.case_id:<{width}}  {c.outcome}")
    s = summary(checks)
    print(f"caught {len(s['caught'])} of {len(s['wrong'])} wrong; false flags {len(s['false_flags'])} of "
          f"{len(s['right'])} correct shapes, {len(s['right_calls_flagged'])} of {len(s['right_calls'])} calls")
    print(f"report: {out}")
    return 1 if s["harness_errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
