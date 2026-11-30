"""Construction code for the hunt cases and the part controls of the kernel defect suite.

Vendored, read-only, from occt-hunt commit cfad5330fc3b43a5aff9d3397733fcd8bd14b3a8
(D:/10_PROJECTS/cad-engineering/occt-hunt). Only the OCC construction of the
configurations the suite runs is kept; the sweeps, variants and signed distance
functions are not.

- `hunt_port_profile` and `hunt_port`: repro/case1_touching_port_chamfers.py and
  repro/case2_cross_drilling_not_opened.py, function `port`.
- `build_hunt1`, `build_hunt2`, `build_hunt3`: the `run` function of the three repro
  scripts, one observed operation per CadQuery call (`Workplane.cut` and `union` are
  a boolean followed by `clean()`; `Workplane.fillet` is a fillet followed by `clean()`).
- `port_profile`, `revolve_profile_occ`, `cylinder_occ`, `box_occ`: parts/common.py.
- `build_manifold`, `build_pump_housing`, `build_bracket`: parts/manifold.py,
  parts/pump_housing.py, parts/bracket.py, `build` with `NOMINAL` parameters. Their
  `Ops` ran booleans as CadQuery does (with `clean()`) and fillets and shells without it.

The cross-bore parts are not from occt-hunt. They were rebuilt on 30 November 2026
from the names of six throwaway probe parts whose scripts were deleted (the
diagnosis of `_boundary_consistent`); see `cross_bore` for the definitions.

Plain Python at import: no CadQuery, OCP or numpy, so the truth code can import the
profiles without importing a kernel. Every builder takes `ops`, an object with
`cut`, `fuse`, `fillet` and `shell` methods that run and observe one kernel call.

This is a module of `scripts/kernel_defect_suite.py`, not a script: it has no command
line. `scripts/test_kernel_defect_suite.py` covers it (blocking CI step): the profiles
by hand, every truth built on them, and each builder run end to end in a child process
on its correct configuration.
"""

from __future__ import annotations

import math
from typing import Any

HUNT_COMMIT = "cfad5330fc3b43a5aff9d3397733fcd8bd14b3a8"
TAN59 = math.tan(math.radians(59))  # 118 degree drill point: half angle 59 degrees

Profile = list[tuple[float, float]]  # (rho, s): radius, and depth below the entry face


# --------------------------------------------------------------------------
# Drilling profiles (plain Python)
# --------------------------------------------------------------------------

def hunt_port_profile(bore_d: float, depth: float, cb_d: float, cb_h: float, ch: float,
                      point: bool = True, margin: float = 2.0) -> Profile:
    """Repro scripts' `port` profile: entry chamfer, spot face, bore, drill point (s = 0 at the face)."""
    rb, rc = bore_d / 2, cb_d / 2
    return [(0.0, -margin), (rc + ch + margin, -margin), (rc, ch), (rc, cb_h), (rb, cb_h), (rb, depth),
            (0.0, depth + (rb / TAN59 if point else 0.0))]


def port_profile(bore_d: float, bore_depth: float, cb_d: float = 0.0, cb_depth: float = 0.0,
                 chamfer: float = 0.0, margin: float = 2.0, point: bool = True) -> Profile:
    """parts/common.py `port_profile`: the manifold's drilling profile."""
    rb = bore_d / 2
    r_mouth = cb_d / 2 if cb_d > 0 else rb
    pts = [(0.0, -margin)]
    if chamfer > 0:
        pts.append((r_mouth + chamfer + margin, -margin))
        pts.append((r_mouth, chamfer))
    else:
        pts.append((r_mouth, -margin))
    if cb_d > 0:
        pts.append((r_mouth, cb_depth))
        pts.append((rb, cb_depth))
    pts.append((rb, bore_depth))
    pts.append((0.0, bore_depth + (rb / TAN59 if point else 0.0)))
    return pts


# Hunt case 1 (repro/case1_touching_port_chamfers.py): manifold block 80 x 60 x 50, top face z = 50.
HUNT1_BLOCK = (80.0, 60.0, 50.0)
HUNT1_T_CB_NOMINAL, HUNT1_T_CB_BAD = 18.0, 18.0000015


