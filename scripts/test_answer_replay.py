"""Self-test for scripts/answer_replay.py, on synthetic answers and constructed engine records.

- compare(): agreement, a volume flag, a solid-count flag, refusal below convergence ratio 2, refusal when
  the twin's selections or topology change between levels, unpaired calls (delivered shape still
  compared), and the failure outcomes. Levels are built to converge at ratio 4 around a chosen truth, so
  the extrapolated value and E are known by hand;
- clopper_pearson(): closed forms at the ends, 1 - (0.025)^(1/n) for 0 of n and its mirror;
- the answer walk: only built dev ("eval") and train answers are replayed; test files, unbuilt answers and
  re-scored copies are skipped; equal code is one program;
- bucket(): deterministic, about one program in five in the tune set;
- end to end: three synthetic programs through both worker processes (agree, OCCT failure, refusal) and
  the report (LF only, no em dash).

    python scripts/test_answer_replay.py
"""

from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import answer_replay as ar

FAILURES: list[str] = []


def check(name: str, condition: bool, detail: Any = "") -> None:
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def levels(truth: float, c: float) -> list[float]:
    """Twin values at n, 2n, 4n converging as 1/n^2 to `truth`: errors 16c, 4c, c. Extrapolation gives the
    truth exactly; E = |4c - c| / 3 = c."""
    return [truth - 16 * c, truth - 4 * c, truth - c]


def shim(vols: list[float], solids: int = 1, calls: list[list[dict[str, Any]]] | None = None,
         selections: list[list[str]] | None = None) -> dict[str, Any]:
    return {"levels": [{"ok": True, "volume": v, "solids": solids, "cavities": 0, "euler": 2,
                        "calls": (calls[i] if calls else []), "selections": (selections[i] if selections else [])}
                       for i, v in enumerate(vols)]}


def occt(v: float, solids: int = 1, calls: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"ok": True, "volume": v, "solids": solids, "shells": solids, "calls": calls or []}


def test_compare() -> None:
    c = 1e-3
    r = ar.compare(occt(1000.0), shim(levels(1000.0, c)))
    check("agree at the truth", r["outcome"] == "agree", r)
    check("E is c", math.isclose(r["e_volume"], c, rel_tol=1e-9), r)
    r = ar.compare(occt(1000.0 + 3 * c + 1e-6 + 2e-6), shim(levels(1000.0, c)))
    check("flag just outside 3 E + slack", r["outcome"] == "flag", r)
    r = ar.compare(occt(1000.0 + 3 * c), shim(levels(1000.0, c)))
    check("agree at 3 E", r["outcome"] == "agree", r)
    r = ar.compare(occt(1000.0, solids=2), shim(levels(1000.0, c)))
    check("solid count flag", r["outcome"] == "flag" and "solids" in r["why"], r)
    r = ar.compare(occt(1000.0), shim([1000.0 - 3 * c, 1000.0 - 2 * c, 1000.0 - c]))
    check("refused below ratio 2", r["outcome"] == "refused" and "convergence" in r["why"], r)
    sel = [["faces('>Z'): a"], ["faces('>Z'): a"], ["faces('>Z'): b"]]
    r = ar.compare(occt(1000.0), shim(levels(1000.0, c), selections=sel))
    check("refused when selections change", r["outcome"] == "refused" and "selections" in r["why"], r)
    s = shim(levels(1000.0, c))
    s["levels"][0]["solids"] = 2
    r = ar.compare(occt(1000.0), s)
    check("refused when twin topology changes", r["outcome"] == "refused", r)
    # One paired cut: OCCT removes 10, the twin removes 10 (with E) -> agree; OCCT removes 12 -> flag.
    tw = [[{"kind": "cut", "va": 1010.0, "vr": v, "solids": 1}] for v in levels(1000.0, c)]
    r = ar.compare(occt(1000.0, calls=[{"kind": "cut", "va": 1010.0, "vr": 1000.0, "solids": 1}]),
                   shim(levels(1000.0, c), calls=tw))
    check("paired call agrees", r["outcome"] == "agree" and r["paired"] and r["calls"] == 1, r)
    r = ar.compare(occt(1000.0, calls=[{"kind": "cut", "va": 1012.0, "vr": 1000.0, "solids": 1}]),
                   shim(levels(1000.0, c), calls=tw))
    check("paired call volume change flags", r["outcome"] == "flag" and "call 1 cut" in r["why"], r)
    r = ar.compare(occt(1000.0, calls=[{"kind": "fuse", "va": 1010.0, "vr": 1000.0, "solids": 1}]),
                   shim(levels(1000.0, c), calls=tw))
    check("kinds differ: unpaired, delivered still compared", r["outcome"] == "agree" and not r["paired"], r)
    dp = [[{"kind": "dprism"}] for _ in range(3)]
    r = ar.compare(occt(1000.0, calls=[{"kind": "dprism"}]), shim(levels(1000.0, c), calls=dp))
    check("dprism calls are not paired", r["outcome"] == "agree" and not r["paired"], r)
    check("occt failure", ar.compare({"ok": False, "error": "x"}, {})["outcome"] == "occt failed")
    refused = {"levels": [{"ok": False, "refused": "edges"}]}
    check("shim refusal", ar.compare(occt(1.0), refused)["outcome"] == "refused")
    failed = {"levels": [{"ok": False, "error": "ValueError: x"}]}
    check("shim failure", ar.compare(occt(1.0), failed)["outcome"] == "shim failed")
    check("harness", ar.compare({"ok": False, "harness": "timeout"}, {})["outcome"] == "harness")


