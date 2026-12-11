"""Static estimate: how many saved cad-spec answers could a manifold3d-backed CadQuery shim re-execute?

Design note docs/design/trust-check.md, section 9.6. Reads the saved answers of the dev ("eval") and train
splits only (CLAUDE.md rule 2: the files of the test and replication splits are skipped unread past their
meta line), parses each answer's code with `ast` (never runs it), and puts it in one tier by the CadQuery
calls it makes:

- core: only calls a shim maps onto manifold3d directly (primitives, 2D outlines on a workplane, extrude,
  revolve, booleans, transforms, point lists);
- planar selectors: core plus face, edge or vertex selection by a simple axis string (">Z", "<X", "|Z", "#Y"),
  workplanes on the selected planar faces, holes and through or blind cuts, a chamfer of one length (one
  positional argument, twin step B) and a fillet of one radius (twin step C), which a shim must emulate
  from CadQuery's own semantics (face centres, projected origins, hole depth);
- refused: any other CadQuery call (a chamfer with two lengths or a keyword, a fillet with a keyword, shell,
  loft, sweep, splines, sketches, text, selector objects, direct OCP use) or code that does not parse. A refusal means
  "no second engine", never a pass.

A CadQuery call is an attribute call whose name is a public name of cq.Workplane, cq.Shape, cq.Solid,
cq.Sketch or the cadquery module; other attribute calls (math.cos, list.append) are plain Python and ignored.

    python scripts/shim_coverage.py                       # table to a new temporary folder
    python scripts/shim_coverage.py --out FILE.md
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
import re
import sys
import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SPLITS = ("eval", "train")      # dev and train; never "test" or "replication"
SKIP_DIRS = ("superseded",)     # results/superseded is untracked and not a record

CORE = frozenset({
    "Workplane", "workplane", "transformed", "box", "cylinder", "sphere", "rect", "circle", "polygon",
    "polyline", "close", "wire", "lineTo", "line", "hLine", "vLine", "hLineTo", "vLineTo", "moveTo", "move", "center",
    "pushPoints", "rarray", "extrude", "revolve", "cut", "union", "intersect", "translate", "rotate",
    "mirror", "val", "vals", "Vector", "Location", "add", "combine", "copyWorkplane", "makeBox",
    "makeCylinder", "findSolid", "solids", "end", "first", "last", "item", "size",
})
PLANAR = frozenset({
    "faces", "edges", "Edges", "vertices", "hole", "cboreHole", "cskHole", "cutThruAll", "cutBlind", "tag",
    "workplaneFromTagged",
})
IGNORED = frozenset({"export", "exportStep", "exportStl", "exportSvg", "show_object", "toSvg", "toString"})
SIMPLE_SELECTOR = re.compile(r"^\s*[<>|#+-]?\s*[XYZ]\s*$")
# edges() takes >A, <A, |A, #A and "S1 or S2 ..." of them (cq_shim._select_edges, twin step A).
EDGE_SELECTOR = re.compile(r"^\s*[<>|#]\s*[XYZ](\s+or\s+[<>|#]\s*[XYZ])*\s*$")
SELECTING = ("faces", "edges", "vertices")
TIERS = ("core", "planar selectors", "refused")


def cadquery_names() -> frozenset[str]:
    """Public names of the CadQuery API that answers call as methods or constructors."""
    import cadquery as cq

    names: set[str] = set()
    for obj in (cq, cq.Workplane, cq.Shape, cq.Solid, cq.Sketch, cq.Vector, cq.Location, cq.Compound):
        names.update(n for n in dir(obj) if not n.startswith("_"))
    return frozenset(names)


def code_of(completion: str) -> str:
    """The first fenced code block of a completion, or the completion itself."""
    m = re.search(r"```(?:python|py)?[ \t]*\n(.*?)```", completion, re.S)
    return m.group(1) if m else completion


def _axis_selector(call: ast.Call, grammar: re.Pattern[str]) -> bool:
    """True when a selecting call has no selector, a literal None, or a literal string of `grammar`, given by
    position or as `selector=` (Codex r2 of loop/twin-edges-v2); `**kwargs` may hide one, so it is not."""
    if any(k.arg is None for k in call.keywords):
        return False
    sel = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "selector"), None)
    if sel is None:
        return True
    return isinstance(sel, ast.Constant) and (sel.value is None or (isinstance(sel.value, str)
                                                                    and bool(grammar.match(sel.value))))


def classify(code: str, api: frozenset[str]) -> tuple[str, list[str]]:
    """(tier, reasons): reasons name the calls that put the answer above "core"."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return "refused", ["does not parse"]
    planar: list[str] = []
    refused: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            refused += [f"imports {m}" for m in mods if m.split(".")[0] == "OCP"]
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        name = node.func.attr
        if name in IGNORED or name not in api:
            continue
        if name in CORE:
            continue
        if name in ("chamfer", "fillet"):  # twin steps B and C: one length or radius (cq_shim.Workplane)
            if len(node.args) == 1 and not node.keywords and not isinstance(node.args[0], ast.Starred):
                planar.append(name)
            else:
                refused.append("chamfer with two lengths or a keyword" if name == "chamfer"
                               else "fillet with a keyword or more than one argument")
            continue
        if name in PLANAR:
            if name in SELECTING and not _axis_selector(node, EDGE_SELECTOR if name == "edges" else SIMPLE_SELECTOR):
                refused.append(f"{name} with a non-axis selector")
            else:
                planar.append(name)
            continue
        refused.append(name)
    if refused:
        return "refused", sorted(set(refused))
    return ("planar selectors", sorted(set(planar))) if planar else ("core", [])