def hunt1_steps(t_cb_d: float) -> list[tuple[str, tuple[float, float, float], tuple[float, float, float], Profile]]:
    """(name, origin, drill direction, profile) of the five cuts, in order."""
    return [
        ("P port", (-22.0, 8.0, 50.0), (0.0, 0.0, -1.0), hunt_port_profile(10, 34, 18, 2.5, 1.0)),
        ("T port", (22.0, 8.0, 50.0), (0.0, 0.0, -1.0), hunt_port_profile(10, 44, t_cb_d, 2.5, 1.0)),
        ("cartridge R", (0.0, 8.0, 50.0), (0.0, 0.0, -1.0), hunt_port_profile(16, 30, 22, 3.0, 1.0)),
        ("crossover CR", (40.0, 8.0, 40.0), (-1.0, 0.0, 0.0), hunt_port_profile(6, 40, 10, 1.5, 0.5)),
        ("mount hole M3", (32.0, 22.0, 50.0), (0.0, 0.0, -1.0),
         hunt_port_profile(6.6, 51, 11, 6.5, 0.0, point=False)),
    ]


# Hunt case 2 (repro/case2_cross_drilling_not_opened.py): same block, P from the top, A from the front to P's axis.
HUNT2_A_NOMINAL, HUNT2_A_BAD = 10.0, 10.000001


def hunt2_steps(a_d: float) -> list[tuple[str, tuple[float, float, float], tuple[float, float, float], Profile]]:
    return [
        ("P port", (-22.0, 8.0, 50.0), (0.0, 0.0, -1.0), hunt_port_profile(10.0, 34, 18, 2.5, 1.0)),
        ("A port", (-22.0, -30.0, 30.0), (0.0, 1.0, 0.0), hunt_port_profile(a_d, 38, 14, 2.0, 0.8)),
    ]


# Hunt case 3 (repro/case3_bolt_holes_grazing_flange_fillet.py): pump body d90 x 70, flange ring d130/d82 x 10,
# R4 fillet in the flange-to-body corner, six d9 bolt holes on the pitch circle.
HUNT3_PCD_NOMINAL, HUNT3_PCD_BAD = 53.5, 53.499
HUNT3_BODY_R, HUNT3_BODY_H, HUNT3_RING_RO, HUNT3_RING_RI, HUNT3_RING_H = 45.0, 70.0, 65.0, 41.0, 10.0
HUNT3_FILLET_R, HUNT3_HOLE_R = 4.0, 4.5


def hunt3_hole_centres(pcd_r: float, n: int) -> list[tuple[float, float]]:
    return [(pcd_r * math.cos(math.radians(30 + 60 * k)), pcd_r * math.sin(math.radians(30 + 60 * k)))
            for k in range(n)]


# --------------------------------------------------------------------------
# Kernel builders (CadQuery and OCP imported inside)
# --------------------------------------------------------------------------

def hunt_port(origin: tuple[float, float, float], direction: tuple[float, float, float], profile: Profile) -> Any:
    """Repro scripts' `port`: the profile revolved about the drill axis, through CadQuery."""
    import cadquery as cq

    w = cq.Vector(*direction).normalized()
    helper = cq.Vector(1, 0, 0) if abs(w.x) < 0.9 else cq.Vector(0, 1, 0)
    u = helper.cross(w).normalized()
    plane = cq.Plane(origin=origin, xDir=u, normal=u.cross(w))
    return cq.Workplane(plane).polyline(profile).close().revolve(360, (0, 0, 0), (0, 1, 0)).val().wrapped


def _hunt_block() -> Any:
    import cadquery as cq

    lx, ly, lz = HUNT1_BLOCK
    return cq.Workplane("XY").box(lx, ly, lz, centered=(True, True, False)).val().wrapped


def build_hunt1(ops: Any, t_cb_d: float, upto: str) -> Any:
    """Case 1 up to and including the cut named `upto`."""
    shape = _hunt_block()
    for name, origin, direction, profile in hunt1_steps(t_cb_d):
        shape = ops.cut(shape, hunt_port(origin, direction, profile), f"cut {name}")
        if name == upto:
            return shape
    raise ValueError(upto)


def build_hunt2(ops: Any, a_d: float) -> Any:
    shape = _hunt_block()
    for name, origin, direction, profile in hunt2_steps(a_d):
        shape = ops.cut(shape, hunt_port(origin, direction, profile), f"cut {name}")
    return shape


