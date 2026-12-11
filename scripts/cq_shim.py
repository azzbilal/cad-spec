"""A manifold3d-backed stand-in for the part of CadQuery that cad-spec answers use.

Design note docs/design/trust-check.md, section 9.5: a saved answer is re-executed with `import cadquery`
resolved to this module, so its booleans run in manifold3d (a mesh engine with no OCCT code) and can be
compared with what OCCT returned for the same program. Every method mirrors the CadQuery 2.8 source of the
same name (workplane stack, plane frames, `eachpoint`, `_combineWithBase`, `findSolid`, selectors): the
geometry engine changes, the semantics must not. Anything not mirrored raises `NotSupported`, which
derives from BaseException so model code cannot catch it with `except Exception`; a refusal is never a pass.

Faces. CadQuery selects B-rep faces by their centre of mass. Here every triangle carries a face id naming
the analytic surface it was built on (a plane, or a cylinder for circle chords), in the primitive's own
frame; after any number of booleans and moves, manifold3d keeps the id and the run transform. A face is a
connected set of triangles on one surface (as after CadQuery's default `clean()`, which unifies faces on
the same surface). A selection that the meshing could flip (a centre within SELECT_GUARD of a cluster
boundary) is refused.

Meshing. Circles are inscribed n-gons with vertex 0 on the local +x axis; `set_level(n)` sets n. The
caller runs a program at three levels and extrapolates (scripts/dual_engine_probe.py, section 9.1).

Every boolean that CadQuery would send to `Shape._bool_op` is logged in `LOG` with its kind, the volume
of its argument operands and of its result, and the result's solid count, in call order, so it can be
paired with OCCT's own record of the same calls. A thru-all cut (CadQuery's `dprism`, not `_bool_op`) is
logged with kind "dprism".
"""

from __future__ import annotations

import itertools
import math
import re
from collections.abc import Iterable
from typing import Any, ClassVar

import numpy as np

SEGMENTS = 256          # segments per full circle; set by set_level
CTX_TOL = 1e-4          # CadQuery's CQContext tolerance and selector tolerance
SELECT_GUARD = 1e-6     # a selector key this close to a cluster boundary is refused (meshing could flip it)
PLANE_TOL = 1e-7        # same-surface tolerance, as OCCT's Precision::Confusion in UnifySameDomain
SNAP_RADIUS = 2.0 ** -27  # mm: CrossSection moves a vertex at most 2^-28 mm per axis (5.3e-9 mm in all)
# Face contact (`_weld_groups`). WELD_GAP is cad-spec's numerical slack (DR-DIM-RELAXED-EPS, 1e-9 mm; double
# rounding of a contact plane is about 1e-15 mm): a gap this small is a contact. OCCT 7.9 joined two boxes
# 2e-7 mm apart and kept them apart at 5e-7 mm, so a gap up to REFUSE_GAP may or may not close: refused.
WELD_GAP = 1e-9
REFUSE_GAP = 1e-6
# OCCT fills the gap of a weld (volume about g x contact area; Codex review of PR #53: 6e-10 mm between two
# 0.5 x 10 mm faces adds 3e-9 mm3). The twin's meshes leave it out, a one-sided bias (P27): correct or refuse,
# never fold it into a tolerance. A weld is refused when its fill could reach a tenth of the replay's smallest
# volume tolerance, 1e-9 x the volume of the welded components.
FILL_SHARE = 1e-10
CONTACT_REFUSAL = "solids that touch on an edge or a point, a curved face, or a strip at most 1e-6 mm wide"
# Line outlines (polyline, lineTo, close). CadQuery's close() adds a closing segment only when the gap is above
# CLOSE_EDGE (its literal 1e-6, in the plane's coordinates). Below that OCCT closes the wire within its vertex
# tolerance; measured on a 10 x 4 x 3 prism (4 December 2026) the volume then drops by about 5 g, a one-sided
# bias (P27), and the solid is invalid from 5e-7 mm. The twin closes a chain only within `_close_slack`
# (CLOSE_SLACK plus the round trip of a coordinate through a plane) and only while the bias stays under
# FILL_SHARE of the volume (`wire`); it refuses a gap from the slack to CLOSE_EDGE. A segment at most
# REFUSE_GAP long is refused (OCCT makes no edge under 1e-7 mm).
CLOSE_EDGE = 1e-6
CLOSE_SLACK = 1e-12
LOG: list[dict[str, Any]] = []
REFUSED: list[str] = []
SELECTIONS: list[str] = []  # a signature of every selection, compared across levels by the caller
# Set when a boolean meets two coaxial cylinders of one radius (a bore cut again, a stack, a two-sided cut):
# OCCT keeps the first seam, or splits the face, and the twin cannot tell which (blind check of
# loop/twin-edges), so edges() of any cylinder face is refused for the rest of the program.
_SEAM_UNSURE: list[bool] = [False]
# Set when any later boolean meets an operand carrying a half cylinder of extrude(both=True) (`_prism(apart=True)`)
# and the other operand does not stand apart from it: OCCT may then join the halves (measured 5 December 2026: a
# coaxial fuse leaves one wall, Codex r1 of loop/twin-edges; a box notch across the split leaves 8 faces, not 9) or
# keep them apart, so faces() of a solid with a half cylinder is refused for the rest of the program.
_SPLIT_UNSURE: list[bool] = [False]
_FACE_IDS = [0]
_SURFACES: dict[int, tuple[Any, ...]] = {}  # face id -> surface in the primitive's local frame
_MAX_R = [0.0]          # largest circle radius meshed in this run (mm); set_level resets it


class NotSupported(BaseException):
    """The shim does not mirror this call: the program gets no second engine (a refusal, never a pass)."""

    def __init__(self, what: str) -> None:
        super().__init__(what)
        REFUSED.append(what)


def set_level(n: int) -> None:
    """Start a new run at n segments per circle."""
    global SEGMENTS
    SEGMENTS = int(n)
    LOG.clear()
    REFUSED.clear()
    SELECTIONS.clear()
    _SEAM_UNSURE[0] = False
    _SPLIT_UNSURE[0] = False
    _SURFACES.clear()
    _FILLET_FACES.clear()
    _GROUPS.clear()
    _MAX_R[0] = 0.0


def _mf() -> Any:
    import manifold3d

    return manifold3d


def __getattr__(name: str) -> Any:  # module level: `cq.Sketch`, `cq.Assembly`, `cq.selectors`, ...
    if name.startswith("__"):
        raise AttributeError(name)
    raise NotSupported(f"cadquery.{name}")


# --------------------------------------------------------------------------
# Vectors and planes (CadQuery's geom.Vector and geom.Plane, in numpy)
# --------------------------------------------------------------------------

class Vector:
    def __init__(self, *args: Any) -> None:
        if len(args) == 1 and isinstance(args[0], Vector):
            v = args[0].v
        elif len(args) == 1 and isinstance(args[0], np.ndarray) and args[0].shape == (3,):
            v = args[0]
        elif len(args) == 1 and isinstance(args[0], (tuple, list)):
            t = [float(a) for a in args[0]]
            v = np.array(t + [0.0] * (3 - len(t)), dtype=float)
        elif len(args) in (2, 3):
            v = np.array([float(a) for a in args] + [0.0] * (3 - len(args)), dtype=float)
        elif not args:
            v = np.zeros(3)
        else:
            raise NotSupported("Vector(" + ", ".join(type(a).__name__ for a in args) + ")")
        self.v = np.array(v, dtype=float)

    x = property(lambda self: float(self.v[0]))
    y = property(lambda self: float(self.v[1]))
    z = property(lambda self: float(self.v[2]))
    Length = property(lambda self: float(np.linalg.norm(self.v)))

    def toTuple(self) -> tuple[float, float, float]:  # noqa: N802 (CadQuery name)
        return (self.x, self.y, self.z)

    def Center(self) -> Vector:  # noqa: N802
        return self

    def add(self, o: Any) -> Vector:
        return Vector(self.v + _vec(o))

    def sub(self, o: Any) -> Vector:
        return Vector(self.v - _vec(o))

    def multiply(self, s: float) -> Vector:
        return Vector(self.v * float(s))

    def dot(self, o: Any) -> float:
        return float(self.v @ _vec(o))

    def cross(self, o: Any) -> Vector:
        return Vector(np.cross(self.v, _vec(o)))

    def normalized(self) -> Vector:
        return Vector(self.v / np.linalg.norm(self.v))

    __add__ = add
    __sub__ = sub

    def __mul__(self, s: float) -> Vector:
        return self.multiply(s)

    __rmul__ = __mul__

    def __neg__(self) -> Vector:
        return Vector(-self.v)

    def __truediv__(self, s: float) -> Vector:
        return Vector(self.v / float(s))

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        raise NotSupported(f"Vector.{name}")


def _vec(o: Any) -> np.ndarray:
    if isinstance(o, Vector):
        return o.v
    if isinstance(o, np.ndarray):
        return o.astype(float)
    if isinstance(o, (tuple, list)) and len(o) in (2, 3):
        return Vector(tuple(o)).v
    raise NotSupported(f"vector from {type(o).__name__}")


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def _rotation(axis: np.ndarray, angle: float) -> np.ndarray:
    a = _unit(axis)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * (k @ k)


class Plane:
    NAMED: ClassVar[dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]]] = {
        "XY": ((1, 0, 0), (0, 0, 1)), "YZ": ((0, 1, 0), (1, 0, 0)), "ZX": ((0, 0, 1), (0, 1, 0)),
        "XZ": ((1, 0, 0), (0, -1, 0)), "YX": ((0, 1, 0), (0, 0, -1)), "ZY": ((0, 0, 1), (-1, 0, 0)),
        "front": ((1, 0, 0), (0, 0, 1)), "back": ((-1, 0, 0), (0, 0, -1)), "left": ((0, 0, 1), (-1, 0, 0)),
        "right": ((0, 0, -1), (1, 0, 0)), "top": ((1, 0, 0), (0, 1, 0)), "bottom": ((1, 0, 0), (0, -1, 0)),
    }

    def __init__(self, origin: Any, xDir: Any, normal: Any) -> None:  # noqa: N803
        z = _vec(normal)
        if np.linalg.norm(z) == 0.0:
            raise ValueError("normal should be non null")
        self.zDir = _unit(z)
        x = _vec(xDir)
        if np.linalg.norm(x) == 0.0:
            raise ValueError("xDir should be non null")
        self.xDir = _unit(x)                       # CadQuery's _setPlaneDir: normalised, not orthogonalised
        self.yDir = _unit(np.cross(self.zDir, self.xDir))
        self.origin = _vec(origin).copy()

    @classmethod
    def named(cls, name: str, origin: Any = (0, 0, 0)) -> Plane:
        if name not in cls.NAMED:
            raise ValueError(f"Supported names are {list(cls.NAMED)}")
        x, n = cls.NAMED[name]
        return cls(origin, x, n)

    def copy(self) -> Plane:
        p = Plane.__new__(Plane)
        p.xDir, p.yDir, p.zDir, p.origin = self.xDir.copy(), self.yDir.copy(), self.zDir.copy(), self.origin.copy()
        return p

    @property
    def rot(self) -> np.ndarray:
        """Columns xDir, yDir, zDir: local to global rotation (CadQuery's rG without the translation)."""
        return np.column_stack([self.xDir, self.yDir, self.zDir])

    def to_world(self, p: Any) -> np.ndarray:
        local = _vec(p)
        return self.origin + self.rot @ local

    def to_local(self, p: np.ndarray) -> np.ndarray:
        return np.linalg.solve(self.rot, p - self.origin)

    def rotated(self, rotate: Any) -> Plane:
        r = _vec(rotate) * math.pi / 180.0
        t = _rotation(self.xDir, r[0]) @ _rotation(self.yDir, r[1]) @ _rotation(self.zDir, r[2])
        return Plane(self.origin, t @ self.xDir, t @ self.zDir)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        raise NotSupported(f"Plane.{name}")


def _ax3_xdir(normal: np.ndarray) -> np.ndarray:
    """The x direction OCCT's gp_Ax3(P, V) picks for a bare normal, as CadQuery's Plane(origin, None, normal)
    uses it: zero the smallest component of V (ties: y, then x, then z) and turn the other two by 90 degrees
    in their plane (gp_Ax2 constructor). Checked against OCCT 7.9.3 on 21 directions, 9 of them ties such as
    (1, 1, 1) (4 December 2026)."""
    a, b, c = (float(t) for t in normal)
    aa, ba, ca = abs(a), abs(b), abs(c)
    if ba <= aa and ba <= ca:
        d = (-c, 0.0, a) if aa > ca else (c, 0.0, -a)
    elif aa <= ba and aa <= ca:
        d = (0.0, -c, b) if ba > ca else (0.0, c, -b)
    else:
        d = (-b, a, 0.0) if aa > ba else (b, -a, 0.0)
    return _unit(np.array(d, dtype=float))


def _close_slack(*points: np.ndarray) -> float:
    """How far two ends of a chain may lie apart and still be one point: CLOSE_SLACK, plus the rounding of a
    coordinate's round trip through a plane (a few ulp of the largest coordinate; blind check of
    loop/twin-coverage: on a turned plane 1e4 mm out the trip alone exceeds 1e-12 mm)."""
    scale = max(float(np.abs(p).max()) for p in points)
    # Capped at WELD_GAP (Codex review r2): far from the origin the trip could otherwise reach the range where
    # OCCT leaves a wire open (it closed 2e-7 mm and built an invalid solid at 5e-7 mm); refuse there instead.
    return min(CLOSE_SLACK + 2.0 ** -50 * scale, WELD_GAP)


def _outline_area(xy: np.ndarray) -> float:
    """Shoelace area of a closed outline, on coordinates taken relative to its first vertex: uncentred, the sum
    cancels about |x| x |y| x 2^-52 per term (a 0.0132 mm square 1e6 mm out came 3.5e-9 relative low, Codex
    review r3 of loop/twin-coverage), which would make the gap budget depend on where the outline is drawn."""
    c = xy - xy[0]
    nxt = np.roll(c, -1, axis=0)
    return 0.5 * abs(float((c[:, 0] * nxt[:, 1] - nxt[:, 0] * c[:, 1]).sum()))


def _refuse_self_contact(xy: np.ndarray) -> None:
    """A line outline must be a simple polygon: two segments that are not neighbours may not cross, touch or
    come within REFUSE_GAP; for a triangle, no vertex within REFUSE_GAP of the opposite side (Codex review of
    loop/twin-coverage: an outline touching itself at an input vertex gives OCCT an invalid solid while the
    mesh stays valid, and `_exact_points` sees no new vertex). Rows are taken in batches of about 2e6 pairs."""
    k = len(xy)
    if k < 3:
        return
    a = xy
    b = np.roll(xy, -1, axis=0)
    d = b - a
    ln2 = (d * d).sum(axis=1)
    j = np.arange(k)

    def orient(p: np.ndarray, q: np.ndarray, r: np.ndarray) -> np.ndarray:
        return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])

    step = max(1, 2_000_000 // k)
    for s in range(0, k, step):
        i = np.arange(s, min(k, s + step))[:, None]
        p = xy[i[:, 0]]
        # vertex i against segment j, unless j starts or ends at i
        t = np.clip(((p[:, None, :] - a[None]) * d[None]).sum(-1) / ln2[None], 0.0, 1.0)
        dist = np.linalg.norm(p[:, None, :] - (a[None] + t[..., None] * d[None]), axis=-1)
        if (dist[(j[None] != i) & (j[None] != (i - 1) % k)] <= REFUSE_GAP).any():
            raise NotSupported("an outline that touches itself (segments within 1e-6 mm)")
        # proper crossings of segments i and j that are not neighbours
        ai, bi = a[i[:, 0]][:, None, :], b[i[:, 0]][:, None, :]
        aj, bj = a[None], b[None]
        crossing = (orient(ai, bi, aj) * orient(ai, bi, bj) < 0) & (orient(aj, bj, ai) * orient(aj, bj, bi) < 0)
        if (crossing & (j[None] > i + 1) & ~((i == 0) & (j[None] == k - 1))).any():
            raise NotSupported("an outline that crosses itself")


def _project_to_plane(p: np.ndarray, origin: np.ndarray, normal: np.ndarray) -> np.ndarray:
    return p - normal * ((p - origin) @ normal) / (normal @ normal)


# --------------------------------------------------------------------------
# Primitives: prisms with tagged faces
# --------------------------------------------------------------------------

def _new_face_id(surface: tuple[Any, ...]) -> int:
    _FACE_IDS[0] += 1
    _SURFACES[_FACE_IDS[0]] = surface
    return _FACE_IDS[0]


def _circle_points(cx: float, cy: float, r: float, n: int) -> list[tuple[float, float]]:
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


class Loop:
    """A closed 2D outline in a plane's local coordinates: a polygon, or a circle (an n-gon when meshed)."""

    def __init__(self, kind: str, data: Any, seam: Any = None) -> None:
        self.kind, self.data = kind, data  # "poly": list of (x, y); "circle": (cx, cy, r)
        # A circle's seam direction in these local coordinates, when it differs from the extrusion's default:
        # an inner circle drawn on a turned workplane keeps its own wire's x direction (Codex r1 of
        # loop/twin-edges, measured: inner seam at (sqrt 2, sqrt 2) under a 45 degree turn).
        self.seam = seam

    def points(self, n: int) -> list[tuple[float, float]]:
        if self.kind == "circle":
            cx, cy, r = self.data
            _MAX_R[0] = max(_MAX_R[0], abs(float(r)))
            return _circle_points(cx, cy, r, n)
        return list(self.data)

    def area(self) -> float:
        if self.kind == "circle":
            return math.pi * self.data[2] ** 2
        p = self.data
        return 0.5 * abs(sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1]
                             for i in range(len(p))))


