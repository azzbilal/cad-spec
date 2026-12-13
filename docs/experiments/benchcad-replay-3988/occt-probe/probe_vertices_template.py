"""OCCT per-vertex re-measure of one flagged hollow tube (Codex review r1 of the result PR), run only inside a
locked container (python - < this file). The program text and the hand dimensions are inserted by
make_probes.py. For every vertex: its signed coordinates and its own tolerance; for every edge and face: its
tolerance. Then, for the vertices that lie past the hand end plane (|axis coordinate| > L / 2), the offset and
whether each offset is at most that vertex's own tolerance. Prints one JSON line."""
import json

import cadquery as cq
from OCP.BRep import BRep_Tool
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

PROGRAM = __PROGRAM__
STEM = __STEM__
W, S, L = __WSL__  # outer side, bore side, length, read by hand from the source
AXIS = __AXIS__  # index of the length axis (0 x, 1 y, 2 z), read by hand from the source

ns = {"show_object": lambda *a, **k: None, "cq": cq}
exec(PROGRAM, ns)
shape = ns["result"].val().wrapped if hasattr(ns["result"], "val") else ns["result"].wrapped


def explore(kind, cast):
    seen, ex = [], TopExp_Explorer(shape, kind)
    while ex.More():
        item = cast(ex.Current())
        if not any(item.IsSame(s) for s in seen):
            seen.append(item)
        ex.Next()
    return seen


verts = []
for v in explore(TopAbs_VERTEX, TopoDS.Vertex_s):
    p = BRep_Tool.Pnt_s(v)
    verts.append({"xyz": [p.X(), p.Y(), p.Z()], "tol": BRep_Tool.Tolerance_s(v)})
half = L / 2
past = []
for v in verts:
    a = v["xyz"][AXIS]
    off = abs(a) - half
    if off > 1e-12:
        past.append({"xyz": v["xyz"], "tol": v["tol"], "offset": off, "within_own_tol": off <= v["tol"]})
out = {
    "stem": STEM,
    "vertices": verts,
    "edge_tols": sorted(BRep_Tool.Tolerance_s(e) for e in explore(TopAbs_EDGE, TopoDS.Edge_s)),
    "face_tols": sorted(BRep_Tool.Tolerance_s(f) for f in explore(TopAbs_FACE, TopoDS.Face_s)),
    "past_end_plane": past,
    "all_past_within_own_tol": bool(past) and all(p["within_own_tol"] for p in past),
}
print(json.dumps(out))
