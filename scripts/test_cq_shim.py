"""Self-test for scripts/cq_shim.py (the manifold3d stand-in for CadQuery), on hand-written programs.

Every expected value is a hand derivation, never a run of OCCT or of the shim itself (P31):

- volumes at one meshing level n are exact polygon volumes: a circle of radius r is an inscribed n-gon of
  area A_n = (n / 2) r^2 sin(2 pi / n), with vertex 0 on local +x, so a quarter of it is exactly A_n / 4;
- CadQuery semantics that decide where a feature lands: a workplane on a face takes the projected origin
  by default (a hole at the plate's corner removes a quarter cylinder) and the face's centre with
  centerOption="CenterOfMass" (a full hole in the middle);
- face grouping: a plate drilled with four through holes has 10 faces (top, bottom, 4 sides, 4 bores);
- selectors: ">Z", "<Z", "|Z", "#Z", "+Z" on a box; a key at a cluster boundary is refused;
- the call log: a hole is one "cut", a union one "fuse", a thru-all cut one "dprism";
- refusals: unsupported calls raise NotSupported, and model code cannot swallow it with `except Exception`;
- stacks (trust-check.md 9.12): a cut on stacked solids that overlap, touch, or stand within twice the
  facet depth r (1 - cos(pi / n)) of each other is refused (the meshes can stand clear while the solids
  overlap); positional picks among unordered solids are refused, through repeated selections too.

    python scripts/test_cq_shim.py
"""

from __future__ import annotations

import itertools
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cq_shim as cq

FAILURES: list[str] = []
N = 256


def check(name: str, condition: bool, detail: Any = "") -> None:
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def area_n(r: float, n: int = N) -> float:
    return 0.5 * n * r * r * math.sin(2 * math.pi / n)


def close(a: float, b: float, rel: float = 1e-9) -> bool:
    return abs(a - b) <= rel * max(1.0, abs(b))


def run(code: str, n: int = N) -> tuple[Any, list[dict[str, Any]]]:
    cq.set_level(n)
    ns: dict[str, Any] = {"cq": cq}
    exec(compile(code, "<test>", "exec"), ns)
    return ns["result"], list(cq.LOG)


def volume(result: Any) -> float:
    return sum(p.volume() for s in result.vals() if isinstance(s, cq.Solid) for p in s.parts)


def test_plate_with_four_holes() -> None:
    code = ('result = cq.Workplane("XY").box(80, 60, 6).faces(">Z").workplane()'
            '.rect(64, 44, forConstruction=True).vertices().hole(6.5)')
    for n in (64, 256, 1024):
        res, log = run(code, n)
        want = 80 * 60 * 6 - 4 * 6 * area_n(3.25, n)
        check(f"plate volume at n={n}", close(volume(res), want), (volume(res), want))
    check("plate: one cut call", [c["kind"] for c in log] == ["cut"], log)
    check("plate: the cut's argument is the box", close(log[0]["va"], 28800.0), log[0])
    faces = res.faces().vals()
    check("plate: 10 faces", len(faces) == 10, len(faces))
    check("plate: 4 cylindrical faces", sum(f.kind == "cylinder" for f in faces) == 4, [f.kind for f in faces])
    bottom = res.faces("<Z").vals()
    check("plate: <Z is one face at z = -3", len(bottom) == 1 and abs(bottom[0].centre[2] + 3) < 1e-9, bottom)


def test_projected_origin_and_centre_of_mass() -> None:
    base = 'p = cq.Workplane("XY").box(50, 40, 5).translate((25, 20, 2.5))\n'
    res, _ = run(base + 'result = p.faces(">Z").workplane().hole(4)')
    want = 50 * 40 * 5 - 5 * area_n(2.0) / 4  # projected origin (0, 0, 5): a quarter hole at the corner
    check("ProjectedOrigin puts the hole at the corner", close(volume(res), want), (volume(res), want))
    res, _ = run(base + 'result = p.faces(">Z").workplane(centerOption="CenterOfMass").hole(4)')
    want = 50 * 40 * 5 - 5 * area_n(2.0)  # face centre (25, 20, 5): a full hole
    check("CenterOfMass puts the hole at the face centre", close(volume(res), want), (volume(res), want))
    res, _ = run(base + 'result = p.faces(">Z").workplane(offset=2).plane')
    check("workplane offset along the face normal", abs(res.origin[2] - 7.0) < 1e-12, res.origin)


def test_selectors() -> None:
    res, _ = run('result = cq.Workplane().box(10, 20, 4)')
    for sel, count, z in ((">Z", 1, 2.0), ("<Z", 1, -2.0), ("+Z", 1, 2.0), ("Z", 1, 2.0), ("-Z", 1, -2.0)):
        got = res.faces(sel).vals()
        check(f"{sel}: {count} face(s)", len(got) == count and abs(got[0].centre[2] - z) < 1e-12, got)
    check("|Z: 2 faces", len(res.faces("|Z").vals()) == 2)
    check("#Z: 4 faces", len(res.faces("#Z").vals()) == 4)
    # Two box tops 1e-4 apart: CadQuery's cluster tolerance exactly; the meshing must not decide it.
    try:
        run('a = cq.Workplane().box(10, 10, 10)\n'
            'b = cq.Workplane().box(4, 4, 10).translate((20, 0, 1e-4))\n'
            'result = a.union(b).faces(">Z")')
        check("key at a cluster boundary is refused", False, "no refusal")
    except cq.NotSupported:
        pass


def test_circles_extrude_and_thru_cut() -> None:
    res, log = run('result = cq.Workplane().box(40, 30, 5).faces(">Z").workplane()'
                   '.pushPoints([(10, 5), (-10, -5)]).circle(2).cutThruAll()')
    want = 40 * 30 * 5 - 2 * 5 * area_n(2.0)
    check("thru-all cut of two circles", close(volume(res), want), (volume(res), want))
    check("thru-all cut is logged as dprism", [c["kind"] for c in log] == ["dprism"], log)
    res, log = run('result = cq.Workplane().box(40, 30, 5).faces(">Z").workplane().circle(5).extrude(10)')
    want = 40 * 30 * 5 + 10 * area_n(5.0)
    check("boss extruded from the top face", close(volume(res), want), (volume(res), want))
    check("boss is one fuse with the base", [c["kind"] for c in log] == ["fuse"], log)
    res, _ = run('result = cq.Workplane().rect(10, 10).circle(2).extrude(3)')
    check("rect with a nested circle extrudes a holed prism", close(volume(res), 3 * (100 - area_n(2.0))))
    try:
        run('result = cq.Workplane().rect(10, 10).center(5, 0).circle(2).extrude(3)')
        check("crossing outlines are refused", False, "no refusal")
    except cq.NotSupported:
        pass


def test_union_blind_hole_and_stack() -> None:
    res, log = run('a = cq.Workplane().box(20, 20, 5)\nb = cq.Workplane().box(5, 5, 20)\nresult = a.union(b)')
    check("union of a box and a post", close(volume(res), 20 * 20 * 5 + 5 * 5 * 15), volume(res))
    check("union is one fuse", [c["kind"] for c in log] == ["fuse"], log)
    res, _ = run('result = cq.Workplane().box(40, 40, 10).faces(">Z").workplane().hole(8, 4)')
    check("blind hole of depth 4", close(volume(res), 16000 - 4 * area_n(4.0)), volume(res))
    res, _ = run('result = cq.Workplane().box(40, 40, 10).faces(">Z").workplane().center(10, 0)'
                 '.rarray(10, 10, 2, 2).hole(2)')
    check("rarray of four holes after center()", close(volume(res), 16000 - 4 * 10 * area_n(1.0)), volume(res))
    res, log = run('result = cq.Workplane().pushPoints([(0, 0), (30, 0)]).box(10, 10, 10)')
    check("two boxes from two points: one fuse of the compound", [c["kind"] for c in log] == ["fuse"], log)
    check("two disjoint boxes keep two solids", log[0]["solids"] == 2, log)


def test_refusals() -> None:
    # Twin step C answers a one-radius fillet of straight edges; a box's every edge stays refused (sphere corners).
    for code, what in (('result = cq.Workplane().box(20, 20, 5).edges().fillet(2)', "three filleted edges"),
                       ('result = cq.Workplane().box(20, 20, 5).faces(">Z").shell(1)', "Workplane.shell"),
                       ('result = cq.Sketch()', "cadquery.Sketch"),
                       ('result = cq.Workplane().box(9, 9, 9).faces(">Z[1]")', "face selector"),
                       # Review round 1: cases where the shim would build a different shape than OCCT.
                       ('result = cq.Workplane().box(10, 10, 10).cut(cq.Workplane().box(2, 2, 2))',
                        "enclosed cavity"),
                       ('result = cq.Workplane().box(10, 10, 2).faces(">Z").translate((1, 0, 0))',
                        "translate of a selection"),
                       ('result = cq.Workplane().pushPoints([(-10, 0), (10, 0)]).circle(2).extrude(3)',
                        "several disjoint profiles"),
                       ('result = cq.Workplane().rect(6, 4).transformed(rotate=(30, 0, 0)).extrude(3)',
                        "extrusion direction"),
                       # Review round 2.
                       ('result = cq.Workplane().box(20, 10, 4).faces().first()', "first() of several faces"),
                       ('result = cq.Workplane().box(10, 10, 4).faces(">Z").workplane().rect(4, 4)'
                        '.cutBlind(-2, True, 15.0)', "legacy positional taper"),
                       ('result = cq.Workplane().box(20, 20, 4).faces(">Z").workplane()'
                        '.pushPoints([(-2, 0), (2, 0)]).circle(2).cutBlind(-1)', "outlines touch")):
        try:
            run(code)
            check(f"refused: {what}", False, "no refusal")
        except cq.NotSupported as exc:
            check(f"refusal names the call: {what}", what in str(exc), str(exc))
    try:
        run('try:\n    x = cq.Workplane().box(5, 5, 5).edges().fillet(1)\nexcept Exception:\n    pass\n'
            'result = cq.Workplane().box(5, 5, 5)')
        check("NotSupported escapes `except Exception`", False, "swallowed")
    except cq.NotSupported:
        pass
    check("a refusal is recorded even if caught by a bare except", bool(cq.REFUSED), cq.REFUSED)


def refused(code: str, what: str, case: str = "", n: int = N) -> None:
    try:
        run(code, n)
        check(f"refused: {what} {case}", False, "no refusal")
    except cq.NotSupported as exc:
        check(f"refusal names the reason: {what} {case}", what in str(exc), str(exc))


# Two boxes 10 x 10 x 4 added to one stack without fusing (trust-check.md 9.11). A is centred at x = 0;
# B at x = 5 overlaps it, at x = 10 touches it on the face x = 5, at x = 20 stands 10 mm clear of it.
STACK = 'cq.Workplane().box(10, 10, 4).add(cq.Workplane().center({x}, 0).box(10, 10, 4))'


def test_unfused_stacks() -> None:
    """Twin defects of PR #47's review (trust-check.md 9.11): a cut whose base is an unfused stack of
    overlapping or touching solids is refused: OCCT never merges them (it splits overlapping argument
    solids against each other), while a union first would (FP07: refuse, never guess). A stack of solids
    that stand clear of each other is cut as before: union and per-solid cut give the same pieces."""
    for x, how in ((5, "overlapping"), (10, "touching")):
        refused(f"result = {STACK.format(x=x)}.cut(cq.Workplane().box(2, 2, 10))", "unfused stack", f"cut, {how}")
        refused(f"w = {STACK.format(x=x)}\nresult = w.moveTo(0, 0).rect(2, 2).cutThruAll()", "unfused stack",
                f"cutThruAll, {how}")
        refused(f"w = {STACK.format(x=x)}\nf = w.findSolid().Faces()\nresult = w", "unfused stack",
                f"faces of the stack's compound, {how}")
        # faces() collects each stack object's faces, as CadQuery does: one top face per box at z = 2.
        result, _ = run(f"result = {STACK.format(x=x)}.faces('>Z')")
        check(f"faces per stack object, {how}: two top faces", result.size() == 2
              and all(close(f.Center().z, 2.0) for f in result.vals()), result.size())
    # Clear stack, a 2 x 2 x 10 tool through box A only: 2 x 400 - 2 x 2 x 4 = 784 mm3, still two solids.
    result, log = run(f"result = {STACK.format(x=20)}.cut(cq.Workplane().box(2, 2, 10))")
    check("clear stack: cut volume 784", close(volume(result), 784.0), volume(result))
    check("clear stack: two solids", sum(len(s.parts) for s in result.vals()) == 2, result.vals())
    check("clear stack: one cut logged", [e["kind"] for e in log] == ["cut"], log)


def test_overlap_hidden_by_facets() -> None:
    """Codex review of PR #49: two cylinders r = 10, 4 mm tall, axes 20 - 1e-4 mm apart, overlap by 1e-4 mm,
    so OCCT splits them in a cut. Placed along the direction pi/N, each 256-gon shows the other a facet
    midpoint at r cos(pi/N): the meshes stand 20 (1 - cos(pi/256)) - 1e-4 = 1.406e-3 mm apart, the union
    keeps two solids and the count cannot see the overlap. The shim refuses a cut whose stack solids are
    within twice the facet depth of the largest circle, 2 x 10 (1 - cos(pi/256)) = 1.506e-3 mm. At
    20 + 0.01 mm the meshes stand over 0.01 mm apart and the cut goes ahead: two prisms less the tool."""
    a = math.pi / N
    stack = ("A = cq.Workplane().circle(10).extrude(4)\n"
             "B = cq.Workplane().center({x!r}, {y!r}).circle(10).extrude(4)\n"
             "w = A.add(B)\n")
    tool = "result = w.cut(cq.Workplane().box(2, 2, 10))"
    d = 20 - 1e-4
    refused(stack.format(x=d * math.cos(a), y=d * math.sin(a)) + tool, "unfused stack", "overlap hidden by facets")
    d = 20 + 0.01
    result, _ = run(stack.format(x=d * math.cos(a), y=d * math.sin(a)) + tool)
    want = 2 * area_n(10) * 4 - 2 * 2 * 4
    check("clear cylinders: cut volume", close(volume(result), want), (volume(result), want))
    # Blind check of PR #49: the same two cylinders fused. OCCT joins the overlapping pair into 1 solid;
    # the meshes stay 2 pieces, so the shim refuses instead of flagging. Clear by 0.01 mm: 2 prisms.
    fuse = ("A = cq.Workplane().circle(10).extrude(4)\n"
            "result = A.union(cq.Workplane().center({x!r}, {y!r}).circle(10).extrude(4))")
    d = 20 - 1e-4
    refused(fuse.format(x=d * math.cos(a), y=d * math.sin(a)), "facet depth", "fuse of cylinders")
    d = 20 + 0.01
    result, _ = run(fuse.format(x=d * math.cos(a), y=d * math.sin(a)))
    check("clear cylinders fused: two prisms", close(volume(result), 2 * area_n(10) * 4), volume(result))