def _exact_points(xy: np.ndarray, exact: np.ndarray) -> np.ndarray:
    """Each mesh vertex moved back onto the input point it was snapped from. CrossSection rounds every
    vertex to a grid at most 2^-28 mm from it, at every magnitude (measured on 2,400 rectangles from 0.1 to
    10,000 mm), so a 39.56 x 3.96 x 3.96 box came out 9.9e-7 mm3 small: a known bias of the twin, corrected
    here rather than folded into a tolerance (P27; BenchCAD walk, 3 December 2026). A vertex farther than
    SNAP_RADIUS from every input point was made by Clipper (crossing outlines) and is refused."""
    order = np.argsort(exact[:, 0], kind="stable")
    xs = exact[order, 0]
    lo = np.searchsorted(xs, xy[:, 0] - SNAP_RADIUS, "left")
    k = np.searchsorted(xs, xy[:, 0] + SNAP_RADIUS, "right") - lo  # input points within the radius in x
    if (k == 0).any():
        raise NotSupported("a profile whose outlines cross (a vertex that is no input point)")
    seg = np.repeat(np.arange(len(xy)), k)
    cand = order[np.repeat(lo, k) + np.arange(int(k.sum())) - np.repeat(np.cumsum(k) - k, k)]
    d = np.linalg.norm(xy[seg] - exact[cand], axis=1)
    o = np.lexsort((d, seg))
    first = o[np.searchsorted(seg[o], np.arange(len(xy)))]  # nearest candidate of each vertex
    if (d[first] > SNAP_RADIUS).any():
        raise NotSupported("a profile whose outlines cross (a vertex that is no input point)")
    return exact[cand[first]]


