"""Self-test for scripts/shim_coverage.py, on synthetic answers.

- tiers of hand-written code: core (box, extrude, booleans, plain Python around them), planar selectors
  (axis selectors, workplanes on faces, holes, one-argument chamfer and fillet), refused (a fillet or
  chamfer with a keyword, selector objects, a non-axis
  selector string, an OCP import, code that does not parse);
- the fenced-code extraction;
- the file walk: only the dev ("eval") and train splits are read; test and replication files and
  results/superseded are skipped;
- the tally and the report (LF only, no em dash, counts that add up).

    python scripts/test_shim_coverage.py
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shim_coverage as s

FAILURES: list[str] = []


def check(name: str, condition: bool, detail: Any = "") -> None:
    if not condition:
        FAILURES.append(f"{name}: {detail}")


CORE = '''
import math
import cadquery as cq
pts = []
for k in range(4):
    pts.append((10 * math.cos(k), 10 * math.sin(k)))
plate = cq.Workplane("XY").box(80, 60, 6)
pins = cq.Workplane("XY").pushPoints(pts).circle(3.25).extrude(6)
result = plate.cut(pins).translate((0, 0, 1))
'''
PLANAR = '''
import cadquery as cq
result = (cq.Workplane("XY").box(80, 60, 6).faces(">Z").workplane()
          .rect(60, 40, forConstruction=True).vertices().hole(6.5))
'''
FILLET = 'import cadquery as cq\nresult = cq.Workplane("XY").box(10, 10, 2).edges("|Z").fillet(1)\n'
# Still refused after twin step C (a keyword), so the tally test keeps one refused answer.
FILLET_KEYWORD = FILLET.replace("fillet(1)", "fillet(radius=1)")
CHAMFER = 'import cadquery as cq\nresult = cq.Workplane("XY").box(10, 10, 2).faces(">Z").chamfer(0.5)\n'
SELECTOR_OBJECT = ('import cadquery as cq\nresult = cq.Workplane("XY").box(10, 10, 2)'
                   '.faces(cq.selectors.NearestToPointSelector((0, 0, 9))).workplane().hole(2)\n')
COMPOUND_SELECTOR = 'import cadquery as cq\nresult = cq.Workplane("XY").box(10, 10, 2).faces(">Z or <Z").shell(1)\n'
OCP_IMPORT = 'from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox\nimport cadquery as cq\nresult = cq.Workplane("XY")\n'


def test_classify() -> None:
    api = s.cadquery_names()
    check("core", s.classify(CORE, api) == ("core", []), s.classify(CORE, api))
    wire = ("import cadquery as cq\n"
            "result = cq.Workplane().polyline([(0, 0), (9, 0), (0, 9), (0, 0)]).wire().extrude(1)\n")
    check("an explicit wire() is core (Codex review of loop/twin-coverage)", s.classify(wire, api) == ("core", []),
          s.classify(wire, api))
    tier, why = s.classify(PLANAR, api)
    check("planar selectors", tier == "planar selectors" and set(why) == {"faces", "vertices", "hole"}, why)
    # Twin step C: a fillet of one radius (one positional argument) is in the planar tier; a keyword, a second
    # argument or a starred argument keep it refused.
    check("fillet of one radius is planar", s.classify(FILLET, api) == ("planar selectors", ["edges", "fillet"]),
          s.classify(FILLET, api))
    for extra in ("radius=1", "1, 2", "*args", "**kw"):
        code = FILLET.replace("fillet(1)", f"fillet({extra})")
        want = ("refused", ["fillet with a keyword or more than one argument"])
        check(f"fillet({extra}) refused", s.classify(code, api) == want, s.classify(code, api))
    # Twin step B: a chamfer of one length (one positional argument, no keyword) is in the planar tier; a second
    # length, a keyword or **kwargs keep it refused.
    check("chamfer of one length is planar", s.classify(CHAMFER, api) == ("planar selectors", ["chamfer", "faces"]),
          s.classify(CHAMFER, api))
    for extra in ("0.5, 0.2", "length=0.5", "0.5, length2=0.2", "*args", "**kw"):
        code = CHAMFER.replace("chamfer(0.5)", f"chamfer({extra})")
        want = ("refused", ["chamfer with two lengths or a keyword"])
        check(f"chamfer({extra}) refused", s.classify(code, api) == want, s.classify(code, api))
    check("selector object refused (the selector call and the selection)",
          s.classify(SELECTOR_OBJECT, api) == ("refused", ["NearestToPointSelector", "faces with a non-axis selector"]),
          s.classify(SELECTOR_OBJECT, api))
    tier, why = s.classify(COMPOUND_SELECTOR, api)
    check("compound selector string refused", tier == "refused" and "faces with a non-axis selector" in why, why)
    # Twin step A: edges() takes "S1 or S2"; faces() still does not; "and" stays refused for both.
    for code, want in (('result = cq.Workplane().box(2, 2, 2).edges(">Z or <Z")', "planar selectors"),
                       ('result = cq.Workplane().box(2, 2, 2).faces(">Z or <Z")', "refused"),
                       ('result = cq.Workplane().box(2, 2, 2).edges(">Z and |X")', "refused"),
                       ('result = cq.Workplane().box(2, 2, 2).edges("+Z")', "refused")):
        check(f"classifier: {code}", s.classify(code, api)[0] == want, s.classify(code, api))
    # Codex r1 of loop/twin-edges. P3 (Solid.Edges): the direct call is a planar selection, not refused.
    tier, why = s.classify("result = cq.Workplane().box(2, 2, 2).val().Edges()", api)
    check("Solid.Edges() is planar (Codex r1 P3)", tier == "planar selectors" and why == ["Edges"], (tier, why))
    # P3 (grammar): one table, the classifier and the twin agree on each string (accept = the twin selects; the
    # box(2, 4, 6) counts are by hand: 4 top edges, 4 bottom, 8 for both).
    import cq_shim

    for sel, n in ((">Z\tor\t<Z", 8), (">Z or <Z", 8), (" >Z\t or  <Z\t", 8), ("> Z", 4), ("|Z\tor\t>Z", 8),
                   ("+Z", None), ("Z", None), (">Z or +Z", None), (">Z or Z", None), (">Zor<Z", None),
                   (">Z and <Z", None)):
        code = f"result = cq.Workplane().box(2, 4, 6).edges({sel!r})"
        static = s.classify(code, api)[0] == "planar selectors"
        cq_shim.set_level(64)
        ns: dict[str, Any] = {"cq": cq_shim}
        try:
            exec(code, ns)
            got: int | None = ns["result"].size()
        except cq_shim.NotSupported:
            got = None
        check(f"selector {sel!r}: classifier and twin agree, {n} edges", static == (n is not None) and got == n,
              (static, got))
    # Codex r2 of loop/twin-edges-v2: the selector given as `selector=` or as None follows the same table (box(2, 4, 6)
    # by hand: 4 top edges, 12 edges, 6 faces); `**kwargs` may hide a selector: refused statically.
    for call, n in (("edges(selector='>Z')", 4), ("edges(selector='>Z or <Z')", 8), ("edges(selector='+Z')", None),
                    ("edges(None)", 12), ("edges(selector=None)", 12), ("faces(None)", 6),
                    ("faces(selector='>Z')", 1), ("faces(selector='>Z or <Z')", None)):
        code = f"result = cq.Workplane().box(2, 4, 6).{call}"
        static = s.classify(code, api)[0] == "planar selectors"
        cq_shim.set_level(64)
        ns = {"cq": cq_shim}
        try:
            exec(code, ns)
            got = ns["result"].size()
        except cq_shim.NotSupported:
            got = None
        check(f"{call}: classifier and twin agree, {n}", static == (n is not None) and got == n, (static, got))
    check("**kwargs in edges() refused statically",
          s.classify("k = {}\nresult = cq.Workplane().box(2, 2, 2).edges(**k)", api)[0] == "refused")
    check("OCP import refused", s.classify(OCP_IMPORT, api) == ("refused", ["imports OCP.BRepPrimAPI"]),
          s.classify(OCP_IMPORT, api))
    check("syntax error refused", s.classify("result = (", api) == ("refused", ["does not parse"]))
    for sel in (">Z", "<X", "|Z", "#Y", " >Z "):
        code = f'import cadquery as cq\nresult = cq.Workplane("XY").box(1, 1, 1).faces("{sel}").workplane().hole(0.2)\n'
        check(f"axis selector {sel!r} is planar", s.classify(code, api)[0] == "planar selectors")


def test_code_of() -> None:
    check("fenced python", s.code_of("text\n```python\nx = 1\n```\nmore") == "x = 1\n")
    check("fenced bare", s.code_of("```\ny = 2\n```") == "y = 2\n")
    check("no fence", s.code_of("z = 3") == "z = 3")


def write(path: Path, meta: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"meta": meta}) + "\n")
        for r in rows:
            f.write(json.dumps(r) + "\n")


def test_files_tally_render() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        key = {"run_id": "A", "tier": "L1", "rollout": 0, "seed": 0}
        rows = [{**key, "spec_id": "s1", "completion": f"```python\n{CORE}```", "built": "True"},
                {**key, "spec_id": "s2", "completion": PLANAR, "built": "True"},
                {**key, "spec_id": "s3", "completion": FILLET_KEYWORD, "built": "False"}]
        footer = {"end": {"answers": 3}}  # a footer record is not an answer
        write(root / "results" / "runs" / "a.jsonl", {"split": "eval", "provider": "p"}, [*rows, footer])
        write(root / "results" / "runs" / "b.jsonl", {"split": "train", "provider": "q"},
              [{**rows[0], "run_id": "B"}])
        # A re-scored copy of run A: the same answers again (built as a JSON bool there), counted once.
        write(root / "results" / "rescored" / "0.4.0" / "a.jsonl", {"split": "eval", "provider": "p"},
              [{**r, "built": r["built"] == "True"} for r in rows])
        write(root / "results" / "runs" / "t.jsonl", {"split": "test", "provider": "p"}, rows)
        write(root / "results" / "runs" / "r.jsonl", {"split": "replication", "provider": "p"}, rows)
        write(root / "results" / "superseded" / "x.jsonl", {"split": "eval", "provider": "p"}, rows)
        files = list(s.answer_files(root))
        check("only dev and train files", sorted(p.name for p, _ in files) == ["a.jsonl", "a.jsonl", "b.jsonl"],
              [p.name for p, _ in files])
        recs, dups = s.collect(files)
        check("footer is not an answer, copies counted once", (len(recs), dups) == (4, 3), (len(recs), dups))
        # The original is kept, not the re-scored copy: make them differ in `built` and look which one counted.
        write(root / "results" / "rescored" / "0.4.0" / "a.jsonl", {"split": "eval", "provider": "p"},
              [{**r, "built": False} for r in rows])
        recs2, _ = s.collect(list(s.answer_files(root)))
        check("the original is kept over the re-scored copy", sum(b for _, _, b, _ in recs2) == 3,
              [b for _, _, b, _ in recs2])
        t = s.tally(recs)
        check("tally overall", dict(t["overall"]) == {"core": 2, "planar selectors": 1, "refused": 1},
              dict(t["overall"]))
        check("tally built", dict(t["overall_built"]) == {"core": 2, "planar selectors": 1}, dict(t["overall_built"]))
        check("tally reasons", dict(t["reasons"]) == {"fillet with a keyword or more than one argument": 1},
              dict(t["reasons"]))
        text = s.render(t, len(files), dups)
        check("render LF only", "\r\n" not in text)
        check("render no em dash", chr(0x2014) not in text)
        check("render overall row", "| all | 4 | 2 (50.0%) | 1 (25.0%) | 1 (25.0%) |" in text, text)


def main() -> int:
    test_classify()
    test_code_of()
    test_files_tally_render()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s):")
        for f in FAILURES:
            print(f"  FAIL {f}")
        return 1
    print("shim coverage self-test: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