def test_unordered_positional_picks() -> None:
    """A boolean result with several solids is unordered: OCCT's solid order is not reproduced, so a
    positional pick among its solids is refused; counting, summing and iterating stay allowed. A slab
    2 mm wide cut from the middle of a 20 x 4 x 4 bar leaves two bars 9 x 4 x 4 (2 x 144 = 288 mm3)."""
    bar = 'cq.Workplane().box(20, 4, 4).cut(cq.Workplane().box(2, 10, 10))'
    for pick in (".solids().first()", ".solids().last()", ".solids().val()"):
        refused(f"result = {bar}{pick}", "unordered")
    refused(f"s = {bar}.solids().vals()[0]\nresult = cq.Workplane().add(s)", "unordered")
    refused(f"s = {bar}.val().Solids()[0]\nresult = cq.Workplane().add(s)", "unordered")
    refused(f"s = {bar}.solids().vals().pop()\nresult = cq.Workplane().add(s)", "unordered")
    refused(f"s = {bar}.solids().vals().copy()[0]\nresult = cq.Workplane().add(s)", "unordered")
    # Codex review of PR #49: the mark survives a second selection and findSolid().
    refused(f"result = {bar}.solids().solids().first()", "unordered")
    refused(f"s = {bar}.solids().findSolid().Solids()[0]\nresult = cq.Workplane().add(s)", "unordered")
    result, _ = run(f"result = {bar}.solids().solids()")
    check("unordered: a second selection still counts two", result.size() == 2, result.size())
    result, _ = run(f"w = {bar}.solids()\nn = w.size()\nresult = w")
    check("unordered: two solids counted", result.size() == 2, result.size())
    result, _ = run(f"v = sum(s.Volume() for s in {bar}.solids().vals())\nresult = cq.Workplane().box(1, 1, v)")
    check("unordered: iteration sums 288", close(volume(result), 288.0), volume(result))
    # A stack keeps CadQuery's order (one object per add), so first() picks the first box added.
    result, _ = run(f"result = {STACK.format(x=20)}.solids().first()")
    check("ordered stack: first() is box A", close(result.val().Center().x, 0.0), result.val().Center().x)


DRILLED_PLATE = (
    'p = cq.Workplane("XY").box(80, 60, 6)\n'
    'p = p.faces(">Z").workplane().pushPoints([(-17, -10)]).hole(4)\n'
    'p = p.faces(">Z").workplane().pushPoints([(13, 9)]).hole(6)\n'
)


def test_unordered_face_picks() -> None:
    # CadQuery 2.8.0 / OCCT 7.9.3 selects the top face first. The centered 6 mm plate
    # puts it at z = +6 / 2 = 3 mm. Both bores are through, so neither changes that Z.
    occt_z = 3.0
    selection = DRILLED_PLATE + 'f = p.faces("|Z")\n'
    try:
        result, _ = run(selection + "result = f.val().Center().z")
        check("twice-drilled plate: val() must refuse", False, f"returned z={result:g}; OCCT z={occt_z:g} mm")
    except cq.NotSupported as exc:
        check("val() names the order mismatch", "order is not reproduced" in str(exc), str(exc))

    for expr in ("f.first()", "f.last()", "f.item(-1)", "f.vals()[0]", "f.objects[-1]",
                 "f.vals().copy()[0]", "f.vals().pop()", "p.val().Faces()[0]",
                 "cq.Workplane().add(f).val()", "p.copyWorkplane(f).val()",
                 'f.tag("caps").workplaneFromTagged("caps").val()', "f.faces().val()",
                 "f[0]", "f[-1]", "f[:1]", "f[[0]]"):
        try:
            refused(selection + f"result = {expr}", "order is not reproduced", expr)
        except TypeError as exc:
            check(f"{expr} uses the shim refusal path", False, str(exc))

    faces, _ = run(selection + "result = f")
    zs = sorted(face.Center().z for face in faces.vals())
    check("twice-drilled plate: both plate faces available", len(zs) == 2 and
          all(close(z, expected) for z, expected in zip(zs, (-3.0, 3.0), strict=True)), zs)


def test_ordered_face_and_edge_picks() -> None:
    for expr in ("f.val()", "f.first().val()", "f.last().val()", "f.item(0).val()",
                 "f[0].val()", "f.vals()[0]"):
        try:
            result, _ = run(DRILLED_PLATE + f'f = p.faces(">Z")\nresult = {expr}.Center().z')
            check(f"single top face: {expr}", close(result, 3.0), result)
        except (cq.NotSupported, TypeError) as exc:
            check(f"single top face: {expr}", False, str(exc))

    # A sketch's edges follow the input points. Their midpoints are (6, 0, 0) and (12, 3, 0).
    sketch = "w = cq.Workplane().polyline([(0, 0), (12, 0), (12, 6)])\n"
    result, _ = run(sketch + "result = (w.val().Center().x, w.last().val().Center().y)")
    check("ordered sketch edges can be picked", result == (6.0, 3.0), result)
    # Every index form picks edge 2, (12, 0) to (12, 6): one object, centre (12, 3, 0).
    for expr in ("w.item(1)", "w[1]", "w[1:]", "w[[1]]"):
        result, _ = run(sketch + f"r = {expr}\nresult = (r.size(), r.val().Center().x, r.val().Center().y)")
        check(f"ordered sketch edges: {expr} is edge 2", result == (1, 12.0, 3.0), result)
    refused(DRILLED_PLATE + 'result = p.edges("|Z").val()', "edges", "kernel edge selection")


def test_vertices_far_from_origin() -> None:
    """Vertex deduplication is an absolute distance (1e-9 mm), so translating a sketch cannot merge
    distinct corners: an 8 x 8 construction rectangle centred at (1e6, 1e6) has four vertices."""
    for code in ('result = cq.Workplane().center(1e6, 1e6).rect(8, 8, forConstruction=True).vertices()',
                 'result = cq.Workplane().center(1e6, 1e6).rect(8, 8, forConstruction=True)'
                 '\nresult = cq.Workplane().newObject(result.val().Vertices())'):
        result, _ = run(code)
        check("four corners at 1e6", result.size() == 4, result.size())


def test_exact_profile_coordinates() -> None:
    """A prism keeps the profile's double coordinates (BenchCAD walk, 3 December 2026). manifold3d's
    CrossSection snaps every vertex to a grid (at most 2^-28 mm = 3.7e-9 mm off, at every magnitude), which
    made a 39.56 x 3.96 x 3.96 key 9.9e-7 mm3 small, above the 6.2e-7 tolerance (three false flags).
    Expected values by hand: L x W x H, and L x W - A_n(r) for a holed profile; the bound 1e-13 relative is
    far below that bias (1.6e-9 relative) and far above double rounding."""
    for dims in ((39.56, 3.96, 3.96), (12.345, 6.789, 3.21), (100.1, 0.3, 0.7)):
        length, width, height = dims
        result, _ = run(f"result = cq.Workplane('XY').box({length}, {width}, {height})")
        want = length * width * height
        check(f"box {dims}: volume exact", abs(volume(result) - want) <= 1e-13 * want, (volume(result), want))
        box = result.val().parts[0].bounding_box()
        corner = (-length / 2, -width / 2, -height / 2, length / 2, width / 2, height / 2)
        check(f"box {dims}: faces on the input coordinates", tuple(box) == corner, (tuple(box), corner))
    result, _ = run("result = cq.Workplane('XY').rect(12.345, 6.789).circle(1.234).extrude(3.21)")
    want = (12.345 * 6.789 - area_n(1.234)) * 3.21
    check("holed profile: volume exact", abs(volume(result) - want) <= 1e-13 * want, (volume(result), want))
    # Crossing outlines make vertices that are no input point: refused, never a mixed mesh.
    try:
        cq._prism([cq.Loop("poly", [(0, 0), (4, 0), (4, 4), (0, 4)]),
                   cq.Loop("poly", [(2, 2), (6, 2), (6, 6), (2, 6)])], 0.0, 1.0, N)
        check("crossing outlines refused", False, "no refusal")
    except cq.NotSupported:
        pass


PAIR = """
c = (True, True, False)
a = cq.Workplane('XY').box(10.3, 10.3, 5.765, centered=c)
b = cq.Workplane('XY').workplane(offset=5.765 + {g!r}).center({dx!r}, 0).box(10.3, 10.3, 3.21, centered=c)
result = a.union(b)
"""


def test_face_contact_weld() -> None:
    """Solids that touch on a face are one solid in OCCT (fuse); the twin's count followed the sign of a
    1e-15 rounding gap (14 false flags of the BenchCAD walk). Measured on OCCT 7.9 for two boxes stacked
    with gap g: one solid for g <= 2e-7, two from 5e-7; two solids for edge contact at any sign. Expected
    counts read from the construction: the gap is fl(5.765 + g) - 5.765, computed here in double."""
    def gap(g: float) -> float:
        return (5.765 + g) - 5.765

    vol = 10.3 * 10.3 * (5.765 + 3.21)
    check("construction: +1e-15 leaves a positive gap", gap(1e-15) > 0, gap(1e-15))
    for g, case in ((0.0, "exact contact"), (1e-15, "rounding gap"), (-1e-15, "rounding overlap"),
                    (5e-10, "gap 5e-10, inside the weld gap")):
        result, log = run(PAIR.format(g=g, dx=0.0))
        check(f"{case}: fuse logs one solid", [e["solids"] for e in log] == [1], log)
        check(f"{case}: Solids() is one", len(result.val().Solids()) == 1, len(result.val().Solids()))
        check(f"{case}: volume is the two boxes", close(volume(result), vol), (volume(result), vol))
    for g in (2e-9, 5e-8, 9e-7):  # OCCT joins up to about 2e-7 and fills the gap: the twin does not model it
        refused(PAIR.format(g=g, dx=0.0), "OCCT's tolerance", f"gap {g}")
    result, log = run(PAIR.format(g=1.1e-6, dx=0.0))
    check("gap 1.1e-6: two solids", [e["solids"] for e in log] == [2], log)
    refused(PAIR.format(g=0.0, dx=10.3), "edge or a point", "edge contact")
    # Blind check of this branch: b shifted so the shared face is a strip w wide. OCCT 7.9 gives two
    # solids up to w = 3e-7 and one at 1e-6; a rounding-size strip was joined by a noisy area before.
    for w in (1e-14, 1e-10, 1e-7):
        refused(PAIR.format(g=1e-15, dx=10.3 - w), "edge or a point", f"strip {w}")
    result, log = run(PAIR.format(g=1e-15, dx=10.3 - 1e-5))
    check("strip 1e-5 wide: one solid", [e["solids"] for e in log] == [1], log)
    # A round hole through a joined pair: the facet depth is above 0, the pair stays one solid.
    result, log = run(PAIR.format(g=1e-15, dx=0.0) + "result = result.cut(cq.Workplane('XY').circle(1.5).extrude(30))")
    check("round hole through a joined pair: one solid", [e["solids"] for e in log] == [1, 1], log)
    check("round hole through a joined pair: volume", close(volume(result), vol - area_n(1.5) * (5.765 + 3.21)),
          volume(result))
    # Codex review of PR #53, three cases the weld got wrong.
    # (1) OCCT fills a weld gap: two 0.25 x 0.5 x 10 boxes 6e-10 apart across their 0.5 x 10 faces gain
    # 5 x g = 3e-9 mm3, above a tenth of 1e-9 x 2.5 mm3: refused. The 10.3 x 10.3 pair at 5e-10 above
    # gains 106.09 x 5e-10 = 5.3e-8, below 1e-10 x 952 = 9.5e-8, and stays joined.
    thin = ("c = (True, True, False)\na = cq.Workplane('YZ').box(0.5, 10, 0.25, centered=c)\n"
            "b = cq.Workplane('YZ').workplane(offset=0.25 + {g!r}).box(0.5, 10, 0.25, centered=c)\n"
            "result = a.union(b)\n")
    g_thin = (0.25 + 6e-10) - 0.25
    check("construction: thin pair fill above its share", 5 * g_thin > 1e-10 * 2.5, g_thin)
    check("construction: 10.3 pair fill below its share", 10.3 * 10.3 * gap(5e-10) < 1e-10 * vol, gap(5e-10))
    refused(thin.format(g=6e-10), "fill", "thin pair 6e-10 apart")
    result, log = run(thin.format(g=0.0))
    check("thin pair at exact contact: one solid", [e["solids"] for e in log] == [1], log)
    # (2) A facet of a meshed cylinder (r = 0.001, turned by half a segment so a facet faces +X) 5e-10 from
    # a box face: the mesh faces are parallel, the true cylinder is not a plane. Refused, not joined.
    r_cyl = 0.001
    x_facet = r_cyl * math.cos(math.pi / N)
    curved = (f"cyl = cq.Workplane('XY').transformed(rotate=(0, 0, {-180.0 / N!r})).circle({r_cyl!r}).extrude(1)\n"
              f"box = cq.Workplane('YZ').workplane(offset={x_facet + 5e-10!r})"
              ".box(1, 1, 1, centered=(True, False, False))\n"
              "result = cyl.union(box)\n")
    refused(curved, "curved face", "cylinder facet 5e-10 from a box")
    # (3) Strips at exact contact (g = 0): manifold3d merges the operands before the weld can look (blind
    # check 2C). OCCT keeps two solids up to a 3e-7 strip: refused on the operands. 1e-5 wide: one solid.
    for w in (3e-10, 1e-7):
        refused(PAIR.format(g=0.0, dx=10.3 - w), "strip", f"strip {w} at exact contact")
    result, log = run(PAIR.format(g=0.0, dx=10.3 - 1e-5))
    check("strip 1e-5 at exact contact: one solid", [e["solids"] for e in log] == [1], log)
    # A face query on a welded shape would list the contact faces OCCT removed: refused.
    refused(PAIR.format(g=1e-15, dx=0.0) + "result = result.faces('>Z')", "joined by face contact", "faces")
    # A cut keeps the weld: a 2 x 2 hole through both boxes leaves one solid.
    result, log = run(PAIR.format(g=1e-15, dx=0.0)
                      + "result = result.cut(cq.Workplane('XY').box(2, 2, 30, centered=(True, True, False)))")
    check("cut of a welded pair: one solid", [e["solids"] for e in log] == [1, 1], log)
    check("cut of a welded pair: volume", close(volume(result), vol - 4 * (5.765 + 3.21)), volume(result))
    # A box on a tilted plane: the contact plane is not axis-aligned (OCCT 1 solid, the twin 2 before).
    tilted = ("w = cq.Workplane('XY').transformed(rotate=(21.3, 0, 0))\n"
              "result = w.box(30.1, 20.3, 4.42).union(w.workplane(offset=4.42 / 2 + 3.33 / 2).box(10.1, 8.7, 3.33))")
    result, log = run(tilted)
    check("tilted contact: one solid", [e["solids"] for e in log] == [1], log)
    check("tilted contact: volume", close(volume(result), 30.1 * 20.3 * 4.42 + 10.1 * 8.7 * 3.33), volume(result))
    # The walk's tables: a top on four legs flush with its corners, a back on the top, on a YZ workplane
    # (contact planes x = const). The legs meet the top across fl(fl(h + t/2) - t/2) - fl(h/2 + h/2) =
    # +7.1e-15 and the back overlaps it by fl(h + t) - fl(fl(h + t/2) + t/2) = -1.4e-14 (computed below).
    h, t, s = 62.03, 4.235, 10.75
    below = ((h + t / 2) + (-t / 2)) - ((h / 2) + (h / 2))
    above = (h + t) - ((h + t / 2) + t / 2)
    check("construction: legs gapped, back overlapped", below > 0 > above, (below, above))
    table = (f"h, t, s = {h}, {t}, {s}\nw = cq.Workplane('YZ')\n"
             "top = w.workplane(offset=h + t / 2).box(120.07, 60.03, t)\n"
             "legs = (w.workplane(offset=h / 2).pushPoints([(a * (120.07 - s) / 2, b * (60.03 - s) / 2)"
             " for a in (-1, 1) for b in (-1, 1)]).box(s, s, h))\n"
             "back = w.workplane(offset=h + t).center(0, 20).box(120.07, 20.03, 9.1, centered=(True, True, False))\n"
             "result = top.union(legs).union(back)")
    result, log = run(table)
    want = 120.07 * 60.03 * t + 4 * s * s * h + 120.07 * 20.03 * 9.1
    check("table: legs 4 solids, then one solid twice", [e["solids"] for e in log] == [4, 1, 1], log)
    check("table: delivered one solid", len(result.val().Solids()) == 1, len(result.val().Solids()))
    check("table: volume is the sum of the boxes", close(volume(result), want), (volume(result), want))
    # An unfused stack whose boxes touch cannot be cut (OCCT keeps two solids, the twin cannot split them).
    stack = ("c = (True, True, False)\n"
             "a = cq.Workplane('XY').box(10.3, 10.3, 5.765, centered=c)\n"
             "b = cq.Workplane('XY').workplane(offset=5.765 + 1e-15).box(10.3, 10.3, 3.21, centered=c)\n"
             "result = a.add(b).cut(cq.Workplane('XY').box(2, 2, 30))")
    refused(stack, "overlap or touch", "touching unfused stack")