def _prism(loops: list[Loop], z0: float, z1: float, n: int, seam: tuple[float, float, float] = (1.0, 0.0, 0.0),
           apart: bool = False) -> Any:
    """Even-odd region of the loops, extruded from local z0 to z1, every triangle tagged with its surface.
    Vertices sit exactly on the input coordinates (`_exact_points`) and on z0 and z1. A circle's cylinder tag
    carries `seam`, the local direction of OCCT's seam edge from the axis: the gp_Ax2 x direction of the
    circle (+X for CadQuery's circle(), -X for hole()'s bore along -Z; measured 4 December 2026). With
    `apart` its cylinder never merges with another (the second half of extrude(both=True): OCCT 7.9.3 keeps
    the two half cylinders as two faces after translate and after booleans that do not touch them, 4 December
    2026; a later boolean that touches them may join them, `_SPLIT_UNSURE`). A loop's own `seam` (`Loop.seam`)
    replaces `seam` for that circle."""
    m3 = _mf()
    polys = [lp.points(n) for lp in loops]
    cs = m3.CrossSection([[(float(x), float(y)) for x, y in p] for p in polys], m3.FillRule.EvenOdd)
    if cs.area() <= 0.0:
        raise ValueError("empty profile")
    lo, hi = min(z0, z1), max(z0, z1)
    man = cs.extrude(hi - lo).translate((0.0, 0.0, lo))
    mesh = man.to_mesh64()
    vp = np.array(mesh.vert_properties, dtype=np.float64)
    vp[:, :2] = _exact_points(vp[:, :2], np.array([pt for p in polys for pt in p], dtype=np.float64))
    vp[:, 2] = np.where(np.abs(vp[:, 2] - lo) <= np.abs(vp[:, 2] - hi), lo, hi)  # extrude makes two levels
    tv = np.array(mesh.tri_verts, dtype=np.uint64)
    tri = vp[tv.astype(np.int64)][:, :, :3]
    normals = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    cent = tri.mean(axis=1)
    fid = np.zeros(len(tv), dtype=np.uint64)
    cap_lo = _new_face_id(("plane", np.array([0.0, 0.0, -1.0]), np.array([0.0, 0.0, lo])))
    cap_hi = _new_face_id(("plane", np.array([0.0, 0.0, 1.0]), np.array([0.0, 0.0, hi])))
    is_cap = np.abs(normals[:, 2]) > 0.5
    fid[is_cap & (cent[:, 2] < 0.5 * (lo + hi))] = cap_lo
    fid[is_cap & (cent[:, 2] >= 0.5 * (lo + hi))] = cap_hi
    # Side triangles: the loop edge whose segment contains the triangle's 2D centroid.
    segs, ids = [], []
    for lp, p in zip(loops, polys, strict=True):
        circle_id = _new_face_id(("cylinder", np.array([lp.data[0], lp.data[1], 0.0]), np.array([0.0, 0.0, 1.0]),
                                  lp.data[2], np.array(seam if lp.seam is None else lp.seam, dtype=float),
                                  _FACE_IDS[0] + 1 if apart else 0)) if lp.kind == "circle" else None
        for i in range(len(p)):
            a, b = np.array(p[i], dtype=float), np.array(p[(i + 1) % len(p)], dtype=float)
            segs.append((a, b))
            if circle_id is not None:
                ids.append(circle_id)
            else:
                d = b - a
                ids.append(_new_face_id(("plane", np.array([d[1], -d[0], 0.0]) / np.linalg.norm(d),
                                         np.array([a[0], a[1], 0.0]))))
    side = np.where(~is_cap)[0]
    if len(side):
        a = np.array([s[0] for s in segs])
        b = np.array([s[1] for s in segs])
        ab = b - a
        ab2 = (ab * ab).sum(-1)[None]
        id_arr = np.array(ids, dtype=np.uint64)
        step = max(1, 2_000_000 // max(1, len(segs)))     # about 32 MB per temporary
        for k in range(0, len(side), step):
            rows = side[k:k + step]
            q = cent[rows, :2]
            t = np.clip(((q[:, None, :] - a[None]) * ab[None]).sum(-1) / ab2, 0.0, 1.0)
            dist = np.linalg.norm(q[:, None, :] - (a[None] + t[..., None] * ab[None]), axis=-1)
            fid[rows] = id_arr[dist.argmin(axis=1)]
    return m3.Manifold(m3.Mesh64(vp, tv, face_id=fid))


def _placed(man: Any, plane: Plane, point: np.ndarray) -> Any:
    """Local geometry with the plane's axes, its local origin at a global point (CadQuery eachpoint)."""
    m = np.column_stack([plane.rot, point])
    return man.transform(m)


# --------------------------------------------------------------------------
# Shapes
# --------------------------------------------------------------------------

def _volume(parts: list[Any]) -> float:
    return float(sum(p.volume() for p in parts))


def _solid_count(parts: list[Any]) -> int:
    return sum(len(_weld_groups(p)) for p in parts)


# --------------------------------------------------------------------------
# Face contact (BenchCAD walk, 3 December 2026)
# --------------------------------------------------------------------------

def _triangles(m: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Triangles (T, 3, 3), unit normals and a flag per triangle: True when its source face is a plane
    (`_SURFACES`; a facet of a meshed circle, or a face of unknown source, is False). Degenerate triangles
    are left out."""
    mesh = m.to_mesh64()
    vp = np.array(mesh.vert_properties, dtype=np.float64)[:, :3]
    tri = vp[np.array(mesh.tri_verts, dtype=np.int64)]
    fid = np.array(mesh.face_id, dtype=np.int64)
    planar = np.array([_SURFACES.get(int(f), ("",))[0] == "plane" for f in fid], dtype=bool)
    if len(planar) != len(tri):
        planar = np.zeros(len(tri), dtype=bool)
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(nrm, axis=1)
    keep = length > 0
    return tri[keep], nrm[keep] / length[keep][:, None], planar[keep]


def _bounds(m: Any) -> np.ndarray:
    """Axis-aligned bounds of a manifold as (min xyz, max xyz)."""
    b = np.array(m.bounding_box(), dtype=np.float64)
    return b.reshape(2, 3)


def _apart(a: np.ndarray, b: np.ndarray, d: float) -> bool:
    """True when two bounds stand more than d apart along some axis (their solids then do too)."""
    return bool(((a[0] - b[1]) > d).any() or ((b[0] - a[1]) > d).any())


def _clip(subject: list[np.ndarray], clip: np.ndarray) -> list[np.ndarray]:
    """Sutherland-Hodgman: the part of a convex polygon inside a counter-clockwise triangle, in double."""
    out = subject
    for k in range(3):
        a, b = clip[k], clip[(k + 1) % 3]
        e = b - a
        src, out = out, []
        for i, p in enumerate(src):
            q = src[(i + 1) % len(src)]
            sp = e[0] * (p[1] - a[1]) - e[1] * (p[0] - a[0])
            sq = e[0] * (q[1] - a[1]) - e[1] * (q[0] - a[0])
            if sp >= 0:
                out.append(p)
            if (sp >= 0) != (sq >= 0):
                out.append(p + (q - p) * (sp / (sp - sq)))
        if not out:
            break
    return out


def _face_contact(a: Any, b: Any) -> tuple[bool, float]:
    """(touch, fill). touch is True when two solids touch on a face: two triangles on opposite sides of one
    plane (normals opposed, every vertex of each within WELD_GAP of the other's plane) whose overlap is wider
    than REFUSE_GAP (mean width 2 x area / perimeter). OCCT 7.9 keeps two boxes that share a face strip up to
    3e-7 mm wide as two solids and joins them at 1e-6 mm (blind check of this branch), so a narrower strip,
    an edge or a point is False (the caller refuses it). Both triangles must come from plane faces: a facet
    of a meshed circle can face a plane across a weld gap while the true cylinder does not touch it (Codex
    review of PR #53), so any such overlap is False. fill bounds the volume OCCT adds when it closes the gap:
    the sum of overlap area x the larger vertex distance. Coordinates are taken relative to one vertex of the
    first triangle, so the area is not lost to cancellation far from the origin (blind check: at |x| = 5 the
    absolute shoelace sum left 1.8e-15 mm2 of noise on an edge contact)."""
    ta, na, fa = _triangles(a)
    tb, nb, fb = _triangles(b)
    wide, fill = False, 0.0
    lo = np.maximum(ta.min(axis=(0, 1)), tb.min(axis=(0, 1))) - WELD_GAP
    hi = np.minimum(ta.max(axis=(0, 1)), tb.max(axis=(0, 1))) + WELD_GAP
    ia = np.where(((ta.max(axis=1) >= lo) & (ta.min(axis=1) <= hi)).all(axis=1))[0]
    ib = np.where(((tb.max(axis=1) >= lo) & (tb.min(axis=1) <= hi)).all(axis=1))[0]
    step = max(1, 4_000_000 // max(1, len(ib)))
    for k in range(0, len(ia), step):
        rows = ia[k:k + step]
        i, j = np.nonzero(na[rows] @ nb[ib].T < -1.0 + 1e-9)
        i, j = rows[i], ib[j]
        da = np.abs(np.einsum("pk,pvk->pv", na[i], tb[j] - ta[i][:, None, 0])).max(axis=1)
        db = np.abs(np.einsum("pk,pvk->pv", nb[j], ta[i] - tb[j][:, None, 0])).max(axis=1)
        close = (da <= WELD_GAP) & (db <= WELD_GAP)
        for p, q, dp, dq in zip(i[close], j[close], da[close], db[close], strict=True):
            n = na[p]
            u = _unit(np.cross(n, np.eye(3)[int(np.argmin(np.abs(n)))]))
            frame = np.column_stack([u, np.cross(n, u)])
            o = ta[p][0]
            pa, pb = (ta[p] - o) @ frame, (tb[q] - o) @ frame
            e1, e2 = pb[1] - pb[0], pb[2] - pb[0]
            if e1[0] * e2[1] - e1[1] * e2[0] < 0:
                pb = pb[::-1]
            poly = _clip(list(pa), pb)
            if len(poly) < 3:
                continue
            if not (fa[p] and fb[q]):
                return False, 0.0  # a facet of a curved face: the true surfaces need not touch (FP07)
            xy = np.array(poly) - poly[0]
            area = 0.5 * abs(float((xy[:, 0] * np.roll(xy[:, 1], -1) - np.roll(xy[:, 0], -1) * xy[:, 1]).sum()))
            perimeter = float(np.linalg.norm(xy - np.roll(xy, -1, axis=0), axis=1).sum())
            wide = wide or 2.0 * area > REFUSE_GAP * perimeter
            fill += area * max(float(dp), float(dq))
    return wide, fill


_GROUPS: dict[int, tuple[Any, list[list[Any]]]] = {}  # id of a manifold -> (the manifold, its weld groups)


def _joined(group: list[Any]) -> Any:
    """One manifold holding a solid's components (several when they touch on a face)."""
    return group[0] if len(group) == 1 else _mf().Manifold.compose(group)


def _weld_groups(m: Any) -> list[list[Any]]:
    """The solids of one manifold as OCCT counts the solids of a boolean result: its components, joined when
    they touch on a face. OCCT makes one solid of solids that touch on a face, and of solids up to about
    2e-7 mm apart, filling the gap (measured on OCCT 7.9); the twin's meshes stand apart or merge as a
    1e-15 rounding of the contact plane falls (14 false flags of the BenchCAD walk). Components within
    WELD_GAP that touch on a patch of positive area are joined; any other pair within REFUSE_GAP (a gap OCCT
    may close, or an edge or point contact) is refused: the twin does not model OCCT's tolerance (FP07)."""
    hit = _GROUPS.get(id(m))
    if hit is not None and hit[0] is m:
        return hit[1]
    comps = [c for c in m.decompose() if c.volume() > 0]
    bounds = [_bounds(c) for c in comps]
    parent = list(range(len(comps)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    fill = 0.0
    for i, ci in enumerate(comps):
        for j in range(i + 1, len(comps)):
            if _apart(bounds[i], bounds[j], 2 * REFUSE_GAP):  # Codex review of PR #53: skip far pairs cheaply
                continue
            gap = ci.min_gap(comps[j], 2 * REFUSE_GAP)
            if gap > REFUSE_GAP:
                continue
            if gap > WELD_GAP:
                raise NotSupported("solids that stand within OCCT's tolerance of each other (OCCT may join them)")
            touch, pair_fill = _face_contact(ci, comps[j])
            if not touch:
                raise NotSupported(CONTACT_REFUSAL)
            fill += pair_fill
            parent[find(i)] = find(j)
    if fill > FILL_SHARE * sum(c.volume() for c in comps):
        raise NotSupported("solids joined across a gap whose fill (OCCT adds it) could reach the volume tolerance")
    groups: dict[int, list[Any]] = {}
    for i, c in enumerate(comps):
        groups.setdefault(find(i), []).append(c)
    out = list(groups.values())
    _GROUPS[id(m)] = (m, out)
    while len(_GROUPS) > 16:  # the cache keeps its manifolds alive: hold only the latest few
        del _GROUPS[next(iter(_GROUPS))]
    return out


def _refuse_merged_contact(parts: list[Any]) -> None:
    """Before a fuse. manifold3d merges two operands that touch exactly on a strip at most 1e-6 mm wide (or
    on a curved facet) into one component, where OCCT keeps two solids up to a 3e-7 mm strip (blind check
    item 2C; Codex review of PR #53), so `_weld_groups` never sees the pair. Every two components of
    different operands within WELD_GAP are checked on the operands: a real overlap (the intersection's mean
    thickness 2 V / A above REFUSE_GAP) merges in both engines; otherwise the two must share a plane face
    strip wider than REFUSE_GAP, or the fuse is refused. Pairs from WELD_GAP to REFUSE_GAP apart stay apart
    in manifold3d and are refused by `_weld_groups` after the fuse."""
    comps = [(k, c, _bounds(c)) for k, p in enumerate(parts) for c in p.decompose() if c.volume() > 0]
    for i, (ki, ci, bi) in enumerate(comps):
        for kj, cj, bj in comps[i + 1:]:
            if ki == kj or _apart(bi, bj, 2 * WELD_GAP) or ci.min_gap(cj, 2 * WELD_GAP) > WELD_GAP:
                continue
            inter = ci ^ cj
            area = inter.surface_area()
            if area > 0 and 2.0 * inter.volume() > REFUSE_GAP * area:
                continue
            if not _face_contact(ci, cj)[0]:
                raise NotSupported(CONTACT_REFUSAL)


def _facet_depth() -> float:
    """How far a true surface can lie outside its mesh in this run: the only curves the shim meshes are
    circles, each an inscribed SEGMENTS-gon whose facets sit at most r (1 - cos(pi / n)) = 2 r sin^2(pi / 2n)
    inside the circle (written with the sine, which keeps its digits at large n)."""
    return 2.0 * _MAX_R[0] * math.sin(math.pi / (2 * SEGMENTS)) ** 2


def _refuse_close(groups: list[list[Any]], what: str) -> None:
    """Refuse when two solids' meshes stand within twice the facet depth of each other: the mesh can lie
    up to the facet depth inside the true surface, so the true solids may overlap or touch there and OCCT
    may join or split them where the meshes do not (Codex review and blind check of PR #49; P27: refuse a
    known bias, never fold it into a tolerance). `groups` are solids (`_weld_groups`); the components of
    one solid are already joined, so only components of different solids are compared."""
    depth = _facet_depth()
    if depth <= 0 or len(groups) < 2:
        return
    for gi, group in enumerate(groups):
        for other in groups[gi + 1:]:
            for ci in group:
                for cj in other:
                    if ci.min_gap(cj, 4 * depth) <= 2 * depth:
                        raise NotSupported(f"{what} whose solids stand within the mesh's facet depth of each "
                                           "other (they may overlap)")


def _separate_union(parts: list[Any], what: str) -> Any:
    """One manifold for several solids, refused when two of them overlap or touch (trust-check.md 9.12).

    In a cut or a face query OCCT never merges the solids of an unfused stack (a fuse does): the
    compound's faces are every solid's faces, and a cut splits overlapping argument solids against each
    other (two overlapping 10 x 10 x 4 boxes cut by a 2 x 2 tool give 3 solids in OCCT 7.9). A union
    merges overlapping or touching solids and so builds another shape, and the shim does not model OCCT's
    splitting (FP07: refuse, never guess). Solids that stand clear of each other lose nothing in the
    union, which then holds as many solids as its inputs; any merge lowers that count. Meshes can stand
    clear while the true solids overlap, by up to the facet depth of each (Codex review of PR #49: two
    cylinders r = 10 overlapping by 1e-4 mm have meshes 1.4e-3 mm apart at 256 segments). Inscribed facets
    are a one-sided bias, so the union is refused unless every two solids stand more than twice the facet
    depth apart (`_refuse_close`)."""
    if len(parts) == 1:
        return parts[0]
    m3 = _mf()
    u = m3.Manifold.batch_boolean(parts, m3.OpType.Add)
    if _solid_count([u]) != _solid_count(parts):
        raise NotSupported(f"{what} on an unfused stack whose solids overlap or touch")
    _refuse_close([g for p in parts for g in _weld_groups(p)], f"{what} on an unfused stack")
    return u


class _Stack(list[Any]):
    """A Workplane stack or topology collection with an optional unordered mark.

    The mark can be set in place, so an existing `vals()` reference acquires the same guard as the
    Workplane. When marked, indexing, slicing and `pop` refuse positional access among several entries.
    Copies preserve the mark. Bulk iteration supports order-independent operations such as summing.
    Picks through iteration or conversion to an ordinary list bypass the guard (trust-check.md 9.12).
    """

    def __init__(self, values: Iterable[Any] = (), *, unordered_kind: str | None = None) -> None:
        super().__init__(values)
        self.unordered_kind = unordered_kind

    def _refuse_pick(self) -> None:
        if self.unordered_kind is not None and len(self) > 1:
            raise NotSupported(f"positional pick among unordered {self.unordered_kind} "
                               "(OCCT's order is not reproduced)")

    def __getitem__(self, i: Any) -> Any:
        self._refuse_pick()
        return super().__getitem__(i)

    def pop(self, i: Any = -1) -> Any:
        self._refuse_pick()
        return super().pop(i)

    def copy(self) -> _Stack:
        return _Stack(self, unordered_kind=self.unordered_kind)


def _unordered_kind(objs: object) -> str | None:
    return objs.unordered_kind if isinstance(objs, _Stack) else None


def _parent_face(objs: list[Any]) -> Any:
    """CadQuery's `parent.val()` in workplane() at a point: only its normal is used. Among several unordered
    objects any one gives the same normal when all are plane faces with one normal (Codex r4 of
    loop/twin-edges-v2: the four top faces of boxes built per edge), so the first is taken; otherwise the pick
    stays refused (D19). An empty stack gives None (the stack's own plane, as `val()`'s Vector)."""
    items = list(objs)  # iteration is order free; indexing an unordered list refuses
    if _unordered_kind(objs) is not None and len(items) > 1 and all(
            isinstance(o, Face) and o.kind == "plane"
            and float(np.max(np.abs(o.normal - items[0].normal))) <= 1e-12 for o in items):
        return items[0]
    return objs[0] if items else None


def _like(src: list[Any], out: list[Any]) -> list[Any]:
    """`out`, built one item per item of `src` in its order, keeps `src`'s unordered mark (Codex r2 of
    loop/twin-edges-v2: `edges('>Z').box(1, 1, 1, combine=False).first()` picked another edge's box)."""
    if _unordered_kind(src) is not None and len(out) > 1:
        return _Stack(out, unordered_kind="items")
    return out


class Shape:
    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        raise NotSupported(f"{type(self).__name__}.{name}")


class Solid(Shape):
    """A Solid or a Compound: `parts` are its manifolds. `ordered` is False when the parts come from a
    boolean result, whose solid order in OCCT is not known here."""

    def __init__(self, parts: list[Any], ordered: bool = True) -> None:
        self.parts = parts
        self.ordered = ordered
        # True for a low-level Solid.cut/fuse result before clean(): OCCT keeps the edges a touching tool imprints
        # (a 2 mm cube touching a 10 mm cube's face: 7 faces, 16 edges), the twin's topology is the cleaned one.
        self.raw = False
        # Identity of the OCCT shape this stands for: kept by its own solids (Solids()), new for any new shape.
        # Edges dedupe on (origin, geometry), as CadQuery dedupes on IsSame (Codex r1 of loop/twin-edges).
        self.origin: object = object()
        # One identity per part when the parts are other shapes' solids (findSolid's compound shares them in OCCT;
        # Codex r2 of loop/twin-edges-v2): their faces and edges keep those shapes' identities.
        self.part_origins: list[object] | None = None

    def ShapeType(self) -> str:  # noqa: N802
        return "Solid" if len(self.parts) == 1 else "Compound"

    def manifold(self, what: str = "a shape query") -> Any:
        return _separate_union(self.parts, what)

    def Volume(self) -> float:  # noqa: N802
        return _volume(self.parts)

    def Center(self) -> Vector:  # noqa: N802
        return Vector(_centre_of_mass(self.manifold("Center")))

    def translate(self, vec: Any) -> Solid:
        d = _vec(vec)
        out = Solid([p.translate(tuple(float(c) for c in d)) for p in self.parts], self.ordered)
        out.raw = self.raw
        return out

    def clean(self) -> Solid:
        """A raw result's cleaned copy: a new shape in OCCT, so a new identity; the receiver stays raw."""
        return Solid(self.parts, self.ordered) if self.raw else self

    def _refuse_raw(self, what: str) -> None:
        if self.raw:
            raise NotSupported(f"{what} of a Solid.cut or Solid.fuse result without clean() (OCCT keeps the edges "
                               "a tool imprints, the twin does not; Codex r2 of loop/twin-edges-v2)")

    def _origins(self) -> list[object]:
        return self.part_origins if self.part_origins is not None else [self.origin] * len(self.parts)

    def _by_part(self, what: str, read: Any) -> list[Any]:
        """`read` (faces or edges of a manifold) with each item owned by its shape: the whole compound, or each
        part with its own identity (`part_origins`; the parts stand clear of each other, `manifold` checks)."""
        m = self.manifold(what)
        pieces = [(m, self.origin)] if self.part_origins is None else list(zip(self.parts, self.part_origins,
                                                                               strict=True))
        out = []
        for piece, owner in pieces:
            for item in read(piece):
                item.owner = owner
                out.append(item)
        return out

    def Faces(self) -> list[Face]:  # noqa: N802
        self._refuse_raw("faces")
        return _Stack(self._by_part("faces", _faces_of), unordered_kind="faces")

    def Edges(self) -> list[SolidEdge]:  # noqa: N802
        self._refuse_raw("edges")
        return _Stack(self._by_part("edges", _edges_of), unordered_kind="edges")

    def Solids(self) -> list[Solid]:  # noqa: N802
        out = []
        for p, origin in zip(self.parts, self._origins(), strict=True):
            for g in _weld_groups(p):
                kid = Solid([_joined(g)])
                kid.origin = origin  # a compound's solids share its edges in OCCT
                kid.raw = self.raw
                out.append(kid)
        return _Stack(out, unordered_kind="solids") if not self.ordered and len(out) > 1 else out

    def _bool(self, kind: str, tools: list[Solid], args: list[Any] | None = None, halves: bool = False) -> Solid:
        """One `_bool_op` call: `args` are the argument operands (default: this shape), tools the rest. `halves`:
        the fuse of extrude(both=True)'s two halves, which keeps them apart (measured)."""
        m3 = _mf()
        a_parts = args if args is not None else self.parts
        if kind == "cut":
            a = _separate_union(a_parts, "cut")
        else:  # a fuse merges its arguments as OCCT does
            _refuse_merged_contact([*a_parts, *(p for t in tools for p in t.parts)])
            a = a_parts[0] if len(a_parts) == 1 else m3.Manifold.batch_boolean(a_parts, m3.OpType.Add)
        tool_parts = [p for t in tools for p in t.parts]
        if kind == "fuse":
            # Every original part is its own operand: a stack fused by union() merges here first, and the guards
            # must see the parts that meet (Codex r2 of loop/twin-edges-v2: add(a).add(b).union() gave 9 faces).
            _note_coaxial([[p] for p in [*a_parts, *tool_parts]], halves)
        else:
            _note_coaxial([[a], tool_parts], halves)
        if kind == "fuse":
            r = m3.Manifold.batch_boolean([a, *tool_parts], m3.OpType.Add)
        elif kind == "cut":
            r = a - m3.Manifold.batch_boolean(tool_parts, m3.OpType.Add) if tool_parts else a
        else:
            raise NotSupported(f"boolean {kind}")
        comps = [c for c in r.decompose() if abs(c.volume()) > 0]
        if any(c.volume() < 0 for c in comps):
            raise NotSupported("enclosed cavity")
        groups = _weld_groups(r)
        _refuse_close(groups, f"{kind} result")
        out = Solid([r] if len(groups) <= 1 else [_joined(g) for g in groups], ordered=len(groups) <= 1)
        entry = {"kind": kind, "va": _volume(a_parts), "vt": _volume(tool_parts), "vr": r.volume(),
                 "solids": _solid_count([r])}
        if kind == "fuse" and args is None and len(self.parts) > 1:
            # CadQuery's Compound.fuse passes only the first child as the argument; the shim cannot know
            # which child that is, so this call is not compared (Codex r1).
            entry["unpaired"] = True
        LOG.append(entry)
        return out

    def cut(self, *tools: Solid) -> Solid:
        """Shape.cut: no clean, so the result is raw (`_refuse_raw`). Workplane methods call `_cut`, then clean."""
        out = self._cut(*tools)
        out.raw = True
        return out

    def fuse(self, *tools: Solid) -> Solid:
        out = self._fuse(*tools)
        out.raw = True
        return out

    def _cut(self, *tools: Solid) -> Solid:
        return self._bool("cut", list(tools))

    def _fuse(self, *tools: Solid) -> Solid:
        return self._bool("fuse", list(tools))

    def _chamfer(self, d: float, edges: list[SolidEdge]) -> Solid:
        """Solid.chamfer(d, None, edges): BRepFilletAPI_MakeChamfer, no `_bool_op`, so nothing is logged (the
        delivered volume and the next boolean's operand volumes carry it). The removals (`_chamfer_tools`) are cut
        from the solid in one boolean."""
        m = self._edge_feature_part("chamfer", "length", d, edges)
        return self._edge_feature_cut("chamfer", m, _chamfer_tools(m, edges, d))

    def _fillet(self, r: float, edges: list[SolidEdge]) -> Solid:
        """Solid.fillet(r, edges): BRepFilletAPI_MakeFillet, no `_bool_op`, so nothing is logged (as `_chamfer`).
        The removals (`_fillet_tools`) are cut from the solid in one boolean."""
        m = self._edge_feature_part("fillet", "radius", r, edges)
        tools, removal = _fillet_tools(m, edges, r)
        out = self._edge_feature_cut("fillet", m, tools)
        left = out.parts[0].volume()
        # Written to refuse unless the bound holds, so a NaN refuses (FILLET_REMOVAL_CHECK, Codex r1).
        if not abs((m.volume() - left) - removal) <= FILLET_REMOVAL_CHECK * left:
            raise NotSupported("a fillet the boolean did not cut to its constructed volume (the arc near the "
                               "tangent lines within the boolean tolerance: a small fillet far from the origin)")
        return out

    def _edge_feature_part(self, what: str, size: str, d: float, edges: list[SolidEdge]) -> Any:
        """The one manifold a chamfer or fillet (`what`) of size d (`size`: "length", "radius") may change, after
        the guards both share (trust-check 9.16 and 9.17)."""
        if not d > REFUSE_GAP:
            raise NotSupported(f"a {what} {size} at most 1e-6 mm" + (" (OCCT fails on a length of 0)"
                                                                     if what == "chamfer" else ""))
        if not d <= CHAMFER_REACH:
            raise NotSupported(f"a {what} {size} over 1e6 mm")
        self._refuse_raw(what)
        if len(self.parts) != 1 or self.part_origins is not None:
            raise NotSupported(f"a {what} of a compound")
        if any(e.owner is not self.origin for e in edges):
            raise NotSupported(f"a {what} of edges that are not the solid's own")
        m = self.parts[0]
        if not max(abs(float(v)) for v in m.bounding_box()) <= CHAMFER_REACH:
            raise NotSupported(f"a {what} of a part with a coordinate over 1e6 mm")
        if not m.get_tolerance() <= CHAMFER_TOLERANCE:
            raise NotSupported(f"a {what} of a solid whose boolean tolerance is over 2e-7 mm (a coordinate of it, or "
                               "of a tool that built it, over 2e5 mm)")
        return m

    def _edge_feature_cut(self, what: str, m: Any, tools: list[Any]) -> Solid:
        m3 = _mf()
        r = m - (tools[0] if len(tools) == 1 else m3.Manifold.batch_boolean(tools, m3.OpType.Add))
        if len(_weld_groups(r)) != 1:
            raise NotSupported(f"a {what} that splits the solid")
        return Solid([r])


def _compound(shapes: list[Any]) -> Solid:
    parts: list[Any] = []
    for s in shapes:
        if not isinstance(s, Solid):
            raise NotSupported(f"compound of {type(s).__name__}")
        parts.extend(s.parts)
    out = Solid(parts, ordered=all(s.ordered for s in shapes) and _unordered_kind(shapes) is None)
    out.raw = any(s.raw for s in shapes)
    return out


def _compound_fuse(c: Solid) -> Solid:
    """CadQuery's Compound.fuse() with no tools: its first child fused with the others, if any."""
    if len(c.parts) <= 1:
        return c
    if not c.ordered:
        LOG.append({"kind": "fuse", "unpaired": "first child of an unordered compound"})
        _refuse_merged_contact(c.parts)
        _note_coaxial([[p] for p in c.parts])
        r = _mf().Manifold.batch_boolean(c.parts, _mf().OpType.Add)
        _refuse_close(_weld_groups(r), "fuse result")
        return Solid([r])
    return c._bool("fuse", [Solid(c.parts[1:])], args=c.parts[:1])


def _centre_of_mass(m: Any) -> np.ndarray:
    mesh = m.to_mesh64()
    vp = np.array(mesh.vert_properties, dtype=np.float64)[:, :3]
    tri = vp[np.array(mesh.tri_verts, dtype=np.int64)]
    v6 = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2]))
    vol = v6.sum()
    return (v6[:, None] * tri.sum(axis=1)).sum(axis=0) / (4.0 * vol)


class Face(Shape):
    def __init__(self, kind: str, normal: np.ndarray | None, centre: np.ndarray, area: float, key: Any) -> None:
        self.kind, self.normal, self.centre, self.area, self.key = kind, normal, centre, area, key
        self.surface: tuple[Any, ...] = ()  # world surface, index in its solid's face list, that solid
        self.index = -1
        self.mesh: Any = None
        self.owner: object = None  # the Solid.origin of the shape it came from

    def ShapeType(self) -> str:  # noqa: N802
        return "Face"

    def geomType(self) -> str:  # noqa: N802
        return "PLANE" if self.kind == "plane" else "CYLINDER"

    def Center(self) -> Vector:  # noqa: N802
        return Vector(self.centre)


def _world_surface(fid: int, t: np.ndarray, tri_normal: np.ndarray) -> tuple[Any, ...]:
    s = _SURFACES[int(fid)]
    rot, off = t[:3].T, t[3]
    if s[0] == "plane":
        n = _unit(rot @ s[1])
        if n @ tri_normal < 0:
            n = -n
        return ("plane", n, float(n @ (rot @ s[2] + off)))
    axis = _unit(rot @ s[2])
    c = rot @ s[1] + off
    c = c - axis * (c @ axis)  # the axis point nearest the origin
    if axis[np.argmax(np.abs(axis))] < 0:
        axis = -axis
    return ("cylinder", axis, c, float(s[3]), _unit(rot @ s[4]), s[5])


def _world_cylinders(m: Any) -> list[tuple[Any, ...]]:
    """World cylinder surfaces of every tagged run of `m` (`_world_surface`), whether or not they still
    show as a face."""
    mesh = m.to_mesh64()
    fid = np.array(mesh.face_id, dtype=np.int64)
    if not len(fid):
        return []
    run_index = np.array(mesh.run_index, dtype=np.int64) // 3
    transforms = np.array(mesh.run_transform, dtype=np.float64)
    run_of = np.searchsorted(run_index, np.arange(len(fid)), side="right") - 1
    out = []
    for r, f in {(int(a), int(b)) for a, b in zip(run_of, fid, strict=True)}:
        if _SURFACES.get(f, ("",))[0] == "cylinder":
            out.append(_world_surface(f, transforms[r], np.zeros(3)))
    return out


def _note_coaxial(operands: list[list[Any]], halves: bool = False) -> None:
    """Sets `_SEAM_UNSURE` when two operands of one boolean carry cylinders on one axis line and radius, unless
    the two operands stand more than REFUSE_GAP apart (their faces cannot meet: OCCT keeps each cylinder with its
    own seam, measured on two separated coaxial cylinders, Codex r1 of loop/twin-edges). Unless this is the fuse
    of extrude(both=True)'s two `halves`, sets `_SPLIT_UNSURE` when an operand carrying a half cylinder does not
    stand apart from an operand of another group."""
    mans = [(g, m) for g, group in enumerate(operands) for m in group]
    cyl = [_world_cylinders(m) for _, m in mans]
    bounds = [_bounds(m) for _, m in mans]
    if not halves:
        for i, (gi, _) in enumerate(mans):
            if any(s[5] for s in cyl[i]) and any(gj != gi and not _apart(bounds[i], bounds[j], REFUSE_GAP)
                                                 for j, (gj, _) in enumerate(mans)):
                _SPLIT_UNSURE[0] = True
    flat = [(i, s) for i, ss in enumerate(cyl) for s in ss]
    for x, (i, a) in enumerate(flat):
        for j, b in flat[x + 1:]:
            if (i != j and np.linalg.norm(a[1] - b[1]) < 1e-9 and np.linalg.norm(a[2] - b[2]) < PLANE_TOL
                    and abs(a[3] - b[3]) < PLANE_TOL and not _apart(bounds[i], bounds[j], REFUSE_GAP)):
                _SEAM_UNSURE[0] = True


def _same_surface(a: tuple[Any, ...], b: tuple[Any, ...]) -> bool:
    if a[0] != b[0]:
        return False
    if a[0] == "plane":
        return bool(np.linalg.norm(a[1] - b[1]) < 1e-9 and abs(a[2] - b[2]) < PLANE_TOL)
    return bool(np.linalg.norm(a[1] - b[1]) < 1e-9 and np.linalg.norm(a[2] - b[2]) < PLANE_TOL
                and abs(a[3] - b[3]) < PLANE_TOL and a[5] == b[5])


def _faces_of(m: Any) -> list[Face]:
    """B-rep faces of a manifold: connected triangles on one analytic surface. Refused for a solid whose
    components touch on a face: OCCT removes the contact faces, the twin's meshes keep them."""
    return _topology(m)[0]


def _topology(m: Any) -> tuple[list[Face], np.ndarray, np.ndarray, np.ndarray]:
    """Faces of `m` (as `_faces_of`), the face index of every triangle, the vertices and the triangles."""
    if any(len(g) > 1 for g in _weld_groups(m)):
        raise NotSupported("faces of solids joined by face contact (the twin keeps the contact faces)")
    if _SPLIT_UNSURE[0] and any(s[5] for s in _world_cylinders(m)):
        raise NotSupported("faces of a half cylinder of extrude(both=True) after a later boolean (OCCT may join "
                           "the halves)")
    mesh = m.to_mesh64()
    vp = np.array(mesh.vert_properties, dtype=np.float64)[:, :3]
    tv = np.array(mesh.tri_verts, dtype=np.int64)
    if not len(tv):
        return [], np.empty(0, dtype=np.int64), vp, tv
    fid = np.array(mesh.face_id, dtype=np.int64)
    if any(_SURFACES.get(f, ("",))[0] == "cone" for f in set(fid.tolist())):
        raise NotSupported("faces or edges of a solid with a chamfered rim (a cone face, which the twin does not "
                           "model)")
    if _FILLET_FACES & set(fid.tolist()):
        raise NotSupported("faces or edges of a filleted solid (a partial cylinder tangent to its planes; the twin "
                           "does not model OCCT's faces and edges there, known limit D35)")
    run_index = np.array(mesh.run_index, dtype=np.int64) // 3
    transforms = np.array(mesh.run_transform, dtype=np.float64)
    tri = vp[tv]
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = 0.5 * np.linalg.norm(nrm, axis=1)
    nrm = nrm / np.maximum(np.linalg.norm(nrm, axis=1), 1e-300)[:, None]
    run_of = np.searchsorted(run_index, np.arange(len(tv)), side="right") - 1
    # Surfaces in world coordinates, merged when equal (UnifySameDomain).
    surfaces: list[tuple[Any, ...]] = []
    surf_of = np.empty(len(tv), dtype=np.int64)
    seam_of = np.zeros((len(tv), 3))  # each triangle's own seam direction (cylinders), judged per face below
    cache: dict[tuple[int, int, bool], tuple[int, Any]] = {}
    for i in range(len(tv)):
        t = transforms[run_of[i]]
        probe = _world_surface(fid[i], t, nrm[i])
        sign = bool(probe[0] == "plane" and probe[1] @ nrm[i] > 0)
        k = (int(fid[i]), int(run_of[i]), sign)
        if k not in cache:
            for j, s in enumerate(surfaces):
                if _same_surface(s, probe):
                    cache[k] = (j, probe[4] if probe[0] == "cylinder" else None)
                    break
            else:
                surfaces.append(probe)
                cache[k] = (len(surfaces) - 1, probe[4] if probe[0] == "cylinder" else None)
        surf_of[i] = cache[k][0]
        if cache[k][1] is not None:
            seam_of[i] = cache[k][1]
    # Connected components over shared edges, within one surface.
    parent = np.arange(len(tv))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return int(x)

    edge_owner: dict[tuple[int, int], int] = {}
    for i, (a, b, c) in enumerate(tv):
        for u, v in ((a, b), (b, c), (c, a)):
            e = (int(min(u, v)), int(max(u, v)))
            j = edge_owner.get(e)
            if j is None:
                edge_owner[e] = i
            elif surf_of[j] == surf_of[i]:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[ri] = rj
    groups: dict[int, list[int]] = {}
    for i in range(len(tv)):
        groups.setdefault(find(i), []).append(i)
    faces = []
    face_of = np.empty(len(tv), dtype=np.int64)
    for idx in groups.values():
        s = surfaces[surf_of[idx[0]]]
        if s[0] == "cylinder" and float(np.abs(seam_of[idx] - seam_of[idx[0]]).max()) > 1e-9:
            s = (*s[:4], None, s[5])  # one face, two seams: OCCT keeps one, unknown which
        elif s[0] == "cylinder":
            s = (*s[:4], seam_of[idx[0]].copy(), s[5])  # this face's own seam (Codex r1: not its surface's)
        w = area[idx]
        centre = (tri[idx].mean(axis=1) * w[:, None]).sum(axis=0) / w.sum()
        f = Face(s[0], s[1] if s[0] == "plane" else None, centre, float(w.sum()),
                 (s[0], tuple(np.round(centre, 6))))
        f.surface, f.index, f.mesh = s, len(faces), m
        pts = tri[idx].reshape(-1, 3)
        f.lo, f.hi = pts.min(axis=0), pts.max(axis=0)
        face_of[idx] = len(faces)
        faces.append(f)
    _refuse_hidden_tangency(faces)
    return faces, face_of, vp, tv


def _refuse_hidden_tangency(faces: list[Face]) -> None:
    """Refuse a solid where a cylinder face may touch another cylinder face (parallel axes) or a plane face
    parallel to its axis. OCCT splits faces and edges at a tangency (two d5 holes 5 mm apart: 10 faces and 23
    edges, the twin 8 and 18; Codex r2 of loop/twin-edges-v2), and the inscribed facets hide it: they make
    holes and bosses smaller, so a true overlap up to two facet depths can look like a clear gap (P27: a
    one-sided bias, refused, never folded into a tolerance). Clearance `g` is read on the analytic surfaces:
    d - (r1 + r2) and |r1 - r2| - d for two cylinders, the axis-to-plane distance minus r for a plane; refused
    when -(2 depth + REFUSE_GAP) <= g <= REFUSE_GAP and the two faces' boxes come that close. Cylinders on
    non-parallel axes: d - (r1 + r2), d the distance between the axis lines (Codex r3)."""
    depth = _facet_depth()
    band = 2.0 * depth + REFUSE_GAP
    cyl = [f for f in faces if f.kind == "cylinder"]
    for i, a in enumerate(cyl):
        axis, c, r = a.surface[1], a.surface[2], a.surface[3]
        for b in [*cyl[i + 1:], *(f for f in faces if f.kind == "plane")]:
            if bool(np.any(a.lo - band > b.hi)) or bool(np.any(b.lo - band > a.hi)):
                continue
            if b.kind == "plane":
                n, offset = b.surface[1], b.surface[2]
                if abs(float(n @ axis)) > 1e-9:
                    continue
                gaps = [abs(float(n @ c) - offset) - r]
            else:
                cross = np.cross(axis, b.surface[1])
                if float(np.linalg.norm(cross)) > 1e-9:
                    # Non-parallel axes: the infinite cylinders meet when the axis lines stand at most r1 + r2
                    # apart (Codex r3: perpendicular d4 bores 3.999996 apart, clocked, OCCT 19 edges with a
                    # spline, the twin 18 at every level).
                    d = abs(float((b.surface[2] - c) @ cross)) / float(np.linalg.norm(cross))
                    if -band <= d - (r + b.surface[3]) <= REFUSE_GAP:
                        raise NotSupported("a cylinder face that may touch another face tangentially (the mesh's "
                                           "facets can hide where OCCT splits faces and edges)")
                    continue
                w = b.surface[2] - c
                d = float(np.linalg.norm(w - axis * (w @ axis)))
                rb = b.surface[3]
                if d < PLANE_TOL and abs(r - rb) < PLANE_TOL:
                    continue  # one surface (split faces): not a tangency
                gaps = [d - (r + rb), abs(r - rb) - d]
            if any(-band <= g <= REFUSE_GAP for g in gaps):
                raise NotSupported("a cylinder face that may touch another face tangentially (the mesh's facets "
                                   "can hide where OCCT splits faces and edges)")


def _chains(mesh_edges: list[tuple[int, int]]) -> list[tuple[list[int], list[int]]]:
    """Connected runs of mesh edges: (vertices, the two ends) for an open chain, (vertices, []) for a closed
    loop. A vertex on more than two of them is refused (a branching boundary)."""
    nbr: dict[int, list[int]] = {}
    for u, v in mesh_edges:
        nbr.setdefault(u, []).append(v)
        nbr.setdefault(v, []).append(u)
    if any(len(n) > 2 for n in nbr.values()):
        raise NotSupported("a branching boundary between two faces")
    seen: set[int] = set()
    out = []
    for start in sorted(nbr):
        if start in seen:
            continue
        comp, stack = [], [start]
        seen.add(start)
        while stack:
            x = stack.pop()
            comp.append(x)
            for y in nbr[x]:
                if y not in seen:
                    seen.add(y)
                    stack.append(y)
        out.append((comp, [x for x in comp if len(nbr[x]) == 1]))
    return out


def _edges_of(m: Any) -> list[SolidEdge]:
    """B-rep edges of a manifold as OCCT has them after CadQuery's clean (trust-check 9.15): the boundary
    between two of its faces, one edge per connected chain. Two plane faces meet in a straight segment; a plane
    face meets a cylinder face, perpendicular to its axis, in a full circle; a cylinder face bounded by exactly
    two such circles has one seam, a segment along the axis at the seam direction its construction gave it.
    Anything else is refused: a curved boundary, an arc, a cylinder face that is not a full band, a seam whose
    position is unknown, a chain through a vertex where a third face meets (OCCT splits the edge there)."""
    faces, face_of, vp, tv = _topology(m)
    tris_of: dict[tuple[int, int], list[int]] = {}
    vert_faces: dict[int, set[int]] = {}
    for i, tri in enumerate(tv):
        for u, v in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            tris_of.setdefault((int(min(u, v)), int(max(u, v))), []).append(i)
        for v in tri:
            vert_faces.setdefault(int(v), set()).add(int(face_of[i]))
    by_pair: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for e, ts in tris_of.items():
        if len(ts) != 2:
            raise NotSupported("edges of a mesh that is not two-manifold")
        fa, fb = int(face_of[ts[0]]), int(face_of[ts[1]])
        if fa != fb:
            by_pair.setdefault((min(fa, fb), max(fa, fb)), []).append(e)
    edges: list[SolidEdge] = []
    rims: dict[int, list[np.ndarray]] = {}
    for (fa, fb), mesh_edges in sorted(by_pair.items()):
        a_face, b_face = faces[fa], faces[fb]
        for verts, ends in _chains(mesh_edges):
            inner = [v for v in verts if v not in ends]
            if any(vert_faces[v] - {fa, fb} for v in inner):
                raise NotSupported("an edge through a vertex where a third face meets (OCCT splits it there)")
            pts = vp[verts]
            if a_face.kind == "plane" and b_face.kind == "plane":
                if not ends:
                    raise NotSupported("a closed boundary between two plane faces")
                a, b = vp[ends[0]], vp[ends[1]]
                d = _unit(b - a)
                if float(np.linalg.norm(np.cross(pts - a, d), axis=1).max()) > PLANE_TOL:
                    raise NotSupported("a boundary between two plane faces that is not one straight segment")
                edges.append(SolidEdge("LINE", (a + b) / 2, d, (fa, fb), _edge_key("LINE", (a + b) / 2, d,
                                                                                float(np.linalg.norm(b - a)))))
                edges[-1].ends = (a.copy(), b.copy())
                edges[-1].normals = (a_face.surface[1], b_face.surface[1])
            elif {a_face.kind, b_face.kind} == {"plane", "cylinder"}:
                pf, cf = (a_face, b_face) if a_face.kind == "plane" else (b_face, a_face)
                axis, c, r = cf.surface[1:4]
                n, offset = pf.surface[1], pf.surface[2]
                if ends or float(np.linalg.norm(np.cross(n, axis))) > 1e-9:
                    raise NotSupported("a plane-cylinder boundary that is not a full circle across the axis")
                centre = c + axis * ((offset - n @ c) / (n @ axis))  # the axis meets the plane
                radial = np.linalg.norm(np.cross(pts - centre, axis), axis=1)
                if float(np.abs(radial - r).max()) > PLANE_TOL:
                    raise NotSupported("a plane-cylinder boundary off the cylinder's circle")
                rim = SolidEdge("CIRCLE", centre, axis, (fa, fb), _edge_key("CIRCLE", centre, axis, r))
                # For a chamfer (`_chamfer_tools`): the rim's mesh vertices, the plane's outward normal, the side of
                # the cylinder its material is on (+1 inside, a boss; -1 outside, a bore).
                # A concave rim is refused by the chamfer region check.
                idx = np.flatnonzero(face_of == cf.index)
                tri = vp[tv[idx]]
                cen = tri.mean(axis=1)
                rad = (cen - c) - np.outer((cen - c) @ axis, axis)
                rim.rim, rim.plane_normal, rim.radius = pts.copy(), n, float(r)
                rim.sigma = 1.0 if float(np.einsum("ij,ij->", np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]),
                                                   rad)) > 0 else -1.0
                edges.append(rim)
                rims.setdefault(cf.index, []).append(centre)
            else:
                raise NotSupported("an edge between two curved faces")
    for f in faces:
        if f.kind != "cylinder":
            continue
        if _SEAM_UNSURE[0]:
            raise NotSupported("a cylinder face after a boolean of two coaxial cylinders of one radius (seam unknown)")
        cs = rims.get(f.index, [])
        if len(cs) != 2:
            raise NotSupported("a cylinder face that is not a band between two full circles")
        axis, r, seam = f.surface[1], f.surface[3], f.surface[4]
        if seam is None:
            raise NotSupported("a cylinder face whose seam position is not known")
        mid = (cs[0] + cs[1]) / 2 + r * seam
        edges.append(SolidEdge("LINE", mid, axis, (f.index, f.index),
                               _edge_key("LINE", mid, axis, float(np.linalg.norm(cs[0] - cs[1])))))
        edges[-1].seam = True
    return edges


def _edge_key(kind: str, centre: np.ndarray, direction: np.ndarray, size: float) -> tuple[Any, ...]:
    """An edge's geometry, independent of which manifold build it was read from: kind, centre, direction (sign
    free), and a circle's radius or a segment's length (an annulus's two rims share centre and axis)."""
    d = direction if direction[np.argmax(np.abs(direction))] > 0 else -direction
    return (kind, *(round(float(c), 9) + 0.0 for c in centre), *(round(float(c), 9) + 0.0 for c in d),
            round(size, 9) + 0.0)


# --------------------------------------------------------------------------
# Chamfer (step B of docs/design/twin-chamfer-fillet.md; trust-check 9.16)
# --------------------------------------------------------------------------

# Every check tool starts CHAMFER_GAP inside or outside the solid's faces, so it shares no plane with it (a shared
# plane left 1e-16 mm rounding slivers on a turned part, probe_c1 dbg_c3.py), and no material may be missing from the
# region nor present in an exterior tool: no allowance. An allowance grew with the tool and passed a 0.3 mm boss
# beside a 2000 mm edge (exterior, Codex r2 row 1, probe_c2.py) and a 1e-3 mm pocket at the bevel line (region,
# relative 1e-11, Codex r3 row 1, probe_c3.py), and the region's shared planes refused turned boxes OCCT answers
# (Codex r3 row 2). 1e-7 mm: under the 4e-7 mm resolution floor (D8), 900 times the rounding at CHAMFER_REACH.
CHAMFER_GAP = 1e-7
# Largest chamfer length and part coordinate: beyond it rounding (1.1e-16 of a coordinate) nears CHAMFER_GAP and the
# region volume S^2 L can overflow (d = 1e154 gave inf - inf, Codex r2 rows 1 and 3).
CHAMFER_REACH = 1e6
# Largest Manifold tolerance of the solid to chamfer. Manifold merges within it, 1e-12 of the largest coordinate of
# any operand that built the solid (9.9e-7 mm at x = 989000; 9.5e-7 on a 20 mm part cut by a 1.9e6 mm slot), and
# a 1.1e-6 mm chamfer then removed 1000 times its volume (Codex r4 row 1, probe_c4.py; right at 2.2 tolerances).
# A fifth of the 1e-6 mm length floor (REFUSE_GAP), so every chamfer is at least five tolerances.
CHAMFER_TOLERANCE = 2e-7
# Shortest straight edge: OCCT 7.9.3 fails (StdFail_NotDone) at 1e-5 mm and is exact from 1.5e-5 (d = 1e-5 to 3);
# the twin is 5e-7 relative low at 1.5e-5 and 2e-5 (Codex r2 row 2, probe_c2.py). Five times 2e-5.
CHAMFER_EDGE = 1e-4
# Narrowest strip two chamfers may leave on one face. OCCT 7.9.3 fails (StdFail_NotDone) at 1e-6 and 1e-5 mm and
# is exact from 2e-5 mm (d = 0.1, 1, 3; blind check of loop/twin-chamfer, measure_b2.py): five times that.
CHAMFER_STRIP = 1e-4
CHAMFER_REFUSAL = ("a chamfer region that is not all material or meets another face (a concave edge or end, an "
                   "end face not square to the edge, a face narrower than 2 d + 1e-4 + 1e-6 plus two facet depths, a "
                   "nearby feature, an earlier chamfer)")


def _swept(sections: list[np.ndarray], closed: bool, ids: list[int] | None = None) -> Any:
    """A solid through cross sections: `sections[i]` is a (k, 3) polygon, corners in the same order in every
    section; consecutive sections are joined by quads (two triangles each), side j tagged `ids[j]`; an open sweep
    gets end caps tagged `ids[k]`. Orientation is set from the signed volume. Every vertex is an input point."""
    m3 = _mf()
    s_count, k = len(sections), len(sections[0])
    vp = np.concatenate(sections).astype(np.float64)
    tris, fid = [], []
    for i in range(s_count if closed else s_count - 1):
        j = (i + 1) % s_count
        for c in range(k):
            c2 = (c + 1) % k
            a, b, cc, dd = i * k + c, j * k + c, j * k + c2, i * k + c2
            tris += [(a, b, cc), (a, cc, dd)]
            fid += [ids[c] if ids else 0] * 2
    if not closed:
        last = (s_count - 1) * k
        for c in range(1, k - 1):
            tris += [(0, c, c + 1), (last, last + c + 1, last + c)]
            fid += [ids[k] if ids else 0] * 2
    tv = np.array(tris, dtype=np.int64)
    t = vp[tv] - vp.mean(axis=0)  # about the centroid: a slab 1e-6 thick at 1000 mm gets its sign (Codex r1)
    if float(np.einsum("ij,ij->", t[:, 0], np.cross(t[:, 1], t[:, 2]))) < 0:
        tv = tv[:, ::-1]
    return m3.Manifold(m3.Mesh64(vp, tv.astype(np.uint64), face_id=np.array(fid, dtype=np.uint64)))


def _line_sections(e: SolidEdge, corners: list[tuple[float, float]], reach: float) -> list[np.ndarray]:
    """Two sections of a straight edge's tool, at -reach and L + reach along it: corner (s, t) is s below the first
    face and t below the second (against their outward normals)."""
    assert e.ends is not None
    return _span_sections(e, corners, -reach, float(np.linalg.norm(e.ends[1] - e.ends[0])) + reach)


def _span_sections(e: SolidEdge, corners: list[tuple[float, float]], t0: float, t1: float) -> list[np.ndarray]:
    """Two sections of a straight edge's tool, at t0 and t1 along it from its first end (corners as
    `_line_sections`)."""
    assert e.ends is not None and e.normals is not None
    a, b = e.ends
    w = _unit(b - a)
    n1, n2 = e.normals
    return [np.array([p - s * n1 - t * n2 for s, t in corners]) for p in (a + t0 * w, a + t1 * w)]


def _rim_sections(e: SolidEdge, corners: list[tuple[float, float]]) -> list[np.ndarray]:
    """One section per rim vertex, in angle order: corner (q, z) lies q outward from the material across the
    cylinder (sigma) and z above the plane, on the vertex's own radial line, so every section is the rim's
    n-gon scaled about the axis (the tool's faces are planar, the n-gon of a cone)."""
    assert e.rim is not None
    n, c = e.plane_normal, e.centre
    rel = e.rim - c
    rel = rel - np.outer(rel @ n, n)
    x0 = _unit(rel[0])
    order = np.argsort(np.arctan2(rel @ np.cross(n, x0), rel @ x0))
    out = []
    for i in order:
        radius = float(np.linalg.norm(rel[i]))
        u = rel[i] / radius
        out.append(np.array([c + (radius + e.sigma * q) * u + z * n for q, z in corners]))
    return out


def _straight_check_tools(e: SolidEdge, d: float, band: float, what: str) -> tuple[Any, list[Any]]:
    """The check tools of a straight edge for a chamfer or fillet (`what`) of size d: the region square s, t in
    [g, S], S = 2 d + CHAMFER_STRIP + band, from g to L - g along the edge, and the exterior slabs off both faces
    and past both ends (`_chamfer_tools`, `_fillet_tools`). Refused first: faces not at 90 degrees, an edge
    shorter than CHAMFER_EDGE."""
    assert e.ends is not None and e.normals is not None
    if abs(float(e.normals[0] @ e.normals[1])) > 1e-12:
        raise NotSupported(f"a {what} edge whose faces do not meet at 90 degrees")
    length = float(np.linalg.norm(e.ends[1] - e.ends[0]))
    if not length >= CHAMFER_EDGE:
        raise NotSupported(f"a {what} edge shorter than 1e-4 mm (OCCT fails at 1e-5 mm)")
    g = CHAMFER_GAP
    side = 2.0 * d + CHAMFER_STRIP + band
    square = [(g, g), (side, g), (side, side), (g, side)]
    banded = [(-band, -band), (side, -band), (side, side), (-band, side)]
    beside = [[(-band, -band), (-g, -band), (-g, side), (-band, side)],
              [(0.0, -band), (side, -band), (side, -g), (0.0, -g)]]
    region = _swept(_span_sections(e, square, g, length - g), closed=False)
    outside = [_swept(_span_sections(e, c, 0.0, length), closed=False) for c in beside]
    outside += [_swept(_span_sections(e, banded, t0, t1), closed=False)
                for t0, t1 in ((-band, -g), (length + g, length + band))]
    return region, outside


def _check_region(m: Any, region: Any, outside: list[Any], refusal: str) -> None:
    """Missing material in the region, then any material in an exterior tool, each on its own (Codex r1 row 1: one
    volume let the two cancel). Written to refuse unless the bound holds, so a NaN refuses (Codex r2 row 3)."""
    if not (region - m).volume() <= 0.0:
        raise NotSupported(refusal)
    if not all((m ^ t).volume() <= 0.0 for t in outside):
        raise NotSupported(refusal)


def _refuse_three_edge_corner(edges: list[SolidEdge], refusal: str) -> None:
    ends = [p for e in edges if e.ends is not None for p in e.ends]
    for p in ends:
        if sum(bool(np.linalg.norm(p - q) <= 1e-9) for q in ends) >= 3:
            raise NotSupported(refusal)


def _chamfer_tools(m: Any, edges: list[SolidEdge], d: float) -> list[Any]:
    """The removal of each edge for a chamfer of length d, after the checks that make it OCCT's chamfer.

    A straight edge between two plane faces at 90 degrees removes the triangular prism of legs d (s + t < d); a
    rim (a plane meeting a cylinder across its axis, convex) removes the ring of that section about the axis, built
    on the rim's own n-gon. Where two chamfered edges meet at a box corner the removals overlap, and their union is
    OCCT's mitre (measured 4 December 2026, 1.7e-16 relative); three at one corner are refused (OCCT adds a corner
    triangle). Each tool reaches `band` beyond the solid's faces so no face of it is coplanar with one of the solid.

    The check, per edge, on the solid before any removal (g = CHAMFER_GAP): the region, the square s, t in
    [g, S], S = 2 d + CHAMFER_STRIP + band, from g to L - g along the edge (a ring of that section for a rim, its
    far side circumscribing the circle of radius r + S for a bore), must be all material, and the exterior tools,
    slabs from g to `band` off the far side of both faces and past both ends (rings across the cylinder and above
    the plane for a rim), must hold none; no allowance either way. That refuses a concave edge or end, an end face
    not square to the edge, an adjacent face narrower than S (d not below half its width, so removals of two edges
    of one face never meet), a hole, pocket or step within S of the edge, and an edge on an earlier chamfer's
    mitre. `band` is two facet depths plus REFUSE_GAP: an inscribed facet hides a true intrusion up to one depth
    (P27, refused rather than folded into a slack)."""
    band = 2.0 * _facet_depth() + REFUSE_GAP
    g = CHAMFER_GAP
    big = d + band
    cut_line = [(-band, -band), (big, -band), (-band, big)]
    side = 2.0 * d + CHAMFER_STRIP + band
    tools = []
    for e in edges:
        if e.ends is not None and e.normals is not None:
            region, outside = _straight_check_tools(e, d, band, "chamfer")
            n1, n2 = e.normals
            a = e.ends[0]
            ids = [_new_face_id(("plane", n2, a + band * n2)),
                   _new_face_id(("plane", _unit(n1 + n2), a - d * n1)),
                   _new_face_id(("plane", n1, a + band * n1)),
                   _new_face_id(("plane", _unit(e.ends[1] - a), e.ends[1]))]
            tool = _swept(_line_sections(e, cut_line, band), closed=False, ids=ids)
        elif e.rim is not None:
            if len(e.rim) != SEGMENTS:
                raise NotSupported("a rim that is not one meshed circle")
            if e.sigma > 0 and e.radius - side - band <= 0:
                raise NotSupported(CHAMFER_REFUSAL)
            # The far side of the region, at radius r + far (a bore) or r - far (a boss). A bore's polygon must
            # reach the circle r + side between its vertices: (r + far) cos(pi / n) >= r + side (Codex r1 row 2).
            far = (e.radius + side) / math.cos(math.pi / len(e.rim)) - e.radius if e.sigma < 0 else side
            # Toward a bore's axis the padding is at most r / 2: `band` comes from the largest circle of the run
            # and could fold the rings through the axis (Codex r4 row 3). Any q > 0 clears the rim's own n-gon.
            pad = min(band, e.radius / 2.0) if e.sigma < 0 else band
            if not pad > g:
                raise NotSupported(CHAMFER_REFUSAL)
            region = _swept(_rim_sections(e, [(-g, -g), (-far, -g), (-far, -side), (-g, -side)]), closed=True)
            outside = [_swept(_rim_sections(e, [(g, -side), (pad, -side), (pad, band), (g, band)]), closed=True),
                       _swept(_rim_sections(e, [(-far, g), (0.0, g), (0.0, band), (-far, band)]), closed=True)]
            cone = _new_face_id(("cone",))
            # The bevel line q + z = -d through (-big, band) and (pad, -d - pad), as before with pad = band.
            tool = _swept(_rim_sections(e, [(pad, band), (-big, band), (pad, -d - pad)]), closed=True,
                          ids=[cone] * 3)
            _MAX_R[0] = max(_MAX_R[0], e.radius + d)  # the cone's n-gon spans radii r to r + d
        elif e.seam:
            raise NotSupported("a chamfer of a cylinder's seam (not measured)")
        else:
            raise NotSupported("a chamfer of this edge")
        _check_region(m, region, outside, CHAMFER_REFUSAL)
        tools.append(tool)
    _refuse_three_edge_corner(edges, "a corner where three chamfered edges meet (OCCT adds a corner triangle)")
    return tools


# --------------------------------------------------------------------------
# Fillet (step C of docs/design/twin-chamfer-fillet.md; trust-check 9.17)
# --------------------------------------------------------------------------

FILLET_REFUSAL = ("a fillet region that is not all material or meets another face (a concave edge or end, an end "
                  "face not square to the edge, a face narrower than 2 r + 1e-4 + 1e-6 plus two facet depths, a "
                  "nearby feature, an earlier chamfer)")
_FILLET_FACES: set[int] = set()  # face ids of fillet arcs in this run; set_level clears them
# Largest difference between the volume a fillet's cut removed and its removal by construction, as a fraction of
# the result's volume: a tenth of the replay's 1e-9 x volume term. Manifold moves the arc's vertices within its
# boolean tolerance (1e-12 of the largest coordinate): a 20 x 12 x 6 box at 1e5 mm lost 5e-8 mm3 too little at
# n = 64 (3.5e-11 of its volume, answered), a 0.0004 mm box at 199000 mm with a 1e-4 mm fillet 4.7e-11 mm3, 3e-4
# of its volume (Codex r1 on loop/twin-fillet, probe_f1.py; refused). The chamfer is exact there.
FILLET_REMOVAL_CHECK = 1e-10


def _fillet_tools(m: Any, edges: list[SolidEdge], r: float) -> tuple[list[Any], float]:
    """The removal of each edge for a fillet of radius r, after the checks that make it OCCT's fillet, and the
    volume they remove together by construction (`Solid._fillet` checks the cut against it).

    Only straight edges between two plane faces at 90 degrees: each removes, along the edge, the r x r square
    less the quarter disk about the point r below both faces, the arc meshed as a quarter of the SEGMENTS-gon
    (SEGMENTS / 4 chords, its ends exactly on the two tangent lines), so the removal extrapolates over levels like
    a hole. Where two filleted edges meet at a box corner the removals overlap, and their union is OCCT's fillet
    to 9.3e-11 relative (measured 4 December 2026); three at one corner are refused (OCCT puts a sphere patch
    there). The arc's faces are tagged a cylinder about the edge (so later booleans see a curved face) and
    recorded in _FILLET_FACES, which makes every later face or edge query refuse. The check is the chamfer's
    (`_straight_check_tools`, `_check_region`) with d = r: a fillet's removal lies in the square s, t < r, as a
    chamfer's of length r does, and the region square reaches 2 r + 1e-4 + band from the edge."""
    if SEGMENTS % 4:
        raise NotSupported("a fillet at a level whose segment count is not a multiple of 4")
    for e in edges:
        if e.ends is not None and e.normals is not None:
            continue
        if e.rim is not None:
            raise NotSupported("a fillet of a circle edge (a torus ring, not in step C)")
        if e.seam:
            raise NotSupported("a fillet of a cylinder's seam (OCCT leaves a bore's seam alone, measure_c.py; not "
                               "modelled)")
        raise NotSupported("a fillet of this edge")
    band = 2.0 * _facet_depth() + REFUSE_GAP
    k = SEGMENTS // 4
    arc = [(r, 0.0), *((r - r * math.cos(math.pi / 2 * j / k), r - r * math.sin(math.pi / 2 * j / k))
                       for j in range(k - 1, 0, -1)), (0.0, r)]
    section = [(-band, -band), (r, -band), *arc, (-band, r)]
    tools = []
    for e in edges:
        region, outside = _straight_check_tools(e, r, band, "fillet")
        _check_region(m, region, outside, FILLET_REFUSAL)
        assert e.ends is not None and e.normals is not None
        n1, n2 = e.normals
        a = e.ends[0]
        w = _unit(e.ends[1] - a)
        cyl = _new_face_id(("cylinder", a - r * n1 - r * n2, w, r, n1, False))
        _FILLET_FACES.add(cyl)
        ids = [_new_face_id(("plane", n2, a + band * n2)), _new_face_id(("plane", n1, a - r * n1)),
               *([cyl] * k), _new_face_id(("plane", n2, a - r * n2)), _new_face_id(("plane", n1, a + band * n1)),
               _new_face_id(("plane", w, e.ends[1]))]
        tools.append(_swept(_line_sections(e, section, band), closed=False, ids=ids))
    _refuse_three_edge_corner(edges, "a corner where three filleted edges meet (OCCT puts a sphere patch there)")
    _MAX_R[0] = max(_MAX_R[0], r)  # the arcs are inscribed polygons of radius r
    # The removal by construction: per edge L times the spandrel (shoelace of the corner and the arc), less, at
    # each corner two filleted edges share, the overlap: the integral over the depth w below their shared face of
    # h(w)^2, h the spandrel's width, linear on each chord (the arc is symmetric in s and t, so either face).
    poly = [(0.0, 0.0), *arc]
    spandrel = 0.5 * abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1],
                                                                             strict=True)))
    corner = sum(abs(w1 - w0) * (h0 * h0 + h0 * h1 + h1 * h1) / 3
                 for (h0, w0), (h1, w1) in itertools.pairwise(arc))
    ends = [p for e in edges if e.ends is not None for p in e.ends]
    shared = sum(bool(np.linalg.norm(p - q) <= 1e-9) for i, p in enumerate(ends) for q in ends[i + 1:])
    removal = spandrel * sum(float(np.linalg.norm(e.ends[1] - e.ends[0])) for e in edges if e.ends is not None)
    return tools, removal - shared * corner


