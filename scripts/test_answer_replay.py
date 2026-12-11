"""Self-test for scripts/answer_replay.py, on synthetic answers and constructed engine records.

- compare(): agreement, a volume flag, a solid-count flag, refusal below convergence ratio 2, refusal when
  the twin's selections or topology change between levels, unpaired calls (delivered shape still
  compared), and the failure outcomes. Levels are built to converge at ratio 4 around a chosen truth, so
  the extrapolated value and E are known by hand;
- clopper_pearson(): closed forms at the ends, 1 - (0.025)^(1/n) for 0 of n and its mirror;
- the answer walk: only built dev ("eval") and train answers are replayed; test files, unbuilt answers and
  re-scored copies are skipped; equal code is one program;
- freeze() and check_frozen() (rulings L1, L4): only tracked dev and train files are listed, by git blob id
  with their answer counts; a changed answer file or decision file stops the run; a run reads only the
  listed files, so a sealed test file is never opened for answers;
- render() (rulings L2, L3): the per-answer headline with every flag adjudicated (false flags counted,
  unresolved counted neither way, true flags in the denominator), the NOT FINAL upper bound while a flag
  is pending, coverage, and the per-operation secondary line. Expected numbers are set by the rows;
- end to end: three synthetic programs through both worker processes (agree, OCCT failure, refusal) and
  the report (LF only, no em dash);
- twin fixes after run 1 (trust-check.md 9.12): the shim's delivered solid count is a sum over the
  stack's objects, as OCCT counts the solids of the compound it builds (two boxes 10 x 10 x 4 added
  without fusing are 2 solids and 800 mm3 whether they overlap, touch or stand clear); decided calls of a
  refused program reach the per-operation totals; an adjudication settles only the flag it reviewed
  (program id and the discrepancy text); every program runs in fresh worker processes, so state one
  program leaves behind cannot reach the next;
- Codex review of PR #49: a worker folder holding a read-only file is deleted, a folder that cannot be
  deleted is named in the report, and worker rlimits never exceed the inherited hard limit.
- program lists (ruling D14, the BenchCAD record): blob_id equals git's blob id without git (the well-known
  id of "hello\\n", CRLF stored as LF, and git's own ids of the decision code); a list keeps its order and
  ids, equal code under two ids stays two units, and malformed lines are refused; the stopping rule's
  prefix is set by hand from constructed outcome sequences; the ordered walk gives the same prefix for 1
  and 4 jobs while later programs finish first, never starts a worker for a static refusal, and on resume
  never runs a finished program again; the export takes the lowest ids; end to end, a two-program list
  stops after its first compared program, re-renders from its rows, refuses rows of another stop or an
  incomplete last line, and resumes without running anything once the stop is met.

    python scripts/test_answer_replay.py
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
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
    check("the flagged call is counted by kind", r["flagged_calls"] == {"cut": 1} and r["call_kinds"] == {"cut": 1},
          r)
    r = ar.compare(occt(1000.0, calls=[{"kind": "fuse", "va": 1010.0, "vr": 1000.0, "solids": 1}]),
                   shim(levels(1000.0, c), calls=tw))
    check("kinds differ: unpaired, delivered still compared", r["outcome"] == "agree" and not r["paired"], r)
    dp = [[{"kind": "dprism"}] for _ in range(3)]
    r = ar.compare(occt(1000.0, calls=[{"kind": "dprism"}]), shim(levels(1000.0, c), calls=dp))
    check("a dprism call is skipped, not compared", r["outcome"] == "agree" and r["calls"] == 0, r)
    # Review round 1: a dprism entry no longer hides a later matching cut.
    tw2 = [[{"kind": "dprism"}, {"kind": "cut", "va": 1010.0, "vr": v, "solids": 1}] for v in levels(1000.0, c)]
    oc2 = [{"kind": "dprism"}, {"kind": "cut", "va": 1012.0, "vr": 1000.0, "solids": 1}]
    r = ar.compare(occt(1000.0, calls=oc2), shim(levels(1000.0, c), calls=tw2))
    check("a cut after a dprism is compared", r["outcome"] == "flag" and r["calls"] == 1 and "call 2 cut" in r["why"],
          r)
    un = [[{"kind": "fuse", "va": 1010.0, "vr": v, "solids": 1, "unpaired": True}] for v in levels(1000.0, c)]
    r = ar.compare(occt(1000.0, calls=[{"kind": "fuse", "va": 999.0, "vr": 1000.0, "solids": 1}]),
                   shim(levels(1000.0, c), calls=un))
    check("an unpaired fuse is not compared", r["outcome"] == "agree" and r["calls"] == 0, r)
    # Review round 1: a flag outranks a refusal (as in the probe). A: delivered volume 5 off, call 1 at
    # ratio 1.5; B: delivered solids 2 vs 1, twin call solids unstable; C: volume 100 off, twin cavities
    # unstable.
    slow = [[{"kind": "cut", "va": 1010.0, "vr": v, "solids": 1}] for v in (990.0, 992.0, 993.0 + 1 / 3)]
    r = ar.compare(occt(1005.0, calls=[{"kind": "cut", "va": 1010.0, "vr": 1000.0, "solids": 1}]),
                   shim(levels(1000.0, c), calls=slow))
    check("A: a volume flag beats a call refusal", r["outcome"] == "flag" and "delivered volume" in r["why"]
          and r["refusals"], r)
    wob = [[{"kind": "cut", "va": 1010.0, "vr": v, "solids": s}] for v, s in zip(levels(1000.0, c), (1, 2, 1),
                                                                               strict=True)]
    r = ar.compare(occt(1000.0, solids=2, calls=[{"kind": "cut", "va": 1010.0, "vr": 1000.0, "solids": 1}]),
                   shim(levels(1000.0, c), calls=wob))
    check("B: a solid flag beats an unstable call", r["outcome"] == "flag" and "delivered solids" in r["why"], r)
    s = shim(levels(1000.0, c))
    s["levels"][1]["cavities"] = 1
    r = ar.compare(occt(1100.0), s)
    check("C: a volume flag beats unstable twin topology", r["outcome"] == "flag" and "delivered volume" in r["why"],
          r)
    s = shim(levels(1000.0, c))
    s["levels"][1]["cavities"] = 1
    r = ar.compare(occt(1000.0), s)
    check("unstable topology alone is a refusal", r["outcome"] == "refused" and "topology" in r["why"], r)
    # Review round 2: centroids within SELECTION_TOL are the same selection; a face swap is not.
    near = [["faces('>Z'): plane@0.000,-1.108,2.000"], ["faces('>Z'): plane@0.000,-1.109,2.000"],
            ["faces('>Z'): plane@0.000,-1.109,2.000"]]
    check("a moving mesh centroid is the same selection", ar.same_selections(near))
    swap = [near[0], near[1], ["faces('>Z'): plane@0.000,1.108,2.000"]]
    check("a different face is a different selection", not ar.same_selections(swap))
    # OCCT delta -4 + 4e-6; twin deltas converge to -4 with E 1e-6. Tol 3e-6 + 1e-9 x 5000 (tool) = 8e-6 > 4e-6;
    # without the tool volume the scale would be 10 and the call would flag.
    tw_v = (6.0 - 16e-6, 6.0 - 4e-6, 6.0 - 1e-6)
    big = [[{"kind": "cut", "va": 10.0, "vt": 5000.0, "vr": v, "solids": 1}] for v in tw_v]
    r = ar.compare(occt(6.0, calls=[{"kind": "cut", "va": 10.0, "vt": 5000.0, "vr": 6.0 + 4e-6, "solids": 1}]),
                   shim([6.0 - 16e-6, 6.0 - 4e-6, 6.0 - 1e-6], calls=big))
    check("slack scales with the tool volume, as in the probe", r["outcome"] == "agree" and r["calls"] == 1, r)
    check("OCCT harness failure is a harness outcome",
          ar.compare({"ok": False, "harness": "timeout"}, {})["outcome"] == "harness")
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
    lo, hi = ar.clopper_pearson(1, 2)
    check("1 of 2 by hand", math.isclose(lo, 1 - math.sqrt(0.975), rel_tol=1e-9)
          and math.isclose(hi, math.sqrt(0.975), rel_tol=1e-9), (lo, hi))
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
        # The scorer's extract_code dedents and strips the block.
        check("equal code is one program with two answers", len(by_code[PLATE.strip()].answers) == 2,
              by_code.get(PLATE.strip()))
        check("test split not read", all(a["file"] != "results/runs/t.jsonl" for p in progs for a in p.answers))
        check("unbuilt answer skipped", skipped["did not build in the scorer"] == 1, skipped)
        check("re-scored copy skipped", skipped["re-scored copy"] == 1, skipped)


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=root, check=True, capture_output=True)


def test_freeze() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        git(root, "init", "-q")
        write(root, "runs/a.jsonl", "eval", [rec("a", "s1", PLATE), rec("a", "s2", PLATE)])
        write(root, "runs/b.jsonl", "train", [rec("b", "s1", PLATE)])
        write(root, "runs/t.jsonl", "test", [rec("t", "s1", "import cadquery as cq\nresult = 7\n")])
        write(root, "runs/u.jsonl", "eval", [rec("u", "s1", PLATE)])      # untracked: not a record
        for f in ar.CODE_FILES:
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            (root / f).write_text(f"# {f}\n", encoding="utf-8")
        git(root, "add", "results/runs/a.jsonl", "results/runs/b.jsonl", "results/runs/t.jsonl")
        record = ar.freeze(root)
        paths = [e["path"] for e in record["files"]]
        check("freeze lists the tracked dev and train files only", paths == ["results/runs/a.jsonl",
                                                                              "results/runs/b.jsonl"], paths)
        check("freeze counts answers", [e["answers"] for e in record["files"]] == [2, 1] and record["answers"] == 3,
              record)
        blob = subprocess.run(["git", "hash-object", "results/runs/a.jsonl"], cwd=root, capture_output=True,
                              text=True, check=True).stdout.strip()
        check("freeze stores the git blob id", record["files"][0]["blob"] == blob, record["files"][0])
        check("freeze stores every decision file", sorted(record["code"]) == sorted(ar.CODE_FILES), record["code"])
        check("unchanged tree passes", ar.check_frozen(record, root) == [], ar.check_frozen(record, root))
        progs, _ = ar.programs(root, ar.frozen_files(record, root))
        files = {a["file"] for p in progs for a in p.answers}
        check("a run reads only the listed files", files == {"results/runs/a.jsonl", "results/runs/b.jsonl"}, files)
        with (root / "results/runs/a.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec("a", "s9", PLATE)) + "\n")
        bad = ar.check_frozen(record, root)
        check("a changed answer file stops the run", len(bad) == 1 and "a.jsonl" in bad[0], bad)
        (root / ar.CODE_FILES[1]).write_text("# changed\n", encoding="utf-8")
        check("a changed decision file stops the run", len(ar.check_frozen(record, root)) == 2)
        check("manifest: not committed", ar.check_manifest(record, "m.json", root) == ["m.json: not committed"],
              ar.check_manifest(record, "m.json", root))
        sealed = {**record, "files": [*record["files"], {"path": "results/runs/t.jsonl", "split": "test",
                                                          "provider": "", "answers": 1, "blob": "x"}]}
        check("manifest: a sealed entry is refused",
              any("sealed" in x for x in ar.check_manifest(sealed, "m.json", root)))
        lying = {**record, "files": [{**record["files"][1], "path": "results/runs/t.jsonl"}]}
        check("manifest: the meta line is re-read",
              any("meta split 'test'" in x for x in ar.check_manifest(lying, "m.json", root)))
        partial = {**record, "code": {k: v for k, v in record["code"].items() if "measure" not in k}}
        check("manifest: every decision file is required",
              any("decision files" in x for x in ar.check_manifest(partial, "m.json", root)))
        (root / "results/runs/b.jsonl").unlink()
        check("a missing file stops the run", any("missing" in x for x in ar.check_frozen(record, root)))


def row(pid: str, outcome: str, answers: int, **kw: Any) -> dict[str, Any]:
    return {"pid": pid, "tier": "core", "answers": answers, "outcome": outcome, "why": kw.pop("why", "x"), **kw}


def test_render() -> None:
    rows = [row("p_agree", "agree", 3, paired=True, calls=2, call_kinds={"cut": 2}, flagged_calls={}),
            row("p_false", "flag", 2, paired=True, calls=1, call_kinds={"cut": 1}, flagged_calls={"cut": 1}),
            row("p_unres", "flag", 1, paired=True, calls=1, call_kinds={"fuse": 1}, flagged_calls={"fuse": 1}),
            row("p_true", "flag", 4, paired=False, calls=0, call_kinds={}, flagged_calls={}),
            row("p_ref", "refused", 5, why="static: imports OCP")]
    progs = []
    for r in rows:
        p = ar.Program(r["pid"], "core")
        p.answers.append({"file": "results/runs/x.jsonl", "spec_id": "s", "key": ["r", "L1", "s", "0", "0"]})
        progs.append(p)
    by = {p.code: p.pid for p in progs}
    for r in rows:
        r["pid"] = by[r["pid"]]
    adj = {by["p_false"]: {"verdict": "false flag", "truth": "exact volume 1000", "review": "blind checker"},
           by["p_unres"]: {"verdict": "unresolved", "truth": "SDF inconclusive", "review": "blind checker"},
           by["p_true"]: {"verdict": "true flag", "truth": "exact volume 990", "review": "blind checker"}}
    for r in rows:
        if r["pid"] in adj:
            adj[r["pid"]]["flag"] = fingerprint(r["pid"], r["why"])
    text = ar.render(rows, progs, "list", ar.Counter(), adj)
    # Compared answers 3 + 2 + 1 + 4 = 10 of 15; false flags 2; unresolved 1 leaves 9 in the denominator.
    check("final headline: 2 false of 9", "| saved answer | 2 | 9 | 0.2222 |" in text, text)
    check("final: every flag adjudicated", "Every flag is adjudicated" in text and "NOT FINAL" not in text)
    check("coverage 10 of 15", "Coverage: 10 of 15 held-out answers compared (66.7%)" in text, text)
    check("flag split", "1 true" in text and "1 false" in text and "1 unresolved (1 answers" in text, text)
    check("per operation", "cut 1 flagged of 3, fuse 1 flagged of 1" in text, text)
    check("independence note", "come from 5 distinct programs (the largest carries 5 answers)" in text, text)
    # Clopper-Pearson of 2 in 9, from the beta quantiles (scipy.stats.beta.ppf, outside this code).
    check("interval is Clopper-Pearson of 2 in 9", "0.0281 to 0.6001" in text, text)
    bare = {k: {**v, "truth": None, "review": None} for k, v in adj.items()}
    text2 = ar.render(rows, progs, "list", ar.Counter(), bare)
    check("a verdict without truth and review stays pending", "NOT FINAL: 3" in text2, text2)
    text = ar.render(rows, progs, "list", ar.Counter(), {})
    # Pending flags count as false: 2 + 1 + 4 = 7 of 10, upper bound.
    check("pending: upper bound 7 of 10", "| saved answer | 7 | 10 | 0.7000 |" in text and "NOT FINAL: 3" in text,
          text)
    check("report LF only and no em dash", "\r" not in text and chr(0x2014) not in text)


def test_end_to_end() -> None:
    progs = [ar.Program(PLATE, "planar selectors"), ar.Program("import cadquery as cq\nresult = (\n", "x"),
             # Twin step C answers a one-radius fillet of the |Z edges (it agrees with OCCT); every edge of a box
             # (three filleted edges at each corner) stays refused by the shim.
             ar.Program('import cadquery as cq\nresult = cq.Workplane().box(5, 5, 5).edges().fillet(1)\n',
                        "refused")]
    for p in progs:
        p.answers.append({"file": "results/runs/x.jsonl", "spec_id": "s", "key": ["r", "L1", "s", "0", "0"]})
    rows = ar.run(progs, jobs=1)
    got = [r["outcome"] for r in rows]
    check("plate agrees", got[0] == "agree", rows[0])
    check("plate paired one cut", rows[0].get("calls") == 1, rows[0])
    check("syntax error is a program failure (amendment, 3 Dec, third part)", got[1] == "program failed",
          rows[1])
    check("fillet is refused by the shim", got[2] == "refused" and "fillet" in rows[2]["why"], rows[2])
    text = ar.render(rows, progs, "test", ar.Counter())
    check("report LF only", "\r" not in text)
    check("report has no em dash", chr(0x2014) not in text)
    check("report counts the agreement", "| agree | 1 | 1 |" in text, text[:600])


def fingerprint(pid: str, why: str) -> str:
    """The flag id, computed here from its definition (sha256 of program id, newline, discrepancy text)."""
    return hashlib.sha256(f"{pid}\n{why}".encode()).hexdigest()[:16]


def test_delivered() -> None:
    import cq_shim

    for x, how in ((5, "overlapping"), (10, "touching"), (20, "clear")):
        for n in (256, 1024):
            cq_shim.set_level(n)
            res = cq_shim.Workplane().box(10, 10, 4).add(cq_shim.Workplane().center(x, 0).box(10, 10, 4))
            d = ar.shim_delivered(res)
            check(f"delivered {how} at {n}: 2 solids, 800 mm3, no cavity",
                  d["solids"] == 2 and abs(d["volume"] - 800.0) <= 1e-9 and d["cavities"] == 0, d)
    # Fused across a face, the same boxes are one solid even when the contact plane rounds to a gap:
    # b's bottom is fl(4 + 1e-15) = 4 + 8.9e-16 (BenchCAD walk, 14 false flags; OCCT 7.9 gives 1 solid).
    check("construction: a positive rounding gap", (4 + 1e-15) - 4 > 0)
    cq_shim.set_level(256)
    c = (True, True, False)
    res = cq_shim.Workplane().box(10, 10, 4, centered=c).union(
        cq_shim.Workplane().workplane(offset=4 + 1e-15).box(10, 10, 4, centered=c))
    d = ar.shim_delivered(res)
    check("delivered fuse across a rounding gap: 1 solid, 800 mm3",
          d["solids"] == 1 and abs(d["volume"] - 800.0) <= 1e-9, d)
    # Codex review of PR #53: the joined solid's mesh holds two shells (Euler 2 + 2), OCCT's solid one
    # (Euler 2), so the twin withholds it. Two clear boxes keep theirs: 2 boxes x (8 - 12 + 6) = 4.
    check("delivered fuse across a rounding gap: Euler withheld", d["euler"] is None, d)
    clear = ar.shim_delivered(cq_shim.Workplane().box(10, 10, 4).add(cq_shim.Workplane().center(20, 0).box(10, 10, 4)))
    check("delivered clear boxes: Euler 4", clear["euler"] == 4, clear)


def test_render_fixes() -> None:
    rows = [row("p_agree", "agree", 1, paired=True, calls=1, call_kinds={"cut": 1}, flagged_calls={}),
            row("p_ref", "refused", 1, why="delivered volume: convergence ratio 1.5", paired=True, calls=2,
                call_kinds={"cut": 1, "fuse": 1}, flagged_calls={}),
            row("p_flag", "flag", 1, why="delivered solids 2 vs 1", paired=True, calls=0, call_kinds={},
                flagged_calls={})]
    progs = []
    for r in rows:
        p = ar.Program(r["pid"], "core")
        p.answers.append({"file": "results/runs/x.jsonl", "spec_id": "s", "key": ["r", "L1", "s", "0", "0"]})
        progs.append(p)
        r["pid"] = p.pid
    text = ar.render(rows, progs, "list", ar.Counter())
    # One cut in the compared program, one cut and one fuse decided in the refused one.
    check("per operation counts decided calls of refused programs", "cut 0 flagged of 2, fuse 0 flagged of 1"
          in text, text)
    check("the refused program stays out of the rate", "| saved answer | 1 | 2 | 0.5000 |" in text, text)
    pid, why = rows[2]["pid"], rows[2]["why"]
    good = {"verdict": "false flag", "truth": "exact volume", "review": "blind checker", "flag": fingerprint(pid, why)}
    text = ar.render(rows, progs, "list", ar.Counter(), {pid: good})
    check("a bound adjudication settles its flag", "Every flag is adjudicated" in text, text)
    check("the report prints the flag id", fingerprint(pid, why) in text, text)
    for name, d in (("another discrepancy", {**good, "flag": fingerprint(pid, "delivered solids 3 vs 1")}),
                    ("no flag id", {k: v for k, v in good.items() if k != "flag"})):
        text = ar.render(rows, progs, "list", ar.Counter(), {pid: d})
        check(f"an adjudication with {name} stays pending", "NOT FINAL: 1" in text, text)


# The shim worker leaves a mark on its own `Workplane` class; OCCT's worker never does. If the next program
# ran in the same shim process it would see the mark and build a 3 mm cube instead of a 2 mm one.
LEAK = ('import cadquery as cq\nif cq.__name__ != "cadquery":\n    cq.Workplane.replay_leak = 1\n'
        'result = cq.Workplane().box(1, 1, 1)\n')
SEE = ('import cadquery as cq\ns = 3 if getattr(cq.Workplane, "replay_leak", 0) else 2\n'
       'result = cq.Workplane().box(s, s, s)\n')


def test_fresh_workers() -> None:
    progs = [ar.Program(LEAK, "core"), ar.Program(SEE, "core")]
    rows = ar.run(progs, jobs=1)
    check("fresh workers: the second program agrees", [r["outcome"] for r in rows] == ["agree", "agree"], rows)
    # A program that leaves a file behind: the worker's folder is gone after close (Windows included).
    junk = 'open("junk.txt", "w").write("x")\nimport cadquery as cq\nresult = cq.Workplane().box(1, 1, 1)\n'
    for engine in ("occt", "shim"):
        w = ar.Worker(engine)
        r = w.run({"id": "j", "code": junk, "levels": [256]})
        folder = w.tmp
        w.close()
        check(f"{engine} worker folder deleted after close", r.get("ok", True) and folder is not None
              and not Path(folder).exists(), (r, folder))
    # Codex review of PR #49: a read-only file left behind (Windows refuses to unlink it) is deleted too.
    ro = ('import os, stat\nopen("ro.txt", "w").write("x")\nos.chmod("ro.txt", stat.S_IREAD)\n'
          'import cadquery as cq\nresult = cq.Workplane().box(1, 1, 1)\n')
    w = ar.Worker("shim")
    r = w.run({"id": "ro", "code": ro, "levels": [256]})
    folder = w.tmp
    w.close()
    check("read-only leftover: folder deleted", folder is not None and not Path(folder).exists(), (r, folder))


def test_undeleted_folder_reported() -> None:
    """A folder that cannot be deleted is named on stderr and in the report, never dropped in silence
    (Codex review of PR #49). Deletion is made to fail by replacing the remover."""
    saved = ar._remove_tree, ar.time.sleep
    folder = ""
    try:
        folder = tempfile.mkdtemp(prefix="replay-test-")
        ar._remove_tree = lambda path: None  # type: ignore[assignment]
        ar.time.sleep = lambda s: None  # type: ignore[assignment]
        w = ar.Worker("shim")
        w.tmp = folder
        w.close()
        ar._remove_tree, ar.time.sleep = saved
        check("undeleted folder listed", len(ar.LEFT_BEHIND) == 1 and ar.LEFT_BEHIND[0] == folder, ar.LEFT_BEHIND)
        text = ar.render([], [], "test", ar.Counter())
        check("undeleted folder in the report", folder in text, text[-300:])
    finally:
        ar._remove_tree, ar.time.sleep = saved
        ar.LEFT_BEHIND.clear()
        if folder:
            shutil.rmtree(folder, ignore_errors=True)
    # rmtree also reports a failed os.open, os.scandir or os.lstat (POSIX); the remover raises the OSError,
    # which close() retries and then reports, never a TypeError that would end the run.
    # The folder exists, so only the handler's own choice can raise.
    real = ar.shutil.rmtree
    there = tempfile.mkdtemp(prefix="replay-test-")
    try:
        for func in (ar.os.open, ar.os.scandir, ar.os.lstat):
            def fake(path: str, onexc: Any = None, onerror: Any = None, f: Any = func) -> None:
                onexc(f, path, PermissionError(13, "denied", path))
            ar.shutil.rmtree = fake  # type: ignore[assignment]
            try:
                ar._remove_tree(there)
                check(f"remover raises on {func.__name__}", False, "no error")
            except PermissionError:
                pass
            except BaseException as exc:
                check(f"remover raises the PermissionError on {func.__name__}", False, repr(exc))
            finally:
                ar.shutil.rmtree = real
    finally:
        shutil.rmtree(there, ignore_errors=True)


def test_capped_limits() -> None:
    """Worker rlimits never exceed either inherited limit (raising the hard one fails without privilege, and
    a stricter launcher stays stricter; Codex review and blind check of PR #49). inf stands for
    RLIM_INFINITY."""
    inf = -1
    cases = [((256, (128, 128)), (128, 128)), ((256, (64, 4096)), (64, 64)), ((256, (inf, inf)), (256, 256)),
             ((256, (1024, 1024)), (256, 256)), ((256, (inf, 100)), (100, 100))]
    for (want, inherited), expect in cases:
        got = ar._capped(want, inherited, inf)
        check(f"capped {want} under {inherited}", got == expect, got)


def test_blob_id() -> None:
    """blob_id is git's blob id without git: sha1 of "blob <size>\\0" and the bytes as git stores them."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, data in (("lf.txt", b"hello\n"), ("crlf.txt", b"hello\r\n")):
            path = Path(tmp) / name
            path.write_bytes(data)
            # `printf 'hello\n' | git hash-object --stdin`, a well-known value; CRLF is stored as LF.
            check(f"blob id of {name}", ar.blob_id(path) == "ce013625030ba8dba906f756967f9e9ca394464a",
                  ar.blob_id(path))
    got = {f: ar.blob_id(ar.ROOT / f) for f in ar.CODE_FILES}
    check("blob ids of the decision code match git's", got == ar.git_blobs(list(ar.CODE_FILES)), got)


LIST_BOX = "import cadquery as cq\nresult = cq.Workplane().box(10, 10, 4)\n"
# A call shim_coverage refuses (a one-radius fillet is in the planar tier since twin step C).
LIST_SHELL = 'import cadquery as cq\nresult = cq.Workplane().box(5, 5, 5).faces(">Z").shell(1)\n'


def write_list(path: Path, lines: list[Any]) -> Path:
    path.write_text("".join((x if isinstance(x, str) else json.dumps(x)) + "\n" for x in lines),
                    encoding="utf-8", newline="\n")
    return path


def test_load_programs() -> None:
    meta = {"population": "synthetic", "credit": "nobody"}
    with tempfile.TemporaryDirectory() as tmp:
        good = write_list(Path(tmp) / "l.jsonl", [{"meta": meta}, {"id": "b_2", "code": LIST_BOX},
                                                  {"id": "a.1", "code": LIST_SHELL}, {"id": "c-3", "code": LIST_BOX}])
        got_meta, progs = ar.load_programs(good)
        check("meta read from the first line", got_meta == meta, got_meta)
        check("list order and ids kept", [p.pid for p in progs] == ["b_2", "a.1", "c-3"], [p.pid for p in progs])
        check("equal code under two ids stays two units", progs[0].code == progs[2].code and len(progs) == 3)
        check("tiers from the static classifier", [p.tier for p in progs] == ["core", "refused", "core"],
              [p.tier for p in progs])
        check("one answer per program", all(len(p.answers) == 1 for p in progs))
        bad = {"repeated id": [{"id": "x", "code": LIST_BOX}, {"id": "x", "code": LIST_BOX}],
               "id with a space": [{"id": "a b", "code": LIST_BOX}],
               "id with a path": [{"id": "../x", "code": LIST_BOX}],
               "empty id": [{"id": "", "code": LIST_BOX}],
               "empty code": [{"id": "x", "code": "  \n"}],
               "no code": [{"id": "x"}],
               "not an object": ['["x", "code"]'],
               "meta after the first line": [{"id": "x", "code": LIST_BOX}, {"meta": meta}]}
        for name, lines in bad.items():
            path = write_list(Path(tmp) / "bad.jsonl", lines)
            try:
                ar.load_programs(path)
                check(f"refused: {name}", False, "accepted")
            except ValueError:
                pass


def test_stop_prefix() -> None:
    seq = ["agree", "refused", "flag", "occt failed", "agree", "agree", "harness", "agree"]
    # Compared (agree or flag) at indices 0, 2, 4, 5, 7: the Nth compared closes the prefix.
    for stop, want in ((1, 1), (2, 3), (3, 5), (4, 6), (5, 8), (6, 8), (None, 8)):
        check(f"prefix for stop {stop}", ar.stop_prefix(seq, stop) == want, ar.stop_prefix(seq, stop))
    check("empty list", ar.stop_prefix([], 3) == 0)


def test_memory_gate() -> None:
    """Bilal, 3 December 2026: no new program while free memory is under 3 GB. The gate changes when a
    program starts, never the rows: the truth is the ungated run of the same stand-in programs."""
    said: list[str] = []
    readings = iter([5000, 3072, 3071, None, 4000, 4000])
    room = ar.memory_gate(3072, probe=lambda: next(readings), say=said.append)
    got = [room() for _ in range(6)]
    check("gate: yes at and above the floor, no below it or unreadable",
          got == [True, True, False, False, True, True], got)
    check("gate: one line when it holds, one when it releases", len(said) == 2 and "holding" in said[0]
          and "free 3071 MB" in said[0] and "released" in said[1], said)
    free = ar.free_memory_mb()
    check("this machine's free memory is readable", isinstance(free, int) and free > 0, free)

    seq = ["agree", "flag", "agree", "occt failed", "agree"]
    progs = [ar.Program(f"code {i}", "core", ident=f"p{i}") for i in range(len(seq))]

    def fake(p: ar.Program) -> dict[str, Any]:
        time.sleep(0.02)
        return {"pid": p.pid, "answers": 1, "outcome": seq[int(p.pid[1:])], "why": ""}

    want, _ = ar.run_ordered(progs, 2, stop=None, one=fake)
    answers = iter([False, False, True, False, True, False, False, False, True])
    events: list[str] = []

    def room_seq() -> bool:
        ok = next(answers, True)
        events.append("allow" if ok else "deny")
        return ok

    rows, past = ar.run_ordered(progs, 2, stop=None, one=fake, room=room_seq, poll=0.01, settle=0.01,
                                on_start=lambda i: events.append(f"start {i}"),
                                sink=lambda i, r: events.append(f"row {i}"))
    check("gated run: the same rows as the ungated run", rows == want and past == 0, rows)
    check("gated run: every program started once, in list order",
          [e for e in events if e.startswith("start")] == [f"start {i}" for i in range(5)], events)
    # Codex review, round 7: no start line while the gate says no (it would count as an attempt on a
    # resume), and one reading admits one program.
    check("gated run: every start line comes right after an allow, never after a deny",
          all(k > 0 and events[k - 1] == "allow" for k, e in enumerate(events) if e.startswith("start")), events)
    check("gated run: each allow admits at most one program", all(
        not (events[k].startswith("start") and events[k + 1].startswith("start")) for k in range(len(events) - 1)),
        events)
    check("gated run: the gate held (it said no 6 times, and was asked again)", events.count("deny") == 6, events)
    check("this platform has a memory probe", ar.memory_probe_supported())
    # Codex review, round 8: only a platform without /proc/meminfo is unsupported; an error while inspecting
    # it is a failed reading, left to the gate. The truth is the stub's behaviour.
    from unittest import mock

    class Meminfo:
        def __init__(self, path: str) -> None:
            self.path = path

        def is_file(self) -> bool:
            if kind == "denied":
                raise PermissionError(13, "Permission denied", self.path)
            return kind == "present"

    got_probe: dict[str, bool] = {}
    with mock.patch.object(ar.sys, "platform", "linux"), mock.patch.object(ar, "Path", Meminfo):
        for kind in ("present", "absent", "denied"):
            got_probe[kind] = ar.memory_probe_supported()
    check("probe: Linux with /proc/meminfo yes, without it no, an access error is not a missing probe",
          got_probe == {"present": True, "absent": False, "denied": True}, got_probe)

    # Two free slots at once: each start waits `settle` seconds after the one before it, so its reading sees
    # that program's memory (Codex review, round 7), even when a row finishes inside the settle (round 8:
    # program 0 ends after program 1 started and before its settle ran out). The truth is the settle given,
    # on the same monotonic clock the controller reads.
    import threading

    settle = 0.3
    starts: dict[int, float] = {}
    finish: dict[int, float] = {}
    second = threading.Event()

    def note_start(i: int) -> None:
        starts[i] = time.monotonic()
        if i == 1:
            second.set()

    def timed(p: ar.Program) -> dict[str, Any]:
        i = int(p.pid[1:])
        if i == 0:  # ends right after program 1 starts, inside its settle (30 s only guards a hang)
            second.wait(30)
        finish[i] = time.monotonic()
        return {"pid": p.pid, "answers": 1, "outcome": "agree", "why": ""}

    ar.run_ordered(progs[:3], 2, stop=None, one=timed, room=lambda: True, poll=0.01, settle=settle,
                   on_start=note_start)
    gaps = [starts[i + 1] - starts[i] for i in range(2)] if len(starts) == 3 else []
    check("gated run: each start waits the settle time after the one before", len(gaps) == 2
          and min(gaps) >= settle, starts)
    check("gated run: program 0 finished after program 1 started (the case round 8 found)",
          len(starts) == 3 and finish.get(0, -1.0) >= starts[1], (starts, finish))
    # Without the gate nothing waits: program 1 starts while program 0 is still running. Program 0 blocks
    # until program 1's start line, so this checks the order, not a wall-clock deadline (the 30 s wait only
    # stops a broken scheduler from hanging the test).
    begun = threading.Event()
    seen: list[bool] = []

    def overlap(p: ar.Program) -> dict[str, Any]:
        if p.pid == "p0":
            seen.append(begun.wait(30))
        return {"pid": p.pid, "answers": 1, "outcome": "agree", "why": ""}

    ar.run_ordered(progs[:2], 2, stop=None, one=overlap, on_start=lambda i: begun.set() if i == 1 else None)
    check("ungated run: program 1 starts before program 0 ends (the gated check can fail)", seen == [True], seen)


def test_run_ordered() -> None:
    """The cut depends on outcomes in list order only: the same rows for 1 and 4 jobs, whatever order the
    programs finish in (later ones are made to finish first)."""
    import time as _time

    seq = ["agree", "refused", "flag", "occt failed", "agree", "agree", "harness", "agree"]
    progs = [ar.Program(f"code {i}", "core", ident=f"p{i}") for i in range(len(seq))]
    progs[1].tier = "refused"  # statically refused: must never reach a worker
    called: list[str] = []

    def fake(p: ar.Program) -> dict[str, Any]:
        called.append(p.pid)
        i = int(p.pid[1:])
        _time.sleep((len(seq) - i) * 0.01)
        return {"pid": p.pid, "answers": 1, "outcome": seq[i], "why": ""}

    for jobs in (1, 4):
        called.clear()
        sunk: list[int] = []
        rows, past = ar.run_ordered(progs, jobs, stop=3, one=fake, sink=lambda i, r, s=sunk: s.append(i))
        check(f"jobs {jobs}: prefix of 5 holds the 3rd compared", [r["pid"] for r in rows] == [f"p{i}" for i in
              range(5)], [r["pid"] for r in rows])
        check(f"jobs {jobs}: static refusal kept in place", rows[1]["outcome"] == "refused"
              and rows[1]["why"].startswith("static") and "p1" not in called, (rows[1], called))
        check(f"jobs {jobs}: at most jobs - 1 past the stop", 0 <= past <= jobs - 1, past)
        check(f"jobs {jobs}: every finished row reached the sink once", sorted(sunk) == sorted(set(sunk))
              and len(sunk) == len(rows) + past, sunk)
    rows, past = ar.run_ordered(progs, 4, stop=None, one=fake)
    check("no stop: every program", len(rows) == 8 and past == 0, (len(rows), past))
    rows, past = ar.run_ordered(progs, 2, stop=6, one=fake)
    check("stop beyond the list: every program", len(rows) == 8 and past == 0, (len(rows), past))
    called.clear()
    done = {0: {"pid": "p0", "answers": 1, "outcome": "agree", "why": ""},
            2: {"pid": "p2", "answers": 1, "outcome": "flag", "why": "x"}}
    rows, past = ar.run_ordered(progs, 2, stop=3, one=fake, done=done)
    check("resume: finished programs are not run again", "p0" not in called and "p2" not in called, called)
    check("resume: same prefix", [r["pid"] for r in rows] == [f"p{i}" for i in range(5)] and rows[2]["why"] == "x",
          rows)


def test_run_ordered_window_and_interrupt() -> None:
    """Codex review of this PR: a slow head cannot let the walk run far past the stop, and an interrupted
    walk records the programs that were already running."""
    import time as _time

    progs = [ar.Program(f"code {i}", "core", ident=f"p{i}") for i in range(40)]

    def slow_head(p: ar.Program) -> dict[str, Any]:
        if p.pid == "p0":
            _time.sleep(0.5)
        return {"pid": p.pid, "answers": 1, "outcome": "agree", "why": ""}

    rows, past = ar.run_ordered(progs, 2, stop=1, one=slow_head)
    check("blocked head: the stop closes at the head", [r["pid"] for r in rows] == ["p0"], rows)
    check("blocked head: at most jobs - 1 past the stop", past <= 1, past)
    sunk: list[int] = []

    def interrupted(p: ar.Program) -> dict[str, Any]:
        if p.pid == "p0":
            raise KeyboardInterrupt
        _time.sleep(0.2)
        return {"pid": p.pid, "answers": 1, "outcome": "agree", "why": ""}

    try:
        ar.run_ordered(progs, 2, stop=5, one=interrupted, sink=lambda i, r: sunk.append(i))
        check("interrupt propagates", False, "no KeyboardInterrupt")
    except KeyboardInterrupt:
        pass
    check("interrupt: the running program is recorded", sunk == [1], sunk)


def test_list_precision() -> None:
    """0 false flags in 3,688 compared: the upper end 1 - 0.025^(1/3688) = 0.00099974 must print under 0.001;
    at 3,687 it is 0.0010000x (the record's arithmetic)."""
    for n, want in ((3688, "| program | 0 | 3688 | 0.0000 | 0 to 0.0009997 |"),
                    (3687, "| program | 0 | 3687 | 0.0000 | 0 to 0.001 |")):
        progs = [ar.Program("c", "core", ident=f"s{i}") for i in range(n)]
        rows = [row(f"s{i}", "agree", 1) for i in range(n)]
        text = ar.render(rows, progs, "l", ar.Counter(), {}, intro=["# t"])
        check(f"{n} compared, 0 flags: interval printed", want in text,
              [ln for ln in text.splitlines() if ln.startswith("| program")])


def test_program_lines() -> None:
    progs = [ar.Program("c", "core", ident=i) for i in ("d", "a", "c", "b")]
    lines = [json.loads(x) for x in ar.program_lines(progs, 2, {"population": "dev"}).splitlines()]
    check("meta first", lines[0] == {"meta": {"population": "dev"}}, lines[0])
    check("the two lowest ids, in id order", [x["id"] for x in lines[1:]] == ["a", "b"], lines)


def test_list_render() -> None:
    """A program-list report with a flag: one unit per program, the list's own id in the flag table and
    the adjudication, NOT FINAL until it is settled; the stopping-rule line at its edges."""
    progs = [ar.Program("code a", "core", ident="stem_a"), ar.Program("code b", "core", ident="stem_b"),
             ar.Program("code c", "refused", "fillet", ident="stem_c")]
    for p in progs:
        p.answers.append({"where": f"l.jsonl {p.pid}"})
    rows = [row("stem_a", "agree", 1), row("stem_b", "flag", 1, why="volume differs"),
            {**row("stem_c", "refused", 1), "why": "static: fillet"}]
    intro = ar.list_intro({"population": "three"}, "l.jsonl", 2, 3, 0, 3, 1, True)
    text = ar.render(rows, progs, "l.jsonl", ar.Counter(), {}, intro=intro)
    check("list flag pending: counted as false, upper bound", "| program | 1 | 2 | 0.5000 |" in text
          and "NOT FINAL: 1" in text, text)
    check("flag table names the list id", "| `stem_b` |" in text and "l.jsonl stem_b" in text, text)
    check("coverage counts the programs in the report", "Coverage: 2 of the 3 programs in this report" in text, text)
    adj = {"stem_b": {"verdict": "false flag", "truth": "exact volume", "review": "blind checker",
                      "flag": fingerprint("stem_b", "volume differs")}}
    text = ar.render(rows, progs, "l.jsonl", ar.Counter(), adj, intro=intro)
    check("adjudication keyed by the list id settles the flag", "Every flag is adjudicated" in text
          and "| program | 1 | 2 | 0.5000 |" in text, text)
    exact = " ".join(ar.list_intro({}, "l", 2, 3, 0, 3, 1, True))
    check("stop met on the last program: the prefix wording", "here the first 3 of 3; 0 more" in exact, exact)
    fewer = " ".join(ar.list_intro({}, "l", 5, 3, 0, 3, 1, False))
    check("list holds fewer: the whole-list wording", "the list holds fewer, so this report covers all 3" in fewer,
          fewer)


def test_resume_rule() -> None:
    """Ruling 5 on PR #51: a saved row is never run again; a start without a row may run once more; a
    second start without a row gets a harness row instead of a third run. Starts are logged before a
    program starts."""
    progs = [ar.Program(f"code {i}", "core", ident=f"p{i}") for i in range(4)]
    done = {0: {"pid": "p0", "answers": 1, "outcome": "agree", "why": ""}}
    starts = ar.Counter({0: 1, 1: 1, 2: 2})
    plan = ar.resume_plan(progs, done, starts)
    check("only the twice-started program without a row is given up", list(plan) == [2]
          and plan[2]["outcome"] == "harness" and "ruling 5" in plan[2]["why"], plan)
    with tempfile.TemporaryDirectory() as tmp:
        path = write_list(Path(tmp) / "r.jsonl", [{"provenance": {"stop": 1}}, {"i": 0, "start": "p0"},
                                                  {"i": 0, "pid": "p0", "outcome": "agree"}, {"i": 1, "start": "p1"},
                                                  {"i": 1, "start": "p1"}])
        prov, rows, got, _ = ar.read_rows(path)
        check("read_rows: starts counted apart from rows", got == ar.Counter({0: 1, 1: 2}) and list(rows) == [0]
              and prov == {"stop": 1}, (got, rows))
    order: list[str] = []

    def fake(p: ar.Program) -> dict[str, Any]:
        order.append(f"run {p.pid}")
        return {"pid": p.pid, "answers": 1, "outcome": "agree", "why": ""}

    ar.run_ordered(progs, 1, stop=2, one=fake, on_start=lambda i: order.append(f"start p{i}"))
    check("each start is logged before its program runs", order == ["start p0", "run p0", "start p1", "run p1"],
          order)
    intro = " ".join(ar.list_intro({}, "l", 2, 2, 0, 4, 1, True, ["p1"]))
    check("the report names programs started more than once", "Started more than once after a crash" in intro
          and "`p1`" in intro, intro)


class FakeRun:
    """Stands in for subprocess.run: answers `docker image inspect` and `docker run` from canned records."""

    def __init__(self, record: dict[str, Any] | None, timeout: bool = False, image: str = "sha256:feed") -> None:
        self.record, self.timeout, self.image, self.calls = record, timeout, image, []  # type: ignore[var-annotated]

    def __call__(self, cmd: list[str], **kw: Any) -> Any:
        self.calls.append(cmd)
        if cmd[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(cmd, 0 if self.image else 1, stdout=self.image + "\n", stderr="")
        if cmd[:2] in (["docker", "kill"], ["docker", "rm"]):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if cmd[:2] == ["docker", "ps"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        if self.timeout:
            raise subprocess.TimeoutExpired(cmd, 1)
        out = "noise\n" + (ar.TAG + json.dumps(self.record) + "\n" if self.record is not None else "")
        return subprocess.CompletedProcess(cmd, 0 if self.record is not None else 137, stdout=out, stderr="")


def test_container_controller() -> None:
    """Ruling 6 on PR #51: the host compares what one container per program reports; a stale image stops
    the run; a timeout kills the container by name; a container that prints no record is a harness
    outcome."""
    code_ids = {f: ar.blob_id(ar.ROOT / f) for f in ar.CODE_FILES}
    p = ar.Program(PLATE, "planar selectors", ident="one")
    truth = 1000.0
    rec = {"code": code_ids, "engines": {"cadquery": "x"}, "python": ar.python_grammar(), "occt": occt(truth),
           "shim": shim(levels(truth, 0.01))}
    run = FakeRun(rec)
    row = ar.replay_container(p, "sha256:feed", "4096m", code_ids, "feedc0de", run=run)
    docker = run.calls[0]
    check("agreement decided on the host", row["outcome"] == "agree" and row["pid"] == "one", row)
    check("the container gets no mount and stdin", "-i" in docker and not any(f in ("--mount", "-v") for f in docker),
          docker)
    check("wall time recorded", isinstance(row.get("wall_seconds"), float), row)
    stale = FakeRun({**rec, "code": {**code_ids, "scripts/cq_shim.py": "0" * 40}})
    try:
        ar.replay_container(p, "sha256:feed", "4096m", code_ids, "feedc0de", run=stale)
        check("stale image stops the run", False, "accepted")
    except RuntimeError:
        pass
    slow = FakeRun(rec, timeout=True)
    row = ar.replay_container(p, "sha256:feed", "4096m", code_ids, "feedc0de", run=slow)
    name = docker[docker.index("--name") + 1]
    check("timeout: harness, container killed by name", row["outcome"] == "harness"
          and slow.calls[-1][:2] == ["docker", "kill"] and slow.calls[-1][2].startswith("cad-spec-replay-")
          and name.startswith("cad-spec-replay-"), (row, slow.calls))
    row = ar.replay_container(p, "sha256:feed", "4096m", code_ids, "feedc0de", run=FakeRun(None))
    check("no record: harness with the exit code", row["outcome"] == "harness" and "137" in row["why"], row)
    setup = FakeRun(rec)
    image_id, versions = ar.container_setup("cad-spec-benchcad", "4096m", code_ids, "feedc0de", run=setup)
    for what, argv in (("program", docker), ("setup", setup.calls[-1])):
        check(f"{what} container labelled with the run id", "cad-spec.run=feedc0de" in argv
              and argv[argv.index("cad-spec.run=feedc0de") - 1] == "--label", argv)
    check("setup: image id and the image's engines", image_id == "sha256:feed" and versions == {"cadquery": "x"},
          (image_id, versions))
    other = f"{sys.version_info[0]}.{sys.version_info[1] + 1}"  # never the controller's own version
    for name, fake in (("unknown image", FakeRun(rec, image="")),
                       ("stale image", FakeRun({**rec, "code": {}})),
                       ("another Python minor version (Codex, rounds 6, 7)", FakeRun({**rec, "python": other})),
                       ("no Python version", FakeRun({k: v for k, v in rec.items() if k != "python"}))):
        try:
            ar.container_setup("cad-spec-benchcad", "4096m", code_ids, "feedc0de", run=fake)
            check(f"setup refuses: {name}", False, "accepted")
        except RuntimeError:
            pass


class DockerPs:
    """Stands in for subprocess.run in remove_leftovers: `docker ps` lists `listings` in turn (the last one
    repeats); `docker rm -f` is recorded; `fail` makes the listing itself fail."""

    def __init__(self, listings: list[list[str]], fail: bool = False, stall: bool = False) -> None:
        self.listings, self.fail, self.stall, self.calls = listings, fail, stall, []  # type: ignore[var-annotated]

    def __call__(self, cmd: list[str], **kw: Any) -> Any:
        self.calls.append(cmd)
        if cmd[:2] == ["docker", "ps"] and self.stall:
            raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 0))
        if cmd[:2] == ["docker", "ps"]:
            ids = self.listings.pop(0) if len(self.listings) > 1 else self.listings[0]
            return subprocess.CompletedProcess(cmd, 1 if self.fail else 0, stdout="\n".join(ids) + "\n",
                                               stderr="no daemon" if self.fail else "")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


def test_run_label() -> None:
    """Record amendment, 3 December 2026, second part (Codex round 2 of PR #51, item 4): one run id for a
    start and its resume, every container of the run removed by that label first, a refusal if one stays."""
    with tempfile.TemporaryDirectory() as tmp:
        rows = Path(tmp) / "Run" / "benchcad-replay.jsonl"
        rid = ar.run_id(rows)
        want = hashlib.sha256(os.path.normcase(str(rows.resolve())).encode("utf-8")).hexdigest()[:16]
        check("run id: 16 hex of the sha256 of the case-folded full path", rid == want and len(rid) == 16, rid)
        check("run id: the same through another spelling of the path",
              ar.run_id(Path(tmp) / "Run" / "." / "benchcad-replay.jsonl") == rid, rid)
        if sys.platform == "win32":
            check("run id: case ignored where the file system ignores it",
                  ar.run_id(Path(tmp) / "RUN" / "BENCHCAD-REPLAY.jsonl") == rid, rid)
        check("run id: another rows file, another id", ar.run_id(Path(tmp) / "Run" / "other.jsonl") != rid)
    clean = DockerPs([[]])
    ar.remove_leftovers("abc", run=clean, wait_s=0)
    check("nothing labelled: one listing, nothing removed", clean.calls == [
        ["docker", "ps", "-aq", "--filter", "label=cad-spec.run=abc"]], clean.calls)
    once = DockerPs([["c1", "c2"], []])
    ar.remove_leftovers("abc", run=once, wait_s=0)
    check("leftovers removed by id, then listed again", once.calls[1] == ["docker", "rm", "-f", "c1", "c2"]
          and once.calls[2][:2] == ["docker", "ps"] and len(once.calls) == 3, once.calls)
    for name, fake in (("a container that stays", DockerPs([["c1"]])), ("docker cannot list", DockerPs([[]], True)),
                       ("docker stalls (Codex round 3)", DockerPs([[]], stall=True))):
        try:
            ar.remove_leftovers("abc", run=fake, tries=2, wait_s=0)
            check(f"refused: {name}", False, fake.calls)
        except RuntimeError:
            pass
    # main_list: the leftovers go before the setup container, on a start and on a resume, under one id.
    seen: list[tuple[str, str]] = []
    saved = ar.remove_leftovers, ar.container_setup, ar.replay_container

    def fake_setup(image: str, memory: str, ids: dict[str, str], rid: str, run: Any = None) -> Any:
        seen.append(("setup", rid))
        return "sha256:feed", ar.engines()

    def fake_one(p: ar.Program, image: str, memory: str, ids: dict[str, str], rid: str, **kw: Any) -> Any:
        seen.append(("program", rid))
        return ar._row(p, occt(1000.0), shim(levels(1000.0, 0.01)), 0.0)

    ar.remove_leftovers = lambda rid, **kw: seen.append(("leftovers", rid))  # type: ignore[assignment,misc]
    ar.container_setup, ar.replay_container = fake_setup, fake_one  # type: ignore[assignment]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            lst = write_list(t / "l.jsonl", [{"meta": {"population": "two", "credit": "synthetic"}},
                                             {"id": "one", "code": PLATE}, {"id": "two", "code": PLATE}])
            base = ["--programs", str(lst), "--jobs", "1", "--container", "img", "--out", str(t / "r.md")]
            code = ar.main([*base, "--stop-compared", "1"])
            start = list(seen)
            seen.clear()
            (t / "r.md").unlink()  # a crashed run leaves its rows and no report
            code2 = ar.main([*base, "--stop-compared", "1", "--resume"])
            rid = ar.run_id(t / "r.jsonl")
            check("start: leftovers removed first, then setup, again, then the program, one id", code == 0
                  and start == [("leftovers", rid), ("setup", rid), ("leftovers", rid), ("program", rid)],
                  (code, start))
            check("resume: leftovers removed before the setup under the same id", code2 == 0
                  and seen[:2] == [("leftovers", rid), ("setup", rid)], (code2, seen))
            # Codex round 3: a live controller holds the run lock; a second one is refused before any cleanup.
            seen.clear()
            (t / "r.md").unlink()
            with ar.run_lock(t / "r.jsonl"):
                code3 = ar.main([*base, "--stop-compared", "1", "--resume"])
            check("a second controller on live rows refused, nothing removed", code3 == 1 and seen == [],
                  (code3, seen))
            with ar.run_lock(t / "r.jsonl") as lock:
                try:
                    with ar.run_lock(t / "r.jsonl"):
                        check("run lock: a second holder refused", False, lock)
                except RuntimeError:
                    pass
            with ar.run_lock(t / "r.jsonl"):
                pass  # released on exit, so it can be taken again
            with ar.run_lock(t / "." / "r.jsonl"):
                try:
                    with ar.run_lock(t / "r.jsonl"):
                        check("run lock: one lock for two spellings of the rows path", False)
                except RuntimeError:
                    pass
            # Codex round 4: a start whose rows appear while it waits for the lock is refused under the lock.
            real_lock = ar.run_lock
            seen.clear()

            def late(rows: Path) -> Any:
                (t / "late.jsonl").write_text("{}\n", encoding="utf-8")  # another run wrote them meanwhile
                return real_lock(rows)

            ar.run_lock = late  # type: ignore[assignment]
            try:
                code4 = ar.main(["--programs", str(lst), "--jobs", "1", "--container", "img",
                                 "--out", str(t / "late.md"), "--stop-compared", "1"])
            finally:
                ar.run_lock = real_lock  # type: ignore[assignment]
            check("rows written before the lock: refused, nothing removed, rows untouched", code4 == 1
                  and seen == [] and (t / "late.jsonl").read_text(encoding="utf-8") == "{}\n", (code4, seen))
    finally:
        ar.remove_leftovers, ar.container_setup, ar.replay_container = saved