def centre(result: Any) -> tuple[float, ...]:
    s = [o for o in result.vals() if isinstance(o, cq.Solid)]
    return tuple(float(c) for c in s[0].Center().v)


def near(a: Any, b: Any, tol: float = 1e-9) -> bool:
    return max(abs(float(x) - float(y)) for x, y in zip(a, b, strict=True)) <= tol


def test_cylinder() -> None:
    """Workplane.cylinder (BenchCAD walk: the commonest shim refusal). A cylinder at level n is the n-gon
    prism A_n(r) h. CadQuery: makeCylinder(r, h, offset) with offset (r if x not centred, r if y not centred,
    -h/2 if z centred), turned onto `direct` by Plane(normal=direct), whose x is gp_Ax3's choice."""
    r, h = 2.0, 5.0
    res, _ = run("result = cq.Workplane().cylinder(5, 2)")
    check("cylinder: volume A_n(2) x 5", close(volume(res), area_n(r) * h), volume(res))
    check("cylinder: centred on the origin", near(centre(res), (0, 0, 0)), centre(res))
    faces = res.faces().vals()
    check("cylinder: 3 faces (2 caps, 1 side)", sorted(f.kind for f in faces) == ["cylinder", "plane", "plane"],
          [f.kind for f in faces])
    top = res.faces(">Z").vals()
    check("cylinder: >Z is the cap at z = 2.5", len(top) == 1 and abs(top[0].centre[2] - 2.5) < 1e-12, top)
    res, _ = run("result = cq.Workplane().cylinder(5, 2, centered=False)")
    check("cylinder centered=False: base at z = 0, axis at (2, 2)", near(centre(res), (2, 2, 2.5)), centre(res))
    # direct = +X: gp_Ax3 x = (0, 0, 1), y = z x x = (0, -1, 0); the offset (r, 0, -h/2) becomes r x = (0, 0, 2).
    res, _ = run("result = cq.Workplane().cylinder(5, 2, direct=(1, 0, 0), centered=(False, True, True))")
    check("cylinder direct +X: centre (0, 0, 2)", near(centre(res), (0, 0, 2)), centre(res))
    m = res.val().parts[0]
    lo, hi = m.bounding_box()[:3], m.bounding_box()[3:]
    check("cylinder direct +X: x from -2.5 to 2.5", abs(lo[0] + 2.5) < 1e-12 and abs(hi[0] - 2.5) < 1e-12,
          (lo, hi))
    check("cylinder direct +X: volume unchanged", close(volume(res), area_n(r) * h), volume(res))
    # direct = (1, 2, 3): x = (0, 3, -2) / sqrt(13) (smallest component a), z = (1, 2, 3) / sqrt(14), y = z x x;
    # centred in z only: the axis passes through 2 x + 2 y. OCCT 7.9.3 measured (-1.927248223318863,
    # 1.9606003153401277, -0.6646508024537982) for the same call (4 December 2026).
    x = (0.0, 3 / math.sqrt(13), -2 / math.sqrt(13))
    z = (1 / math.sqrt(14), 2 / math.sqrt(14), 3 / math.sqrt(14))
    y = (z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0])
    want = tuple(2 * a + 2 * b for a, b in zip(x, y, strict=True))
    res, _ = run("result = cq.Workplane().cylinder(5, 2, direct=(1, 2, 3), centered=(False, False, True))")
    check("cylinder direct (1, 2, 3): centre 2 x + 2 y", near(centre(res), want, 1e-12), (centre(res), want))
    check("cylinder direct (1, 2, 3): hand value equals OCCT's",
          near(want, (-1.927248223318863, 1.9606003153401277, -0.6646508024537982), 1e-12), want)
    # A tie, direct = (1, 1, 1): b is taken as the smallest, |a| > |c| fails, so x = (c, 0, -a) / |.| =
    # (1, 0, -1) / sqrt(2) (OCCT 7.9.3 gives the same); the offset r x puts the axis through (sqrt 2, 0, -sqrt 2).
    res, _ = run("result = cq.Workplane().cylinder(5, 2, direct=(1, 1, 1), centered=(False, True, True))")
    check("cylinder direct (1, 1, 1): centre (sqrt 2, 0, -sqrt 2)",
          near(centre(res), (math.sqrt(2), 0, -math.sqrt(2)), 1e-12), centre(res))
    # On a box top: base cap on the face z = 1, fused into one solid.
    res, log = run('result = cq.Workplane().box(10, 10, 2).faces(">Z").workplane()'
                   '.cylinder(4, 1.5, centered=(True, True, False))')
    check("cylinder on a box: volume 200 + A_n(1.5) x 4", close(volume(res), 200 + area_n(1.5) * 4), volume(res))
    check("cylinder on a box: one fuse, one solid", [e["kind"] for e in log] == ["fuse"] and log[0]["solids"] == 1,
          log)
    res, _ = run("result = cq.Workplane().rarray(5, 1, 2, 1).cylinder(2, 1)")
    check("cylinders at two points: 2 x A_n(1) x 2", close(volume(res), 2 * area_n(1.0) * 2), volume(res))
    # Every arm of the gp_Ax3 rule (blind check), by hand: zero the smallest component, turn the other two.
    for d, x_want in (((3, 1, 2), (-2, 0, 3)), ((2, 1, 3), (3, 0, -2)), ((1, 3, 2), (0, -2, 3)),
                      ((1, 2, 3), (0, 3, -2)), ((3, 2, 1), (-2, 3, 0)), ((2, 3, 1), (3, -2, 0))):
        got = cq._ax3_xdir(cq.np.array(d, dtype=float) / math.sqrt(14))
        check(f"gp_Ax3 x for {d}", near(got, [c / math.sqrt(13) for c in x_want], 1e-15), got)
    # Kernel size limit (Codex review): OCCT gives 2/3 of pi r^2 h at h = 1e-7, an invalid solid at r = 1e-7.
    refused("result = cq.Workplane().cylinder(1e-6, 2)", "at most 1e-6")
    refused("result = cq.Workplane().cylinder(5, 1e-7)", "at most 1e-6")
    res, _ = run("result = cq.Workplane().cylinder(2e-6, 2)")
    check("cylinder h = 2e-6: A_n(2) x 2e-6", close(volume(res), area_n(2.0) * 2e-6, 1e-9), volume(res))
    for code, what in (("result = cq.Workplane().cylinder(5, 2, angle=180)", "cylinder(angle)"),
                       ("result = cq.Workplane().cylinder(5, 2, clean=False)", "cylinder(clean=False)"),
                       ("result = cq.Workplane().cylinder(0, 2)", "height or radius")):
        refused(code, what)


def hexagon(d: float, circumscribed: bool = False) -> float:
    """Area of a regular hexagon whose vertices (sides when circumscribed) lie on the circle of diameter d."""
    r = d / 2 / (math.cos(math.pi / 6) if circumscribed else 1.0)
    return 3 * r * r * math.sin(math.pi / 3)


def test_polygon() -> None:
    """Workplane.polygon: planar sides, so the volume is the polygon prism at every level."""
    for n in (64, 1024):
        res, _ = run("result = cq.Workplane().polygon(6, 10).extrude(2)", n)
        check(f"polygon(6, 10) x 2 at n={n}: 3 x 25 x sin(60) x 2", close(volume(res), hexagon(10) * 2, 1e-13),
              volume(res))
    check("hexagon formula equals OCCT's volume", close(hexagon(10) * 2, 129.903810567666, 1e-13))
    res, _ = run("result = cq.Workplane().polygon(6, 10, circumscribed=True).extrude(2)")
    check("polygon circumscribed: r = 5 / cos(30)", close(volume(res), hexagon(10, True) * 2, 1e-13), volume(res))
    res, _ = run('result = cq.Workplane().box(40, 20, 3).faces(">Z").workplane()'
                 '.pushPoints([(-10, 0), (10, 0)]).polygon(6, 6).cutThruAll()')
    check("two hexagonal holes: 2400 - 2 x hex(6) x 3", close(volume(res), 2400 - 2 * hexagon(6) * 3), volume(res))
    res, _ = run("result = cq.Workplane().polygon(6, 10).extrude(2)")
    check("hexagon prism: 6 side faces (#Z), 2 caps (|Z)",
          len(res.faces("#Z").vals()) == 6 and len(res.faces("|Z").vals()) == 2,
          (len(res.faces("#Z").vals()), len(res.faces("|Z").vals())))
    refused("result = cq.Workplane().polygon(2, 10).extrude(2)", "fewer than 3 sides")
    refused("result = cq.Workplane().polygon(3.0, 10).extrude(2)", "not an int")
    # Vertex positions (blind check): polygon(4, 2) has vertices at (1, 0), (0, 1), (-1, 0), (0, -1); turned by
    # half a step when circumscribed, with r = 1 / cos 45, at (+-1, +-1).
    for code, want in (("polygon(4, 2)", [(-1, 0), (0, -1), (0, 1), (1, 0)]),
                       ("polygon(4, 2, circumscribed=True)", [(-1, -1), (-1, 1), (1, -1), (1, 1)])):
        res, _ = run(f"result = cq.Workplane().{code}.vertices()")
        got = sorted((round(float(v.p[0]), 12) + 0.0, round(float(v.p[1]), 12) + 0.0) for v in res.vals())
        check(f"{code}: vertices", got == [(float(x), float(y)) for x, y in want], got)
    # Side length (Codex review): OCCT merges sides of 3e-8 mm. polygon(100, 1e-6) refused; a hexagon with
    # sides of 1.1e-6 mm (d = 2.2e-6) builds, area 3 r^2 sin 60.
    refused("result = cq.Workplane().polygon(100, 1e-6).extrude(1)", "polygon sides at most 1e-6")
    # CadQuery's last point (i = n) lands r x (cos 2 pi - 1, sin 2 pi) from the first: about 2.4e-16 r, so
    # 1.2e-7 mm at d = 1e9, where OCCT leaves the wire open (Codex review r2): refused.
    refused("result = cq.Workplane().polygon(6, 1e9).extrude(3)", "seam")
    res, _ = run("result = cq.Workplane().polygon(6, 2.2e-6).extrude(1)")
    check("hexagon with 1.1e-6 sides", close(volume(res), hexagon(2.2e-6), 1e-9), (volume(res), hexagon(2.2e-6)))


L_PTS = "[(0, 0), (10, 0), (10, 4), (4, 4), (4, 8), (0, 8)]"  # an L: 10 x 4 plus 4 x 4, area 56 (by hand)