class Wire(Shape):
    """A closed outline on a plane: `loop` in the plane's local coordinates."""

    def __init__(self, plane: Plane, loop: Loop, construction: bool) -> None:
        self.plane, self.loop, self.forConstruction = plane, loop, construction

    def ShapeType(self) -> str:  # noqa: N802
        return "Wire"

    def Center(self) -> Vector:  # noqa: N802
        if self.loop.kind == "circle":
            cx, cy, _ = self.loop.data
            return Vector(self.plane.to_world((cx, cy, 0.0)))
        p = self.loop.data
        num, den = np.zeros(2), 0.0
        for i in range(len(p)):
            a, b = np.array(p[i], dtype=float), np.array(p[(i + 1) % len(p)], dtype=float)
            length = float(np.linalg.norm(b - a))
            num += length * (a + b) / 2
            den += length
        c = num / den
        return Vector(self.plane.to_world((c[0], c[1], 0.0)))

    def Vertices(self) -> list[Vertex]:  # noqa: N802
        if self.loop.kind != "poly":
            raise NotSupported("vertices of a circle")
        out: list[Vertex] = []
        for x, y in self.loop.data:
            p = self.plane.to_world((x, y, 0.0))
            if not any(np.allclose(p, q.p, rtol=0.0, atol=1e-9) for q in out):  # absolute: 1e-9 mm
                out.append(Vertex(p))
        return out