def test_interval() -> None:
    for n in (1, 10, 300):
        lo, hi = ar.clopper_pearson(0, n)
        want = 1 - 0.025 ** (1 / n)
        check(f"0 of {n}", lo == 0.0 and math.isclose(hi, want, rel_tol=1e-9), (hi, want))
        lo, hi = ar.clopper_pearson(n, n)
        check(f"{n} of {n}", hi == 1.0 and math.isclose(lo, 0.025 ** (1 / n), rel_tol=1e-9), lo)
    lo, hi = ar.clopper_pearson(5, 10)
    check("5 of 10 symmetric", math.isclose(lo, 1 - hi, rel_tol=1e-9), (lo, hi))
    check("no trials", ar.clopper_pearson(0, 0) == (0.0, 1.0))


PLATE = ('import cadquery as cq\nresult = cq.Workplane("XY").box(30, 20, 4).faces(">Z").workplane()'
         '.rect(20, 10, forConstruction=True).vertices().hole(3)\n')


def write(root: Path, name: str, split: str, recs: list[dict[str, Any]]) -> None:
    p = root / "results" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"meta": {"split": split, "provider": "reference"}})] + [json.dumps(r) for r in recs]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def rec(run: str, spec: str, code: str, built: bool = True) -> dict[str, Any]:
    return {"run_id": run, "tier": "L1", "spec_id": spec, "rollout": "0", "seed": "0", "reward": "1.0",
            "built": str(built), "completion": f"```python\n{code}```"}


def test_programs() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        write(root, "runs/a.jsonl", "eval", [rec("a", "s1", PLATE), rec("a", "s2", PLATE),
                                            rec("a", "s3", "x = 1\n", built=False)])
        write(root, "runs/b.jsonl", "train", [rec("b", "s1", "import cadquery as cq\nresult = 1\n")])
        write(root, "rescored/a.jsonl", "eval", [rec("a", "s1", PLATE)])
        write(root, "runs/t.jsonl", "test", [rec("t", "s1", PLATE)])
        progs, skipped = ar.programs(root)
        by_code = {p.code: p for p in progs}
        check("two distinct programs", len(progs) == 2, [p.code for p in progs])
        check("equal code is one program with two answers", len(by_code[PLATE].answers) == 2,
              by_code.get(PLATE))
        check("test split not read", all(a["file"] != "results/runs/t.jsonl" for p in progs for a in p.answers))
        check("unbuilt answer skipped", skipped["did not build in the scorer"] == 1, skipped)
        check("re-scored copy skipped", skipped["re-scored copy"] == 1, skipped)


def test_bucket() -> None:
    codes = [f"result = {i}\n" for i in range(2000)]
    tune = sum(ar.bucket(c) == "tune" for c in codes)
    check("about one in five in tune", 300 <= tune <= 500, tune)
    check("deterministic", all(ar.bucket(c) == ar.bucket(c) for c in codes[:50]))


def test_end_to_end() -> None:
    progs = [ar.Program(PLATE, "planar selectors"), ar.Program("import cadquery as cq\nresult = (\n", "x"),
             ar.Program('import cadquery as cq\nresult = cq.Workplane().box(5, 5, 5).edges("|Z").fillet(1)\n',
                        "refused")]
    for p in progs:
        p.answers.append({"file": "results/runs/x.jsonl", "spec_id": "s", "key": ["r", "L1", "s", "0", "0"]})
    rows = ar.run(progs, jobs=1)
    got = [r["outcome"] for r in rows]
    check("plate agrees", got[0] == "agree", rows[0])
    check("plate paired one cut", rows[0].get("calls") == 1, rows[0])
    check("syntax error is an OCCT failure", got[1] == "occt failed", rows[1])
    check("fillet is refused by the shim", got[2] == "refused" and "edges" in rows[2]["why"], rows[2])
    text = ar.render(rows, progs, "test", ar.Counter())
    check("report LF only", "\r" not in text)
    check("report has no em dash", chr(0x2014) not in text)
    check("report counts the agreement", "| agree | 1 | 1 |" in text, text[:600])


def main() -> int:
    for t in (test_compare, test_interval, test_programs, test_bucket, test_end_to_end):
        try:
            t()
        except BaseException as exc:  # a crash in one test is a failure, not the end of the run
            FAILURES.append(f"{t.__name__} raised {type(exc).__name__}: {exc}")
    if FAILURES:
        print("FAILED")
        for f in FAILURES:
            print(" -", f)
        return 1
    print("answer_replay self-test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