def test_line_outlines() -> None:
    """polyline, lineTo, line, hLine, vLine, hLineTo, vLineTo, close (pending edges closed into a wire)."""
    res, _ = run(f"result = cq.Workplane().polyline({L_PTS}).close().extrude(3)")
    check("polyline L: 56 x 3", close(volume(res), 168.0, 1e-13), volume(res))
    res, _ = run(f"result = cq.Workplane().polyline({L_PTS}[::-1]).close().extrude(3)")
    check("polyline L clockwise: 56 x 3", close(volume(res), 168.0, 1e-13), volume(res))
    px = res.faces("+X").vals()
    check("clockwise L: +X picks the faces at x = 10 and x = 4",
          sorted(round(float(f.centre[0]), 9) for f in px) == [4.0, 10.0], [f.centre for f in px])
    check("clockwise L: >X is the face at x = 10", abs(res.faces(">X").vals()[0].centre[0] - 10) < 1e-12)
    check("clockwise L: 6 side faces", len(res.faces("#Z").vals()) == 6, len(res.faces("#Z").vals()))
    for code, case in (
            ("cq.Workplane().moveTo(0, 0).lineTo(10, 0).lineTo(10, 4).lineTo(0, 4).close()", "lineTo"),
            ("cq.Workplane().moveTo(1, 1).hLine(10).vLine(4).hLine(-10).close()", "hLine, vLine"),
            ("cq.Workplane().moveTo(0, 0).hLineTo(10).vLineTo(4).hLineTo(0).close()", "hLineTo, vLineTo"),
            ("cq.Workplane().transformed(rotate=(0, 0, 30), offset=(5, 7, 0)).moveTo(1, 2).hLineTo(11).vLineTo(6)"
             ".hLineTo(1).close()", "hLineTo, vLineTo on a turned plane"),
            ("cq.Workplane().transformed(rotate=(15, 25, 0), offset=(3, -4, 2)).moveTo(-1, 1).hLine(10).vLine(4)"
             ".line(-10, 0).close()", "hLine, vLine, line on a turned plane"),
            ("cq.Workplane().moveTo(2, 3).line(10, 0).line(0, 4).line(-10, 0).close()", "line"),
            ("cq.Workplane().polyline([(0, 0), (10, 0), (10, 4), (0, 4), (0, 0)]).close()", "closed polyline"),
            ('cq.Workplane("XZ").polyline([(0, 0), (10, 0), (10, 4), (0, 4)]).close()', "XZ plane"),
            ("cq.Workplane().transformed(rotate=(20, 30, 40), offset=(1e3, -7, 3))"
             ".polyline([(0, 0), (10, 0), (10, 4), (0, 4)]).close()", "turned plane far out")):
        res, _ = run(f"result = {code}.extrude(3)")
        check(f"10 x 4 x 3 by {case}", close(volume(res), 120.0, 1e-12), volume(res))
    res, _ = run('result = cq.Workplane().box(20, 20, 5).faces(">Z").workplane()'
                 '.polyline([(-2, -2), (2, -2), (2, 2), (-2, 2)]).close().cutThruAll()')
    check("polyline square cut through: 2000 - 16 x 5", close(volume(res), 1920.0, 1e-13), volume(res))
    # The close() gap, last point at (g, 0): closed within CLOSE_SLACK (1e-12), refused up to CadQuery's 1e-6,
    # a closing segment above it (area 40 - 2 g by the shoelace sum, so 120 - 6 g; OCCT: 119.999988 at 2e-6).
    gap = "cq.Workplane().polyline([(0, 0), (10, 0), (10, 4), (0, 4), ({g}, 0)]).close().extrude(3)"
    res, _ = run("result = " + gap.format(g=5e-13))
    check("close gap 5e-13: closed", close(volume(res), 120.0, 1e-12), volume(res))
    for g in (2e-12, 5e-10, 9e-7, 1e-6):
        refused("result = " + gap.format(g=g), "close() gap", f"g={g}")
    # Above CLOSE_EDGE a closing segment is added. The last point (g, g), g = 2e-6, keeps that segment clear of
    # the bottom edge (a point (g, 0) would fold back onto it: refused as self-contact); shoelace 40 - 2 g.
    res, _ = run("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 4), (0, 4), (2e-6, 2e-6)]).close()"
                 ".extrude(3)")
    check("close gap 2.8e-6: closing segment, 120 - 6 g", abs(volume(res) - (120 - 6 * 2e-6)) < 1e-12, volume(res))
    refused("result = " + gap.format(g=2e-6), "touches itself", "closing segment back along an edge")
    # A thin outline (Codex review): 10 x 2e-6, closing 5e-13 short. Inside CLOSE_SLACK, but the bias
    # (about 0.05 x gap x perimeter x height) beats 1e-9 x volume: refused. The same gap on 10 x 4 is closed.
    refused("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 2e-6), (0, 2e-6), (0, 5e-13)]).close()"
            ".extrude(3)", "volume bias")
    # Codex review r2. An internal joint 5e-13 apart on the same thin outline: refused by the same budget.
    refused("result = cq.Workplane().polyline([(0, 0), (10, 0)]).moveTo(10, 5e-13).lineTo(10, 2e-6)"
            ".lineTo(0, 2e-6).close().extrude(3)", "volume bias", "internal joint")
    # Codex review r3: the budget sums the gaps. On 10 x 0.001 (perimeter 20.002, area 0.01) the budget is
    # 1e-10 x 0.01 / 20.002 = 5.0e-14 mm: one internal gap of 4e-14 builds (shoelace 0.01 - 2e-13 by hand),
    # two of them (8e-14) are refused. A largest-gap rule would build both.
    gaps = ("result = cq.Workplane().polyline([(0, 0), (10, 0)]).moveTo(10, {g1}).lineTo(10, 0.001)"
            ".lineTo(0, 0.001).moveTo({g2}, 0.001).lineTo(0, 0).close().extrude(3)")
    for g1, g2 in (("4e-14", "0"), ("0", "4e-14")):
        res, _ = run(gaps.format(g1=g1, g2=g2))
        check(f"one internal gap ({g1}, {g2}) on 10 x 0.001: built", close(volume(res), 0.03, 1e-12), volume(res))
    refused(gaps.format(g1="4e-14", g2="4e-14"), "volume bias", "two 4e-14 gaps")
    # Codex review r3: the area is taken relative to the first vertex. Square 0.0132 at x = 1e6: by construction
    # its sides are fl(1e6 + 0.0132) - 1e6 (exact, Sterbenz) and 0.0132; the uncentred sum was 3.5e-9 low.
    x0, s = 1e6, 0.0132
    sq = np.array([[x0, 0.0], [x0 + s, 0.0], [x0 + s, s], [x0, s]])
    want = ((x0 + s) - x0) * s
    check("outline area 1e6 mm out: centred", abs(cq._outline_area(sq) - want) <= 1e-15 * want,
          cq._outline_area(sq) - want)
    # A triangle whose apex is 1e-7 from the opposite side: OCCT 6e-7 mm3, the mesh 1.5e-6: refused. A plain
    # triangle (0, 0), (10, 0), (4, 3): area 15 by hand.
    refused("result = cq.Workplane().polyline([(0, 0), (10, 0), (4, 1e-7)]).close().extrude(3)", "touches itself")
    res, _ = run("result = cq.Workplane().polyline([(0, 0), (10, 0), (4, 3)]).close().extrude(3)")
    check("triangle: 15 x 3", close(volume(res), 45.0, 1e-13), volume(res))
    # Corners 7e-10 off the plane (real 3D input, not round-off): refused.
    refused("result = cq.Workplane().polyline([(0, 0, 0), (10, 0, 7e-10), (10, 2e-6, 0), (0, 2e-6, 7e-10)])"
            ".close().extrude(3)", "off the workplane")
    # Far from the origin the slack stays capped at 1e-9: a 4.8e-7 gap 1e9 mm out is refused.
    refused("result = cq.Workplane().transformed(offset=(1e9, 0, 0)).polyline([(0, 0), (1e5, 0), (1e5, 1e5),"
            " (0, 1e5), (4.8e-7, 0)]).close().extrude(3)", "close() gap")
    res, _ = run("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 4), (0, 4), (0, 5e-13)]).close()"
                 ".extrude(3)")
    check("gap 5e-13 on 10 x 4: closed", close(volume(res), 120.0, 1e-12), volume(res))
    # Segment length (blind check): a collinear extra point 9e-7 below (10, 4) is refused, 2e-6 builds 120.
    refused("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 4 - 9e-7), (10, 4), (0, 4)]).close()"
            ".extrude(3)", "segment at most 1e-6")
    res, _ = run("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 4 - 2e-6), (10, 4), (0, 4)]).close()"
                 ".extrude(3)")
    check("collinear 2e-6 segment: 120", close(volume(res), 120.0, 1e-12), volume(res))
    refused("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 4), (0, 4)]).wire().extrude(1)",
            "an open wire")
    res, _ = run("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 4), (0, 4), (0, 0)]).wire().extrude(3)")
    check("explicit wire() of a closed chain: 120", close(volume(res), 120.0, 1e-13), volume(res))
    # Self-contact (Codex review): the outline's vertex (4, 2) lies on its segment (1, 5)-(5, 1); OCCT builds an
    # invalid solid. A crossing without a shared point is refused too.
    refused("result = cq.Workplane().polyline([(0, 4), (1, 5), (5, 1), (0, 2), (4, 2)]).close().extrude(3)",
            "touches itself")
    try:
        run("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 4), (0, 4), (0, 0)]).extrude(3)")
        check("polyline without close: no pending wire", False, "built")
    except ValueError as exc:
        check("polyline without close: CadQuery's error", "No pending wires" in str(exc), str(exc))
    try:
        run("result = cq.Workplane().polyline([(0, 0), (10, 0), (10, 4)], forConstruction=True).close().extrude(3)")
        check("construction polyline: nothing to close", False, "built")
    except ValueError as exc:
        check("construction polyline: no start point", "No start point" in str(exc), str(exc))
    for code, what in (
            ("cq.Workplane().polyline([(0, 0), (10, 0)]).moveTo(20, 0).lineTo(20, 4).lineTo(0, 4).close()",
             "one chain"),
            ("cq.Workplane().polyline([(0, 0), (10, 0), (10, 0), (0, 4)]).close()", "segment at most 1e-6"),
            ("cq.Workplane().pushPoints([(0, 0, 1)]).lineTo(10, 0).lineTo(10, 4).lineTo(0, 4).close()",
             "wire off the workplane"),
            ("cq.Workplane().polyline([(0, 0), (10, 4), (10, 0), (0, 4)]).close()", "crosses itself")):
        refused(f"result = {code}.extrude(3)", what)
    refused("result = cq.Workplane().polyline([(0, 0), (10, 0)]).vertices()", "vertices of a face, solid or edge")


def test_edges() -> None:
    """Step A of docs/design/twin-chamfer-fillet.md: edges and edge selectors. Truth by construction: a box's 12
    edges and their midpoints; circle centres where the axis meets the plane; a seam (OCCT's line edge of every
    full cylinder face) at r along the gp_Ax2 x direction of the construction axis: +X for circle() and for
    cylinder() along +Z, -X for hole() (bore along -Z: zero the smallest component, (c, 0, -a) = (-1, 0, 0)),
    +Z for cylinder(direct=+X) ((-c, 0, a) = (0, 0, 1)). OCCT 7.9.3 gave the same on 4 December 2026."""

    def centres(wp: Any) -> list[tuple[str, float, float, float]]:
        return sorted((e.geomType(), *(round(float(c), 9) + 0.0 for c in e.centre)) for e in wp.vals())

    box = "cq.Workplane().box(20, 12, 6)"
    res, _ = run("result = " + box)
    wp = cq.Workplane().add(res.val())
    check("box: 12 edges", wp.edges().size() == 12, wp.edges().size())
    check("box >Z: 4 top midpoints", centres(wp.edges(">Z")) == sorted(
        [("LINE", 0.0, 6.0, 3.0), ("LINE", 0.0, -6.0, 3.0), ("LINE", 10.0, 0.0, 3.0), ("LINE", -10.0, 0.0, 3.0)]),
        centres(wp.edges(">Z")))
    check("box |Z: 4 verticals", centres(wp.edges("|Z")) == sorted(
        ("LINE", x, y, 0.0) for x in (10.0, -10.0) for y in (6.0, -6.0)), centres(wp.edges("|Z")))
    sizes = {s: wp.edges(s).size() for s in ("<Z", "#Z", ">Z or <Z", " >Z  or <X ")}
    check("box <Z 4, #Z 8, >Z or <Z 8, >Z or <X 7 (one shared edge)",
          sizes == {"<Z": 4, "#Z": 8, ">Z or <Z": 8, " >Z  or <X ": 7}, sizes)
    side = cq.Workplane().add(res.val()).faces("#Z").edges().size()
    check("faces(#Z).edges(): 16 incidences, 12 distinct", side == 12, side)
    check("faces(>Z).edges(): 4", cq.Workplane().add(res.val()).faces(">Z").edges().size() == 4)

    res, _ = run("result = cq.Workplane().cylinder(8, 5)")
    wp = cq.Workplane().add(res.val())
    check("cylinder: 2 circles and the seam at +X", centres(wp.edges()) == [
        ("CIRCLE", 0.0, 0.0, -4.0), ("CIRCLE", 0.0, 0.0, 4.0), ("LINE", 5.0, 0.0, 0.0)], centres(wp.edges()))
    check("cylinder |Z and >X: the seam; #Z: none", centres(wp.edges("|Z")) == centres(wp.edges(">X"))
          == [("LINE", 5.0, 0.0, 0.0)] and wp.edges("#Z").size() == 0)
    res, _ = run("result = cq.Workplane().cylinder(8, 5, direct=(1, 0, 0))")
    got = centres(cq.Workplane().add(res.val()).edges(">Z"))
    check("cylinder direct +X: >Z is the seam alone, at (0, 0, 5)", got == [("LINE", 0.0, 0.0, 5.0)], got)

    for label, code, seam, top in (
            ("hole", box + ".faces('>Z').workplane().hole(4)", (-2.0, 0.0, 0.0), (0.0, 0.0, 3.0)),
            ("offset hole", box + ".faces('>Z').workplane().center(3, 2).hole(4)", (1.0, 2.0, 0.0), (3.0, 2.0, 3.0)),
            ("circle cutThruAll", box + ".faces('>Z').workplane().circle(2).cutThruAll()", (2.0, 0.0, 0.0),
             (0.0, 0.0, 3.0))):
        res, _ = run("result = " + code)
        wp = cq.Workplane().add(res.val())
        seams = [c for c in centres(wp.edges("|Z")) if abs(abs(c[1]) - 10.0) > 1e-9]
        check(f"{label}: 15 edges, |Z 5, seam at {seam}", wp.edges().size() == 15 and wp.edges("|Z").size() == 5
              and seams == [("LINE", *seam)], (wp.edges().size(), seams))
        check(f"{label}: >Z is 4 lines and the rim at {top}", ("CIRCLE", *top) in centres(wp.edges(">Z"))
              and wp.edges(">Z").size() == 5, centres(wp.edges(">Z")))
    # On >X the workplane's x direction is Z x X = +Y, so the hole's seam is at local -X = -Y.
    res, _ = run("result = " + box + ".faces('>X').workplane().hole(4)")
    wp = cq.Workplane().add(res.val())
    check("hole on >X: seam at (0, -2, 0), >X 5, #Z 9", ("LINE", 0.0, -2.0, 0.0) in centres(wp.edges("#Z"))
          and wp.edges(">X").size() == 5 and wp.edges("#Z").size() == 9, centres(wp.edges("#Z")))

    # Selector key boundary (CTX_TOL 1e-4, guard 1e-6): a second box whose top is d higher.
    two = "result = cq.Workplane().box(4, 4, 6).union(cq.Workplane().box(4, 4, 6).translate((10, 0, {d})))"
    for d, want in ((1e-4 - 2e-6, 8), (1e-4 + 2e-6, 4)):
        res, _ = run(two.format(d=d))
        n = cq.Workplane().add(res.val()).edges(">Z").size()
        check(f"edge cluster, top step {d}: {want}", n == want, n)
    refused(two.format(d=1e-4) + ".edges('>Z')", "cluster boundary")

    # Refusals. extrude(both=True) of a circle: OCCT keeps two half cylinders (4 faces, measured); the twin
    # keeps them apart too, and their shared circle is an edge between curved faces.
    res, _ = run("result = cq.Workplane().circle(2).extrude(3, both=True)")
    check("extrude(both) circle: 4 faces as OCCT", len(res.val().Faces()) == 4, len(res.val().Faces()))
    for code, what in (
            ("cq.Workplane().circle(2).extrude(3, both=True).edges()", "two curved faces"),
            ("cq.Workplane().cylinder(20, 5).cut(cq.Workplane('YZ').cylinder(20, 2)).edges()", "two curved faces"),
            (box + ".cut(cq.Workplane().transformed(rotate=(30, 0, 0)).cylinder(30, 2)).edges()", "full circle"),
            (box + ".cut(cq.Workplane().center(10, 0).cylinder(10, 3)).edges()", "full circle"),
            ("cq.Workplane().cylinder(4, 2, centered=(True, True, False)).union(cq.Workplane().cylinder(4, 2, "
             "direct=(0, 0, -1), centered=(True, True, False))).edges()", "coaxial cylinders"),
            (box + ".edges('+Z')", "edge selector"), (box + ".edges('Z')", "edge selector"),
            (box + ".edges('>Z and |X')", "edge selector"), (box + ".edges('>Z').val()", "positional pick"),
            (box + ".edges('>Z').vertices()", "vertices of"), (box + ".edges('>Z').workplane()", "selected edges"),
            ("cq.Workplane().cylinder(8, 5).edges('>Z').lineTo(1, 1)", "selected edge"),
            # Blind check of loop/twin-edges: a bore cut again by a coaxial tool of one radius keeps the first
            # seam in OCCT (or splits the face); a two-sided cut of a circle fuses two such halves.
            (box + ".faces('>Z').workplane().circle(2).cutThruAll().faces('>Z').workplane().hole(4)"
             ".edges('|Z')", "coaxial cylinders"),
            (box + ".faces('>Z').workplane().hole(4).cut(cq.Workplane().cylinder(20, 2)).edges()",
             "coaxial cylinders"),
            (box + ".faces('>Z').workplane().hole(4, 4).faces('>Z').workplane().circle(2).cutThruAll()"
             ".edges()", "coaxial cylinders"),
            (box + ".faces('>Z').workplane(offset=-3).circle(2).cutBlind(4, both=True).edges()",
             "coaxial cylinders"),
            ("cq.Workplane().cylinder(4, 2, centered=(True, True, False)).union(cq.Workplane()"
             ".workplane(offset=4).cylinder(4, 2, centered=(True, True, False))).edges()", "coaxial cylinders")):
        refused("result = " + code, what)

    # D19 (ruled by Bilal, 5 December 2026; PR #60 for faces): never a wrong number. OCCT's edge order is not
    # reproduced, so every single pick on a selection of several edges refuses, whichever way it is made.
    for pick in (".val()", ".first()", ".last()", ".vals()[0]", ".vals()[-1]", ".vals()[1:]", ".vals().pop()",
                 ".edges('#Z').first()"):
        refused("result = " + box + ".edges('>Z')" + pick, "positional pick", pick)
    refused("result = " + box + ".faces('>Z').edges().last()", "positional pick", "faces(>Z).edges().last()")
    refused("result = " + box + ".val().Edges()[0]", "positional pick", "Solid.Edges()[0]")
    # item() is mirrored since PR #60 (merged in with main): on several edges it refuses like any other pick.
    refused("result = " + box + ".edges('>Z').item(0)", "positional pick", "item(0)")
    # A selection of exactly one edge answers: the box's top edge at x = +10 runs along Y, midpoint (10, 0, 3).
    one, _ = run("result = " + box + ".edges('>Z').edges('>X')")
    for how, edge in (("val()", one.val()), ("first()", one.first().val()), ("last()", one.last().val()),
                      ("vals()[0]", one.vals()[0]), ("item(0)", one.item(0).val())):
        got = tuple(float(c) for c in edge.Center().v)
        check(f"one edge answered by {how}: midpoint (10, 0, 3)", edge.geomType() == "LINE" and near(
            got, (10.0, 0.0, 3.0), 1e-12), (edge.geomType(), got))
    # The selection signature is the same at every level (analytic centres, sorted).
    sigs = []
    for n in (64, 1024):
        cq.set_level(n)
        ns: dict[str, Any] = {"cq": cq}
        exec("r = " + box + ".faces('>Z').workplane().hole(4).edges('>Z or |Z')", ns)
        sigs.append([s for s in cq.SELECTIONS if s.startswith("edges(")])
    check("edge selection signature: same at 64 and 1024 segments", sigs[0] == sigs[1] and len(sigs[0]) == 1, sigs)