class Vertex(Shape):
    def __init__(self, p: np.ndarray) -> None:
        self.p = p

    def ShapeType(self) -> str:  # noqa: N802
        return "Vertex"

    def Center(self) -> Vector:  # noqa: N802
        return Vector(self.p)


class Edge(Shape):
    """A straight segment from `a` to `b` in global coordinates (CadQuery's Edge.makeLine)."""

    def __init__(self, a: np.ndarray, b: np.ndarray) -> None:
        if float(np.linalg.norm(b - a)) <= REFUSE_GAP:
            raise NotSupported("a segment at most 1e-6 mm long (OCCT makes no edge under its tolerance)")
        self.a, self.b = a, b

    def ShapeType(self) -> str:  # noqa: N802
        return "Edge"

    def Center(self) -> Vector:  # noqa: N802 (centre of mass of a segment: its midpoint)
        return Vector((self.a + self.b) / 2)


class SolidEdge(Shape):
    """An edge of a twin solid (`_edges_of`): "LINE" (a segment between two plane faces, or a cylinder's seam)
    or "CIRCLE". `centre` is OCCT's centre of mass of the edge (a segment's midpoint, a circle's centre),
    `direction` a LINE's direction (sign not kept) or a CIRCLE's axis, `faces` the two face indices (a seam:
    its cylinder twice), `key` its identity in its solid."""

    def __init__(self, kind: str, centre: np.ndarray, direction: np.ndarray, faces: tuple[int, int],
                 key: Any) -> None:
        self.kind, self.centre, self.direction, self.faces, self.key = kind, centre, direction, faces, key
        self.owner: object = None  # the Solid.origin of the shape it came from
        # Chamfer data (`_edges_of`): a plane-plane segment's ends and its faces' outward normals; a rim's mesh
        # vertices, plane normal, radius and material side; a seam's flag.
        self.ends: tuple[np.ndarray, np.ndarray] | None = None
        self.normals: tuple[np.ndarray, np.ndarray] | None = None
        self.rim: np.ndarray | None = None
        self.plane_normal = np.zeros(3)
        self.radius = 0.0
        self.sigma = 0.0
        self.seam = False

    def ShapeType(self) -> str:  # noqa: N802
        return "Edge"

    def geomType(self) -> str:  # noqa: N802
        return self.kind

    def Center(self) -> Vector:  # noqa: N802
        return Vector(self.centre)