def raised(f: Any) -> BaseException:
    try:
        f()
    except BaseException as exc:  # the exception under test
        return exc
    raise AssertionError("no exception")


def test_failure_kind() -> None:
    """Record amendment, 3 December 2026, third part. The truth of each case is its construction: the
    exception type chosen, the stage given, and for OCCT a class placed in an `OCP.*` module (and one just
    outside, in `OCPX`); then the real CadQuery worker on programs whose failure is read from their text."""
    from multimethod import DispatchError

    names = frozenset({"Workplane", "Sketch"})
    occ = type("StdFail_NotDone", (Exception,), {"__module__": "OCP.OCP.StdFail"})
    near = type("StdFail_NotDone", (Exception,), {"__module__": "OCPX.StdFail"})
    top = type("Standard_Failure", (Exception,), {"__module__": "OCP"})
    own = type("MyFailure", (occ,), {"__module__": "program"})  # a program's subclass (Codex, round 5)
    for name, exc, running, want in (
            ("AttributeError while running", AttributeError("x"), True, "api"),
            ("AttributeError after the program ran", AttributeError("x"), False, "program"),
            ("TypeError", TypeError("x"), True, "api"),
            ("multimethod DispatchError", DispatchError("x"), True, "api"),
            ("ModuleNotFoundError", ModuleNotFoundError("x"), True, "api"),
            ("NameError for a cadquery name", NameError("x", name="Workplane"), True, "api"),
            ("NameError for another name", NameError("x", name="Wrkplane"), True, "program"),
            ("ValueError", ValueError("x"), True, "program"),
            ("an OCP class (OCP.OCP.StdFail)", occ("x"), True, "occt"),
            ("an OCP class after the program ran", occ("x"), False, "occt"),
            ("a class in module OCP", top("x"), True, "occt"),
            ("a class in module OCPX (just outside)", near("x"), True, "program"),
            ("a program's own subclass of an OCP class", own("x"), True, "program")):
        got = ar.failure_kind(exc, running, names)
        check(f"failure kind: {name}", got == want, got)
    err = "BuildError: execution failed [raised in model code]: AttributeError: x"
    got = ar.compare({"ok": False, "error": err, "kind": "api"}, {"ok": False, "harness": "timeout"})
    check("compare: an api error is its own outcome, before any other", got == {"outcome": ar.API_ERROR,
                                                                               "why": err}, got)
    for kind, want in (("occt", "occt failed"), ("program", "program failed"), (None, "occt failed")):
        rec = {"ok": False, "error": "e", **({"kind": kind} if kind else {})}
        check(f"compare: kind {kind} gives {want}", ar.compare(rec, {})["outcome"] == want)
    check("none of the three is compared", not {ar.API_ERROR, "occt failed", "program failed"} & set(ar.COMPARED))
    programs = {
        "TypeError inside cadquery's box (negates a string)": ('result = cq.Workplane().box("a", 1, 1)', "api"),
        "missing method on a cadquery object": ("result = cq.Workplane().no_such_method()", "api"),
        "wrong keyword": ("result = cq.Workplane().box(1, 1, 1, no_such_keyword=2)", "api"),
        "NameError for a cadquery name": ("result = Workplane().box(1, 1, 1)", "api"),
        "NameError for cadquery's __version__ (Codex, round 5)": ("result = __version__", "api"),
        "fillet larger than the box (StdFail_NotDone from OCCT)": (
            "result = cq.Workplane().box(1, 1, 1).edges().fillet(5)", "occt"),
        "division by zero": ("result = 1 / 0", "program"),
        "a result that is no shape": ("result = 5", "program"),
        "syntax error": ("result = (", "program"),
    }
    w = ar.Worker("occt")
    try:
        for i, (name, (body, want)) in enumerate(programs.items()):
            rec = w.run({"id": f"k{i}", "code": "import cadquery as cq\n" + body + "\n"})
            check(f"worker: {name} is {want}", not rec.get("ok") and rec.get("kind") == want, rec)
    finally:
        w.close()
    rows = [{"pid": f"p{i}", "tier": "t", "answers": 1, "outcome": o, "why": "w"}
            for i, o in enumerate(["agree", ar.API_ERROR, "occt failed", "program failed"])]
    progs = [ar.Program(PLATE, "t", ident=f"p{i}") for i in range(4)]
    text = ar.render(rows, progs, "label", Counter(), {}, intro=["# t", ""])
    cells = [ln.split("|") for ln in text.splitlines() if ln.startswith("| ")]
    counts = [int(c[2]) for c in cells if len(c) == 5 and c[1].strip() in ar.OUTCOMES]
    check("report: one line per outcome, adding up to the rows, and the note", len(counts) == len(ar.OUTCOMES)
          and sum(counts) == len(rows) and f"| {ar.API_ERROR} | 1 |" in text and ar.FAILURE_NOTE in text,
          (counts, text[:1500]))