def build_hunt3(ops: Any, pcd_r: float, holes: int) -> Any:
    import cadquery as cq

    body = cq.Workplane("XY").circle(HUNT3_BODY_R).extrude(HUNT3_BODY_H).val().wrapped
    ring = cq.Workplane("XY").circle(HUNT3_RING_RO).circle(HUNT3_RING_RI).extrude(HUNT3_RING_H).val().wrapped
    part = ops.fuse(body, ring, "union flange ring")
    # As the repro: boundingbox=True selects only the r45 corner circle, not the r65 flange rim.
    edges = (cq.Workplane("XY").add(cq.Shape.cast(part))
             .edges(cq.selectors.BoxSelector((-46, -46, 9.9), (46, 46, 10.1), boundingbox=True)).vals())
    part = ops.fillet(part, HUNT3_FILLET_R, [e.wrapped for e in edges], "fillet flange corner", clean=True)
    for k, (x, y) in enumerate(hunt3_hole_centres(pcd_r, holes)):
        hole = (cq.Workplane("XY").workplane(offset=-1).center(x, y).circle(HUNT3_HOLE_R).extrude(12)
                .val().wrapped)
        part = ops.cut(part, hole, f"cut bolt hole {k + 1}")
    return part


def _frame(axis: tuple[float, float, float]) -> tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]:
    """parts/common.py `frame`: orthonormal (u, v, w) with w along `axis`."""
    n = math.sqrt(sum(c * c for c in axis))
    w = tuple(c / n for c in axis)
    helper = (1.0, 0.0, 0.0) if abs(w[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = (helper[1] * w[2] - helper[2] * w[1], helper[2] * w[0] - helper[0] * w[2], helper[0] * w[1] - helper[1] * w[0])
    nu = math.sqrt(sum(c * c for c in u))
    u = tuple(c / nu for c in u)
    v = (w[1] * u[2] - w[2] * u[1], w[2] * u[0] - w[0] * u[2], w[0] * u[1] - w[1] * u[0])
    return u, v, w


def revolve_profile_occ(profile: Profile, origin: tuple[float, float, float],
                        axis: tuple[float, float, float]) -> Any:
    """parts/common.py: OCCT solid of revolution of a (rho, s) profile about `axis` through `origin`."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt

    u, _, w = _frame(axis)
    poly = BRepBuilderAPI_MakePolygon()
    for rho, s in profile:
        poly.Add(gp_Pnt(*(origin[i] + u[i] * rho + w[i] * s for i in range(3))))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(*origin), gp_Dir(*w)), 2 * math.pi).Shape()


def cylinder_occ(origin: tuple[float, float, float], axis: tuple[float, float, float], radius: float,
                 length: float) -> Any:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    u, _, w = _frame(axis)
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*map(float, origin)), gp_Dir(*w), gp_Dir(*u)),
                                    float(radius), float(length)).Shape()


def box_occ(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> Any:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    return BRepPrimAPI_MakeBox(gp_Pnt(*map(float, lo)), gp_Pnt(*map(float, hi))).Shape()


# --------------------------------------------------------------------------
# Cross-bore parts (rebuilt from the probe names; truth in kernel_defect_suite.py)
# --------------------------------------------------------------------------

CROSS_BORE: dict[str, dict[str, Any]] = {
    # half sizes of the block centred on the origin; bore A d10 along `a_axis` through the block;
    # bore B through the block (or blind to A's axis) along `b_axis`, its axis offset by `b_offset` along z.
    "xb_p1": dict(half=(30.0, 30.0, 20.0), a_axis="x", b_d=8.0, b_axis=(0.0, 1.0, 0.0), b_offset=0.0, blind=False,
                  text="d10 bore along x crossed by a d8 bore along y, axes intersecting"),
    "xb_p2": dict(half=(30.0, 30.0, 20.0), a_axis="x", b_d=10.0, b_axis=(0.0, 1.0, 0.0), b_offset=0.0, blind=False,
                  text="d10 bore along x crossed by an equal d10 bore along y"),
    "xb_p3": dict(half=(30.0, 30.0, 20.0), a_axis="x", b_d=6.0, b_axis=(0.0, 1.0, 0.0), b_offset=2.0, blind=False,
                  text="d10 bore along x crossed by a d6 bore along y whose axis is 2 mm above: "
                       "the d6 wall touches the d10 wall at one point (2 + 3 = 5)"),
    "xb_p4": dict(half=(30.0, 30.0, 20.0), a_axis="z", b_d=8.0, b_axis=(math.sqrt(0.5), 0.0, math.sqrt(0.5)),
                  b_offset=0.0, blind=False,
                  text="d10 bore along z crossed at 45 degrees by a d8 bore in the xz plane"),
    "xb_p5": dict(half=(30.0, 30.0, 20.0), a_axis="z", b_d=6.0, b_axis=(1.0, 0.0, 0.0), b_offset=0.0, blind=True,
                  text="d10 bore along z, blind flat-bottom d6 tee from the x = +30 face to the d10 axis"),
    "xb_p6": dict(half=(30.0, 30.0, 25.0), a_axis="z", b_d=6.0,
                  b_axis=(math.cos(math.radians(30)), 0.0, math.sin(math.radians(30))), b_offset=0.0, blind=True,
                  text="d10 bore along z, blind flat-bottom d6 drilled 30 degrees below horizontal from the "
                       "x = +30 face, ending on the d10 axis"),
}
CROSS_BORE_A_D = 10.0


def build_cross_bore(ops: Any, name: str) -> Any:
    spec = CROSS_BORE[name]
    hx, hy, hz = spec["half"]
    shape = box_occ((-hx, -hy, -hz), (hx, hy, hz))
    # Tools overshoot every face by far more than a tilted end disc dips (r sin 45 = 2.8 mm for xb_p4).
    reach = 4 * max(hx, hy, hz)
    a_dir = {"x": (1.0, 0.0, 0.0), "z": (0.0, 0.0, 1.0)}[spec["a_axis"]]
    a = cylinder_occ(tuple(-reach / 2 * c for c in a_dir), a_dir, CROSS_BORE_A_D / 2, reach)
    shape = ops.cut(shape, a, "cut bore A")
    b_dir = spec["b_axis"]
    base = (0.0, 0.0, spec["b_offset"])
    if spec["blind"]:
        # From A's axis (flat end there) out through the block face, overshooting it.
        b = cylinder_occ(base, b_dir, spec["b_d"] / 2, reach)
    else:
        b = cylinder_occ(tuple(base[i] - reach / 2 * b_dir[i] for i in range(3)), b_dir, spec["b_d"] / 2, reach)
    return ops.cut(shape, b, "cut bore B")


# --------------------------------------------------------------------------
# occt-hunt nominal parts (parts/*.py, NOMINAL parameters only)
# --------------------------------------------------------------------------

MANIFOLD_NOMINAL: dict[str, Any] = {
    "Lx": 80.0, "Ly": 60.0, "Lz": 50.0,
    "P_x": -22.0, "P_y": 8.0, "P_d": 10.0, "P_depth": 34.0, "P_cb_d": 18.0, "P_cb_h": 2.5, "P_ch": 1.0,
    "T_x": 22.0, "T_y": 8.0, "T_d": 10.0, "T_depth": 44.0, "T_cb_d": 18.0, "T_cb_h": 2.5, "T_ch": 1.0,
    "R_x": 0.0, "R_y": 8.0, "R_d": 16.0, "R_depth": 30.0, "R_cb_d": 22.0, "R_cb_h": 3.0, "R_ch": 1.0,
    "A_x": -22.0, "A_z": 30.0, "A_d": 8.0, "A_depth": 38.0, "A_cb_d": 14.0, "A_cb_h": 2.0, "A_ch": 0.8,
    "B_x": 22.0, "B_z": 30.0, "B_d": 10.0, "B_seat_depth": 18.0, "B_cb_d": 16.0, "B_cb_h": 2.0, "B_ch": 0.8,
    "B_pass_d": 6.0, "B_depth": 38.0, "B_sph_r": 4.0, "B_sph_off": -1.5,
    "MP_x": -22.0, "MP_z": 22.0, "MP_d": 6.0, "MP_depth": 22.0, "MP_cb_d": 12.0, "MP_cb_h": 2.0, "MP_ch": 0.5,
    "MT_x": 22.0, "MT_z": 22.0, "MT_d": 6.0, "MT_depth": 22.0, "MT_cb_d": 12.0, "MT_cb_h": 2.0, "MT_ch": 0.5,
    "C_y": 8.0, "C_z": 40.0, "C_d": 6.0, "CL_depth": 40.0, "CR_depth": 40.0,
    "D_y": 8.0, "D_z": 8.0, "D_d": 6.0, "DL_depth": 41.0, "DR_d": 6.0, "DR_depth": 41.0,
    "plug_cb_d": 10.0, "plug_cb_h": 1.5, "plug_ch": 0.5,
    "M_x": 32.0, "M_y": 22.0, "M_d": 6.6, "M_cb_d": 11.0, "M_cb_h": 6.5,
}


def _manifold_features(p: dict[str, Any]) -> list[tuple[str, tuple[float, float, float], tuple[float, float, float],
                                                        Profile]]:
    """parts/manifold.py `features` at nominal (no tilts, spherical seat, no mounting-hole shift)."""
    hx, hy, hz = p["Lx"] / 2, p["Ly"] / 2, p["Lz"]
    feats = []
    for k in ("P", "T", "R"):
        feats.append((k, (p[f"{k}_x"], p[f"{k}_y"], hz), (0.0, 0.0, -1.0),
                      port_profile(p[f"{k}_d"], p[f"{k}_depth"], p[f"{k}_cb_d"], p[f"{k}_cb_h"], p[f"{k}_ch"])))
    feats.append(("A", (p["A_x"], -hy, p["A_z"]), (0.0, 1.0, 0.0),
                  port_profile(p["A_d"], p["A_depth"], p["A_cb_d"], p["A_cb_h"], p["A_ch"])))
    b_o = (p["B_x"], -hy, p["B_z"])
    feats.append(("B", b_o, (0.0, 1.0, 0.0),
                  port_profile(p["B_d"], p["B_seat_depth"], p["B_cb_d"], p["B_cb_h"], p["B_ch"], point=False)))
    feats.append(("Bpass", b_o, (0.0, 1.0, 0.0), port_profile(p["B_pass_d"], p["B_depth"], margin=1.0)))
    for k in ("MP", "MT"):
        feats.append((k, (p[f"{k}_x"], hy, p[f"{k}_z"]), (0.0, -1.0, 0.0),
                      port_profile(p[f"{k}_d"], p[f"{k}_depth"], p[f"{k}_cb_d"], p[f"{k}_cb_h"], p[f"{k}_ch"])))
    plug = (p["plug_cb_d"], p["plug_cb_h"], p["plug_ch"])
    feats.append(("CL", (-hx, p["C_y"], p["C_z"]), (1.0, 0.0, 0.0), port_profile(p["C_d"], p["CL_depth"], *plug)))
    feats.append(("CR", (hx, p["C_y"], p["C_z"]), (-1.0, 0.0, 0.0), port_profile(p["C_d"], p["CR_depth"], *plug)))
    feats.append(("DL", (-hx, p["D_y"], p["D_z"]), (1.0, 0.0, 0.0), port_profile(p["D_d"], p["DL_depth"], *plug)))
    feats.append(("DR", (hx, p["D_y"], p["D_z"]), (-1.0, 0.0, 0.0), port_profile(p["DR_d"], p["DR_depth"], *plug)))
    for i, (sx, sy) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        feats.append((f"M{i + 1}", (sx * p["M_x"], sy * p["M_y"], hz), (0.0, 0.0, -1.0),
                      port_profile(p["M_d"], hz + 1.0, p["M_cb_d"], p["M_cb_h"], 0.0, point=False)))
    return feats


def build_manifold(ops: Any) -> Any:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt

    p = MANIFOLD_NOMINAL
    shape = box_occ((-p["Lx"] / 2, -p["Ly"] / 2, 0.0), (p["Lx"] / 2, p["Ly"] / 2, p["Lz"]))
    for label, origin, axis, prof in _manifold_features(p):
        shape = ops.cut(shape, revolve_profile_occ(prof, origin, axis), f"cut {label}")
    centre = (p["B_x"], -p["Ly"] / 2 + p["B_seat_depth"] + p["B_sph_off"], p["B_z"])
    return ops.cut(shape, BRepPrimAPI_MakeSphere(gp_Pnt(*centre), p["B_sph_r"]).Shape(), "cut B seat sphere")


PUMP_NOMINAL: dict[str, Any] = {
    "R": 45.0, "H": 70.0, "R_t": 8.0, "t": 4.0, "Rf": 65.0, "hf": 10.0, "R_c": 4.0,
    "ib_r": 15.0, "ib_h": 12.0, "ib_bore_d": 20.0,
    "ob_r": 10.0, "ob_x0": 42.5, "ob_x1": 62.0, "ob_z": 40.0, "ob_bore_d": 12.0,
    "bolt_d": 9.0, "bolt_pcd_r": 55.0, "bolt_n": 6, "R_bf": 3.0, "ob_end_r": 1.0,
}


def _edge_info(e: Any) -> tuple[str, tuple[float, ...], tuple[float, ...], tuple[float, ...]]:
    """parts/common.py `edge_info`: (curve type, first point, last point, mid point)."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    c = BRepAdaptor_Curve(e)
    u0, u1 = c.FirstParameter(), c.LastParameter()
    p0, p1, pm = c.Value(u0), c.Value(u1), c.Value(0.5 * (u0 + u1))
    kind = str(c.GetType()).split(".")[-1].replace("GeomAbs_", "")
    return kind, (p0.X(), p0.Y(), p0.Z()), (p1.X(), p1.Y(), p1.Z()), (pm.X(), pm.Y(), pm.Z())


def _downcast(kind: str) -> Any:
    """TopoDS downcast to an edge or a face on either binding: OCP 7.9 has the static `TopoDS.Edge_s`,
    OCP 8 (OCCT 8 made TopoDS a namespace) has the function `TopoDS.Edge` and no `Edge_s`."""
    from OCP.TopoDS import TopoDS

    return getattr(TopoDS, f"{kind}_s", None) or getattr(TopoDS, kind)


def _edges_of(shape: Any) -> list[Any]:
    """parts/common.py `edges_of`: unique edges in explorer order."""
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    to_edge = _downcast("Edge")
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    seen: set[int] = set()
    out = []
    while ex.More():
        e = to_edge(ex.Current())
        h = e.__hash__()
        if h not in seen:
            seen.add(h)
            out.append(e)
        ex.Next()
    return out


def _circle_edges(shape: Any, z: float, r: float, tol: float = 1e-3) -> list[Any]:
    out = []
    for e in _edges_of(shape):
        kind, p0, _, pm = _edge_info(e)
        if kind == "Circle" and abs(pm[2] - z) < tol and abs(math.hypot(pm[0], pm[1]) - r) < tol \
                and abs(p0[2] - z) < tol:
            out.append(e)
    return out


def build_pump_housing(ops: Any) -> Any:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer

    to_face = _downcast("Face")
    p = PUMP_NOMINAL
    big_r, h, t = p["R"], p["H"], p["t"]
    body = cylinder_occ((0, 0, 0), (0, 0, 1), big_r, h)
    body = ops.fillet(body, p["R_t"], _circle_edges(body, h, big_r), "fillet top rim")
    bottom = []
    ex = TopExp_Explorer(body, TopAbs_FACE)
    while ex.More():
        f = to_face(ex.Current())
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(f, g)
        kind = str(BRepAdaptor_Surface(f).GetType()).split(".")[-1]
        if kind == "GeomAbs_Plane" and abs(g.CentreOfMass().Z()) < 1e-6:
            bottom.append(f)
        ex.Next()
    body = ops.shell(body, bottom, -t, "shell")
    poly = BRepBuilderAPI_MakePolygon()
    for x, z in ((big_r - t, 0.0), (p["Rf"], 0.0), (p["Rf"], p["hf"]), (big_r - t, p["hf"])):
        poly.Add(gp_Pnt(x, 0.0, z))
    poly.Close()
    ring = BRepPrimAPI_MakeRevol(BRepBuilderAPI_MakeFace(poly.Wire(), True).Face(),
                                 gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 2 * math.pi).Shape()
    body = ops.fuse(body, ring, "fuse flange")
    body = ops.fillet(body, p["R_c"], _circle_edges(body, p["hf"], big_r), "fillet flange")
    body = ops.fuse(body, cylinder_occ((0, 0, h), (0, 0, 1), p["ib_r"], p["ib_h"]), "fuse inlet boss")
    body = ops.fillet(body, p["R_bf"], _circle_edges(body, h, p["ib_r"]), "fillet inlet boss foot")
    ax = (1.0, 0.0, 0.0)
    body = ops.fuse(body, cylinder_occ((p["ob_x0"], 0.0, p["ob_z"]), ax, p["ob_r"], p["ob_x1"] - p["ob_x0"]),
                    "fuse outlet boss")
    top = h + p["ib_h"]
    body = ops.cut(body, cylinder_occ((0, 0, top + 1), (0, 0, -1), p["ib_bore_d"] / 2, p["ib_h"] + t + 3),
                   "cut inlet bore")
    body = ops.cut(body, cylinder_occ((p["ob_x1"] + 1, 0.0, p["ob_z"]), (-1.0, 0.0, 0.0), p["ob_bore_d"] / 2,
                                      p["ob_x1"] + 1 - (big_r - t - 3)), "cut outlet bore")
    end_c = (p["ob_x1"], 0.0, p["ob_z"])
    edges = []
    for e in _edges_of(body):
        kind, _, _, pm = _edge_info(e)
        d = tuple(pm[i] - end_c[i] for i in range(3))
        if kind == "Circle" and abs(d[0]) < 1e-3 and abs(math.sqrt(sum(c * c for c in d)) - p["ob_r"]) < 1e-3:
            edges.append(e)
    body = ops.fillet(body, p["ob_end_r"], edges, "fillet outlet boss end")
    for i in range(int(p["bolt_n"])):
        a = math.radians(30 + 60 * i)
        x, y = p["bolt_pcd_r"] * math.cos(a), p["bolt_pcd_r"] * math.sin(a)
        body = ops.cut(body, cylinder_occ((x, y, -1), (0, 0, 1), p["bolt_d"] / 2, p["hf"] + 2), f"cut bolt {i + 1}")
    return body


BRACKET_NOMINAL: dict[str, Any] = {
    "L": 120.0, "W": 80.0, "T": 6.0, "Rb": 6.0, "Hf": 38.0, "Rpc": 8.0,
    "pk1_x": 36.0, "pk2_x": 84.0, "pk_hx": 20.0, "pk_hy": 28.0, "dp": 4.0, "rc": 6.0, "rf": 2.0,
    "lh_r": 12.0, "mh_r": 3.2, "mh_x1": 8.0, "mh_x2": 112.0, "mh_y": 30.0,
    "fh_r": 3.2, "fh_lambda": 23.0, "fh_y": 25.0,
}


def build_bracket(ops: Any) -> Any:
    import cadquery as cq
    from OCP.BRepBuilderAPI import (
        BRepBuilderAPI_MakeEdge,
        BRepBuilderAPI_MakeFace,
        BRepBuilderAPI_MakeWire,
        BRepBuilderAPI_Transform,
    )
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.GC import GC_MakeArcOfCircle, GC_MakeSegment
    from OCP.gp import gp_Pnt, gp_Trsf, gp_Vec

    p = BRACKET_NOMINAL
    big_w, big_t, big_l, rb = p["W"], p["T"], p["L"], p["Rb"]
    # parts/bracket.py `_geom` with bend_dang 0: bend centre (0, Rb + T), flange along +z.
    cx, cz = 0.0, rb + big_t
    n = (-1.0, 0.0)   # radial at the bend end, phi1 = -180 degrees
    tv = (0.0, 1.0)   # along the flange
    mid = math.radians(-135.0)
    nm = (math.cos(mid), math.sin(mid))

    def pnt(q: tuple[float, float]) -> Any:
        return gp_Pnt(float(q[0]), 0.0, float(q[1]))

    def at(r: float, d: tuple[float, float]) -> tuple[float, float]:
        return (cx + r * d[0], cz + r * d[1])

    o0, o1 = (0.0, 0.0), at(rb + big_t, n)
    i0, i1 = (0.0, big_t), at(rb, n)
    o_top = (o1[0] + p["Hf"] * tv[0], o1[1] + p["Hf"] * tv[1])
    i_top = (i1[0] + p["Hf"] * tv[0], i1[1] + p["Hf"] * tv[1])
    segs = [
        GC_MakeSegment(pnt((big_l, 0.0)), pnt(o0)).Value(),
        GC_MakeArcOfCircle(pnt(o0), pnt(at(rb + big_t, nm)), pnt(o1)).Value(),
        GC_MakeSegment(pnt(o1), pnt(o_top)).Value(),
        GC_MakeSegment(pnt(o_top), pnt(i_top)).Value(),
        GC_MakeSegment(pnt(i_top), pnt(i1)).Value(),
        GC_MakeArcOfCircle(pnt(i1), pnt(at(rb, nm)), pnt(i0)).Value(),
        GC_MakeSegment(pnt(i0), pnt((big_l, big_t))).Value(),
        GC_MakeSegment(pnt((big_l, big_t)), pnt((big_l, 0.0))).Value(),
    ]
    wire = BRepBuilderAPI_MakeWire()
    for g in segs:
        wire.Add(BRepBuilderAPI_MakeEdge(g).Edge())
    face = BRepBuilderAPI_MakeFace(wire.Wire(), True).Face()
    tr = gp_Trsf()
    tr.SetTranslation(gp_Vec(0, -big_w / 2, 0))
    s = BRepPrimAPI_MakePrism(BRepBuilderAPI_Transform(face, tr, True).Shape(), gp_Vec(0, big_w, 0)).Shape()
    tol = 1e-4

    def lines(shape: Any, pred: Any) -> list[Any]:
        out = []
        for e in _edges_of(shape):
            kind, a, b, m = _edge_info(e)
            if kind == "Line" and pred(a, b, m):
                out.append(e)
        return out

    s = ops.fillet(s, p["Rpc"], lines(s, lambda a, b, m: abs(m[0] - big_l) < tol and abs(abs(m[1]) - big_w / 2) < tol
                                      and abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol), "fillet plate corners")
    mid_ref = at(rb + big_t / 2, n)

    def top_lambda(q: tuple[float, ...]) -> float:
        return (q[0] - mid_ref[0]) * tv[0] + (q[2] - mid_ref[1]) * tv[1]

    s = ops.fillet(s, p["Rpc"], lines(s, lambda a, b, m: abs(abs(m[1]) - big_w / 2) < tol
                                      and abs(top_lambda(a) - p["Hf"]) < tol and abs(top_lambda(b) - p["Hf"]) < tol),
                   "fillet flange corners")
    for i, px in enumerate((p["pk1_x"], p["pk2_x"])):
        z0 = big_t - p["dp"]
        sk = cq.Sketch().rect(2 * p["pk_hx"], 2 * p["pk_hy"]).vertices().fillet(p["rc"])
        tool = cq.Workplane("XY", origin=(px, 0, z0)).placeSketch(sk).extrude(p["dp"] + 1.0).val().wrapped
        s = ops.cut(s, tool, f"cut pocket {i + 1}")
    zf = big_t - p["dp"]
    floor = []
    for e in _edges_of(s):
        _, a, b, m = _edge_info(e)
        if abs(a[2] - zf) < tol and abs(b[2] - zf) < tol and abs(m[2] - zf) < tol:
            floor.append(e)
    s = ops.fillet(s, p["rf"], floor, "fillet pocket floors")
    for i, px in enumerate((p["pk1_x"], p["pk2_x"])):
        s = ops.cut(s, cylinder_occ((px, 0.0, -1.0), (0, 0, 1), p["lh_r"], big_t + 2), f"cut lightening hole {i + 1}")
    for i, (x, y) in enumerate(((p["mh_x1"], -p["mh_y"]), (p["mh_x1"], p["mh_y"]), (p["mh_x2"], -p["mh_y"]),
                                (p["mh_x2"], p["mh_y"]))):
        s = ops.cut(s, cylinder_occ((x, y, -1), (0, 0, 1), p["mh_r"], big_t + 2), f"cut base hole {i + 1}")
    q = at(rb - 1.0, n)
    q = (q[0] + p["fh_lambda"] * tv[0], q[1] + p["fh_lambda"] * tv[1])
    for i, y in enumerate((-p["fh_y"], p["fh_y"])):
        s = ops.cut(s, cylinder_occ((q[0], y, q[1]), (n[0], 0.0, n[1]), p["fh_r"], big_t + 2),
                    f"cut flange hole {i + 1}")
    return s
