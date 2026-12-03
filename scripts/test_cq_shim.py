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

import math
import sys
from pathlib import Path
from typing import Any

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
    for code, what in (('result = cq.Workplane().box(20, 20, 5).edges("|Z").fillet(2)', "edges"),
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


def refused(code: str, what: str, case: str = "") -> None:
    try:
        run(code)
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


def main() -> int:
    for t in (test_plate_with_four_holes, test_projected_origin_and_centre_of_mass, test_selectors,
              test_circles_extrude_and_thru_cut, test_union_blind_hole_and_stack, test_refusals,
              test_unfused_stacks, test_overlap_hidden_by_facets, test_unordered_positional_picks,
              test_vertices_far_from_origin, test_exact_profile_coordinates, test_face_contact_weld):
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