def test_container_memory() -> None:
    """All containers together stay within 8192 MB (ruling 4; Codex review of PR #51, round 2)."""
    for asked, jobs, want in ((None, 2, "4096m"), (None, 4, "2048m"), ("4g", 2, "4096m"), ("4096m", 2, "4096m"),
                              ("3000m", 2, "3000m"), ("4g", 4, None), ("5000m", 2, None), ("lots", 2, None),
                              ("0m", 1, None)):
        got = ar.container_memory(asked, jobs)
        check(f"cap {asked} for {jobs} jobs", got == want, got)


def test_contained_and_show_object() -> None:
    """The in-container entry with real workers (as inside the image), and ruling 2: a program that calls
    show_object, undefined in both engines' namespaces, now builds in both and agrees."""
    info = ar.contained({"info": True})
    check("info: decision code ids as git has them, no records", info["code"] == ar.git_blobs(list(ar.CODE_FILES))
          and "occt" not in info, info)
    check("info: the Python minor version", info.get("python") == f"{sys.version_info[0]}.{sys.version_info[1]}",
          info)
    rec = ar.contained({"id": "s", "code": PLATE + "show_object(result)\nshow_object(result, name='plate')\n"})
    res = ar.compare(rec["occt"], rec["shim"])
    check("show_object stub: both engines build, agree", res["outcome"] == "agree", (res, rec["occt"]))