# Codex r1 of loop/twin-edges (P2 rows 1, 2, 4, 5, 6), one test per row. Each part was measured in CadQuery 2.8 /
# OCCT on 5 December 2026 (../twin-chamfer-fillet-measure/probe_r1-after.txt); expected values here are by hand.
def edge_centres(wp: Any) -> list[tuple[str, float, float, float]]:
    return sorted((e.geomType(), *(round(float(c), 9) + 0.0 for c in e.centre)) for e in wp.vals())


def test_r1_row2_seam_per_circle() -> None:
    # Row 2: a circle's seam lies along its own wire's x direction. Inner circle on a workplane turned 45 degrees:
    # (2 cos 45, 2 sin 45) = (sqrt 2, sqrt 2); both turned 30 then the inner 45 more: outer (6 cos 30, 6 sin 30),
    # inner (2 cos 75, 2 sin 75); seams at mid height 1.5.
    r2 = math.sqrt(2.0)
    c75, s75 = 2 * math.cos(math.radians(75)), 2 * math.sin(math.radians(75))
    for label, code, want in (
            ("inner circle turned 45", "cq.Workplane().circle(6).transformed(rotate=(0, 0, 45)).circle(2).extrude(3)",
             [(6.0, 0.0, 1.5), (r2, r2, 1.5)]),
            ("outer turned 30, inner 75", "cq.Workplane().transformed(rotate=(0, 0, 30)).circle(6)"
             ".transformed(rotate=(0, 0, 45)).circle(2).extrude(3)",
             [(6 * math.cos(math.radians(30)), 3.0, 1.5), (c75, s75, 1.5)])):
        res, _ = run("result = " + code)
        got = [c[1:] for c in edge_centres(cq.Workplane().add(res.val()).edges("|Z"))]
        check(f"row 2, {label}: seams at {want}", len(got) == 2 and all(
            any(near(g, w) for g in got) for w in want), got)



def test_r1_row1_half_cylinders() -> None:
    # Row 1: a later boolean touching a half cylinder of extrude(both=True) may join the halves in OCCT (coaxial
    # fuse: 3 faces; a box notch across the split: 8, not 9): faces refused. A box standing clear keeps them:
    # 2 half walls + 2 caps + 6 box faces = 10.
    both = "cq.Workplane().circle(2).extrude(4, both=True)"
    for code in (both + ".union(cq.Workplane().circle(2).extrude(6))",
                 both + ".cut(cq.Workplane().center(2, 0).box(1, 1, 2))"):
        refused("result = " + code + ".faces()", "half cylinder", code)
    res, _ = run("result = " + both + ".union(cq.Workplane().center(10, 0).box(1, 1, 1))")
    check("row 1: halves with a box 6 mm clear: 10 faces", len(res.val().Faces()) == 10, len(res.val().Faces()))



def test_r1_row6_separated_coaxial() -> None:
    # Row 6: coaxial cylinders of one radius in one boolean but standing apart keep their own seams: +X for direct
    # +Z, -X for direct -Z (gp_Ax2 x direction of -Z), each at its mid height. Gap 0.5: answered; gap 2e-6: refused
    # by the facet-depth rule (`_refuse_close`) before the coaxial rule is reached; touching (gap 0): refused, as a
    # stack.
    for gap in (6.0, 0.5):
        code = ("cq.Workplane().cylinder(4, 2, centered=(True, True, False)).union(cq.Workplane()"
                f".workplane(offset={8 + gap}).cylinder(4, 2, direct=(0, 0, -1), centered=(True, True, False)))")
        res, _ = run("result = " + code)
        got = edge_centres(cq.Workplane().add(res.val()).edges())
        want = sorted([("CIRCLE", 0.0, 0.0, 0.0), ("CIRCLE", 0.0, 0.0, 4.0), ("CIRCLE", 0.0, 0.0, 4.0 + gap),
                       ("CIRCLE", 0.0, 0.0, 8.0 + gap), ("LINE", 2.0, 0.0, 2.0), ("LINE", -2.0, 0.0, 6.0 + gap)])
        check(f"row 6: separated coaxial cylinders, gap {gap}: 6 edges, two seams", len(got) == 6 and all(
            g[0] == w[0] and near(g[1:], w[1:]) for g, w in zip(got, want, strict=True)), got)
    refused("result = cq.Workplane().cylinder(4, 2, centered=(True, True, False)).union(cq.Workplane()"
            ".workplane(offset=8).cylinder(4, 2, direct=(0, 0, -1), centered=(True, True, False))).edges()",
            "coaxial cylinders", "touching")
    refused("result = cq.Workplane().cylinder(4, 2, centered=(True, True, False)).union(cq.Workplane()"
            ".workplane(offset=8.000002).cylinder(4, 2, direct=(0, 0, -1), centered=(True, True, False))).edges()",
            "facet depth", "gap 2e-6")



def test_r1_row4_edge_identity() -> None:
    # Row 4: one shape on the stack twice, or with its own faces or solids, counts each edge once (a box 20 x 2 x 2
    # cut by a 2 x 4 x 4 box: two 9 x 2 x 2 boxes, 12 edges each, 24); faces from two faces() calls of one shape
    # share edges (4 top + 4 bottom per box: 16). Two shapes whose edges coincide are refused: OCCT shares the
    # edges a boolean leaves untouched (a box and that box with a hole: 15, not 27).
    split = "cq.Workplane().box(20, 2, 2).cut(cq.Workplane().box(2, 4, 4))"
    for label, code, want in (
            ("twice", "s = " + split + ".val(); result = cq.Workplane().add(s).add(s)", 24),
            ("with its top faces", "c = " + split + "; result = cq.Workplane().add(c.val()).add(c.faces('>Z'))", 24),
            ("with its solids", "c = " + split + "; result = cq.Workplane().add(c.val()).add(c.solids())", 24),
            ("faces of two calls", "c = " + split + "; result = cq.Workplane().add(c.faces('>Z')).add(c.faces('<Z'))",
             16)):
        res, _ = run(code)
        check(f"row 4: compound {label}: {want} edges", res.edges().size() == want, res.edges().size())
    for code in ("b = cq.Workplane().box(4, 4, 4); result = cq.Workplane().add(b.val())"
                 ".add(b.faces('>Z').workplane().hole(1).val()).edges()",
                 "result = cq.Workplane().add(cq.Workplane().box(2, 2, 2).val()).add(cq.Workplane().box(2, 2, 2)"
                 ".val()).edges()"):
        refused(code, "coincide", code[:40])



def test_r1_row5_unordered_copies() -> None:
    # Row 5: the unordered mark survives tag/workplaneFromTagged, add() and copyWorkplane(): val() stays refused.
    sel = "cq.Workplane().box(2, 4, 6).edges('>Z')"
    for code in (sel + ".tag('t').end().end().workplaneFromTagged('t').val()",
                 "cq.Workplane().add(" + sel + ").val()",
                 "cq.Workplane().copyWorkplane(" + sel + ").val()",
                 "cq.Workplane().add(cq.Workplane().box(2, 2, 2).union(cq.Workplane().center(10, 0).box(2, 2, 2))"
                 ".solids()).val()"):
        refused("result = " + code, "positional pick", code[-40:])


PLATE = "cq.Workplane().box(20, 20, 4).faces('>Z').workplane()"


def test_r2_row1_hidden_tangency() -> None:
    # Codex r2 row 1: a hole tangent to another hole, to a side face or inside a boss (OCCT splits faces and edges
    # there; two d5 holes 5 mm apart: 10 faces, 23 edges) is refused, also with the hole's frame turned (no mesh
    # vertex on the tangent line) and with a true overlap of 1e-6 that the facets hide. Clear by more than
    # REFUSE_GAP: answered, by hand: plate 6 faces and 12 edges, each through hole 1 face and 3 edges (2 rims and
    # a seam). Centres (3, 4 + 2.5e-6) stand 5 + 2e-6 apart: 2e-6 clear.
    for label, code in (
            ("two holes tangent", PLATE + ".pushPoints([(0, 0), (3, 4)]).hole(5)"),
            ("two holes overlapping 1e-6", PLATE + ".pushPoints([(0, 0), (3, 4 - 1.25e-6)]).hole(5)"),
            ("hole tangent to a side", PLATE + ".pushPoints([(7.5, 0)]).hole(5)"),
            ("hole tangent to a side, frame turned 10", PLATE + ".center(7.5, 0).transformed(rotate=(0, 0, 10))"
             ".hole(5)"),
            ("hole tangent inside a boss, turned 10", "cq.Workplane().circle(5).extrude(4).faces('>Z').workplane()"
             ".center(3, 0).transformed(rotate=(0, 0, 10)).hole(4)")):
        for query in (".faces()", ".edges()"):
            refused("result = " + code + query, "tangentially", label + query)
    for label, code, faces, edges in (
            ("two holes 0.41 apart", PLATE + ".pushPoints([(0, 0), (3, 4.5)]).hole(5)", 8, 18),
            ("two holes 2e-6 clear", PLATE + ".pushPoints([(0, 0), (3, 4 + 2.5e-6)]).hole(5)", 8, 18),
            ("hole 0.5 from a side", PLATE + ".pushPoints([(7, 0)]).hole(5)", 7, 15),
            ("hole 2e-6 from a side", PLATE + ".pushPoints([(7.5 - 2e-6, 0)]).hole(5)", 7, 15)):
        res, _ = run("result = " + code)
        got = (res.faces().size(), res.edges().size())
        check(f"r2 row 1: {label}: {faces} faces, {edges} edges", got == (faces, edges), got)


def test_r2_row2_unordered_through_builders() -> None:
    # Codex r2 row 2: one shape per selected edge keeps the edges' unordered mark (OCCT put the first box at
    # (-5, 0, 5), the twin at (0, -5, 5)): first() and val() refused. Order free uses stay answered: 4 boxes,
    # and combine=True on a 10 mm cube adds 3/4 of each 1 mm box (centred on an edge, a quarter inside): 1003.
    sel = "cq.Workplane().box(10, 10, 10).edges('>Z')"
    for code in (sel + ".box(1, 1, 1, combine=False).first()", sel + ".box(1, 1, 1, combine=False).val()",
                 sel + ".cylinder(1, 0.5, combine=False).first()"):
        refused("result = " + code, "positional pick", code[-45:])
    res, _ = run("result = " + sel + ".box(1, 1, 1, combine=False)")
    check("r2 row 2: 4 boxes on the top edges", res.size() == 4, res.size())
    res, _ = run("result = " + sel + ".box(1, 1, 1)")
    check("r2 row 2: combine=True: volume 1003", close(volume(res), 1003.0), volume(res))


def test_r2_row3_stack_union_guards() -> None:
    # Codex r2 row 3: add(a).add(b).union() is guarded as a.union(b): a 2 mm cube at (2, 0, 0) on the half
    # cylinders of extrude(both=True) (OCCT 8 faces, the twin gave 9) and two coaxial cylinders of one radius
    # end to end (seam unknown) are refused. A cube 6 mm clear keeps the halves: 2 half walls, 2 caps, 6 = 10.
    both = "cq.Workplane().circle(2).extrude(4, both=True).val()"
    refused("result = cq.Workplane().add(" + both + ").add(cq.Workplane().center(2, 0).box(2, 2, 2).val())"
            ".union().faces()", "half cylinder", "stack union")
    refused("result = cq.Workplane().add(cq.Workplane().circle(2).extrude(3).val()).add(cq.Workplane()"
            ".workplane(offset=3).circle(2).extrude(3).val()).union().edges()", "coaxial", "stack union")
    res, _ = run("result = cq.Workplane().add(" + both + ").add(cq.Workplane().center(10, 0).box(2, 2, 2).val())"
                 ".union()")
    check("r2 row 3: stack union, cube clear: 10 faces", res.faces().size() == 10, res.faces().size())
    # One box per selected edge, combined with no solid on the stack: the first child (CadQuery's argument) is not
    # known, so the fuse is logged unpaired; 4 disjoint 1 mm boxes: volume 4.
    res, log = run("result = cq.Workplane().add(cq.Workplane().box(10, 10, 10).edges('>Z').vals()).box(1, 1, 1)")
    check("r2 row 3: unordered compound fuse logged unpaired", any(e.get("unpaired") for e in log), log)
    check("r2 row 3: unordered compound fuse: volume 4", close(volume(res), 4.0), volume(res))