# --------------------------------------------------------------------------
# Selectors (CadQuery's StringSyntaxSelector, axis strings only)
# --------------------------------------------------------------------------

AXES = {"X": np.array([1.0, 0, 0]), "Y": np.array([0, 1.0, 0]), "Z": np.array([0, 0, 1.0])}


def _cluster_pick(faces: list[Face], d: np.ndarray, maximum: bool) -> list[Face]:
    """CadQuery's DirectionMinMaxSelector: sort by centre . d, cluster from each cluster's start within
    CTX_TOL, take the last (max) or first (min) cluster. Refused if any key is within SELECT_GUARD of a
    cluster boundary, where the meshing of a centre could change the selection."""
    keyed = sorted(((float(f.centre @ d), i) for i, f in enumerate(faces)), key=lambda t: t[0])
    if not keyed:
        raise ValueError("Can not return the Nth element of an empty list")
    clusters: list[list[int]] = [[]]
    start = keyed[0][0]
    for k, i in keyed:
        gap = abs(k - start)
        if abs(gap - CTX_TOL) <= SELECT_GUARD:
            raise NotSupported("selector key at a cluster boundary")
        if gap <= CTX_TOL:
            clusters[-1].append(i)
        else:
            clusters.append([i])
            start = k
    pick = clusters[-1] if maximum else clusters[0]
    return [faces[i] for i in sorted(pick)]


def _select_faces(faces: list[Face], selector: str) -> list[Face]:
    s = selector.replace(" ", "")
    if not s or s[-1] not in AXES or len(s) > 2:
        raise NotSupported(f"face selector {selector!r}")
    d, op = AXES[s[-1]], (s[0] if len(s) == 2 else "")
    if op in (">", "<"):
        return _cluster_pick(faces, d, op == ">")
    planar = [f for f in faces if f.kind == "plane"]
    if op in ("", "+"):
        return [f for f in planar if _angle(d, f.normal) < CTX_TOL]
    if op == "-":
        return [f for f in planar if _angle(-d, f.normal) < CTX_TOL]
    if op == "|":
        return [f for f in planar if np.linalg.norm(np.cross(d, f.normal)) < CTX_TOL]
    if op == "#":
        return [f for f in planar if abs(_angle(d, f.normal) - math.pi / 2) < CTX_TOL]
    raise NotSupported(f"face selector {selector!r}")


def _select_edges(edges: list[SolidEdge], selector: str) -> list[SolidEdge]:
    """CadQuery's string selectors on edges: `>A`, `<A` (centres, `_cluster_pick`), `|A` and `#A` (LINE edges
    only, by direction, as BaseDirSelector), and "S1 or S2 ..." (their union). `+A`, `-A` and a bare axis
    depend on an edge's orientation, which the twin does not keep: refused, as is any other syntax."""
    out: list[SolidEdge] = []
    for part in re.split(r"\s+or\s+", selector.strip()):  # any whitespace, as shim_coverage.EDGE_SELECTOR
        s = re.sub(r"\s", "", part)
        if len(s) != 2 or s[-1] not in AXES or s[0] not in "<>|#":
            raise NotSupported(f"edge selector {selector!r}")
        d, op = AXES[s[-1]], s[0]
        if op in "<>":
            picked = _cluster_pick(edges, d, op == ">")
        elif op == "|":
            picked = [e for e in edges if e.kind == "LINE" and np.linalg.norm(np.cross(d, e.direction)) < CTX_TOL]
        else:
            picked = [e for e in edges if e.kind == "LINE" and abs(_angle(d, e.direction) - math.pi / 2) < CTX_TOL]
        out.extend(e for e in picked if all(e is not q for q in out))
    return out


def _angle(a: np.ndarray, b: Any) -> float:
    c = float(np.clip(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)), -1.0, 1.0))
    return math.acos(c)


# --------------------------------------------------------------------------
# Workplane
# --------------------------------------------------------------------------

class _Ctx:
    def __init__(self) -> None:
        self.pending: list[Wire] = []
        self.edges: list[Edge] = []                # CadQuery's ctx.pendingEdges
        self.first_point: np.ndarray | None = None  # ctx.firstPoint, in the local coordinates of its plane
        self.tags: dict[str, Workplane] = {}