def test_list_end_to_end() -> None:
    """A program list through both real workers, the report, a re-render and a resume that runs nothing."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        lst = write_list(t / "l.jsonl", [{"meta": {"population": "two plates", "credit": "synthetic, CC0"}},
                                         {"id": "one", "code": PLATE}, {"id": "two", "code": PLATE}])
        out = t / "r.md"
        code = ar.main(["--programs", str(lst), "--stop-compared", "1", "--jobs", "1", "--out", str(out)])
        text = out.read_text(encoding="utf-8") if out.exists() else ""
        check("list run exits 0", code == 0, code)
        check("list report header", text.startswith("# Dual-engine replay of a program list"), text[:200])
        check("population and credit in the report", "Population: two plates." in text
              and "Credit: synthetic, CC0." in text, text[:900])
        check("stop after the first compared", "here the first 1 of 2; 0 more finished past it" in text, text[:1200])
        check("unit is the program", "| program | 0 | 1 |" in text, text)
        check("bound named", "two-sided 95% Clopper-Pearson" in text)
        check("no saved-answer lines", "Independence" not in text and "Answers not replayed" not in text)
        check("report LF only and no em dash", "\r" not in text and chr(0x2014) not in text)
        side = out.with_suffix(".jsonl")
        lines = side.read_text(encoding="utf-8").splitlines() if side.exists() else []
        head = json.loads(lines[0]) if lines else {}
        check("rows: provenance, the start of program 0, its row", len(lines) == 3 and head["provenance"]["stop"] == 1
              and json.loads(lines[1]) == {"i": 0, "start": "one"} and json.loads(lines[2])["i"] == 0, lines)
        check("provenance code ids match git's", head.get("provenance", {}).get("code")
              == ar.git_blobs(list(ar.CODE_FILES)), head)
        out2 = t / "r2.md"
        code = ar.main(["--programs", str(lst), "--stop-compared", "1", "--rows", str(side), "--out", str(out2)])
        check("re-render exits 0 and gives the same table", code == 0 and "| program | 0 | 1 |"
              in out2.read_text(encoding="utf-8"), code)
        code = ar.main(["--programs", str(lst), "--stop-compared", "2", "--rows", str(side), "--out", str(t / "x.md")])
        check("re-render under another stop refused", code == 1 and not (t / "x.md").exists(), code)
        shutil.copy(side, t / "r3.jsonl")
        code = ar.main(["--programs", str(lst), "--stop-compared", "1", "--jobs", "1", "--resume",
                        "--out", str(t / "r3.md")])
        check("resume with the stop already met runs nothing", code == 0 and
              (t / "r3.jsonl").read_bytes() == side.read_bytes(), code)
        code = ar.main(["--programs", str(lst), "--stop-compared", "1", "--jobs", "1", "--out", str(t / "r3b.md"),
                        "--resume"])
        check("resume without rows refused", code == 1, code)
        (t / "cut.jsonl").write_bytes(side.read_bytes()[:-5])
        code = ar.main(["--programs", str(lst), "--stop-compared", "1", "--jobs", "1", "--rows", str(t / "cut.jsonl"),
                        "--out", str(t / "cut2.md")])
        check("incomplete last line refused", code == 1, code)


def test_list_static_outcomes() -> None:
    """Codex review, round 5: in a list run, code that does not parse never starts a worker and is `program
    failed` (record amendment, 3 December 2026, third part), while another static refusal (a shell, which
    shim_coverage refuses; a one-radius fillet is planar since twin step C) stays `refused`. The truth is each
    program's text."""
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        sel = 'import cadquery as cq\nresult = cq.Workplane().box(5, 5, 5).faces(">Z").shell(1)\n'
        lst = write_list(t / "l.jsonl", [{"meta": {"population": "p", "credit": "synthetic, CC0"}},
                                         {"id": "a", "code": "import cadquery as cq\nresult = (\n"},
                                         {"id": "b", "code": sel}, {"id": "c", "code": PLATE}])
        out = t / "r.md"
        code = ar.main(["--programs", str(lst), "--stop-compared", "1", "--jobs", "1", "--out", str(out)])
        side = out.with_suffix(".jsonl")
        rows = [json.loads(ln) for ln in side.read_text(encoding="utf-8").splitlines()] if side.exists() else []
        got = {r["pid"]: (r["outcome"], r["why"]) for r in rows if "outcome" in r}
        check("list run with static outcomes exits 0", code == 0, code)
        check("code that does not parse is a program failure", got.get("a") == ("program failed",
                                                                                 "static: does not parse"), got)
        check("a static refusal stays refused", got.get("b", ("",))[0] == "refused", got)
        check("the plate agrees", got.get("c", ("",))[0] == "agree", got)
        text = out.read_text(encoding="utf-8") if out.exists() else ""
        check("report: one program failed, one refused", "| program failed | 1 | 1 |" in text
              and "| refused | 1 | 1 |" in text, text)


def main() -> int:
    for t in (test_compare, test_interval, test_programs, test_freeze, test_render, test_end_to_end,
              test_delivered, test_render_fixes, test_fresh_workers, test_undeleted_folder_reported,
              test_capped_limits, test_blob_id, test_load_programs, test_stop_prefix, test_run_ordered,
              test_program_lines, test_list_render, test_run_ordered_window_and_interrupt,
              test_list_precision, test_resume_rule, test_container_controller, test_container_memory,
              test_run_label, test_failure_kind, test_list_static_outcomes, test_memory_gate,
              test_contained_and_show_object,
              test_list_end_to_end):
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