def test_r2_row4_raw_booleans() -> None:
    # Codex r2 row 4: Solid.cut and Solid.fuse do not clean, so OCCT keeps the edges a touching tool imprints (a 2 mm
    # cube touching a 10 mm cube's face: 7 faces, 16 edges; two 10 mm cubes side by side: 10 faces, 20 edges).
    # Faces and edges of such a result are refused, through translate() and a stack too, and the receiver of clean()
    # stays raw. Cleaned, or through Workplane.cut: a cube, 6 faces and 12 edges by hand. Volumes stay answered.
    big = "cq.Workplane().box(10, 10, 10).val()"
    cut = big + ".cut(cq.Workplane().center(6, 0).box(2, 2, 2).val())"
    fuse = big + ".fuse(cq.Workplane().center(10, 0).box(10, 10, 10).val())"
    for label, code in (("cut faces", cut + ".Faces()"), ("cut edges", cut + ".Edges()"),
                        ("fuse faces", fuse + ".Faces()"), ("stack edges", "cq.Workplane().add(" + cut + ").edges()"),
                        ("translated faces", cut + ".translate((1, 0, 0)).Faces()"),
                        ("receiver of clean()", "s = " + cut + "; s.clean(); result = s.Faces()")):
        refused(("result = " if not code.startswith("s = ") else "") + code, "without clean()", label)
    for label, code in (("clean()", "cq.Workplane().add(" + cut + ".clean())"),
                        ("Workplane.cut", "cq.Workplane().box(10, 10, 10).cut(cq.Workplane().center(6, 0)"
                         ".box(2, 2, 2))")):
        res, _ = run("result = " + code)
        got = (res.faces().size(), res.edges().size())
        check(f"r2 row 4: {label}: 6 faces, 12 edges", got == (6, 12), got)
    res, _ = run("result = cq.Workplane().add(" + fuse + ")")
    check("r2 row 4: raw fuse volume 2000", close(volume(res), 2000.0), volume(res))


def test_r2_row5_findsolid_identity() -> None:
    # Codex r2 row 5: findSolid() over a stack of disjoint boxes makes a compound that shares their solids, so the
    # compound (or its solids) with one of the boxes counts each edge once: 2 boxes x 12 = 24 (OCCT 24); its top faces
    # with box 0: box 0's 12 and box 1's 4 top edges = 16. Two boxes built separately still coincide and stay
    # refused (test_r1_row4_edge_identity).
    two = "c = cq.Workplane().pushPoints([(0, 0), (10, 0)]).box(2, 2, 2, combine=False); "
    for label, code in (("compound + box", two + "result = cq.Workplane().add(c.findSolid()).add(c.vals()[0])"),
                        ("its solids + box", two + "result = cq.Workplane().add(c.findSolid().Solids())"
                         ".add(c.vals()[1])"),
                        ("its top faces + box", two + "result = cq.Workplane().add(cq.Workplane()"
                         ".add(c.findSolid()).faces('>Z')).add(c.vals()[0])")):
        want = 16 if "faces" in code else 24
        res, _ = run(code)
        check(f"r2 row 5: findSolid {label}: {want} edges", res.edges().size() == want, res.edges().size())


def test_r3_codex_rows() -> None:
    # Codex r3 row 1: perpendicular d4 bores in a 20 mm cube whose axes stand 3.999996 mm apart (a true overlap of
    # 4e-6 the facets hide, workplanes clocked 0.17578125 degrees) give OCCT a spline edge (19 edges): refused. Clear
    # by 2e-6 or 0.5: by hand, cube 6 faces and 12 edges, each through bore 1 face and 3 edges: 8 and 18.
    cube = "cq.Workplane().box(20, 20, 20).faces('>Z').workplane().transformed(rotate=(0, 0, 0.17578125)).hole(4)"
    def bores(y: str) -> str:
        return (f"{cube}.cut(cq.Workplane('YZ', origin=(-10, 0, 0)).center({y}, 0)"
                ".transformed(rotate=(0, 0, 0.17578125)).circle(2).extrude(20))")
    for query in (".faces()", ".edges()"):
        refused("result = " + bores("3.999996") + query, "tangentially", "perpendicular bores" + query)
    for y in ("4.000002", "4.5"):
        res, _ = run("result = " + bores(y))
        got = (res.faces().size(), res.edges().size())
        check(f"r3 row 1: perpendicular bores, axes {y} apart: 8 faces, 18 edges", got == (8, 18), got)
    # Row 2: faces() of shapes built one per selected edge keeps the unordered mark (OCCT's first top face at
    # (-5, 0, 5.5), the twin's at (0, -5, 5.5)): val() refused, the count (4) answered.
    boxes = "cq.Workplane().box(10, 10, 10).edges('>Z').box(1, 1, 1, combine=False).faces('>Z')"
    refused("result = " + boxes + ".val()", "positional pick", "faces of unordered boxes")
    res, _ = run("result = " + boxes)
    check("r3 row 2: 4 top faces", res.size() == 4, res.size())
    # Codex r4 row 1: a workplane at a point takes only the parent face's normal. The four top faces share the
    # normal +Z, so any order gives one plane: stack plane origin (0, 0, 0) moved 1 along +Z, xDir +X (the z
    # axis crossed with +Z vanishes); offset=(1, 2, 0) moves the origin to (1, 2, 1). The |Z faces of the same
    # boxes have normals +Z and -Z: the plane depends on OCCT's first face (its -Z, measured), still refused.
    for move, want in (("", (0.0, 0.0, 1.0)), ("offset=(1, 2, 0)", (1.0, 2.0, 1.0))):
        res, _ = run("result = " + boxes + f".transformed({move}).workplane(offset=1)")
        p = res.plane
        check(f"r4 row 1: workplane on 4 top faces, transformed({move}): origin {want}, z +Z, x +X",
              near(p.origin, want, 1e-12) and near(p.zDir, (0, 0, 1), 1e-12) and near(p.xDir, (1, 0, 0), 1e-12),
              (p.origin, p.zDir, p.xDir))
    refused("result = " + boxes.replace("'>Z'", "'|Z'") + ".transformed().workplane(offset=1)",
            "positional pick", "r4 row 1: faces of two normals")
    # Row 3: union() cleans on its fast paths too (CadQuery's clean=True): a raw cut on the stack, or passed to
    # union(), comes out clean, 6 faces and 12 edges as a cube; the raw input itself stays raw.
    raw = "cq.Workplane().box(10, 10, 10).val().cut(cq.Workplane().center(6, 0).box(2, 2, 2).val())"
    for label, code in (("add(raw).union()", "cq.Workplane().add(" + raw + ").union()"),
                        ("union(raw)", "cq.Workplane().union(" + raw + ")")):
        res, _ = run("result = " + code)
        got = (res.faces().size(), res.edges().size())
        check(f"r3 row 3: {label}: 6 faces, 12 edges", got == (6, 12), got)
    refused("s = " + raw + "; cq.Workplane().add(s).union(); result = s.Faces()", "without clean()", "input stays raw")


def k_n(n: int = N) -> float:
    """Area of the inscribed n-gon of unit circumradius: A_n(r) = k_n r^2 (k_n tends to pi)."""
    return 0.5 * n * math.sin(2 * math.pi / n)


def test_chamfer() -> None:
    """Step B of docs/design/twin-chamfer-fillet.md: chamfer of one length d. Truth by hand (P31): one 90 degree
    edge of length L removes L d^2 / 2; the >Z loop of the 20 x 12 x 6 box removes 32 d^2 - (4/3) d^3 (mitre
    corners, the union of the two edge removals, measured equal to OCCT on 4 December 2026); at level n a bore
    mouth of radius r removes k_n (r d^2 + d^3 / 3) and a boss rim k_n (r d^2 - d^3 / 3), the integral over the
    depth z of the n-gon annulus between radius r and r +/- (d - z) (pi in place of k_n in OCCT, measured 4 and 7
    December 2026). Faces and edges after the >Z chamfer: 10 and 20 (by hand, OCCT the same)."""
    box = 'cq.Workplane("XY").box(20, 12, 6)'
    for d in (0.5, 1.0, 2.0):
        res, log = run(f"result = {box}.edges('>Z').chamfer({d})")
        want = 1440 - (32 * d * d - 4 / 3 * d ** 3)
        check(f"chamfer >Z loop d={d}", close(volume(res), want, 1e-12), (volume(res), want))
        check(f"chamfer d={d}: no logged call (OCCT's chamfer is no _bool_op)", log == [], log)
    res, _ = run(f"result = {box}.edges('>Z').chamfer(1)")
    got = (res.faces().size(), res.edges().size())
    check("chamfer >Z: 10 faces and 20 edges", got == (10, 20), got)
    res, _ = run(f"result = {box}.faces('>Z').chamfer(1)")
    check("faces('>Z').chamfer takes the face's four edges", close(volume(res), 1440 - (32 - 4 / 3), 1e-12),
          volume(res))
    res, _ = run(f"result = {box}.edges('|X').chamfer(1)")
    check("four parallel edges, no shared vertex: 4 x 20 x 1 / 2", close(volume(res), 1400.0, 1e-12), volume(res))
    res, _ = run('result = cq.Workplane("XY").transformed(rotate=(0, 0, 30)).box(20, 12, 6).edges(">Z").chamfer(1)')
    check("a box turned 30 degrees about Z", close(volume(res), 1440 - (32 - 4 / 3), 1e-12), volume(res))
    # Chains: a second chamfer with no vertex on the first one's faces is answered; one whose edges end on the
    # mitre corners (the |Z edges after the >Z loop) is refused.
    res, _ = run(f"result = {box}.edges('>Z').chamfer(1).edges('<Z').chamfer(1)")
    check("top loop then bottom loop", close(volume(res), 1440 - 2 * (32 - 4 / 3), 1e-12), volume(res))
    refused(f"result = {box}.edges('>Z').chamfer(1).edges('|Z').chamfer(0.5)", "chamfer region", "chain")
    # Face width: on a plain box (no circle, facet depth 0) the limit is h = 2 d + 1e-4 + 1e-6 for the four |X
    # edges of a 12 x h section (OCCT fails on a strip of 1e-5 mm, exact from 2e-5 mm and at both answered rows,
    # measure_b2.py): at the limit and above it answered, below it refused.
    d = 1.0
    for delta, ok in ((0.0, True), (1e-6, True), (-0.5e-6, False)):
        h = 2 * d + 1e-4 + 1e-6 + delta
        code = f"result = cq.Workplane('XY').box(20, 12, {h!r}).edges('|X').chamfer({d})"
        if ok:
            res, _ = run(code)
            want = 20 * 12 * h - 4 * 20 * d * d / 2
            check(f"face width h = 2d + 1e-4 + 1e-6 {delta:+g}", close(volume(res), want, 1e-12), (volume(res), want))
        else:
            refused(code, "chamfer region", f"face width h = 2d + 1e-4 + 1e-6 {delta:+g}")
    # Dihedral angle: a rectangle answered, the same with one side turned 1e-9 rad refused.
    for tilt, ok in ((0.0, True), (1e-8, False)):
        code = (f"result = cq.Workplane('XY').polyline([(0, 0), (10, 0), ({10 + tilt!r}, 10), (0, 10)]).close()"
                ".extrude(6).edges('|Z').chamfer(1)")
        if ok:
            res, _ = run(code)
            check("rectangle prism |Z chamfer: 600 - 4 x 6 / 2", close(volume(res), 588.0, 1e-12), volume(res))
        else:
            refused(code, "90 degrees", "dihedral 90 + 1e-9 rad")
    refused(f"result = {box}.edges().chamfer(1)", "three chamfered edges", "every edge")
    refused(f"result = {box}.edges('>Z or |Z').chamfer(1)", "three chamfered edges", "loop and verticals")
    refused("result = cq.Workplane('XY').polyline([(0, 0), (20, 0), (20, 6), (8, 6), (8, 12), (0, 12)]).close()"
            ".extrude(6).edges('|Z').chamfer(1)", "chamfer region", "concave edge of an L")
    refused(f"result = {box}.edges('>Z').chamfer(1, 2)", "two lengths")
    # Edges of another solid on the stack (OCCT: Standard_NoSuchObject; blind check F2).
    refused(f"a = {box}; b = {box}; result = b.newObject(a.edges('>Z').vals()).chamfer(1)", "not the solid's own")
    refused(f"result = {box}.edges('>Z').chamfer(0)", "length")
    try:
        run(f"result = {box}.faces('>Z').edges('|Z').chamfer(1)")
        check("empty edge selection raises ValueError", False, "no error")
    except ValueError as exc:
        check("empty edge selection: CadQuery's message", "requires that edges be selected" in str(exc), str(exc))
    # Circles. Bore mouth: the box with a d4 through hole, edges(">Z") = the four top lines and the mouth.
    holed = f"{box}.faces('>Z').workplane().hole(4)"
    for d in (0.5, 1.0):
        for n in (64, 256):
            res, _ = run(f"result = {holed}.edges('>Z').chamfer({d})", n)
            want = 1440 - 6 * k_n(n) * 4 - (32 * d * d - 4 / 3 * d ** 3) - k_n(n) * (2 * d * d + d ** 3 / 3)
            check(f"bore mouth chamfer d={d} n={n}", close(volume(res), want, 1e-12), (volume(res), want))
    for n in (64, 256):
        res, _ = run("result = cq.Workplane().cylinder(8, 5).edges('>Z').chamfer(1)", n)
        want = k_n(n) * 25 * 8 - k_n(n) * (5 - 1 / 3)
        check(f"boss rim chamfer n={n}", close(volume(res), want, 1e-12), (volume(res), want))
    refused("result = cq.Workplane().cylinder(8, 5).edges('>Z').chamfer(1).faces()", "cone")
    refused("result = cq.Workplane().cylinder(8, 5).edges('|Z').chamfer(1)", "seam")
    # A concave rim: the foot of a boss on the box (the boss wall stands above the box's top face).
    refused("w = cq.Workplane().box(20, 12, 6).faces('>Z').workplane().circle(2).extrude(3)\n"
            "foot = [e for e in w.edges().vals()\n"
            "        if e.geomType() == 'CIRCLE' and abs(e.Center().toTuple()[2] - 3) < 1e-9]\n"
            "result = w.newObject(foot).chamfer(0.5)", "chamfer region", "boss foot")
    refused("result = cq.Workplane().cylinder(8, 5).edges('>Z').chamfer(2.5)", "chamfer region", "boss d = r / 2")
    # A hole near the edge: a d2 hole centred 1.5 from the right face comes within 0.5 of it. d = 0.5
    # needs 2d + band = 1 + band of material from the edge: the hole is in the way (refused); d = 0.2 is clear.
    near = f"{box}.faces('>Z').workplane().center(8.5, 0).hole(2)"
    refused(f"result = {near}.edges('>Z').chamfer(0.5)", "chamfer region", "hole within 2d of the edge")
    res, _ = run(f"result = {near}.edges('>Z').chamfer(0.2)")
    d = 0.2
    want = 1440 - 6 * k_n() - (32 * d * d - 4 / 3 * d ** 3) - k_n() * (d * d + d ** 3 / 3)
    check("hole clear of the edge chamfer, both chamfered", close(volume(res), want, 1e-12), (volume(res), want))