class Workplane:
    def __init__(self, inPlane: Any = "XY", origin: Any = (0, 0, 0), obj: Any = None) -> None:  # noqa: N803
        if isinstance(inPlane, Plane):
            self.plane = inPlane.copy()
        elif isinstance(inPlane, str):
            self.plane = Plane.named(inPlane, origin)
        else:
            raise NotSupported(f"Workplane({type(inPlane).__name__})")
        if obj is not None:
            raise NotSupported("Workplane(obj=...)")
        self.objects: list[Any] = _Stack()
        self.parent: Workplane | None = None
        self.ctx = _Ctx()

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        raise NotSupported(f"Workplane.{name}")

    # -- stack ----------------------------------------------------------------
    def newObject(self, objs: Any) -> Workplane:  # noqa: N802
        ns = Workplane.__new__(Workplane)
        ns.plane = self.plane.copy()
        ns.parent = self
        ns.objects = _Stack(objs, unordered_kind=_unordered_kind(objs))
        ns.ctx = self.ctx
        return ns

    def val(self) -> Any:
        return self.objects[0] if self.objects else Vector(self.plane.origin)

    def vals(self) -> list[Any]:
        return self.objects

    def size(self) -> int:
        return len(self.objects)

    def first(self) -> Workplane:
        if len(self.objects) > 1 and any(isinstance(o, Face) for o in self.objects):
            raise NotSupported("first() of several faces (CadQuery's face order is not reproduced)")
        return self.newObject(self.objects[0:1])

    def last(self) -> Workplane:
        if len(self.objects) > 1 and any(isinstance(o, Face) for o in self.objects):
            raise NotSupported("last() of several faces (CadQuery's face order is not reproduced)")
        return self.newObject(self.objects[-1:])

    def item(self, i: int) -> Workplane:
        return self.newObject([self.objects[i]])

    def __getitem__(self, index: Any) -> Workplane:
        if isinstance(index, slice):
            return self.newObject(self.objects[index])
        if isinstance(index, Iterable):
            return self.newObject(self.objects[i] for i in index)
        return self.item(index)

    # Keep Python from treating indexing as Workplane iteration.
    __iter__ = None

    def end(self, n: int = 1) -> Workplane:
        rv: Workplane = self
        for _ in range(n):
            if rv.parent is None:
                raise ValueError("Cannot End the chain-- no parents!")
            rv = rv.parent
        return rv

    def add(self, obj: Any) -> Workplane:
        """Append in place so any earlier `vals()` reference stays live, as in CadQuery.

        Several unordered entries mark the same list, including through existing references.
        A singleton leaves the stack's order mark as it was.
        """
        items = obj.objects if isinstance(obj, Workplane) else obj
        if isinstance(items, list):
            kind = _unordered_kind(items)
            if kind is not None and len(items) > 1:
                if not isinstance(self.objects, _Stack):
                    raise NotSupported("add() of an unordered selection to a replaced stack list")
                self.objects.unordered_kind = self.objects.unordered_kind or kind
            self.objects.extend(items)
        else:
            self.objects.append(items)
        if isinstance(obj, Workplane):
            self._merge_tags(obj)
        return self

    def tag(self, name: str) -> Workplane:
        self.ctx.tags[name] = self
        return self

    def _merge_tags(self, obj: Workplane) -> None:
        if self.ctx is not obj.ctx:
            self.ctx.tags = {**obj.ctx.tags, **self.ctx.tags}

    def _get_tagged(self, name: str) -> Workplane:
        rv = self.ctx.tags.get(name)
        if rv is None:
            raise ValueError(f"No Workplane object named {name} in chain")
        return rv

    def workplaneFromTagged(self, name: str) -> Workplane:  # noqa: N802
        tagged = self._get_tagged(name)
        out = Workplane.__new__(Workplane)
        out.plane, out.objects, out.parent, out.ctx = tagged.plane.copy(), tagged.objects.copy(), self, self.ctx
        return out

    def _find_solid(self, required: bool = True) -> Solid | None:
        node: Workplane | None = self
        while node is not None:
            found: list[Any] = []
            for o in node.objects:
                if isinstance(o, Solid):
                    found.extend(o.Solids() if len(o.parts) > 1 or o.ShapeType() == "Compound" else [o])
            if found:
                if len(found) == 1:
                    return found[0]
                ordered = _unordered_kind(node.objects) is None and all(
                    o.ordered for o in node.objects if isinstance(o, Solid))
                out = Solid([p for s in found for p in s.parts], ordered=ordered and len(found) == len(
                    [o for o in node.objects if isinstance(o, Solid)]))
                out.raw = any(s.raw for s in found)
                out.part_origins = [o for s in found for o in s._origins()]
                return out
            node = node.parent
        if required:
            raise ValueError("Cannot find a solid on the stack or in the parent chain")
        return None

    def findSolid(self) -> Solid:  # noqa: N802
        s = self._find_solid()
        assert s is not None
        return s

    def solids(self, selector: Any = None) -> Workplane:
        if selector is not None:
            raise NotSupported("solids(selector)")
        out: list[Any] = []
        unordered = _unordered_kind(self.objects) is not None  # a second selection keeps the mark (PR #49)
        for o in self.objects:
            if isinstance(o, Solid):
                kids = o.Solids()
                unordered = unordered or _unordered_kind(kids) is not None
                out.extend(kids)
        return self.newObject(_Stack(out, unordered_kind="solids") if unordered else out)

    # -- points -----------------------------------------------------------------
    def _points(self) -> list[np.ndarray]:
        """eachpoint: global points (a Vector or a shape's centre), or the plane origin for an empty stack."""
        if not self.objects:
            return [self.plane.origin.copy()]
        pts = []
        for o in self.objects:
            if isinstance(o, (Vector, Shape)):
                pts.append(o.Center().v.copy())
            else:
                raise NotSupported(f"eachpoint over {type(o).__name__}")
        return _like(self.objects, pts)

    def pushPoints(self, pntList: Any) -> Workplane:  # noqa: N802, N803
        vecs = []
        for p in pntList:
            if not isinstance(p, (tuple, list, Vector)):
                raise NotSupported(f"pushPoints({type(p).__name__})")
            vecs.append(Vector(self.plane.to_world(p)))
        return self.newObject(vecs)

    def center(self, x: float, y: float) -> Workplane:
        new_origin = self.plane.to_world((x, y))
        n = self.newObject([Vector(new_origin)])
        n.plane.origin = new_origin
        return n

    def moveTo(self, x: float = 0, y: float = 0) -> Workplane:  # noqa: N802
        return self.newObject([Vector(self.plane.to_world((x, y, 0.0)))])

    def move(self, xDist: float = 0, yDist: float = 0) -> Workplane:  # noqa: N803
        obj = self.objects[-1] if self.objects else Vector(self.plane.origin)
        if isinstance(obj, Vector):
            p = obj.v
        elif isinstance(obj, Vertex):
            p = obj.p
        elif isinstance(obj, Edge):
            p = obj.b
        else:
            raise NotSupported(f"move from {type(obj).__name__}")
        local = self.plane.to_local(p) + np.array([xDist, yDist, 0.0])
        return self.newObject([Vector(self.plane.to_world(local))])

    def rarray(self, xSpacing: float, ySpacing: float, xCount: int, yCount: int,  # noqa: N803
               center: Any = True) -> Workplane:
        if (xSpacing <= 0 and ySpacing <= 0) or xCount < 1 or yCount < 1:
            raise ValueError("Spacing and count must be > 0 in at least one direction")
        if isinstance(center, bool):
            center = (center, center)
        off = np.zeros(2)
        if center[0]:
            off[0] = -xSpacing * (xCount - 1) * 0.5
        if center[1]:
            off[1] = -ySpacing * (yCount - 1) * 0.5
        pts = [(xSpacing * i + off[0], ySpacing * j + off[1]) for i in range(xCount) for j in range(yCount)]
        return self.pushPoints(pts)

    def transformed(self, rotate: Any = (0, 0, 0), offset: Any = (0, 0, 0)) -> Workplane:
        p = self.plane.rotated(rotate)
        p.origin = self.plane.to_world(offset)
        ns = self.newObject([Vector(p.origin)])
        ns.plane = p
        return ns

    # -- workplanes -------------------------------------------------------------
    def workplane(self, offset: float = 0.0, invert: bool = False, centerOption: str = "ProjectedOrigin",  # noqa: N803
                  origin: Any = None) -> Workplane:
        if centerOption not in ("CenterOfMass", "ProjectedOrigin"):
            raise NotSupported(f"workplane(centerOption={centerOption!r})")
        if any(isinstance(o, SolidEdge) for o in self.objects):
            raise NotSupported("workplane on selected edges of a solid")

        def xdir(normal: np.ndarray) -> np.ndarray:
            xd = np.cross(np.array([0.0, 0.0, 1.0]), normal)
            return xd if np.linalg.norm(xd) >= CTX_TOL else np.array([1.0, 0.0, 0.0])

        if len(self.objects) > 1:
            faces = [o for o in self.objects if isinstance(o, Face)]
            if len(faces) < len(self.objects) or not all(f.kind == "plane" for f in faces):
                raise ValueError("If multiple objects selected, they all must be planar faces.")
            f0 = faces[0]
            for f in faces[1:]:
                if not (np.any(np.abs(f0.normal - f.normal) < CTX_TOL)
                        and abs(f0.normal @ (f0.centre - f.centre)) < CTX_TOL):
                    raise ValueError("Selected faces must be co-planar.")
            w = np.array([f.area for f in faces])
            center = (np.array([f.centre for f in faces]) * w[:, None]).sum(axis=0) / w.sum()
            normal = f0.normal.copy()
            xd = xdir(normal)
        else:
            obj = self.val()
            if isinstance(obj, Face):
                if obj.kind != "plane":
                    raise NotSupported("workplane on a curved face")
                center, normal = obj.centre.copy(), obj.normal.copy()
                xd = xdir(normal)
            elif isinstance(obj, (Shape, Vector)):
                center = obj.Center().v.copy()
                pv = _parent_face(self.parent.objects) if self.parent else None
                if isinstance(pv, Face):
                    if pv.kind != "plane":
                        raise NotSupported("workplane on a curved face")
                    normal = pv.normal.copy()
                    xd = xdir(normal)
                else:
                    normal, xd = self.plane.zDir.copy(), self.plane.xDir.copy()
            else:
                raise ValueError("Needs a face or a vertex or point on a work plane")
        if centerOption == "ProjectedOrigin":
            orig = self.plane.origin if origin is None else _vec(origin)
            center = _project_to_plane(orig, center, _unit(normal))
        if invert:
            normal = -normal
        s = Workplane(Plane(center + _unit(normal) * offset, xd, normal))
        s.parent = self
        s.ctx = self.ctx
        return s

    def copyWorkplane(self, obj: Workplane) -> Workplane:  # noqa: N802
        out = Workplane.__new__(Workplane)
        out.plane, out.objects, out.parent, out.ctx = obj.plane.copy(), obj.objects.copy(), self, self.ctx
        return out

    # -- selection --------------------------------------------------------------
    def faces(self, selector: Any = None, tag: Any = None) -> Workplane:
        src = self._get_tagged(tag) if tag else self
        faces: list[Face] = []
        for o in src.objects:
            if isinstance(o, Solid):
                faces.extend(o.Faces())
            elif isinstance(o, Face):
                faces.append(o)
        if selector is not None:
            if not isinstance(selector, str):
                raise NotSupported("selector object")
            faces = _select_faces(faces, selector)
        SELECTIONS.append(f"faces({selector!r}): " + ";".join(
            f"{f.kind}@" + ",".join(f"{(round(float(c), 3) + 0.0) or 0.0:.3f}" for c in f.centre[:3])
            for f in faces))
        return self.newObject(_Stack(faces, unordered_kind="faces") if len(faces) > 1 else faces)

    def vertices(self, selector: Any = None, tag: Any = None) -> Workplane:
        if selector is not None:
            raise NotSupported("vertices(selector)")
        src = self._get_tagged(tag) if tag else self
        out: list[Vertex] = []
        for o in src.objects:
            if isinstance(o, Wire):
                for v in o.Vertices():
                    if not any(np.allclose(v.p, q.p, rtol=0.0, atol=1e-9) for q in out):  # absolute: 1e-9 mm
                        out.append(v)
            elif isinstance(o, (Solid, Face, Edge, SolidEdge)):
                raise NotSupported("vertices of a face, solid or edge")
        return self.newObject(_like(src.objects, out))

    def edges(self, selector: Any = None, tag: Any = None) -> Workplane:
        """CadQuery's edges(): the distinct edges of every solid and face on the stack (`_edges_of`), then the
        selector (`_select_edges`). OCCT's edge order is not reproduced: the result refuses positional picks."""
        src = self._get_tagged(tag) if tag else self
        found: dict[Any, SolidEdge] = {}
        by_mesh: dict[int, list[SolidEdge]] = {}
        for o in src.objects:
            if isinstance(o, Solid):
                for e in o.Edges():
                    found.setdefault((id(e.owner), e.key), e)
            elif isinstance(o, Face):
                if o.mesh is None or o.owner is None:
                    raise NotSupported("edges of a face without its solid")
                if id(o.mesh) not in by_mesh:
                    by_mesh[id(o.mesh)] = _edges_of(o.mesh)
                    for e in by_mesh[id(o.mesh)]:
                        e.owner = o.owner
                for e in by_mesh[id(o.mesh)]:
                    if o.index in e.faces:
                        found.setdefault((id(o.owner), e.key), e)
            elif isinstance(o, SolidEdge):
                if o.owner is None:
                    raise NotSupported("an edge without its solid")
                found.setdefault((id(o.owner), o.key), o)
            else:
                raise NotSupported(f"edges of a {type(o).__name__}")
        shapes: dict[Any, int] = {}
        for _, key in found:
            shapes[key] = shapes.get(key, 0) + 1
        if any(n > 1 for n in shapes.values()):
            # OCCT shares the edges a boolean leaves untouched with its input (a box and the box with a hole: 15
            # edges, measured 5 December 2026), but not those of a shape built again: the twin cannot tell which.
            raise NotSupported("edges of two shapes on the stack that coincide (OCCT may share them)")
        edges = list(found.values())
        if selector is not None:
            if not isinstance(selector, str):
                raise NotSupported("selector object")
            edges = _select_edges(edges, selector)
        SELECTIONS.append(f"edges({selector!r}): " + ";".join(sorted(
            f"{e.kind}@" + ",".join(f"{(round(float(c), 3) + 0.0) or 0.0:.3f}" for c in e.centre[:3])
            for e in edges)))
        return self.newObject(_Stack(edges, unordered_kind="edges"))

    # -- 2D ---------------------------------------------------------------------
    def _wires(self, loop: Loop, construction: bool) -> Workplane:
        """eachpoint for a wire: one copy per stack point, in the plane's axes (`useLocalCoordinates`)."""
        out = []
        pts = self._points()
        for p in pts:
            local = self.plane.to_local(p)
            if abs(local[2]) > 1e-9:
                raise NotSupported("wire off the workplane")
            if loop.kind == "circle":
                cx, cy, r = loop.data
                moved = Loop("circle", (cx + local[0], cy + local[1], r))
            else:
                moved = Loop("poly", [(x + local[0], y + local[1]) for x, y in loop.data])
            w = Wire(self.plane.copy(), moved, construction)
            if not construction:
                self.ctx.pending.append(w)
            out.append(w)
        return self.newObject(_like(pts, out))

    def rect(self, xLen: float, yLen: float, centered: Any = True, forConstruction: bool = False) -> Workplane:  # noqa: N803
        if isinstance(centered, bool):
            centered = (centered, centered)
        ox = 0.0 if centered[0] else xLen / 2
        oy = 0.0 if centered[1] else yLen / 2
        pts = [(-xLen / 2 + ox, -yLen / 2 + oy), (xLen / 2 + ox, -yLen / 2 + oy), (xLen / 2 + ox, yLen / 2 + oy),
               (-xLen / 2 + ox, yLen / 2 + oy)]
        return self._wires(Loop("poly", pts), bool(forConstruction))

    def circle(self, radius: float, forConstruction: bool = False) -> Workplane:  # noqa: N803
        return self._wires(Loop("circle", (0.0, 0.0, float(radius))), bool(forConstruction))

    def polygon(self, nSides: int, diameter: float, forConstruction: bool = False,  # noqa: N803
                circumscribed: bool = False) -> Workplane:
        """A regular polygon whose vertices sit on the circle of `diameter` (on its sides when circumscribed),
        with CadQuery's own arithmetic (angle * i), one copy per stack point. Its sides are planes in both
        engines, so it is not meshed by level. CadQuery passes nSides + 1 points, the last 1e-16 r from the
        first; OCCT merges the two, the twin keeps nSides."""
        if not isinstance(nSides, int) or isinstance(nSides, bool) or nSides < 3:  # CadQuery: range(nSides + 1)
            raise NotSupported("polygon with fewer than 3 sides or a count that is not an int")
        angle = 2.0 * math.pi / nSides
        radius = diameter / 2.0
        if circumscribed:
            radius /= math.cos(angle / 2.0)
        if 2.0 * abs(radius) * math.sin(math.pi / nSides) <= REFUSE_GAP:
            # Measured 4 Dec 2026 (Codex review of loop/twin-coverage): OCCT merges sides of 3e-8 mm (100 become 25).
            raise NotSupported("polygon sides at most 1e-6 mm long (OCCT merges them)")
        pts = []
        for i in range(nSides + 1):
            o = angle * i
            if circumscribed:
                o += angle / 2.0
            pts.append((radius * math.cos(o), radius * math.sin(o)))
        if math.dist(pts[0], pts[-1]) > WELD_GAP:  # Codex review r2: polygon(6, 1e9) leaves OCCT's wire open
            raise NotSupported("a polygon whose seam OCCT may leave open (last point off the first)")
        return self._wires(Loop("poly", pts[:-1]), bool(forConstruction))

    # -- line outlines (pending edges, closed into a wire by close() or wire()) ---------------
    def _find_from_point(self, local: bool) -> np.ndarray:
        """CadQuery's _findFromPoint: the end of the last edge, or the last point, or the plane origin."""
        obj = self.objects[-1] if self.objects else Vector(self.plane.origin)
        if isinstance(obj, SolidEdge):
            raise NotSupported("a 2D call on a selected edge of a solid")
        if isinstance(obj, Edge):
            p = obj.b
        elif isinstance(obj, Vector):
            p = obj.v
        elif isinstance(obj, Vertex):
            p = obj.p
        else:
            raise ValueError(f"Cannot convert object type {type(obj)} to vector.")
        return self.plane.to_local(p) if local else p.copy()

    def _add_pending_edge(self, e: Edge) -> None:
        self.ctx.edges.append(e)
        if self.ctx.first_point is None:
            self.ctx.first_point = self.plane.to_local(e.a)

    def lineTo(self, x: float, y: float, forConstruction: bool = False) -> Workplane:  # noqa: N802, N803
        e = Edge(self._find_from_point(False), self.plane.to_world((x, y)))
        if not forConstruction:
            self._add_pending_edge(e)
        return self.newObject([e])

    def line(self, xDist: float, yDist: float, forConstruction: bool = False) -> Workplane:  # noqa: N803
        p = self._find_from_point(True)
        return self.lineTo(p[0] + xDist, yDist + p[1], forConstruction)

    def hLine(self, distance: float, forConstruction: bool = False) -> Workplane:  # noqa: N802, N803
        return self.line(distance, 0, forConstruction)

    def vLine(self, distance: float, forConstruction: bool = False) -> Workplane:  # noqa: N802, N803
        return self.line(0, distance, forConstruction)

    def hLineTo(self, xCoord: float, forConstruction: bool = False) -> Workplane:  # noqa: N802, N803
        p = self._find_from_point(True)
        return self.lineTo(xCoord, p[1], forConstruction)

    def vLineTo(self, yCoord: float, forConstruction: bool = False) -> Workplane:  # noqa: N802, N803
        p = self._find_from_point(True)
        return self.lineTo(p[0], yCoord, forConstruction)

    def polyline(self, listOfXYTuple: Any, forConstruction: bool = False,  # noqa: N803
                 includeCurrent: bool = False) -> Workplane:  # noqa: N803
        pts = list(listOfXYTuple)
        if includeCurrent:
            start = self._find_from_point(False)
        else:
            start, pts = self.plane.to_world(pts[0]), pts[1:]
        edges = []
        for t in pts:
            end = self.plane.to_world(t)
            edges.append(Edge(start, end))
            start = end
            if not forConstruction:
                self._add_pending_edge(edges[-1])
        return self.newObject(edges)

    def close(self) -> Workplane:
        end = self._find_from_point(True)
        if self.ctx.first_point is None:
            raise ValueError("No start point specified - cannot close")
        start = self.ctx.first_point
        gap = float(np.linalg.norm(end - start))
        if gap > CLOSE_EDGE:
            self.polyline([end, start])
        elif gap > _close_slack(self.plane.origin, end, start):
            raise NotSupported("a close() gap from 1e-12 to 1e-6 mm (OCCT closes it within its tolerance)")
        self.ctx.first_point = None
        return self.wire()

    def wire(self, forConstruction: bool = False) -> Workplane:  # noqa: N803
        """CadQuery's wire(): every pending edge into one wire (Wire.assembleEdges). Mirrored only for one
        simple chain in order on this workplane that closes within `_close_slack`; anything else is refused."""
        if not self.ctx.edges:
            return self
        edges, self.ctx.edges = self.ctx.edges, []
        slack = _close_slack(*(e.a for e in edges), *(e.b for e in edges), self.plane.origin)
        gap = 0.0  # every joint's gap, the closing one included (Codex review r2: internal joints bias too)
        for e, f in itertools.pairwise(edges):
            g = float(np.linalg.norm(e.b - f.a))
            if g > slack:
                raise NotSupported("edges that do not follow each other in one chain")
            gap += g
        g = float(np.linalg.norm(edges[-1].b - edges[0].a))
        if g > slack:
            raise NotSupported("an open wire")
        gap += g
        local = [self.plane.to_local(e.a) for e in edges] + [self.plane.to_local(e.b) for e in edges]
        if any(abs(p[2]) > slack for p in local):  # beyond round-off: real 3D geometry (Codex review r2)
            raise NotSupported("wire off the workplane")
        local = local[:len(edges)]
        xy = np.array([p[:2] for p in local], dtype=float)
        _refuse_self_contact(xy)
        if gap > 0.0:
            # OCCT closes the gap within its tolerance and its volume moves by about 0.04 to 0.06 x gap x
            # perimeter x height (two parts, 4 Dec 2026; Codex review of loop/twin-coverage): a known one-sided
            # bias (P27), refused when it could reach FILL_SHARE of the volume (the tolerance is 1e-9 x volume).
            perimeter = float(np.linalg.norm(np.roll(xy, -1, axis=0) - xy, axis=1).sum())
            if gap * perimeter > FILL_SHARE * _outline_area(xy):
                raise NotSupported("gaps in an outline whose volume bias could reach the tolerance (a thin outline)")
        w = Wire(self.plane.copy(), Loop("poly", [(float(p[0]), float(p[1])) for p in xy]),
                 bool(forConstruction))
        if not forConstruction:
            self.ctx.pending.append(w)
        return self.newObject([o for o in self.objects if not isinstance(o, Edge)] + [w])

    def _pending_faces(self) -> tuple[Plane, list[Loop]]:
        """CadQuery's wiresToFaces on the pending wires, as an even-odd region. Refused unless every pair of
        outlines is disjoint or nested (OCCT's ShapeFix decides crossing outlines) and the first outline
        contains every nested one."""
        if any(isinstance(o, (Face,)) for o in self.objects):
            raise NotSupported("extrude of selected faces")
        wires = self.ctx.pending
        self.ctx.pending = []
        if not wires:
            raise ValueError("No pending wires present")
        plane = wires[0].plane
        for w in wires[1:]:
            if not (np.allclose(w.plane.zDir, plane.zDir, atol=1e-12)
                    and abs((w.plane.origin - plane.origin) @ plane.zDir) < 1e-9):
                raise NotSupported("pending wires on different planes")
        loops = []
        for w in wires:
            pts_world = [w.plane.to_world((x, y, 0.0)) for x, y in w.loop.points(64)]
            if w.loop.kind == "circle":
                c = plane.to_local(w.plane.to_world((w.loop.data[0], w.loop.data[1], 0.0)))
                x = np.linalg.solve(plane.rot, w.plane.xDir)  # the wire's seam (its plane's x) in this frame
                x = _unit(np.array([x[0], x[1], 0.0]))
                loops.append(Loop("circle", (c[0], c[1], w.loop.data[2]), seam=tuple(float(v) for v in x)))
            else:
                loops.append(Loop("poly", [tuple(plane.to_local(p)[:2]) for p in pts_world]))
        _check_nesting(loops)
        return plane, loops

    # -- solids -----------------------------------------------------------------
    def _combine(self, made: list[Solid], combine: Any) -> Workplane:
        """_combineWithBase(mode=combine, clean=True)."""
        if combine in (True, "a"):
            obj = _compound(made)
            base = self._find_solid(required=False)
            r = base._fuse(obj) if base is not None else _compound_fuse(obj)
            return self.newObject([r])
        if combine in ("cut", "s"):
            obj = _compound(made)
            base = self._find_solid(required=False)
            return self.newObject([base._cut(obj) if base is not None else obj])
        if combine is False:
            return self.newObject(made)
        raise NotSupported(f"combine={combine!r}")

    def box(self, length: float, width: float, height: float, centered: Any = True, combine: Any = True,
            clean: bool = True) -> Workplane:
        if clean is not True:
            raise NotSupported("box(clean=False)")
        if isinstance(centered, bool):
            centered = (centered, centered, centered)
        off = [-length / 2 if centered[0] else 0.0, -width / 2 if centered[1] else 0.0,
               -height / 2 if centered[2] else 0.0]
        x0, x1 = sorted((off[0], off[0] + length))
        y0, y1 = sorted((off[1], off[1] + width))
        z0, z1 = sorted((off[2], off[2] + height))
        local = _prism([Loop("poly", [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])], z0, z1, SEGMENTS)
        pts = self._points()
        made = _like(pts, [Solid([_placed(local, self.plane, p)]) for p in pts])
        return self._combine(made, combine)

    def cylinder(self, height: float, radius: float, direct: Any = (0, 0, 1), angle: float = 360,
                 centered: Any = True, combine: Any = True, clean: bool = True) -> Workplane:
        """CadQuery 2.8: Solid.makeCylinder(radius, height, offset, +Z, angle), turned by
        Plane(origin 0, normal=direct).location, then one copy per stack point in the plane's axes. The centring
        offset is applied before the turn, so it follows the plane's x direction (`_ax3_xdir`)."""
        if clean is not True:
            raise NotSupported("cylinder(clean=False)")
        if angle != 360:
            raise NotSupported("cylinder(angle) other than 360")
        if not (height > REFUSE_GAP and radius > REFUSE_GAP):
            # Measured 4 Dec 2026 (Codex review of loop/twin-coverage): OCCT gives 2/3 of the volume at h = 1e-7 and an
            # invalid solid at r = 1e-7; exact from 5e-7.
            raise NotSupported("cylinder with a height or radius at most 1e-6 mm")
        if isinstance(centered, bool):
            centered = (centered, centered, centered)
        ox = float(radius) if not centered[0] else 0.0
        oy = float(radius) if not centered[1] else 0.0
        oz = -height / 2 if centered[2] else 0.0
        local = _prism([Loop("circle", (ox, oy, float(radius)))], oz, oz + height, SEGMENTS)
        d = _vec(direct)
        if np.linalg.norm(d) == 0.0:
            raise ValueError("normal should be non null")
        z = _unit(d)
        if not np.array_equal(z, np.array([0.0, 0.0, 1.0])):
            x = _ax3_xdir(z)
            local = local.transform(np.column_stack([x, _unit(np.cross(z, x)), z, np.zeros(3)]))
        pts = self._points()
        made = _like(pts, [Solid([_placed(local, self.plane, p)]) for p in pts])
        return self._combine(made, combine)

    def extrude(self, until: Any, combine: Any = True, clean: bool = True, both: bool = False,
                taper: Any = None) -> Workplane:
        if taper or clean is not True or not isinstance(until, (int, float)) or isinstance(until, bool):
            raise NotSupported("extrude(until/taper/clean)")
        if combine in ("cut", "s"):
            return self.cutBlind(until, clean, both)
        r = self._extruded(float(until), both)
        return self._combine([r], combine)

    def _extruded(self, distance: float, both: bool, for_cut: bool = False) -> Solid:
        plane, loops = self._pending_faces()
        if not np.allclose(self.plane.zDir, plane.zDir, atol=1e-9):
            raise NotSupported("extrusion direction differs from the profile's plane")
        if (both or not for_cut) and _has_disjoint_outlines(loops):
            # CadQuery extrudes each profile on its own (and fuses both directions per profile).
            raise NotSupported("several disjoint profiles in one extrude")
        local = _prism(loops, 0.0, distance, SEGMENTS)
        s1 = Solid([_placed(local, plane, plane.origin)])
        if not both:
            return s1
        s2 = Solid([_placed(_prism(loops, 0.0, -distance, SEGMENTS, apart=not for_cut), plane, plane.origin)])
        return s1._bool("fuse", [s2], halves=True)  # CadQuery: s1.fuse(s2, glue=True), one _bool_op call

    def cutBlind(self, until: Any, clean: bool = True, both: bool = False, taper: Any = None) -> Workplane:  # noqa: N802
        if taper or clean is not True or not isinstance(until, (int, float)) or isinstance(until, bool):
            raise NotSupported("cutBlind(until/taper/clean)")
        if not isinstance(both, bool):
            raise NotSupported("cutBlind legacy positional taper")
        to_cut = self._extruded(float(until), both, for_cut=True)
        return self.newObject([self.findSolid()._cut(to_cut)])

    def cutThruAll(self, clean: bool = True, taper: float = 0) -> Workplane:  # noqa: N802
        if taper or clean is not True:
            raise NotSupported("cutThruAll(taper/clean)")
        solid = self.findSolid()
        plane, loops = self._pending_faces()
        m = solid.manifold("cutThruAll")
        lo, hi = np.array(m.bounding_box()[:3]), np.array(m.bounding_box()[3:])
        reach = float(np.linalg.norm(hi - lo)) + float(np.linalg.norm(plane.origin - (lo + hi) / 2)) + 1.0
        tool = _placed(_prism(loops, -reach, reach, SEGMENTS), plane, plane.origin)
        _note_coaxial([[m], [tool]])
        r = m - tool
        LOG.append({"kind": "dprism", "va": solid.Volume(), "vr": r.volume(), "solids": _solid_count([r])})
        groups = _weld_groups(r)
        _refuse_close(groups, "cutThruAll result")
        return self.newObject([Solid([r] if len(groups) <= 1 else [_joined(g) for g in groups],
                                     ordered=len(groups) <= 1)])

    def chamfer(self, length: float, length2: Any = None) -> Workplane:
        """CadQuery 2.8's chamfer: the edges on the stack (`edges()`), of the solid findSolid gives, one length;
        the result is not cleaned (as CadQuery), and OCCT's chamfer leaves no faces to unify (measured: 10 faces
        and 20 edges after the >Z loop of a box, 7 December 2026)."""
        if length2 is not None:
            raise NotSupported("a chamfer with two lengths")
        if isinstance(length, bool) or not isinstance(length, (int, float)):
            raise NotSupported("a chamfer length that is not a number")
        solid = self.findSolid()
        edges = self.edges().vals()
        if len(edges) < 1:
            raise ValueError("Chamfer requires that edges be selected")
        if not -CHAMFER_REACH <= length <= CHAMFER_REACH:  # before float(): 10 ** 400 overflows it (Codex r3 row 3)
            raise NotSupported("a chamfer length over 1e6 mm")
        return self.newObject([solid._chamfer(float(length), edges)])

    def fillet(self, radius: float) -> Workplane:
        """CadQuery 2.8's fillet: the edges on the stack (`edges()`), of the solid findSolid gives, one radius,
        then `clean()` (the twin's faces are merged by surface already, and no face or edge query is answered
        after a fillet)."""
        if isinstance(radius, bool) or not isinstance(radius, (int, float)):
            raise NotSupported("a fillet radius that is not a number")
        solid = self.findSolid()
        edges = self.edges().vals()
        if len(edges) < 1:
            raise ValueError("Fillets requires that edges be selected")
        if not -CHAMFER_REACH <= radius <= CHAMFER_REACH:  # before float(), as chamfer (10 ** 400)
            raise NotSupported("a fillet radius over 1e6 mm")
        return self.newObject([solid._fillet(float(radius), edges)])

    def hole(self, diameter: float, depth: Any = None, clean: bool = True) -> Workplane:
        if clean is not True:
            raise NotSupported("hole(clean=False)")
        solid = self.findSolid()
        if depth is None:
            m = solid.manifold("hole")
            bb = m.bounding_box()
            depth = float(np.linalg.norm(np.array(bb[3:]) - np.array(bb[:3])))
        local = _prism([Loop("circle", (0.0, 0.0, diameter / 2.0))], -float(depth), 0.0, SEGMENTS,
                       seam=(-1.0, 0.0, 0.0))  # makeCylinder along local -Z: gp_Ax2 x direction -X
        tools = [Solid([_placed(local, self.plane, p)]) for p in self._points()]
        return self.newObject([solid._cut(*tools)])

    def translate(self, vec: Any) -> Workplane:
        if any(not isinstance(o, Solid) for o in self.objects):
            raise NotSupported("translate of a selection that is not solids")
        moved = [o.translate(vec) for o in self.objects]
        kind = _unordered_kind(self.objects)
        return self.newObject(_Stack(moved, unordered_kind=kind) if kind is not None else moved)

    def union(self, toUnion: Any = None, clean: bool = True, glue: bool = False, tol: Any = None) -> Workplane:  # noqa: N803
        if clean is not True or glue or tol:
            raise NotSupported("union(clean/glue/tol)")
        if isinstance(toUnion, Workplane):
            new = toUnion.solids().vals()
            if len(new) < 1:
                raise ValueError("Workplane object must have at least one solid on the stack to union!")
            self._merge_tags(toUnion)
        elif isinstance(toUnion, Solid):
            new = [toUnion]
        elif toUnion is None:
            new = []
        else:
            raise ValueError(f"Cannot union type '{type(toUnion)}'")
        base = self._find_solid(required=False)
        if base is not None and not new and len(base.parts) == 1:
            r = base  # CadQuery returns the single solid without a _bool_op call
        elif base is not None:
            r = base._fuse(*new)
        elif len(new) > 1:
            r = new[0]._fuse(*new[1:])
        else:
            r = new[0]
        return self.newObject([r.clean()])  # clean=True on every path, the fast ones too (Codex r3)

    def cut(self, toCut: Any, clean: bool = True, tol: Any = None) -> Workplane:  # noqa: N803
        if clean is not True or tol:
            raise NotSupported("cut(clean/tol)")
        base = self.findSolid()
        if isinstance(toCut, Workplane):
            tools = [o for o in toCut.vals() if isinstance(o, Shape)]
            if not all(isinstance(t, Solid) for t in tools):
                raise NotSupported("cut by a non-solid")
            self._merge_tags(toCut)
        elif isinstance(toCut, Solid):
            tools = [toCut]
        else:
            raise ValueError(f"Cannot cut type '{type(toCut)}'")
        return self.newObject([base._cut(*tools)])


