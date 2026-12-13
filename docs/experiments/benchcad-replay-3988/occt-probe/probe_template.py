"""OCCT re-measure of one flagged hollow tube, run only inside a locked container (python - < this file).
Same probe as benchcad-fixcheck-17/probe0867b.py (4 Dec 2026). The program text and the hand dimensions are
inserted by make_probes.py. Prints one JSON line."""
import json

import cadquery as cq
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_VERTEX
from OCP.BRep import BRep_Tool
from OCP.TopoDS import TopoDS

PROGRAM = __PROGRAM__
STEM = __STEM__
W, S, L = __WSL__  # outer side, bore side, length, read by hand from the source

ns = {"show_object": lambda *a, **k: None, "cq": cq}
exec(PROGRAM, ns)
shape = ns["result"].val().wrapped if hasattr(ns["result"], "val") else ns["result"].wrapped
solid = cq.Shape.cast(shape)

out = {"stem": STEM, "OCP": __import__("OCP").__version__, "cadquery": cq.__version__}
out["valid"] = BRepCheck_Analyzer(shape).IsValid()
out["solids"] = len(solid.Solids())
out["faces"] = sorted(f.geomType() for f in solid.Faces())
out["cq_Volume"] = solid.Volume()
for eps in (None, 1e-6, 1e-9, 1e-12):
    p = GProp_GProps()
    if eps is None:
        BRepGProp.VolumeProperties_s(shape, p)
    else:
        BRepGProp.VolumeProperties_s(shape, p, eps)
    out[f"gprop_eps_{eps}"] = p.Mass()
for tol in (0.1, 0.001):
    vs, tris = solid.tessellate(tol)
    vol = 0.0
    for a, b, c in tris:
        A, B, C = vs[a], vs[b], vs[c]
        vol += (A.x * (B.y * C.z - B.z * C.y) - A.y * (B.x * C.z - B.z * C.x) + A.z * (B.x * C.y - B.y * C.x)) / 6.0
    out[f"mesh_volume_{tol}"] = vol
pts, tmax = set(), 0.0
ex = TopExp_Explorer(shape, TopAbs_VERTEX)
while ex.More():
    v = TopoDS.Vertex_s(ex.Current())
    p = BRep_Tool.Pnt_s(v)
    pts.add((p.X(), p.Y(), p.Z()))
    tmax = max(tmax, BRep_Tool.Tolerance_s(v))
    ex.Next()
out["vertex_count"] = len(pts)
out["vertex_abs_coords"] = sorted({abs(c) for p in pts for c in p})
out["max_vertex_tolerance"] = tmax
bb = solid.BoundingBox()
out["bbox"] = [bb.xmin, bb.xmax, bb.ymin, bb.ymax, bb.zmin, bb.zmax]
faces = []
for f in solid.Faces():
    b = f.BoundingBox()
    n = f.normalAt()
    faces.append({"n": [round(c, 9) for c in n.toTuple()], "area": f.Area(), "c": [round(c, 9) for c in f.Center().toTuple()],
                  "bb": [b.xmin, b.xmax, b.ymin, b.ymax, b.zmin, b.zmax]})
out["faces_detail"] = faces
out["exact_hand"] = (W ** 2 - S ** 2) * L
out["bore_wall_area_hand"] = S * L
out["outer_wall_area_hand"] = W * L
out["end_ring_area_hand"] = W ** 2 - S ** 2
print(json.dumps(out))