def test_chamfer_codex_r1() -> None:
    """Codex r1 on PR #61, each case measured in OCCT first (probe_c1.py, probe_c1b.py, 7 December 2026)."""
    # Row 1: missing material at one end and excess at the other cancelled in one volume. The trapezoid
    # (0, 0), (3, 0), (6, 3), (3h, 3): OCCT 38.83332 and 7 faces, the twin answered 38.99999.
    s_ = 2.000101
    h = (2e-6 * s_ - 1e-12) / s_ ** 2
    trap = "result = cq.Workplane().polyline([(0, 0), ({}, 0), ({}, 3), ({!r}, 3)]).close().extrude(3)"
    for n in (64, 256, 1024):
        refused(trap.format(3, 6, 3 * h) + ".faces('>Z').edges('<Y').chamfer(1)", "chamfer region",
                f"r1 row 1: ends that cancel, n={n}", n)
    # Ends not square to the edge, at the scales where a volume slack would hide them (OCCT answers both with
    # another shape: 17013.33 and 40.5 mm3, 7 faces).
    refused(trap.format(2000, 2003, 0) + ".faces('>Z').edges('<Y').chamfer(1)", "chamfer region",
            "45 degree end on a 2000 mm edge")
    refused(trap.format(3, 6, 0) + ".faces('>Z').edges('<Y').chamfer(1e-5)", "chamfer region",
            "45 degree end, d = 1e-5")
    # The same far from the origin: only the end slab (1e-6 mm thick at 1000 mm) sees the excess, so it must be
    # built the right way out (orientation about the centroid, not the origin).
    for d in (1e-5, 0.1):
        refused(trap.format(3, 6, 0) + f".translate((1000, 1000, 1000)).faces('>Z').edges('<Y').chamfer({d})",
                "chamfer region", f"45 degree end at (1000, 1000, 1000), d = {d}")
    # Row 2: two d4 bores 44 apart on a line pi / 1024 off X, d = 20: the cones touch (OCCT StdFail_NotDone);
    # the check ring's polygon must reach the circle r + 2 d + 1e-4 between its vertices. 44.01 apart: answered,
    # 220 x 140 x 60 less two bores of depth 60 less the >Z loop (perimeter 720) less two bore mouths.
    a = math.pi / 1024
    plate = ("result = cq.Workplane().box(220, 140, 60).faces('>Z').workplane()"
             ".pushPoints([({0!r}, {1!r}), ({2!r}, {3!r})]).hole(4).edges('>Z').chamfer(20)")
    for sep, n in ((44.0, 64), (44.0, 256), (44.0, 1024), (44.0 + 1e-5, 256)):
        c, s = math.cos(a) * sep / 2, math.sin(a) * sep / 2
        refused(plate.format(-c, -s, c, s), "chamfer region", f"r1 row 2: bore cones {sep} apart, n={n}", n)
    c, s = math.cos(a) * 44.01 / 2, math.sin(a) * 44.01 / 2
    res, _ = run(plate.format(-c, -s, c, s))
    d = 20.0
    want = 220 * 140 * 60 - 2 * k_n() * 4 * 60 - (360 * d * d - 4 / 3 * d ** 3) - 2 * k_n() * (2 * d * d + d ** 3 / 3)
    check("r1 row 2: bores 44.01 apart answered", close(volume(res), want, 1e-12), (volume(res), want))
    # Row 3: small chamfers and parts far from the origin were refused by an artefact of the check (a slab
    # S^2 band dropped where the check crossed an end face). OCCT agrees with the hand value on each.
    for d in (1e-5, 3e-5):
        res, _ = run(f"result = cq.Workplane().box(20, 12, 6).edges('>Z').chamfer({d!r})")
        want = 1440 - (32 * d * d - 4 / 3 * d ** 3)
        check(f"r1 row 3: box >Z chamfer d={d}", close(volume(res), want, 1e-12), (volume(res), want))
    d = 0.1
    res, _ = run("result = cq.Workplane().box(220, 140, 60).translate((1000, 1000, 1000)).edges('>Z').chamfer(0.1)")
    want = 220 * 140 * 60 - (360 * d * d - 4 / 3 * d ** 3)
    check("r1 row 3: 220 box at (1000, 1000, 1000), d = 0.1", close(volume(res), want, 1e-12), (volume(res), want))


def test_chamfer_codex_r2() -> None:
    """Codex r2 on PR #61, each case measured in OCCT first (probe_c2.py, 7 December 2026)."""
    # Row 1: a mean-thickness allowance over a whole exterior slab grows with the slab's area, so a small
    # obstruction on a long edge passed. A 0.3 x 0.6 x 1.15 boss on the +Y face of a 2000 mm box, reaching from
    # inside the chamfer (z 2.65) to below it (z 1.5): OCCT StdFail_NotDone, the twin answered 141989.437.
    for a in (0.3, 0.05):
        refused(f"boss = cq.Workplane().box({a}, {2 * a}, 1.15).translate((0, 6, 2.075)); "
                "result = cq.Workplane().box(2000, 12, 6).union(boss).edges('>Z').chamfer(1)",
                "chamfer region", f"r2 row 1: {a} mm boss beside a 2000 mm edge")
    # The 45 degree end of r1 row 1 far from the origin: OCCT 38.8333 at every offset, the twin answered 38.99999
    # at 6e6. Refused by the check at 1.5e5 (9e5 until Codex r4 row 1, now refused first by the tolerance bound),
    # by the coordinate cap past 1e6 mm.
    trap = ("result = cq.Workplane().polyline([({0}, 0), ({0} + 3, 0), ({0} + 6, 3), ({0}, 3)]).close().extrude(3)"
            ".faces('>Z').edges('<Y').chamfer(1)")
    refused(trap.format(1.5e5), "chamfer region", "r2 row 1: 45 degree end at x = 1.5e5")
    refused(trap.format(9e5), "boolean tolerance", "r2 row 1: 45 degree end at x = 9e5")
    refused(trap.format(6e6), "over 1e6", "r2 row 1: 45 degree end at x = 6e6")
    refused("result = cq.Workplane().box(20, 12, 6).translate((2e6, 0, 0)).edges('>Z').chamfer(1)", "over 1e6",
            "box at x = 2e6")
    res, _ = run("result = cq.Workplane().box(20, 12, 6).translate((1e5, 0, 0)).edges('>Z').chamfer(1)")
    want = 1440 - (32 - 4 / 3)  # four prisms of d^2 / 2 less four corner pyramids of d^3 / 3
    check("box at x = 1e5 answered", close(volume(res), want, 1e-12), (volume(res), want))
    # Row 2: a straight edge too short for OCCT. box(20, 12, h).edges('|Z').chamfer(d): OCCT fails at h = 1e-5,
    # is exact from 1.5e-5 (d = 1e-5 to 3); the twin is off by 5e-7 relative at 1.5e-5 and 2e-5. Refused below
    # 1e-4 mm; at and above it the hand value 240 h - 4 (d^2 / 2) h.
    for h in (1e-5, 2e-5, 9e-5):
        refused(f"result = cq.Workplane().box(20, 12, {h!r}).edges('|Z').chamfer(1)", "shorter than",
                f"r2 row 2: |Z edges of length {h}")
    for h in (1e-4, 1.1e-4):
        res, _ = run(f"result = cq.Workplane().box(20, 12, {h!r}).edges('|Z').chamfer(1)")
        want = 238 * h
        check(f"r2 row 2: |Z edges of length {h} answered", close(volume(res), want, 1e-12), (volume(res), want))
    # Row 3: an extreme length overflowed the region volume to inf and inf > inf passed (OCCT StdFail_NotDone).
    for d in ("1e154", "1e400", "1e400 - 1e400", "1e6 + 1"):
        refused(f"result = cq.Workplane().box(20, 12, 6).edges('>Z').chamfer({d})", "chamfer length",
                f"r2 row 3: d = {d}")


def test_chamfer_codex_r3() -> None:
    """Codex r3 on PR #61, each case measured in OCCT first (probe_c3.py, 7 December 2026)."""
    # Row 1: a relative allowance on the region's missing material passed a 1e-3 mm pocket at the bevel line of a
    # 1 mm chamfer (it removes 5e-10 mm3, the allowance was 8e-10): OCCT StdFail_NotDone, the twin answered.
    pocket = ("p = cq.Workplane().box({0}, {1}, {2}).translate((0, {3}, {4})); "
              "result = cq.Workplane().box(20, 12, 6).cut(p).faces('>Z').edges('>Y').chamfer(1)")
    a = 1e-3
    for n in (64, 256, 1024):
        refused(pocket.format(a, a, a / 2, 5.0, 3.0 - a / 4), "chamfer region", f"r3 row 1: top face pocket, n={n}",
                n)
        refused(pocket.format(a, a / 2, a, 6.0 - a / 4, 2.0), "chamfer region", f"r3 row 1: side face pocket, n={n}",
                n)
    # Past the region (y 3.5, S = 2.0001 from the edge at y 6): answered, OCCT 1429.9999999995 = 1430 - a^3 / 2.
    res, _ = run(pocket.format(a, a, a / 2, 3.5, 3.0 - a / 4))
    check("r3 row 1: pocket past the region answered", close(volume(res), 1430 - a ** 3 / 2, 1e-12), volume(res))
    # A pocket in a bore wall at the bevel line breaks the cylinder face, refused before the chamfer check (OCCT
    # StdFail_NotDone too, for a = 1e-3 to 1e-2).
    refused("p = cq.Workplane().box(0.0025, 0.001, 0.001).translate((4.99925, 0, 4)); "
            "result = cq.Workplane().box(40, 40, 10).faces('>Z').workplane().hole(10).cut(p).edges('>Z').chamfer(1)",
            "full circle", "r3 row 1: bore wall pocket")
    # The rim region sees a channel the old allowance hid: 3e-5 x 3e-5 mm from the bottom face to z 3.5 at r 6.9,
    # inside S of the d10 bore mouth (chamfer 1) but clear of the cone; 299ac3d answered it. OCCT answers it too
    # (15119.18000910909): refused all the same, a known limit (D24).
    refused("p = cq.Workplane().box(3e-5, 3e-5, 8.5).translate((6.9, 0, -0.75)); "
            "result = cq.Workplane().box(40, 40, 10).faces('>Z').workplane().hole(10).cut(p).edges('>Z').chamfer(1)",
            "chamfer region", "r3 row 1: channel inside the rim region")
    # Row 2: turned boxes were refused where OCCT answers: the region shared the solid's planes and its rounding
    # slivers passed the allowance. Hand value: four prisms of d^2 / 2 less four corner pyramids of d^3 / 3
    # (1e-11 relative at 1e5 mm, where coordinates round at 1.5e-11 mm and OCCT itself is 2e-12 off).
    turned = ("result = cq.Workplane().transformed(rotate=(0, 0, {})).box(20, 12, 6).translate({})"
              ".edges('>Z').chamfer({})")
    for theta, off, d, tol in ((30, (0, 0, 0), 1e-5, 1e-12), (45, (0, 0, 0), 1e-5, 1e-12),
                               (45, (1000, 1000, 1000), 0.01, 1e-12), (30, (1e5, 1e5, 1e5), 0.01, 1e-11),
                               (45, (1e5, 1e5, 1e5), 0.01, 1e-11)):
        want = 1440 - (32 * d * d - 4 / 3 * d ** 3)
        try:
            got = volume(run(turned.format(theta, off, d))[0])
        except cq.NotSupported as exc:
            got = str(exc)[:40]
        check(f"r3 row 2: box turned {theta} at {off}, d = {d}", isinstance(got, float) and close(got, want, tol),
              (got, want))
    # Row 3: an integer too large for a float raised OverflowError before the 1e6 mm cap.
    for d in ("10 ** 400", "-(10 ** 400)"):
        refused(f"result = cq.Workplane().box(20, 12, 6).edges('>Z').chamfer({d})", "chamfer length",
                f"r3 row 3: d = {d}")


def test_chamfer_codex_r4() -> None:
    """Codex r4 on PR #61, each case measured in OCCT first (probe_c4.py, 7 December 2026)."""
    # Row 1: Manifold merges within its tolerance, 1e-12 of the largest coordinate of any operand that built the
    # solid (9.9e-7 mm at x = 989000). A 1.1e-6 mm chamfer then removed 1000 times its volume: 0.19999514636 where
    # OCCT and the hand value 0.01^2 x 2000 - 4 x d^2 / 2 x 2000 give 0.19999999516. Refused, also on a 20 mm part
    # that only a 1.9e6 mm slot cutter made far (tolerance 9.5e-7, 1359.99996615 where OCCT has 1359.99999999999).
    far = "result = cq.Workplane().box(2000, 0.01, 0.01).translate(({}, 0, 0)).edges('|X').chamfer({})"
    for n in (64, 256, 1024):
        refused(far.format(989000.0, 1.1e-6), "boolean tolerance", f"r4 row 1: x = 989000, n={n}", n)
    slot = ("s = cq.Workplane().box({}, 4, 1).translate((0, -4, -2.5)); "
            "result = cq.Workplane().box(20, 12, 6).cut(s).faces('>Z').edges('>Y').chamfer(1.1e-6)")
    refused(slot.format(1.9e6), "boolean tolerance", "r4 row 1: part cut by a 1.9e6 mm slot")
    # Below the bound (tolerance 1e-7 at x = 1e5, 5e-8 for a 1e5 mm slot): answered on the hand value.
    d = 1.1e-6
    got = volume(run(far.format(1e5, d))[0])
    check("r4 row 1: x = 1e5 answered", close(got, 0.01 ** 2 * 2000 - 4 * d * d / 2 * 2000, 1e-12), got)
    got = volume(run(slot.format(1e5))[0])
    check("r4 row 1: 1e5 mm slot answered", close(got, 1440 - 80 - d * d / 2 * 20, 1e-12), got)
    # The bound on both sides: largest coordinate 1.99e5 (tolerance 1.99e-7) answered, 2.01e5 refused
    # (probe_c4_edge.py: OCCT agrees on the hand value at 1.89e5 and 1.99e5 for d = 1.1e-6 to 1e-3).
    got = volume(run(far.format(1.98e5, d))[0])
    check("r4 row 1: largest coordinate 1.99e5 answered", close(got, 0.01 ** 2 * 2000 - 4 * d * d / 2 * 2000, 1e-12),
          got)
    refused(far.format(2.0e5, d), "boolean tolerance", "r4 row 1: largest coordinate 2.01e5")
    # Row 2, known limit (D25): on a cylinder r10, hole(2) then edges('>Z').chamfer(0.2) is answered at n = 256
    # and 512 on the n-gon hand value (boss ring d^2 (R - d/3), bore ring d^2 (r + d/3)) and refused at 1024,
    # where the drill cap survives (5 faces, the bore rim's normal -Z; probe_c4_normal.py). OCCT answers.
    drill = "result = cq.Workplane().cylinder(10, 10).faces('>Z').workplane().hole(2).edges('>Z').chamfer(0.2)"
    for n in (256, 512):
        want = 10 * (area_n(10, n) - area_n(1, n)) - 0.04 * ((10 - 0.2 / 3) + (1 + 0.2 / 3)) * area_n(1, n)
        got = volume(run(drill, n)[0])
        check(f"r4 row 2: drill chamfer answered at n={n}", close(got, want, 1e-12), (got, want))
    refused(drill, "chamfer region", "r4 row 2: drill chamfer at n=1024 (known limit D25)", 1024)
    # Row 3: a bore's cutter and inner exterior ring reached `band` toward the axis; a 2000 mm cylinder meshed
    # first makes band 0.301 at n = 256, past the axis of a d0.2 bore, which was refused where OCCT answers
    # (15999.6648968, circle). The padding toward the axis is now at most r / 2. Hand value on the n-gon: the
    # bore 10 x area_n(r), the ring d^2 (r + d / 3) x area_n(1).
    bore = ("{}w = cq.Workplane().box(40, 40, 10).faces('>Z').workplane().hole({}); "
            "result = w.newObject([e for e in w.edges('>Z').vals() if e.geomType() == 'CIRCLE']).chamfer(0.2)")
    for r in (0.1, 0.2):
        for big in ("", "cq.Workplane().cylinder(10, 2000); "):
            want = 16000 - 10 * area_n(r) - 0.2 ** 2 * (r + 0.2 / 3) * area_n(1.0)
            try:
                got = volume(run(bore.format(big, 2 * r))[0])
            except cq.NotSupported as exc:
                got = str(exc)[:40]
            check(f"r4 row 3: bore r = {r}, {'after' if big else 'without'} a 2000 mm cylinder",
                  isinstance(got, float) and close(got, want, 1e-12), (got, want))