def answer_files(root: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Saved answer files of the dev and train splits, with their meta record."""
    for path in sorted((root / "results").rglob("*.jsonl")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        with path.open(encoding="utf-8") as fh:
            first = fh.readline()
        try:
            meta = json.loads(first).get("meta", {}) if first.strip() else {}
        except json.JSONDecodeError:
            continue
        if meta.get("split") in SPLITS:
            yield path, meta


def answers(path: Path) -> Iterator[dict[str, Any]]:
    """Answer records of one file: the meta line and footer records (no completion, e.g. {"end": ...}) are not
    answers (blind review)."""
    with path.open(encoding="utf-8") as fh:
        next(fh, None)  # the meta line
        for line in fh:
            if line.strip():
                rec = json.loads(line)
                if "meta" not in rec and "completion" in rec:
                    yield rec


def answer_key(rec: dict[str, Any]) -> tuple[str, ...]:
    """One answer, wherever it is saved: results/rescored/ holds re-scored copies of the original runs."""
    return tuple(str(rec.get(k)) for k in ("run_id", "tier", "spec_id", "rollout", "seed"))


def collect(files: Iterable[tuple[Path, dict[str, Any]]]) -> tuple[list[tuple[str, str, bool, str]], int]:
    """(split, provider, built, code) for every distinct answer, and how many duplicate copies were skipped."""
    seen: set[tuple[str, ...]] = set()
    out, dups = [], 0
    # Originals first, so a re-scored copy is the one skipped (rescored/ sorts before runs/; blind delta review).
    for path, meta in sorted(files, key=lambda f: "rescored" in f[0].parts):
        for r in answers(path):
            key = answer_key(r)
            if key in seen:
                dups += 1
                continue
            seen.add(key)
            code = code_of(str(r.get("completion") or ""))
            out.append((meta.get("split", ""), meta.get("provider", ""), built(r), code))
    return out, dups


def built(rec: dict[str, Any]) -> bool:
    return str(rec.get("built")) == "True"


def tally(records: Iterable[tuple[str, str, bool, str]]) -> dict[str, Any]:
    """records: (split, provider, built, code) -> counts by tier, overall and per (split, provider)."""
    api = cadquery_names()
    by_group: dict[tuple[str, str], collections.Counter[str]] = collections.defaultdict(collections.Counter)
    overall: collections.Counter[str] = collections.Counter()
    overall_built: collections.Counter[str] = collections.Counter()
    reasons: collections.Counter[str] = collections.Counter()
    for split, provider, ok, code in records:
        tier, why = classify(code, api)
        by_group[(split, provider)][tier] += 1
        overall[tier] += 1
        if ok:
            overall_built[tier] += 1
        if tier == "refused":
            reasons.update(why)
    return {"by_group": by_group, "overall": overall, "overall_built": overall_built, "reasons": reasons}


def render(t: dict[str, Any], files: int, dups: int = 0) -> str:
    def row(name: str, c: collections.Counter[str]) -> str:
        n = sum(c.values())
        cells = " | ".join(f"{c[tier]} ({100 * c[tier] / n:.1f}%)" if n else "0" for tier in TIERS)
        return f"| {name} | {n} | {cells} |"

    lines = [
        "# CadQuery shim coverage (static)",
        "",
        "Generated by `scripts/shim_coverage.py` (design note `docs/design/trust-check.md`, section 9.6). Saved",
        f"answers of the splits {', '.join(SPLITS)} only, {files} files; code parsed with `ast`, never run. Each",
        f"answer counted once ({dups} re-scored copies under results/rescored/ skipped); footer records are not",
        "answers.",
        "",
        "| Answers | Count | Core | Planar selectors | Refused |",
        "|---|---|---|---|---|",
        row("all", t["overall"]),
        row("built in CadQuery", t["overall_built"]),
    ]
    for (split, provider), c in sorted(t["by_group"].items()):
        lines.append(row(f"{split}, {provider}", c))
    lines += ["", "## Why answers were refused", "", "| Call | Answers |", "|---|---|"]
    lines += [f"| `{name}` | {n} |" for name, n in t["reasons"].most_common()]
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, help="markdown path (default: a new temporary folder)")
    args = ap.parse_args(argv)
    files = list(answer_files(ROOT))
    recs, dups = collect(files)
    t = tally(recs)
    out = args.out or Path(tempfile.mkdtemp(prefix="shim-coverage-")) / "shim-coverage.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        f.write(render(t, len(files), dups))
    n = sum(t["overall"].values())
    print(" ".join(f"{tier}: {t['overall'][tier]} of {n}" for tier in TIERS))
    print(f"report: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