def _has_disjoint_outlines(loops: list[Loop]) -> bool:
    """True when some outline lies outside the first one (a second profile, not a hole)."""
    if len(loops) < 2:
        return False
    m3 = _mf()
    secs = [m3.CrossSection([[(float(x), float(y)) for x, y in lp.points(256)]], m3.FillRule.NonZero)
            for lp in loops]
    return any((secs[0] ^ s).area() <= 1e-12 * min(secs[0].area(), s.area()) for s in secs[1:])


def _check_nesting(loops: list[Loop]) -> None:
    """Refuse outlines whose boundaries cross or touch, and nesting OCCT's ShapeFix might resolve otherwise."""
    m3 = _mf()
    n = 1024
    secs = [m3.CrossSection([[(float(x), float(y)) for x, y in lp.points(n)]], m3.FillRule.NonZero) for lp in loops]
    areas = [s.area() for s in secs]
    for i in range(len(loops)):
        for j in range(i + 1, len(loops)):
            inter = (secs[i] ^ secs[j]).area()
            small = min(areas[i], areas[j])
            if inter <= 1e-12 * small:
                if (secs[i] + secs[j]).area() < areas[i] + areas[j] - 1e-9 * small:
                    raise NotSupported("outlines touch")
                grown = secs[i].offset(1e-3, m3.JoinType.Round)  # polygon sagitta at 1024 segments is below this
                if (grown ^ secs[j]).area() > 0.0:
                    raise NotSupported("outlines touch")
                continue
            if abs(inter - small) > 1e-9 * small:
                raise NotSupported("outlines cross")
            if i != 0:
                raise NotSupported("nesting not under the first outline")


class Location:
    def __init__(self, *args: Any) -> None:
        raise NotSupported("Location")