def test_add_keeps_vals_live() -> None:
    # The top of a box has one edge at +X and two parallel to X. Adding either selection must
    # extend the original list, as measured in CadQuery 2.8. Adding the pair introduces D19's guard.
    for selector, n_edges in ((">X", 1), ("|X", 2)):
        for arg in ("edges", "edges.vals()"):
            code = ("w = cq.Workplane().box(20, 20, 6)\nbox = w.val()\nbefore = w.vals()\n"
                    f"edges = cq.Workplane().box(20, 20, 6).edges('>Z').edges({selector!r})\n"
                    f"w.add({arg})\n")
            (w, box, before), _ = run(code + "result = (w, box, before)")
            case = f"add({arg}) with {n_edges} selected"
            check(f"{case} keeps vals() live: {1 + n_edges} entries",
                  len(before) == 1 + n_edges and before is w.vals(),
                  f"retained={len(before)}, current={w.size()}, same list={before is w.vals()}")
            check(f"{case} retains the box and adds {n_edges} edges",
                  sum(o is box for o in before) == 1 and sum(isinstance(o, cq.SolidEdge) for o in before) == n_edges)
            if n_edges == 1:
                check(f"{case} leaves the first entry accessible", w.first().val() is box and before[0] is box)
            else:
                for pick in ("w.first()", "w.vals()[0]", "before[0]", "before.copy()[0]", "before.pop()"):
                    refused(code + f"result = {pick}", "positional pick", f"{case}: {pick}")
    # A stack list the program replaced with a plain list cannot carry the unordered mark: adding the
    # two-edge selection to it is refused, never answered unguarded (review of L1-10).
    refused("w = cq.Workplane().box(20, 20, 6)\nw.objects = list(w.objects)\n"
            "w.add(cq.Workplane().box(20, 20, 6).edges('>Z').edges('|X'))\nresult = w",
            "replaced stack list", "add() of two edges")


def fillet_area(r: float, n: int = N) -> float:
    """Section removed along one 90 degree edge by a fillet of radius r at level n: the r x r square less the
    quarter of the inscribed n-gon about the arc's centre, r^2 - (n / 8) r^2 sin(2 pi / n) (tends to
    (1 - pi / 4) r^2, OCCT's value)."""
    return r * r - n / 8 * r * r * math.sin(2 * math.pi / n)


def fillet_corner(r: float, n: int = N) -> float:
    """Overlap of the removals of two filleted edges meeting at a box corner (the >Z loop), at level n: the
    integral over the depth w below the shared face of h(w)^2, h the spandrel's width at depth w, linear on each
    chord of the quarter n-gon (vertices r - r cos(phi), r - r sin(phi)): per chord dw (h0^2 + h0 h1 + h1^2) / 3
    (tends to (5/3 - pi/2) r^3, the design note's corner term)."""
    k = n // 4
    pts = [(r - r * math.cos(math.pi / 2 * j / k), r - r * math.sin(math.pi / 2 * j / k)) for j in range(k + 1)]
    out = 0.0
    for (h0, w0), (h1, w1) in itertools.pairwise(pts):
        out += abs(w1 - w0) * (h0 * h0 + h0 * h1 + h1 * h1) / 3
    return out


def test_fillet() -> None:
    """Step C of docs/design/twin-chamfer-fillet.md: fillet of one radius r on straight 90 degree edges. Truth by
    hand (P31): one edge of length L removes L fillet_area(r, n); the >Z loop of the 20 x 12 x 6 box removes
    64 fillet_area - 4 fillet_corner (the union of the edge removals, measured against OCCT on 4 December 2026 to
    9.3e-11 relative). OCCT 7.9.3 on 11 December 2026 (`measure_c.py`): the box's |Z fillet is (1 - pi/4) r^2 L
    to 2.3e-13 mm3 at r = 0.5, 1, 2, turned 30 and 45 degrees and at (1000, 1000, 1000)."""
    box = 'cq.Workplane("XY").box(20, 12, 6)'
    for n in (64, 256, 1024):
        for r in (0.5, 1.0, 2.0):
            res, log = run(f"result = {box}.edges('|Z').fillet({r})", n)
            want = 1440 - 4 * 6 * fillet_area(r, n)
            check(f"fillet |Z r={r} n={n}", close(volume(res), want, 1e-12), (volume(res), want))
            check(f"fillet r={r} n={n}: no logged call (OCCT's fillet is no _bool_op)", log == [], log)
        res, _ = run(f"result = {box}.edges('|X').fillet(1)", n)
        want = 1440 - 4 * 20 * fillet_area(1.0, n)
        check(f"fillet |X r=1 n={n}", close(volume(res), want, 1e-12), (volume(res), want))
        for r in (0.5, 1.0, 2.0):
            want = 1440 - (64 * fillet_area(r, n) - 4 * fillet_corner(r, n))
            res, _ = run(f"result = {box}.edges('>Z').fillet({r})", n)
            check(f"fillet >Z loop r={r} n={n} (mitre union)", close(volume(res), want, 1e-12), (volume(res), want))
        res, _ = run(f"result = {box}.faces('>Z').fillet(1)", n)
        want = 1440 - (64 * fillet_area(1.0, n) - 4 * fillet_corner(1.0, n))
        check(f"faces('>Z').fillet takes the face's four edges n={n}", close(volume(res), want, 1e-12),
              (volume(res), want))
    # The construction converges on OCCT's values (the extrapolation over levels relies on it).
    check("fillet_area tends to (1 - pi/4) r^2", close(fillet_area(2.0, 1 << 16), (1 - math.pi / 4) * 4, 1e-8))
    check("fillet_corner tends to (5/3 - pi/2) r^3", close(fillet_corner(2.0, 1 << 16), (5 / 3 - math.pi / 2) * 8,
                                                             1e-8))
    # Turned and moved boxes (OCCT exact to 1.6e-9 mm3 at 1e5, measure_c.py).
    for turn in (30, 45):
        for off in (0, 1000):
            res, _ = run(f'result = cq.Workplane("XY").transformed(rotate=(0, 0, {turn})).box(20, 12, 6)'
                         f'.translate(({off}, {off}, {off})).edges("|Z").fillet(1)')
            want = 1440 - 4 * 6 * fillet_area(1.0)
            check(f"fillet of a box turned {turn} degrees at {off}", close(volume(res), want, 1e-12),
                  (volume(res), want))
    # Face width: on a plain box (no circle before the fillet, facet depth 0) the limit is h = 2 r + 1e-4 + 1e-6
    # for the four |X edges of a 12 x h section (OCCT fails only at h = 2 r, measure_c.py: the twin is stricter).
    r = 1.0
    for delta, ok in ((0.0, True), (1e-6, True), (-0.5e-6, False)):
        h = 2 * r + 1e-4 + 1e-6 + delta
        code = f"result = cq.Workplane('XY').box(20, 12, {h!r}).edges('|X').fillet({r})"
        if ok:
            res, _ = run(code)
            want = 20 * 12 * h - 4 * 20 * fillet_area(r)
            check(f"fillet face width h = 2r + 1e-4 + 1e-6 {delta:+g}", close(volume(res), want, 1e-12),
                  (volume(res), want))
        else:
            refused(code, "fillet region", f"face width h = 2r + 1e-4 + 1e-6 {delta:+g}")
    for tilt, ok in ((0.0, True), (1e-8, False)):
        code = (f"result = cq.Workplane('XY').polyline([(0, 0), (10, 0), ({10 + tilt!r}, 10), (0, 10)]).close()"
                ".extrude(6).edges('|Z').fillet(1)")
        if ok:
            res, _ = run(code)
            check("rectangle prism |Z fillet", close(volume(res), 600 - 4 * 6 * fillet_area(1.0), 1e-12), volume(res))
        else:
            refused(code, "90 degrees", "fillet dihedral 90 + 1e-9 rad")
    # Refusals.
    refused(f"result = {box}.edges().fillet(1)", "three filleted edges", "every edge (OCCT: sphere patches)")
    refused(f"result = {box}.edges('>Z or |Z').fillet(1)", "three filleted edges", "loop and verticals")
    refused("result = cq.Workplane('XY').polyline([(0, 0), (20, 0), (20, 6), (8, 6), (8, 12), (0, 12)]).close()"
            ".extrude(6).edges('|Z').fillet(1)", "fillet region", "concave edge of an L")
    refused("result = cq.Workplane().cylinder(8, 5).edges('>Z').fillet(1)", "circle", "boss rim (a torus)")
    refused(f"result = {box}.faces('>Z').workplane().hole(4).edges('>Z').fillet(0.5)", "circle", "bore mouth")
    refused("result = cq.Workplane().cylinder(8, 5).edges('|Z').fillet(1)", "seam", "a cylinder's seam")
    # Known limit (DECISIONS D35): OCCT leaves a bore's seam alone (measure_c.py row 7); the twin refuses it.
    refused(f"result = {box}.faces('>Z').workplane().hole(4).edges('|Z').fillet(0.5)", "seam", "holed plate |Z")
    # After a fillet the twin answers no face or edge query (the fillet face is a partial cylinder tangent to its
    # planes, which the twin does not model as OCCT's faces and edges; known limit D35), so every chain is refused.
    for after in ("faces()", "edges()", "faces('>Z')", "edges('>Z').chamfer(0.5)", "edges('>Z').fillet(0.5)"):
        refused(f"result = {box}.edges('|Z').fillet(1).{after}", "filleted", f"after a fillet: {after}")
    # Chains onto a chamfer: the fillet ends on the chamfer's face (OCCT off the union by 4.4e-8 relative, |X
    # chamfer then |Z fillet; 6.2e-10 after the >Z loop, measurement 4 of 4 December 2026): refused.
    refused(f"result = {box}.edges('|X').chamfer(1).edges('|Z').fillet(1)", "fillet region", "on a |X chamfer")
    refused(f"result = {box}.edges('>Z').chamfer(0.5).edges('|Z').fillet(1)", "fillet region", "on a mitre corner")
    refused(f"result = {box}.edges('>Z').fillet(0)", "radius", "r = 0")
    refused(f"result = {box}.edges('>Z').fillet(10 ** 400)", "over 1e6", "r = 10 ** 400")
    refused(f"result = {box}.edges('>Z').fillet(-(10 ** 400))", "radius", "r = -(10 ** 400)")
    refused(f"a = {box}; b = {box}; result = b.newObject(a.edges('>Z').vals()).fillet(1)", "not the solid's own")
    try:
        run(f"result = {box}.faces('>Z').edges('|Z').fillet(1)")
        check("empty edge selection raises ValueError", False, "no error")
    except ValueError as exc:
        check("empty fillet selection: CadQuery's message", "requires that edges be selected" in str(exc), str(exc))


def test_fillet_codex_r1() -> None:
    """Codex r1 on loop/twin-fillet (11 December 2026): the arc vertex next to a tangent line lies
    2 r sin^2(pi / n) from the face plane, far less than r. A 0.0004 x 0.0004 x 1 box at (199000, 199000, 199000)
    passes the chamfer's guards (tolerance under 2e-7 mm) and its 1e-4 mm fillet put that vertex at 1.9e-9 mm, inside
    Manifold's boolean tolerance (about 2e-7 mm there): the replay flagged OCCT's right answer. Refused now at every
    level; the 20 x 12 x 6 box at 1e5 mm (clearance 1.9e-5 mm at n = 1024) stays answered on its hand value."""
    far = ("result = cq.Workplane('XY').box(0.0004, 0.0004, 1).translate((199000, 199000, 199000))"
           ".edges('|Z').fillet(0.0001)")
    for n in (64, 256, 1024):
        refused(far, "tangent", f"1e-4 mm fillet at 199000 n={n}", n)
    for n in (64, 256, 1024):
        res, _ = run("result = cq.Workplane('XY').box(20, 12, 6).translate((1e5, 1e5, 1e5)).edges('|Z').fillet(1)", n)
        want = 1440 - 4 * 6 * fillet_area(1.0, n)
        # Manifold moves the arc vertices within its tolerance there (3.5e-11 of the volume at n = 64, probe_f1.py):
        # the check bounds it by 1e-10 of the volume, a tenth of the replay's 1e-9 term.
        check(f"fillet r=1 of a box at 1e5 n={n}", close(volume(res), want, 1e-10), (volume(res), want))
    # At the origin the same small fillet is far above the tolerance (about 1e-15 mm): answered.
    res, _ = run("result = cq.Workplane('XY').box(0.0004, 0.0004, 1).edges('|Z').fillet(0.0001)")
    want = 0.0004 * 0.0004 - 4 * fillet_area(0.0001)
    check("1e-4 mm fillet at the origin", close(volume(res), want, 1e-12), (volume(res), want))


def main() -> int:
    for t in (test_plate_with_four_holes, test_projected_origin_and_centre_of_mass, test_selectors,
              test_circles_extrude_and_thru_cut, test_union_blind_hole_and_stack, test_refusals,
              test_unfused_stacks, test_overlap_hidden_by_facets, test_unordered_positional_picks,
              test_unordered_face_picks, test_ordered_face_and_edge_picks,
              test_vertices_far_from_origin, test_exact_profile_coordinates, test_face_contact_weld,
              test_add_keeps_vals_live,
              test_cylinder, test_polygon, test_line_outlines, test_edges,
              test_r1_row2_seam_per_circle, test_r1_row1_half_cylinders, test_r1_row6_separated_coaxial,
              test_r1_row4_edge_identity, test_r1_row5_unordered_copies, test_r2_row1_hidden_tangency,
              test_r2_row2_unordered_through_builders, test_r2_row3_stack_union_guards, test_r2_row4_raw_booleans,
              test_r2_row5_findsolid_identity, test_r3_codex_rows, test_chamfer, test_chamfer_codex_r1,
              test_chamfer_codex_r2, test_chamfer_codex_r3, test_chamfer_codex_r4, test_fillet,
              test_fillet_codex_r1):
        try:
            t()
        except BaseException as exc:  # a crash in one test is a failure, not the end of the run
            FAILURES.append(f"{t.__name__} raised {type(exc).__name__}: {exc}")
    if FAILURES:
        print("FAILED")
        for f in FAILURES:
            print(" -", f)
        return 1
    print("cq_shim self-test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
