"""Saved-answer replay of the dual-engine check: does manifold3d agree with OCCT on real cad-spec answers?

Design note docs/design/trust-check.md, section 9 and ruling D9: a dual-engine disagreement is logged only,
until zero false flags are confirmed on held-out data. This script is that measurement. It changes no
verdict, no reward and no recorded result: it reads saved answers and writes a report to a temporary
folder (or --out).

The held-out set (rulings L1 and L4, 1 December 2026; trust-check.md 9.10) is every saved answer of the dev
("eval") and train splits: none was used to build, tune or fix the check (the 34 suite cases and the three
occt-hunt parts are not saved answers). The test and replication splits are sealed until the final honest
score. The list is frozen before the first run in `docs/experiments/answer-replay-heldout.json`: each file
by its git blob id, plus the blob ids of the code that decides. A run opens only the files in that list and
refuses to start if any blob id differs. For every distinct program among those answers, two worker
processes run the same code:

- OCCT: real CadQuery, as the scorer runs it (`cad_spec.measure._exec_result`, `_result_topods`), with
  `Shape._bool_op` wrapped to record every boolean call (kind, argument volume, result volume, solid count);
- the shim: `scripts/cq_shim.py` installed as `cadquery`, at the three meshing levels of the probe.

The tolerance and refusal rule are the probe's (scripts/dual_engine_probe.py, section 9.1): Richardson
extrapolation over 256, 512 and 1024 segments, tolerance 3 E + 1e-9 x volume, refusal when the observed
convergence ratio is below 2 or the twin's topology or selections change between levels. Per ruling D10
the deciding quantities are the volume change of each paired boolean call, the delivered volume, and the
solid counts; the Euler characteristic and cavities are recorded only. As in the probe, a flag outranks a
refusal. Calls are paired by index when both engines logged the same kinds in the same order; if the call
lists differ, only the delivered shape is compared (the probe has the construction and never meets this
case). A refusal is never counted as agreement.

Trust: every program runs in two fresh worker processes (one per engine) that exit after it, so nothing a
program leaves in Python state reaches the next one. Each worker gets its own temporary folder (working
and temp directory, deleted afterwards, retried while Windows releases the handles) and a scrubbed
environment; on POSIX also its own session (killed whole) and rlimits on CPU time, file size, open files
and address space. A worker's timeout (TIMEOUT_S) now includes its interpreter start and engine import.
That is not a sandbox: a worker runs as the user, can read what the user can read and can reach the
network. Saved answers already ran on this machine when the scorer built them (`reuse` mode); third-party
programs did not, and belong in a container or on a disposable machine (trust-check.md 9.12).

Counting (rulings L2 and L3): a flag is a false flag only when a third truth (an exact volume or an SDF)
and a blind-checker review say the answer's shape is right; a flag that cannot be settled is unresolved,
reported on its own line and counted neither way. The headline is the false-flag rate per saved answer
with its exact 95% Clopper-Pearson interval; per-operation counts are a secondary line. Adjudications are
read from a JSON file (`--adjudication`), keyed by program id; an entry settles a flag only when its
`flag` field is that flag's id (`flag_id`: the program id and the discrepancy text), so a review of one
discrepancy never settles another. Until every flag has one, the headline says it is not final.

    python scripts/answer_replay.py --freeze                 # once, before the first run; never rewritten
    python scripts/answer_replay.py --out FILE.md --jobs 4   # the run (report, plus FILE.jsonl rows)
    python scripts/answer_replay.py --rows FILE.jsonl --adjudication ADJ.json --out FILE2.md   # re-render

Program lists (ruling D14; the BenchCAD record, docs/experiments/benchcad-replay-sample.md): `--programs
LIST.jsonl` replays a list of programs instead of the saved answers. The list is one JSON object per line,
{"id": ..., "code": ...}, after an optional first line {"meta": {...}} whose `population` and `credit`
fields go into the report. Each program is one unit under its own id, in list order; no git and no
held-out list are needed, so it runs in a container. `--stop-compared N` is the record's stopping rule:
the report covers the shortest prefix of the list that holds N compared programs (agree or flag), or the
whole list if it holds fewer; programs that finished past that prefix are counted and left out. The cut
depends only on outcomes in list order, so it is the same for any --jobs. Rows are appended to the
.jsonl beside the report as they finish, so a crash loses nothing; `--resume` continues such a file
without running a finished program again; each start is logged first, and a program that started but left
no row may run once more, never a third time (ruling 5 on PR #51). `--container IMAGE` runs every program
in its own fresh container of that image (ruling 6 on PR #51: `--contained` inside it gets only the code
on stdin and has no mounts) while this controller keeps the walk, the comparison, the rows and the report
on the host. Every container of a run carries the run's label and a hard time limit inside it, and a start
or a resume first takes a lock on the rows (one controller per run) and removes any container left with
that label. A CadQuery failure is an `api error (version or program)` (an AttributeError, TypeError,
ImportError, or NameError for a cadquery name, raised while the program runs), `occt failed` (an exception
from OCCT itself) or `program failed` (anything else); none is compared (record amendment, 3 December
2026, third part). Both engines get a no-op
`show_object` (ruling 2). `--export-programs` writes the lowest-id
programs of the dev ("eval") or train answers of the frozen held-out list in this format (the container's smoke test).

    python scripts/answer_replay.py --export-programs DEV10.jsonl --split eval --limit 10
    python scripts/answer_replay.py --programs LIST.jsonl --stop-compared 3688 --jobs 2 --out FILE.md
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
LEVELS = (256, 512, 1024)
TIMEOUT_S = {"occt": 60.0, "shim": 180.0}
TAG = "@@REPLAY "
HELDOUT = ROOT / "docs" / "experiments" / "answer-replay-heldout.json"
# The code that decides an outcome: frozen with the list, checked before every run.
CODE_FILES = ("scripts/answer_replay.py", "scripts/cq_shim.py", "scripts/dual_engine_probe.py",
              "scripts/shim_coverage.py", "environments/cad_spec/cad_spec/measure.py")
VERDICTS = ("false flag", "true flag", "unresolved")
COMPARED = ("agree", "flag")
API_ERROR = "api error (version or program)"
# Every outcome, in report order; only agree and flag are compared (record amendment, 3 Dec, third part).
OUTCOMES = ("agree", "flag", "refused", "shim failed", "occt failed", API_ERROR, "program failed", "harness")
FAILURE_NOTE = ("api error (version or program): an AttributeError, TypeError (DispatchError included), "
                "ImportError, or NameError for a cadquery name, raised while the program ran; it may come "
                "from the CadQuery version (2.8.0 kept, ruling 3) or from the program, and this does not tell "
                "them apart. occt failed: an exception from OCCT itself (its own class from OCP). program "
                "failed: any other failure of the program on the CadQuery engine, code that does not parse "
                "included.")
LIST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


# --------------------------------------------------------------------------
# Answers and programs
# --------------------------------------------------------------------------

@dataclass
class Program:
    code: str
    tier: str
    why: str = ""
    answers: list[dict[str, Any]] = field(default_factory=list)
    ident: str = ""  # a program list's own id: each listed program is its own unit, even if code repeats

    @property
    def pid(self) -> str:
        return self.ident or hashlib.sha256(self.code.encode("utf-8")).hexdigest()[:16]


def blob_id(path: Path) -> str:
    """Git's blob id of a text file as git stores it (CRLF read as LF), computed without git, so a container
    with no git and no .git records the same id as `git_blobs` on a checkout."""
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def load_programs(path: Path) -> tuple[dict[str, Any], list[Program]]:
    """The meta record and the programs of a program list, in list order. Refuses (ValueError) a malformed
    line, an id outside LIST_ID, a repeated id or empty code."""
    import shim_coverage as sc

    api = sc.cadquery_names()
    meta: dict[str, Any] = {}
    progs: list[Program] = []
    seen: set[str] = set()
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        rec = json.loads(line)
        if n == 1 and isinstance(rec, dict) and set(rec) == {"meta"} and isinstance(rec["meta"], dict):
            meta = rec["meta"]
            continue
        ident = rec.get("id") if isinstance(rec, dict) else None
        code = rec.get("code") if isinstance(rec, dict) else None
        if not isinstance(ident, str) or not LIST_ID.fullmatch(ident):
            raise ValueError(f"{path.name} line {n}: id {ident!r} is not {LIST_ID.pattern}")
        if ident in seen:
            raise ValueError(f"{path.name} line {n}: id {ident} occurs twice")
        if not isinstance(code, str) or not code.strip():
            raise ValueError(f"{path.name} line {n}: no code")
        seen.add(ident)
        tier, reasons = sc.classify(code, api)
        prog = Program(code, tier, "; ".join(reasons), ident=ident)
        prog.answers.append({"where": f"{path.name} {ident}"})
        progs.append(prog)
    return meta, progs


def program_lines(progs: list[Program], limit: int, meta: dict[str, Any]) -> str:
    """A program list of the `limit` programs with the lowest ids (a fixed rule, never an outcome)."""
    pick = sorted(progs, key=lambda p: p.pid)[:limit]
    return "".join(json.dumps(r) + "\n" for r in [{"meta": meta}, *({"id": p.pid, "code": p.code} for p in pick)])


def git_blobs(paths: list[str], root: Path = ROOT) -> dict[str, str]:
    """Git blob id of each working-tree file (line endings normalised as git stores them, so the id is the
    same on Windows and Linux)."""
    if not paths:
        return {}
    out = subprocess.run(["git", "hash-object", "--stdin-paths"], cwd=root, input="\n".join(paths) + "\n",
                         capture_output=True, text=True, check=True).stdout.split()
    return dict(zip(paths, out, strict=True))


def freeze(root: Path = ROOT) -> dict[str, Any]:
    """The held-out list (rulings L1, L4): every tracked dev and train answer file with its blob id and answer
    count, and the blob ids of CODE_FILES. Only the meta line of a test or replication file is read, to
    leave it out."""
    import shim_coverage as sc

    tracked = set(subprocess.run(["git", "ls-files", "results"], cwd=root, capture_output=True, text=True,
                                 check=True).stdout.split())
    entries = []
    for path, meta in sc.answer_files(root):
        rel = path.relative_to(root).as_posix()
        if rel in tracked:
            entries.append({"path": rel, "split": meta.get("split", ""), "provider": meta.get("provider", ""),
                            "answers": sum(1 for _ in sc.answers(path))})
    blobs = git_blobs([e["path"] for e in entries] + list(CODE_FILES), root)
    for e in entries:
        e["blob"] = blobs[e["path"]]
    return {"rulings": "L1 to L4, 1 December 2026 (docs/design/trust-check.md 9.10)",
            "held_out": "every saved answer of the dev (eval) and train splits; test and replication sealed",
            "code": {f: blobs[f] for f in CODE_FILES},
            "answers": sum(e["answers"] for e in entries), "files": entries}


def check_frozen(record: dict[str, Any], root: Path = ROOT) -> list[str]:
    """Problems that stop a run: any listed file or decision code whose blob id differs from the frozen one."""
    want = {e["path"]: e["blob"] for e in record["files"]} | dict(record["code"])
    missing = [p for p in want if not (root / p).is_file()]
    have = git_blobs([p for p in want if p not in missing], root)
    return [f"{p}: missing" for p in missing] + [f"{p}: blob {have[p][:12]} differs from the frozen "
                                                  f"{want[p][:12]}" for p in have if have[p] != want[p]]


def check_manifest(record: dict[str, Any], rel: str, root: Path = ROOT) -> list[str]:
    """Problems with the list itself: not committed or changed since HEAD, a decision file missing from it,
    or an entry that is not a dev or train file (its meta line is re-read; nothing else of it is)."""
    import shim_coverage as sc

    problems = []
    git = ["git", "-c", "core.quotepath=off"]
    if subprocess.run([*git, "ls-files", "--error-unmatch", rel], cwd=root, capture_output=True).returncode:
        problems.append(f"{rel}: not committed")
    elif subprocess.run([*git, "diff", "--quiet", "HEAD", "--", rel], cwd=root, capture_output=True).returncode:
        problems.append(f"{rel}: changed since HEAD")
    if set(record.get("code", {})) != set(CODE_FILES):
        problems.append(f"{rel}: decision files {sorted(record.get('code', {}))} are not {sorted(CODE_FILES)}")
    for e in record["files"]:
        path = root / e["path"]
        if e.get("split") not in sc.SPLITS:
            problems.append(f"{e['path']}: split {e.get('split')!r} is sealed or unknown")
        elif path.is_file():
            with path.open(encoding="utf-8") as fh:
                first = fh.readline()
            try:
                split = json.loads(first).get("meta", {}).get("split")
            except json.JSONDecodeError:
                split = None
            if split != e["split"]:
                problems.append(f"{e['path']}: meta split {split!r} differs from the list's {e['split']!r}")
    return problems


def frozen_files(record: dict[str, Any], root: Path = ROOT) -> list[tuple[Path, dict[str, Any]]]:
    return [(root / e["path"], {"split": e["split"], "provider": e["provider"]}) for e in record["files"]]


def programs(root: Path = ROOT, files: list[tuple[Path, dict[str, Any]]] | None = None,
             ) -> tuple[list[Program], Counter[str]]:
    """Distinct programs of the built answers in `files` (default: every dev and train file), each answer
    once (as shim_coverage counts)."""
    import shim_coverage as sc

    sys.path.insert(0, str(ROOT / "environments" / "cad_spec"))
    from cad_spec.measure import extract_code

    api = sc.cadquery_names()
    seen: set[tuple[str, ...]] = set()
    by_code: dict[str, Program] = {}
    skipped: Counter[str] = Counter()
    files = sorted(sc.answer_files(root) if files is None else files, key=lambda f: "rescored" in f[0].parts)
    for path, meta in files:
        for r in sc.answers(path):
            key = sc.answer_key(r)
            if key in seen:
                skipped["re-scored copy"] += 1
                continue
            seen.add(key)
            if str(r.get("spec_id", "")).startswith(("test-", "rep-")):
                raise ValueError(f"{path}: answer of a sealed split ({r.get('spec_id')})")
            if not sc.built(r):
                skipped["did not build in the scorer"] += 1
                continue
            code = extract_code(str(r.get("completion") or ""))  # the scorer's own extraction
            prog = by_code.get(code)
            if prog is None:
                tier, reasons = sc.classify(code, api)
                prog = by_code[code] = Program(code, tier, "; ".join(reasons))
            prog.answers.append({"split": meta.get("split", ""), "provider": meta.get("provider", ""),
                                 "file": path.relative_to(root).as_posix(), "key": list(key),
                                 "reward": r.get("reward"), "tier": r.get("tier"), "spec_id": r.get("spec_id")})
    return list(by_code.values()), skipped


# --------------------------------------------------------------------------
# Workers (one process per engine; one JSON line in, one tagged JSON line out)
# --------------------------------------------------------------------------

def _stub_show_object() -> None:
    """A no-op `show_object` for both engines, as BenchCAD's own harness defines one (ruling 2 on PR #51,
    3 December 2026). Put in builtins, so the scorer's namespace in measure.py stays as it is."""
    import builtins

    builtins.show_object = lambda *a, **k: None  # type: ignore[attr-defined]


def _quiet_crash_dialogs() -> None:
    if os.name == "nt":
        import ctypes

        k = ctypes.windll.kernel32
        k.SetErrorMode(k.GetErrorMode() | 0x0001 | 0x0002)


API_ERRORS = (AttributeError, TypeError, ImportError)  # subclasses: DispatchError, ModuleNotFoundError


def failure_kind(exc: BaseException, running: bool, cq_names: set[str] | frozenset[str]) -> str:
    """How a failure on the CadQuery engine is reported (record docs/experiments/benchcad-replay-sample.md,
    amendment of 3 December 2026, third part). `exc` is what was raised (for a failure while the program ran,
    the exception measure.BuildError wraps), `running` that it was raised while the program ran, before
    `result` was read, and `cq_names` the cadquery package's top-level names.
    "occt": the raised exception's own class comes from the OCP bindings (an `OCP.*` module), at any stage;
    a program's own subclass of an OCP exception does not count (Codex review, round 5).
    "api": while running, an AttributeError, TypeError or ImportError wherever raised, or a NameError for a
    cadquery name; the outcome `api error (version or program)`, since this cannot tell the two apart.
    "program": anything else (another exception, a syntax error, no `result`, a `result` with no shape)."""
    module = type(exc).__module__
    if module == "OCP" or module.startswith("OCP."):
        return "occt"
    if running and (isinstance(exc, API_ERRORS)
                    or (isinstance(exc, NameError) and getattr(exc, "name", None) in cq_names)):
        return "api"
    return "program"


def occt_worker() -> None:
    _quiet_crash_dialogs()
    import io

    import cadquery as cq
    from cad_spec.measure import BuildError, _exec_result, _result_topods
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    shapes = cq.occ_impl.shapes
    cq_names = frozenset(dir(cq))  # every top-level name, `__version__` included (Codex review, round 5)
    log: list[dict[str, Any]] = []

    def volume(s: Any) -> float:
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(s, g, 1e-10)
        return float(g.Mass())

    def count(s: Any, kind: Any) -> int:
        e, n = TopExp_Explorer(s, kind), 0
        while e.More():
            n += 1
            e.Next()
        return n

    orig_bool = shapes.Shape._bool_op
    names = {"BRepAlgoAPI_Cut": "cut", "BRepAlgoAPI_Fuse": "fuse", "BRepAlgoAPI_Common": "common"}

    def bool_op(self: Any, args: Any, tools: Any, op: Any, parallel: bool = True) -> Any:
        args, tools = list(args), list(tools)
        va = sum(volume(a.wrapped) for a in args)
        vt = sum(volume(t.wrapped) for t in tools)
        r = orig_bool(self, args, tools, op, parallel)
        log.append({"kind": names.get(type(op).__name__, type(op).__name__), "va": va, "vt": vt,
                    "vr": volume(r.wrapped), "solids": count(r.wrapped, TopAbs_SOLID)})
        return r

    shapes.Shape._bool_op = bool_op
    orig_dprism = shapes.Mixin3D.dprism

    depth = [0]

    def dprism(self: Any, *a: Any, **k: Any) -> Any:
        if not depth[0]:
            log.append({"kind": "dprism"})
        depth[0] += 1
        try:
            return orig_dprism(self, *a, **k)
        finally:
            depth[0] -= 1

    shapes.Mixin3D.dprism = dprism
    _stub_show_object()
    _limit_self("occt")
    out = sys.stdout
    for line in sys.stdin:
        job = json.loads(line)
        log.clear()
        t0 = time.perf_counter()
        rec: dict[str, Any] = {"id": job["id"]}
        sys.stdout = io.StringIO()
        running = True
        try:
            obj = _exec_result(job["code"])
            running = False
            s = _result_topods(obj)
            rec.update({"ok": True, "volume": volume(s), "solids": count(s, TopAbs_SOLID),
                        "shells": count(s, TopAbs_SHELL)})
        except BaseException as exc:
            rec.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]})
            raised = exc.__cause__ if isinstance(exc, BuildError) and exc.__cause__ is not None else exc
            rec["kind"] = failure_kind(raised, running, cq_names)  # record amendment, 3 Dec, third part
        finally:
            sys.stdout = out
        rec["calls"] = list(log)  # dprism logs only its outer invocation (CadQuery re-dispatches inside)
        rec["seconds"] = time.perf_counter() - t0
        out.write(TAG + json.dumps(rec) + "\n")
        out.flush()


def shim_delivered(res: Any) -> dict[str, Any]:
    """The shim's delivered shape, measured as OCCT measures the compound `_result_topods` builds from the
    stack: every solid of every stack object counts, overlapping or not, and volumes add. Run 1 composed the
    stack into one manifold and counted its union, the cause of all 31 false flags (trust-check.md 9.11).
    Within one stack object, components that touch on a face are one solid (`cq_shim._weld_groups`), as
    the solids of a boolean result are in OCCT (14 false flags of the BenchCAD walk)."""
    import cq_shim
    from dual_engine_probe import mtopo

    items = res.vals() if isinstance(res, cq_shim.Workplane) else [res]
    solids = [o for o in items if isinstance(o, cq_shim.Solid)]
    if not solids or any(isinstance(o, cq_shim.Shape) and not isinstance(o, cq_shim.Solid) for o in items):
        raise cq_shim.NotSupported("delivered shape is not solids only")
    parts = [p for s in solids for p in s.parts]
    topo = [mtopo(p) for p in parts]
    # A joined solid's mesh keeps its components as separate shells, so its Euler characteristic is not
    # the one OCCT's joined solid has (Codex review of PR #53: 4 against 2): withheld, never a wrong number.
    welded = any(len(g) > 1 for p in parts for g in cq_shim._weld_groups(p))
    return {"volume": float(sum(p.volume() for p in parts)), "solids": cq_shim._solid_count(parts),
            "cavities": sum(t[1] for t in topo), "euler": None if welded else sum(t[2] for t in topo)}


def _capped(want: int, inherited: tuple[int, int], infinity: int) -> tuple[int, int]:
    """A worker limit no looser than either inherited limit: raising a hard limit fails without privilege
    (ValueError before the worker reads a job), and a stricter launcher, soft or hard, stays stricter (Codex
    review and blind check of PR #49)."""
    v = min([want, *(x for x in inherited if x != infinity)])
    return (v, v)


def _limit_self(engine: str) -> None:
    """POSIX rlimits a worker sets on itself after its imports, before any model code runs (the scorer's
    fork mode sets the same kinds, measure.py): CPU time, file size, open files and, on Linux, address
    space as the current size plus a budget. Set inside the worker, not through `preexec_fn`, which is
    unsafe from the threads that start the workers. No-op on Windows."""
    if os.name != "posix":
        return
    import resource

    def limit(kind: int, want: int) -> None:
        resource.setrlimit(kind, _capped(want, resource.getrlimit(kind), resource.RLIM_INFINITY))

    limit(resource.RLIMIT_CPU, int(TIMEOUT_S[engine]) + 30)
    limit(resource.RLIMIT_FSIZE, 64 << 20)
    limit(resource.RLIMIT_NOFILE, 256)
    if sys.platform.startswith("linux"):
        with open("/proc/self/status", encoding="ascii") as f:
            vm = next(int(ln.split()[1]) << 10 for ln in f if ln.startswith("VmSize:"))
        limit(resource.RLIMIT_AS, vm + (4 << 30))


def shim_worker() -> None:
    _quiet_crash_dialogs()
    import io
    import types

    import cq_shim

    sys.modules["cadquery"] = cq_shim  # type: ignore[assignment]
    blocked = types.ModuleType("OCP")

    def no_ocp(name: str) -> Any:
        raise cq_shim.NotSupported("OCP")

    blocked.__getattr__ = no_ocp  # type: ignore[method-assign]
    sys.modules["OCP"] = blocked
    _stub_show_object()
    _limit_self("shim")
    out = sys.stdout
    for line in sys.stdin:
        job = json.loads(line)
        rec: dict[str, Any] = {"id": job["id"], "levels": []}
        t0 = time.perf_counter()
        for n in job["levels"]:
            cq_shim.set_level(n)
            ns: dict[str, Any] = {"cq": cq_shim, "cadquery": cq_shim, "math": math}
            lev: dict[str, Any] = {"n": n}
            sys.stdout = io.StringIO()
            try:
                exec(compile(job["code"], "<model>", "exec"), ns)
                lev.update({"ok": True, **shim_delivered(ns.get("result"))})
            except cq_shim.NotSupported as exc:
                lev.update({"ok": False, "refused": str(exc)})
            except BaseException as exc:
                lev.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]})
            finally:
                sys.stdout = out
            if cq_shim.REFUSED and lev.get("ok"):
                lev.update({"ok": False, "refused": cq_shim.REFUSED[0]})  # refused inside a caught block
            lev["calls"] = list(cq_shim.LOG)
            lev["selections"] = list(cq_shim.SELECTIONS)
            rec["levels"].append(lev)
            if not lev.get("ok"):
                break
        rec["seconds"] = time.perf_counter() - t0
        out.write(TAG + json.dumps(rec) + "\n")
        out.flush()


LEFT_BEHIND: list[str] = []  # worker folders that could not be deleted; named on stderr and in the report


def _remove_tree(path: str) -> None:
    """rmtree that also removes read-only entries (Windows refuses to unlink them). Only a failed unlink or
    rmdir is retried; any other failure (rmtree also reports os.open, os.scandir and os.lstat, which take
    other arguments) is raised as the OSError it was (blind check of PR #49)."""
    def writable(func: Any, p: str, exc: Any) -> None:
        err = exc if isinstance(exc, BaseException) else exc[1]  # onexc gets the error, onerror exc_info
        if func not in (os.unlink, os.remove, os.rmdir):
            raise err
        os.chmod(p, stat.S_IRWXU)
        func(p)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=writable)
    else:
        shutil.rmtree(path, onerror=writable)


class Worker:
    """A child process with its own temporary folder; `run` starts it on demand, `close` kills it and
    deletes the folder. `run()` below uses a fresh pair of workers for every program."""

    def __init__(self, engine: str) -> None:
        self.engine = engine
        self.proc: subprocess.Popen[str] | None = None
        self.lines: queue.Queue[str | None] = queue.Queue()
        self.tmp: str | None = None

    def _start(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix=f"replay-{self.engine}-")
        keep = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR",
                "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "LANG", "LC_ALL", "HOME", "USERPROFILE",
                "LOCALAPPDATA", "APPDATA", "VIRTUAL_ENV")
        env = {**{k: v for k, v in os.environ.items() if k.upper() in keep}, "PYTHONIOENCODING": "utf-8",
               "PYTHONPATH": os.pathsep.join([str(ROOT / "environments" / "cad_spec"), str(ROOT / "scripts")]),
               "TEMP": self.tmp, "TMP": self.tmp, "TMPDIR": self.tmp}
        posix: dict[str, Any] = {}
        if os.name == "posix":
            posix = {"start_new_session": True}
        self.proc = subprocess.Popen([sys.executable, __file__, "--worker", self.engine], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     encoding="utf-8", env=env, cwd=self.tmp, **posix)
        self.lines = queue.Queue()
        stdout = self.proc.stdout
        assert stdout is not None

        def pump(q: queue.Queue[str | None]) -> None:
            for ln in stdout:
                if ln.startswith(TAG):
                    q.put(ln[len(TAG):])
            q.put(None)

        threading.Thread(target=pump, args=(self.lines,), daemon=True).start()

    def run(self, job: dict[str, Any]) -> dict[str, Any]:
        if self.proc is None or self.proc.poll() is not None:
            self._start()
        assert self.proc is not None and self.proc.stdin is not None
        try:
            self.proc.stdin.write(json.dumps(job) + "\n")
            self.proc.stdin.flush()
            line = self.lines.get(timeout=TIMEOUT_S[self.engine])
        except (queue.Empty, OSError):
            line = None
        if line is None:
            code = self.proc.poll()
            self.close()
            return {"id": job["id"], "ok": False, "harness": "timeout" if code is None else f"worker exit {code}"}
        return dict(json.loads(line))

    def close(self) -> None:
        if self.proc is not None:
            if os.name == "posix":
                import signal

                with contextlib.suppress(OSError):  # the whole session, descendants included
                    os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.kill()
            self.proc.wait()
            self.proc = None
        if self.tmp is not None:
            # Windows releases a dead process's handles a moment after wait() returns: retry for up to 10 s,
            # then name the folder rather than drop it (Codex review of PR #49).
            for _ in range(100):
                with contextlib.suppress(OSError):
                    _remove_tree(self.tmp)
                if not os.path.exists(self.tmp):
                    break
                time.sleep(0.1)
            else:
                LEFT_BEHIND.append(self.tmp)
                print(f"answer_replay: could not delete the worker folder {self.tmp}", file=sys.stderr)
            self.tmp = None


# --------------------------------------------------------------------------
# Comparison (the probe's rule)
# --------------------------------------------------------------------------

SELECTION_TOL = 0.05  # mm: mesh centroids of one face move by far less; distinct faces differ by more


def same_selections(per_level: list[list[str]]) -> bool:
    """True when every level made the same selections: same selectors, same face kinds, centroids within
    SELECTION_TOL (records read "faces('>Z'): kind@x,y,z;kind@x,y,z")."""
    def parse(rec: str) -> tuple[str, list[tuple[str, tuple[float, ...]]]]:
        head, _, body = rec.partition(": ")
        faces = []
        for item in filter(None, body.split(";")):
            kind, at, xyz = item.partition("@")
            faces.append((kind, tuple(float(v) for v in xyz.split(",")) if at else ()))
        return head, faces

    if len({len(lv) for lv in per_level}) != 1:
        return False
    for recs in zip(*per_level, strict=True):
        parsed = [parse(r) for r in recs]
        if len({(h, tuple(k for k, _ in f)) for h, f in parsed}) != 1:
            return False
        for faces in zip(*[f for _, f in parsed], strict=True):
            if any(abs(a - b) > SELECTION_TOL for (_, c1) in faces for (_, c2) in faces
                   for a, b in zip(c1, c2, strict=True)):
                return False
    return True


def compare(occt: dict[str, Any], shim: dict[str, Any]) -> dict[str, Any]:
    """Outcome of one program: agree, flag, or a refusal / failure with its reason.

    As in the probe (dual_engine_probe.py), every quantity that can be compared is compared, and a flag
    outranks a refusal: a disagreement found on one quantity is not hidden because another quantity's
    meshing error is not established. Calls are paired by index when both engines logged the same kinds in
    the same order at every level; within a paired list only cut and fuse entries that neither side marks
    "unpaired" are compared (a dprism entry is skipped on its own). When the call lists differ, only the
    delivered shape is compared (the probe has the construction and never meets this case)."""
    from dual_engine_probe import Quantity

    if occt.get("kind") == "api" and not occt.get("ok"):  # checked before any other failure (record amendment)
        return {"outcome": API_ERROR, "why": occt.get("error")}
    if occt.get("harness") or shim.get("harness"):
        return {"outcome": "harness", "why": occt.get("harness") or shim.get("harness")}
    if not occt.get("ok"):  # a record without a kind (older rows) stays an OCCT failure
        return {"outcome": "program failed" if occt.get("kind") == "program" else "occt failed",
                "why": occt.get("error")}
    levels = shim.get("levels", [])
    bad = next((lv for lv in levels if not lv.get("ok")), None)
    if bad is not None:
        if "refused" in bad:
            return {"outcome": "refused", "why": f"shim: {bad['refused']}"}
        return {"outcome": "shim failed", "why": bad.get("error")}
    if len(levels) != 3:
        return {"outcome": "harness", "why": "missing levels"}
    if not same_selections([lv["selections"] for lv in levels]):
        return {"outcome": "refused", "why": "selections change between levels"}
    disagree: list[str] = []
    refusals: list[str] = []
    flagged_calls: set[int] = set()
    # The probe's delivered scale: the final volume and every operand volume.
    vmax = max([occt["volume"], *[lv["volume"] for lv in levels],
                *[abs(e.get(k, 0.0)) for e in [*occt.get("calls", []), *[c for lv in levels for c in lv["calls"]]]
                  for k in ("va", "vt")]])
    quantities: list[tuple[str, int, Quantity]] = [
        ("delivered volume", -1, Quantity(occt["volume"], tuple(lv["volume"] for lv in levels), 1e-9 * vmax))]
    if len({(lv["solids"], lv["cavities"]) for lv in levels}) != 1:
        refusals.append("twin topology changes between levels")
    elif occt["solids"] != levels[2]["solids"]:
        disagree.append(f"delivered solids {occt['solids']} vs {levels[2]['solids']}")
    oc, sc_ = occt.get("calls", []), [lv["calls"] for lv in levels]
    paired = (all(len(c) == len(oc) for c in sc_)
              and all(o["kind"] == c[i]["kind"] for c in sc_ for i, o in enumerate(oc)))
    compared_calls = [i for i, o in enumerate(oc) if paired and o["kind"] in ("cut", "fuse")
                      and not any("unpaired" in c[i] for c in sc_)]
    decided: set[int] = set()
    for i in compared_calls:
        o, per = oc[i], [c[i] for c in sc_]
        # The probe's scale: the largest of argument, tool and result volumes (dual_engine_probe.py).
        big = max(abs(e.get(k, 0.0)) for e in (o, *per) for k in ("va", "vt", "vr"))
        quantities.append((f"call {i + 1} {o['kind']} volume change", i,
                           Quantity(o["vr"] - o["va"], tuple(p["vr"] - p["va"] for p in per), 1e-9 * big)))
        if len({p["solids"] for p in per}) != 1:
            refusals.append(f"twin solid count changes between levels at call {i + 1}")
        else:
            decided.add(i)
            if o["solids"] != per[2]["solids"]:
                disagree.append(f"call {i + 1} {o['kind']} solids {o['solids']} vs {per[2]['solids']}")
                flagged_calls.add(i)
    for name, idx, q in quantities:
        if not q.established:
            refusals.append(f"{name}: convergence ratio {q.ratio}")
        else:
            if idx >= 0:
                decided.add(idx)
            if not q.agrees:
                disagree.append(f"{name}: OCCT {q.occt:.6f}, twin {q.ext:.6f} (E {q.err:.2e}, tol {q.tol:.2e})")
                if idx >= 0:
                    flagged_calls.add(idx)
    outcome = "flag" if disagree else "refused" if refusals else "agree"
    return {"outcome": outcome, "why": "; ".join(disagree or refusals), "paired": paired,
            "calls": len(decided), "call_kinds": dict(Counter(oc[i]["kind"] for i in decided)),
            "flagged_calls": dict(Counter(oc[i]["kind"] for i in flagged_calls)),
            "refusals": refusals if disagree else [], "euler": levels[2]["euler"],
            "e_volume": quantities[0][2].err, "diff_volume": quantities[0][2].diff}


# --------------------------------------------------------------------------
# Interval (ruling L3: exact Clopper-Pearson, one unit per saved answer)
# --------------------------------------------------------------------------

def _binom_cdf(k: int, n: int, p: float) -> float:
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if k >= n else 0.0
    lp, lq = math.log(p), math.log1p(-p)
    terms = [math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq
             for i in range(k + 1)]
    m = max(terms)
    return min(1.0, math.exp(m) * sum(math.exp(t - m) for t in terms))


def clopper_pearson(k: int, n: int, conf: float = 0.95) -> tuple[float, float]:
    """Exact two-sided interval for k events in n trials (bisection on the binomial tails)."""
    if n == 0:
        return 0.0, 1.0
    a = (1 - conf) / 2

    def solve(f: Any) -> float:
        lo, hi = 0.0, 1.0
        for _ in range(100):
            mid = (lo + hi) / 2
            if f(mid):
                hi = mid
            else:
                lo = mid
        return (lo + hi) / 2

    lower = 0.0 if k == 0 else solve(lambda p: 1.0 - _binom_cdf(k - 1, n, p) >= a)
    upper = 1.0 if k == n else solve(lambda p: _binom_cdf(k, n, p) <= a)
    return lower, upper


# --------------------------------------------------------------------------
# Run and report
# --------------------------------------------------------------------------

def engine_records(pid: str, code: str, levels: tuple[int, ...] = LEVELS) -> tuple[dict[str, Any], dict[str, Any]]:
    """The OCCT and shim records of one program, each from a fresh worker process."""
    wo, ws = Worker("occt"), Worker("shim")  # fresh processes: no state survives into the next program
    try:
        occt = wo.run({"id": pid, "code": code})
        shim = ws.run({"id": pid, "code": code, "levels": list(levels)}) if occt.get("ok") else {}
    finally:
        wo.close()
        ws.close()
    return occt, shim


def _row(p: Program, occt: dict[str, Any], shim: dict[str, Any], wall: float) -> dict[str, Any]:
    return {"pid": p.pid, "tier": p.tier, "answers": len(p.answers), **compare(occt, shim),
            "occt_seconds": occt.get("seconds"), "shim_seconds": shim.get("seconds"), "wall_seconds": wall}


def replay_one(p: Program, levels: tuple[int, ...] = LEVELS) -> dict[str, Any]:
    t0 = time.perf_counter()
    occt, shim = engine_records(p.pid, p.code, levels)
    return _row(p, occt, shim, time.perf_counter() - t0)


def python_grammar() -> str:
    """This interpreter's major.minor: the grammar `ast` parses with, so the static classification of a list
    (code that does not parse is `program failed`) matches the workers only on the same minor version."""
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def engines() -> dict[str, str]:
    from importlib.metadata import version

    return {m: version(m) for m in ("cadquery", "cadquery-ocp", "manifold3d")}


def contained(job: dict[str, Any]) -> dict[str, Any]:
    """Inside a per-program container (ruling 6 on PR #51): the decision code's blob ids and the engine
    versions, and, unless the job only asks for that ({"info": true}), the two engine records of the one
    program on stdin. The comparison and the rows stay with the controller on the host."""
    out: dict[str, Any] = {"code": {f: blob_id(ROOT / f) for f in CODE_FILES}, "engines": engines(),
                           "python": python_grammar()}
    if not job.get("info"):
        out["occt"], out["shim"] = engine_records(str(job["id"]), str(job["code"]),
                                                  tuple(job.get("levels", LEVELS)))
    return out


CONTAINER_TIMEOUT_S = TIMEOUT_S["occt"] + TIMEOUT_S["shim"] + 120.0  # both workers plus container start
# The hard limit inside each container: never below the controller's own, so the controller still decides a
# timeout ("container timeout"); the inner limit only ends a container whose controller died.
CONTAINER_HARD_LIMIT_S = math.ceil(CONTAINER_TIMEOUT_S) + 30
TOTAL_MEMORY_MB = 8192  # all containers together (ruling D14 as changed 2 December 2026; ruling 4 on PR #51)


def run_id(rows: Path) -> str:
    """The run's container label value (record amendment, 3 December 2026, second part): the first 16 hex
    characters of the sha256 of the rows file's full path, case-folded where the file system ignores case,
    so a start and its resume share it however the path was typed."""
    return hashlib.sha256(os.path.normcase(str(rows.resolve())).encode("utf-8")).hexdigest()[:16]


DOCKER_CALL_S = 60.0  # one docker ps or rm during the leftover removal; a stall is a refusal, not a hang


@contextlib.contextmanager
def run_lock(rows: Path) -> Any:
    """Hold `<rows>.lock` for one controller at a time (Codex review of PR #51, round 3: a second start or
    resume on a live run would remove that run's containers). An OS lock on an open file, so the system
    releases it when the controller dies; the empty file stays beside the rows. RuntimeError if held."""
    rows = rows.resolve()  # the same resolved path as run_id, so a symlinked rows file cannot split them
    path = rows.with_name(rows.name + ".lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = path.open("a+b")
    try:
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(f"another controller holds {path.name} (a run of these rows is live)") from exc
        yield path
    finally:
        fh.close()  # closing the handle releases the lock


def remove_leftovers(rid: str, run: Any = subprocess.run, tries: int = 5, wait_s: float = 1.0) -> None:
    """Before a start or a resume, remove every container labelled with this run's id (one that outlived a
    killed controller would overlap the resumed run: Codex review of PR #51, round 2, item 4). Raises
    RuntimeError if docker cannot list them or one is still there after `tries` listings."""
    import benchcad_docker as bd

    def listed() -> list[str]:
        try:
            res = run(["docker", "ps", "-aq", "--filter", f"label={bd.RUN_LABEL}={rid}"], capture_output=True,
                      text=True, timeout=DOCKER_CALL_S)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"docker did not list the run's containers within {DOCKER_CALL_S:.0f} s") from exc
        if res.returncode:
            raise RuntimeError(f"docker cannot list the run's containers: {str(res.stderr).strip()}")
        return str(res.stdout).split()

    left = listed()
    for k in range(tries):
        if not left:
            return
        with contextlib.suppress(subprocess.TimeoutExpired):  # the next listing decides; one gone meanwhile is fine
            run(["docker", "rm", "-f", *left], capture_output=True, text=True, timeout=DOCKER_CALL_S)
        left = listed()
        if left and k + 1 < tries:
            time.sleep(wait_s)
    if left:
        raise RuntimeError(f"containers of run {rid} still there after removal: {' '.join(left)}")


def container_memory(asked: str | None, jobs: int) -> str | None:
    """Each container's memory cap: TOTAL_MEMORY_MB / jobs by default; an explicit cap (`4096m`, `4g`) is
    kept only if `jobs` containers at that cap stay within the total (Codex review of PR #51, round 2)."""
    share = TOTAL_MEMORY_MB // max(1, jobs)
    if asked is None:
        return f"{share}m"
    m = re.fullmatch(r"(\d+)([mg])", asked.strip().lower())
    if m is None:
        return None
    mb = int(m.group(1)) * (1024 if m.group(2) == "g" else 1)
    return f"{mb}m" if 0 < mb <= share else None


def ask_container(cmd: list[str], name: str, job: dict[str, Any], run: Any = subprocess.run,
                  ) -> tuple[dict[str, Any] | None, str]:
    """Run one container (`cmd`, named `name`) with `job` on stdin; its tagged record, or None and why.
    On a timeout the container is killed by name (killing the docker client alone leaves it running)."""
    try:
        res = run(cmd, input=json.dumps(job) + "\n", capture_output=True, text=True, encoding="utf-8",
                  timeout=CONTAINER_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        run(["docker", "kill", name], capture_output=True, text=True)
        return None, "container timeout"
    line = next((ln[len(TAG):] for ln in str(res.stdout).splitlines() if ln.startswith(TAG)), None)
    if line is None:
        return None, f"container exit {res.returncode}"
    return dict(json.loads(line)), ""


def container_setup(image: str, memory: str, code_ids: dict[str, str], rid: str, run: Any = subprocess.run,
                    ) -> tuple[str, dict[str, str]]:
    """The image's id (every program then runs that exact image, even if the tag moves) and its engine
    versions, from one container that runs no program. Refuses (RuntimeError) an unknown image, one whose
    decision code differs from this checkout, or one whose Python minor version differs from the
    controller's (Codex review, round 6)."""
    import uuid

    import benchcad_docker as bd

    res = run(["docker", "image", "inspect", "--format", "{{.Id}}", image], capture_output=True, text=True)
    image_id = str(res.stdout).strip()
    if res.returncode or not image_id:
        raise RuntimeError(f"image {image} not found (python scripts/benchcad_docker.py build)")
    name = f"cad-spec-replay-{uuid.uuid4().hex[:12]}"
    rec, why = ask_container(bd.contained_command(image_id, name, memory, rid, CONTAINER_HARD_LIMIT_S), name,
                             {"info": True}, run)
    if rec is None:
        raise RuntimeError(f"the image does not answer: {why}")
    if rec.get("code") != code_ids:
        raise RuntimeError("the image's decision code differs from this checkout: rebuild the image")
    if rec.get("python") != python_grammar():  # Codex review, round 6
        raise RuntimeError(f"the image's Python {rec.get('python')} is not this controller's {python_grammar()}: "
                           "the static parse of the list would use another grammar than the workers")
    return image_id, dict(rec["engines"])


def replay_container(p: Program, image: str, memory: str, code_ids: dict[str, str], rid: str,
                     levels: tuple[int, ...] = LEVELS, run: Any = subprocess.run) -> dict[str, Any]:
    """One program in one fresh container (ruling 6 on PR #51): no mounts, the code on stdin, so no program
    can reach the rows file, the data or another program. The container must report the host's decision
    code (`code_ids`), or the run stops: a stale image would decide with other code."""
    import uuid

    import benchcad_docker as bd

    name = f"cad-spec-replay-{uuid.uuid4().hex[:12]}"
    t0 = time.perf_counter()
    rec, why = ask_container(bd.contained_command(image, name, memory, rid, CONTAINER_HARD_LIMIT_S), name,
                             {"id": p.pid, "code": p.code, "levels": list(levels)}, run)
    wall = time.perf_counter() - t0
    if rec is None:
        return _row(p, {"id": p.pid, "ok": False, "harness": why}, {}, wall)
    if rec.get("code") != code_ids:
        raise RuntimeError("the image's decision code differs from this checkout: rebuild the image")
    return _row(p, dict(rec.get("occt", {})), dict(rec.get("shim", {})), wall)


PARSE_FAILURE = "does not parse"  # shim_coverage.classify's only reason for code `ast` cannot parse


def static_row(p: Program) -> dict[str, Any]:
    """The row of a statically refused list program, which never starts a worker. Code that does not parse
    is `program failed` (record amendment, 3 December 2026, third part: a syntax error; Codex review, round
    5); any other static refusal stays `refused`."""
    outcome = "program failed" if p.why == PARSE_FAILURE else "refused"
    return {"pid": p.pid, "tier": p.tier, "answers": len(p.answers), "outcome": outcome, "why": f"static: {p.why}"}


def run(progs: list[Program], jobs: int, levels: tuple[int, ...] = LEVELS) -> list[dict[str, Any]]:
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(jobs) as ex:
        return list(ex.map(lambda p: replay_one(p, levels), progs))


def memory_probe_supported() -> bool:
    """Whether free_memory_mb has a way to read this platform's memory (a failed reading is another
    matter: the gate holds until a reading succeeds). Only a platform without the file is unsupported: an
    error while inspecting /proc/meminfo is a failed reading, left to the gate (Codex review, round 8)."""
    if sys.platform == "win32":
        return True
    try:
        return Path("/proc/meminfo").is_file()
    except OSError:
        return True


def free_memory_mb() -> int | None:
    """Free physical memory of this machine in MB (Windows: GlobalMemoryStatusEx's available physical
    memory; Linux: MemAvailable), or None when it cannot be read."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong),
                            *((f, ctypes.c_ulonglong) for f in ("total", "avail", "page_total", "page_avail",
                                                                "virt_total", "virt_avail", "ext_avail"))]

            st = Status()
            st.length = ctypes.sizeof(Status)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):  # type: ignore[attr-defined]
                return None
            return int(st.avail // (1024 * 1024))
        for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, AttributeError):
        return None
    return None


def memory_gate(min_mb: int, probe: Any = free_memory_mb, say: Any = print) -> Any:
    """A `room()` for run_ordered: yes while free memory is at least `min_mb` MB. A probe that cannot read
    the memory counts as no room (fail closed). `say` gets one line when the gate starts holding and one
    when it lets programs start again."""
    state = {"held": False}

    def room() -> bool:
        free = probe()
        ok = free is not None and free >= min_mb
        if ok == state["held"]:
            state["held"] = not ok
            say(f"memory gate: {'holding' if not ok else 'released'}, free {free} MB, floor {min_mb} MB")
        return ok

    return room


def stop_prefix(outcomes: list[str], stop: int | None) -> int:
    """Length of the shortest prefix holding `stop` compared outcomes; the whole list if it holds fewer."""
    if stop is None:
        return len(outcomes)
    k = 0
    for i, o in enumerate(outcomes):
        k += o in COMPARED
        if k >= stop:
            return i + 1
    return len(outcomes)


def run_ordered(progs: list[Program], jobs: int, stop: int | None = None, levels: tuple[int, ...] = LEVELS,
                done: dict[int, dict[str, Any]] | None = None, one: Any = None, sink: Any = None,
                on_start: Any = None, room: Any = None, poll: float = 10.0, settle: float = 5.0,
                ) -> tuple[list[dict[str, Any]], int]:
    """Replay `progs` in list order, at most `jobs` at a time, and stop starting new ones once the finished
    head of the list holds `stop` compared programs. Returns the rows of the shortest such prefix (the whole
    list if it holds fewer) and the number of programs that finished past it. `done` holds rows of an
    earlier, interrupted run by list index (they are not run again); `sink(index, row)` gets each new row as
    it finishes and `on_start(index)` each program before it starts (ruling 5 on PR #51: a resume can then
    tell a program that started but left no row); `one(program)` replaces the real replay (a per-program
    container, or a stand-in in self-tests). A statically refused program never
    starts a worker. `room()`, when given, is asked before each start; while it says no, nothing new starts
    (not even its start line), the running programs go on and are recorded, and it is asked again every
    `poll` seconds (Bilal, 3 December 2026: no new program while free memory is under 3 GB). With `room`,
    one reading admits one program: the next is asked at the earliest `settle` seconds later, once the
    program just started has taken its memory (Codex review, round 7). That deadline holds across rows
    finishing in between: a finished row is recorded at once, but starts nothing before it (round 8). It
    changes when a program starts, never an outcome or the cut."""
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

    rows = dict(done or {})
    replay = one or (lambda p: replay_one(p, levels))

    def task(p: Program) -> dict[str, Any]:
        return static_row(p) if p.tier == "refused" else dict(replay(p))

    def head() -> int:
        n = 0
        while n in rows:
            n += 1
        return n

    def enough() -> bool:  # the finished head of the list already holds `stop` compared programs
        return stop is not None and sum(rows[i]["outcome"] in COMPARED for i in range(head())) >= stop

    pending: dict[Any, int] = {}
    width = max(1, jobs)

    def keep(f: Any) -> None:
        i = pending.pop(f)
        rows[i] = f.result()
        if sink is not None:
            sink(i, rows[i])

    nxt = 0
    earliest = 0.0  # time.monotonic() before which the gate is not asked: the settle after a start
    with ThreadPoolExecutor(width) as ex:
        try:
            while True:
                held = settling = False
                # Start a program only within `width` places of the first unfinished one, so a slow head
                # cannot let the walk run far past the stop (Codex review of this PR).
                while not enough() and len(pending) < width:
                    while nxt in rows:
                        nxt += 1
                    if nxt >= len(progs) or nxt >= head() + width:
                        break
                    if room is not None:
                        if time.monotonic() < earliest:  # still settling (Codex review, round 8)
                            settling = True
                            break
                        if not room():
                            held = True
                            break
                    if on_start is not None:
                        on_start(nxt)
                    pending[ex.submit(task, progs[nxt])] = nxt
                    nxt += 1
                    if room is not None:  # one start per reading (Codex review, round 7)
                        earliest = time.monotonic() + settle
                        settling = True
                        break
                if not pending and not held and not settling:
                    break
                timeout = poll if held else max(0.0, earliest - time.monotonic()) if settling else None
                if not pending:
                    time.sleep(timeout or 0.0)
                    continue
                finished, _ = wait(pending, timeout=timeout, return_when=FIRST_COMPLETED)
                for f in finished:
                    keep(f)
        except BaseException:
            # Interrupted (Ctrl-C, a failing sink): start nothing more, let the running programs finish
            # and record them, so a resume never runs a finished program again (Codex review).
            for f in list(pending):
                with contextlib.suppress(BaseException):
                    keep(f)
            raise
    h = head()
    cut = stop_prefix([rows[i]["outcome"] for i in range(h)], stop)
    return [rows[i] for i in range(cut)], len(rows) - cut


def flag_id(row: dict[str, Any]) -> str:
    """The id of one flag: the program and the discrepancy text. An adjudication names it in its `flag`
    field, so a review settles only the discrepancy it reviewed (Codex review of PR #47)."""
    return hashlib.sha256(f"{row['pid']}\n{row['why']}".encode()).hexdigest()[:16]


def render(rows: list[dict[str, Any]], progs: list[Program], label: str, skipped: Counter[str],
           adjudication: dict[str, dict[str, str]] | None = None, intro: list[str] | None = None) -> str:
    """The report. Rulings L2 (a false flag needs a third truth and a blind review; unresolved is counted
    neither way) and L3 (Clopper-Pearson per saved answer; per-operation counts secondary). `intro` replaces
    the saved-answer header for a program list, whose unit is the listed program."""
    listed = intro is not None
    adj = adjudication or {}
    by_pid = {p.pid: p for p in progs}

    def answers(rs: list[dict[str, Any]]) -> int:
        return sum(r["answers"] for r in rs)

    compared = [r for r in rows if r["outcome"] in ("agree", "flag")]
    flags = [r for r in compared if r["outcome"] == "flag"]
    def settled(r: dict[str, Any]) -> str:
        """A verdict counts only with its third truth and its blind review written down (ruling L2), and
        only for the flag it names."""
        d = adj.get(r["pid"], {})
        v = d.get("verdict", "")
        ok = all(isinstance(d.get(k), str) and d[k].strip() for k in ("truth", "review"))
        return v if v in VERDICTS and ok and d.get("flag") == flag_id(r) else ""

    verdict = {r["pid"]: settled(r) for r in flags}
    group = {v: [r for r in flags if verdict[r["pid"]] == v] for v in VERDICTS}
    pending = [r for r in flags if verdict[r["pid"]] not in VERDICTS]
    n_all, n_cmp = answers(rows), answers(compared)
    biggest = max((r["answers"] for r in rows), default=0)
    lines = (list(intro) if intro is not None else [
        "# Dual-engine replay of saved answers",
        "",
        "Generated by `scripts/answer_replay.py` (design note `docs/design/trust-check.md`, sections 9 and 9.10;",
        "ruling D9: log only). Held-out set (rulings L1, L4): every saved answer of the dev and train splits,",
        f"frozen by blob id ({label}). Each distinct program run once by OCCT and by the manifold3d shim at",
        f"{LEVELS} segments; tolerance 3 E + 1e-9 x volume, refusal below convergence ratio 2.",
    ]) + [
        "",
        "| Outcome | Programs | Answers |",
        "|---|---|---|",
    ]
    for name in OUTCOMES:
        rs = [r for r in rows if r["outcome"] == name]
        lines.append(f"| {name} | {len(rs)} | {answers(rs)} |")
    lines += ["", f"Failures: {FAILURE_NOTE}"]  # even at zero (Codex review, round 3)
    unbuilt = skipped.get("did not build in the scorer", 0)
    cov = f"{n_cmp / (n_all + unbuilt):.1%}" if n_all + unbuilt else "n/a"
    if listed:
        lines += ["", f"Coverage: {n_cmp} of the {n_all} programs in this report compared ({cov}); the rest were "
                  "refused or failed, and none of those says anything about false flags.", ""]
    else:
        lines += ["", f"Coverage: {n_cmp} of {n_all + unbuilt} held-out answers compared ({cov}); {unbuilt} did "
                  "not build in the scorer and the rest were refused or failed; none of those says anything about "
                  "false flags.", ""]
    k = answers(group["false flag"]) + answers(pending)
    n = n_cmp - answers(group["unresolved"])
    lo, hi = clopper_pearson(k, n)
    rate = f"{k / n:.4f}" if n else "n/a"
    # A program list prints four significant digits: 0 in 3,688 gives an upper end of 0.0009997, which four
    # decimals would round to 0.0010, hiding that it is under 0.1% (the record's amendment; Codex review).
    span = f"{lo:.4g} to {hi:.4g}" if listed else f"{lo:.4f} to {hi:.4f}"
    if pending:
        lines.append(f"NOT FINAL: {len(pending)} flagged programs ({answers(pending)} answers) await adjudication "
                     "(ruling L2). They are counted as false flags below, so the rate is an upper bound.")
    else:
        lines.append("Every flag is adjudicated (ruling L2).")
    lines += ["", "| Unit | False flags | Compared, less unresolved | Rate | 95% exact interval |",
              "|---|---|---|---|---|",
              f"| {'program' if listed else 'saved answer'} | {k} | {n} | {rate} | {span} |", "",
              f"Flags: {len(group['true flag'])} true (the third truth says OCCT's shape is wrong), "
              f"{len(group['false flag'])} false, {len(group['unresolved'])} unresolved "
              f"({answers(group['unresolved'])} answers, counted neither way), {len(pending)} pending.", ""]
    kinds: Counter[str] = Counter()
    flagged: Counter[str] = Counter()
    for r in rows:  # a refused program's decided calls count here; the program stays out of the rate above
        kinds.update(r.get("call_kinds", {}))
        flagged.update(r.get("flagged_calls", {}))
    per_op = ", ".join(f"{kd} {flagged[kd]} flagged of {kinds[kd]}" for kd in sorted(kinds)) or "none paired"
    per_op += " (flagged calls of any verdict)"
    lines += [f"Per operation (secondary, ruling L3; decided boolean calls in every program, refused ones "
              f"included): {per_op}.",
              f"Programs with calls paired: {sum(1 for r in compared if r.get('paired'))} of {len(compared)}.", ""]
    if not listed:
        lines += [f"Independence: the {n_all} answers come from {len(rows)} distinct programs (the largest carries "
                  f"{biggest} answers). Answers that share a program are not independent; the interval treats each "
                  "saved answer as one unit, as ruling L3 asks.", ""]
    for name in OUTCOMES[1:]:
        rs = [r for r in rows if r["outcome"] == name]
        if not rs:
            continue
        lines += [f"## {name} ({len(rs)})", ""]
        if name == "flag":
            lines += ["| Program | Flag id | Answers | First answer | What disagrees | Adjudication |",
                      "|---|---|---|---|---|---|"]
            for r in rs:
                a = by_pid[r["pid"]].answers[0]
                d = adj.get(r["pid"], {})
                v = verdict[r["pid"]]
                note = f"{v}: {d.get('truth', '')} {d.get('review', '')}".strip() if v else "pending"
                where = a.get("where") or f"{a['file']} {a['spec_id']} r{a['key'][3]}"
                lines.append(f"| `{r['pid']}` | `{flag_id(r)}` | {r['answers']} | {where} | {r['why']} | {note} |")
        else:
            reasons = Counter(str(r["why"])[:120] for r in rs)
            lines += ["| Reason | Programs |", "|---|---|"]
            lines += [f"| {why} | {c} |" for why, c in reasons.most_common(25)]
        lines.append("")
    if not listed:
        lines += [f"Answers not replayed: {dict(skipped)}.", ""]
    if LEFT_BEHIND:
        lines += [f"Worker folders not deleted ({len(LEFT_BEHIND)}; delete them by hand): "
                  + ", ".join(f"`{d}`" for d in LEFT_BEHIND) + ".", ""]
    return "\n".join(lines)


def _new_report_path(out: Path | None, prefix: str, rows_beside: bool) -> Path | None:
    """--out, or a new temporary file; None (refused) unless it is a new .md file outside results/ whose
    .jsonl sidecar does not exist yet (or must exist, when `rows_beside`)."""
    out = out or Path(tempfile.mkdtemp(prefix=f"{prefix}-")) / f"{prefix}.md"
    sidecar = out.with_suffix(".jsonl")
    if out.suffix != ".md" or out.exists() or sidecar.exists() != rows_beside or (
            out.resolve().is_relative_to(ROOT / "results")):
        return None
    return out


def read_rows(path: Path) -> tuple[dict[str, Any], dict[int, dict[str, Any]], Counter[int], str]:
    """Provenance, rows by list index, starts per list index ({"i", "start"} lines) and sha256 of a
    program-list rows file. Refuses (ValueError) a repeated row or an incomplete last line (a crash during
    a write: remove that line by hand, then resume)."""
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        raise ValueError(f"{path.name}: the last line is incomplete")
    lines = [json.loads(ln) for ln in raw.decode("utf-8").splitlines() if ln.strip()]
    head = lines.pop(0) if lines and "provenance" in lines[0] else {}
    done: dict[int, dict[str, Any]] = {}
    starts: Counter[int] = Counter()
    for r in lines:
        i = r.pop("i")
        if "start" in r:
            starts[i] += 1
            continue
        if i in done:
            raise ValueError(f"{path.name}: list index {i} occurs twice")
        done[i] = r
    return dict(head.get("provenance", {})), done, starts, hashlib.sha256(raw).hexdigest()


def resume_plan(progs: list[Program], done: dict[int, dict[str, Any]], starts: Counter[int],
                ) -> dict[int, dict[str, Any]]:
    """Ruling 5 on PR #51 (3 December 2026; the record's amendment): a program with a saved row is never
    run again; one that started and left no row (a crash) may run once more. One that has already started
    twice without a row is not run a third time: it gets a harness row here."""
    return {i: {"pid": progs[i].pid, "tier": progs[i].tier, "answers": len(progs[i].answers),
                "outcome": "harness", "why": "no row after two starts (ruling 5: run at most once more)"}
            for i, n in starts.items() if i not in done and n >= 2 and i < len(progs)}


def list_intro(meta: dict[str, Any], label: str, stop: int | None, cut: int, past: int, total: int,
               jobs: int, reached: bool, restarted: list[str] | None = None) -> list[str]:
    """The header of a program-list report: population, credit, list provenance, the stopping rule and the
    bound the interval quotes (the BenchCAD record asks the report to say which)."""
    lines = ["# Dual-engine replay of a program list", "",
             "Generated by `scripts/answer_replay.py --programs` (design note `docs/design/trust-check.md`, section 9;",
             "ruling D9: log only). Each listed program is one unit, run once by OCCT and by the manifold3d shim at",
             f"{LEVELS} segments; tolerance 3 E + 1e-9 x volume, refusal below convergence ratio 2.", "",
             f"Population: {meta.get('population') or 'not stated in the list'}."]
    if meta.get("credit"):
        lines.append(f"Credit: {meta['credit']}.")
    lines.append(f"List and engines: {label}; {jobs} programs at a time.")
    if stop is None:
        lines.append(f"No stopping rule: all {total} listed programs.")
    elif reached:
        lines.append(f"Stopping rule: the shortest prefix of the list holding {stop} compared programs, here the "
                     f"first {cut} of {total}; {past} more finished past it and are left out of this report.")
    else:
        lines.append(f"Stopping rule: the shortest prefix holding {stop} compared programs; the list holds fewer, "
                     f"so this report covers all {total}.")
    if restarted:
        lines.append(f"Started more than once after a crash (ruling 5: a program with no saved row may run once "
                     f"more): {len(restarted)}: " + ", ".join(f"`{x}`" for x in restarted) + ".")
    lines.append("The interval is the two-sided 95% Clopper-Pearson interval (ruling L3); with 0 false flags in n "
                 "compared its upper end is 1 - 0.025^(1/n).")
    return lines


def main_list(args: argparse.Namespace) -> int:
    """A program-list run, resume or re-render. Needs no git and no held-out list (container)."""
    with contextlib.ExitStack() as held:  # the run lock, once taken, lasts until the rows and report are written
        return _main_list(args, held)


def _main_list(args: argparse.Namespace, held: contextlib.ExitStack) -> int:
    path = args.programs.resolve()
    try:
        meta, progs = load_programs(path)
    except (ValueError, json.JSONDecodeError) as exc:
        print(f"refused: {exc}")
        return 1
    stop = args.stop_compared
    if stop is not None and stop < 1:
        print("refused: --stop-compared must be at least 1")
        return 1
    # Only a platform with no memory probe is refused here; a reading that fails now or later holds the
    # gate until one succeeds (Codex review, round 7).
    if args.min_free_mb < 0 or (args.min_free_mb and not args.rows and not memory_probe_supported()):
        print("refused: --min-free-mb must be at least 0, and needs Windows or Linux (/proc/meminfo)")
        return 1
    code_ids = {f: blob_id(ROOT / f) for f in CODE_FILES}
    versions = classifier = engines()  # the static tiers above came from this host's CadQuery API
    one = None
    container: dict[str, str] = {}
    out = _new_report_path(args.out, "program-replay", rows_beside=args.resume)
    if out is None:
        print("refused: --out must be a new .md file outside results/; its .jsonl must not exist (it must, "
              "with --resume)")
        return 1
    if not args.rows:
        try:
            held.enter_context(run_lock(out.with_suffix(".jsonl")))
        except RuntimeError as exc:
            print(f"refused: {exc}")
            return 1
        # Checked again under the lock: another controller may have written them since (Codex review, r4).
        if out.exists() or out.with_suffix(".jsonl").exists() != bool(args.resume):
            print("refused: the report or its rows changed before the run lock was taken")
            return 1
    if args.container and not args.rows:
        memory = container_memory(args.container_memory, args.jobs)
        if memory is None:
            print(f"refused: --container-memory over {TOTAL_MEMORY_MB} MB / --jobs {args.jobs} (ruling 4)")
            return 1
        rid = run_id(out.with_suffix(".jsonl"))
        try:
            remove_leftovers(rid)  # on a start and on a resume, before any container of this run starts
            image_id, versions = container_setup(args.container, memory, code_ids, rid)
            # Again after the setup container's seconds: a docker client orphaned by a killed controller may
            # have finished creating its container since the first sweep (Codex review, round 3).
            remove_leftovers(rid)
        except RuntimeError as exc:
            print(f"refused: {exc}")
            return 1
        container = {"image": image_id, "memory": memory}

        def one(p: Program) -> dict[str, Any]:
            return replay_container(p, image_id, memory, code_ids, rid)
    elif args.rows:
        versions = {}  # a re-render takes the engines from the rows' provenance (host or container)
    provenance = {"programs": hashlib.sha256(path.read_bytes()).hexdigest(), "meta": meta,
                  "code": code_ids, "levels": list(LEVELS), "engines": versions, "classifier": classifier,
                  "stop": stop, "jobs": args.jobs, **({"container": container} if container else {})}
    label = f"{path.name} sha256 {provenance['programs'][:16]}"
    adjudication = json.loads(args.adjudication.read_text(encoding="utf-8")) if args.adjudication else {}
    t0 = time.perf_counter()
    rows_file = args.rows or (out.with_suffix(".jsonl") if args.resume else None)
    done: dict[int, dict[str, Any]] = {}
    starts: Counter[int] = Counter()
    jobs = args.jobs
    if rows_file is not None:
        try:
            prov, done, starts, digest = read_rows(rows_file)
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"refused: {exc}")
            return 1
        free = ("jobs", "engines", "container")  # a re-render runs nothing: these come from the rows
        same = prov == provenance if args.resume else (
            {k: v for k, v in prov.items() if k not in free} == {k: v for k, v in provenance.items() if k not in free})
        if args.rows:
            provenance = prov
        if not same:
            print("refused: the rows come from another list, decision code, levels, engines, stop"
                  + (" or jobs" if args.resume else ""))
            return 1
        if any(i >= len(progs) or r.get("pid") != progs[i].pid for i, r in done.items()):
            print("refused: the rows do not match the list (program ids by position)")
            return 1
        jobs = int(prov.get("jobs", jobs))
    if args.rows:
        h = 0
        while h in done:
            h += 1
        cut = stop_prefix([done[i]["outcome"] for i in range(h)], stop)
        reached = stop is not None and sum(done[i]["outcome"] in COMPARED for i in range(cut)) >= stop
        if not reached and h < len(progs):
            print(f"refused: the rows stop at list index {h} before the stopping rule is met (resume the run)")
            return 1
        rows, past = [done[i] for i in range(cut)], len(done) - cut
        label += f"; rows {args.rows.name} sha256 {digest[:16]}"
    else:
        sidecar = out.with_suffix(".jsonl")
        out.parent.mkdir(parents=True, exist_ok=True)
        with sidecar.open("a", encoding="utf-8", newline="\n") as fh:
            if not args.resume:
                fh.write(json.dumps({"provenance": provenance}) + "\n")

            def sink(i: int, row: dict[str, Any]) -> None:  # one line per finished program, as it finishes
                fh.write(json.dumps({"i": i, **row}) + "\n")
                fh.flush()

            def started(i: int) -> None:  # logged before the program starts (ruling 5)
                starts[i] += 1
                fh.write(json.dumps({"i": i, "start": progs[i].pid}) + "\n")
                fh.flush()

            for i, row in resume_plan(progs, done, starts).items():
                done[i] = row
                sink(i, row)
            room = memory_gate(args.min_free_mb, say=lambda m: print(m, flush=True)) if args.min_free_mb else None
            rows, past = run_ordered(progs, jobs, stop, done=done, sink=sink, on_start=started, one=one,
                                     room=room)
        label += f"; rows {sidecar.name} sha256 {hashlib.sha256(sidecar.read_bytes()).hexdigest()[:16]}"
    label += "; " + ", ".join(f"{m} {v}" for m, v in provenance.get("engines", {}).items())
    if provenance.get("container"):
        label += f"; one container per program, image {provenance['container']['image'][:19]}"
    reached = stop is not None and sum(r["outcome"] in COMPARED for r in rows) >= stop
    restarted = [progs[i].pid for i, n in sorted(starts.items()) if n >= 2 and i < len(progs)]
    intro = list_intro(meta, label, stop, len(rows), past, len(progs), jobs, reached, restarted)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        f.write(render(rows, progs, label, Counter(), adjudication, intro=intro))
    print(" ".join(f"{k}: {v}" for k, v in Counter(r["outcome"] for r in rows).items()),
          f"({len(rows)} programs in the report, {past} past the stop, {time.perf_counter() - t0:.0f} s)")
    print(f"report: {out}")
    return 0


def main_export(args: argparse.Namespace, heldout: Path) -> int:
    """Write the lowest-id programs of one split of the frozen held-out list as a program list. Checks the
    answer files' blob ids (not the decision code's: exporting decides nothing)."""
    out = args.export_programs.resolve()
    if out.exists() or out.is_relative_to(ROOT / "results") or args.limit < 1:
        print("refused: --export-programs must be a new file outside results/, --limit at least 1")
        return 1
    record = json.loads(heldout.read_text(encoding="utf-8"))
    rel = heldout.relative_to(ROOT).as_posix() if heldout.is_relative_to(ROOT) else str(heldout)
    problems = check_manifest(record, rel) or check_frozen({**record, "code": {}})
    if problems:
        print("refused: the frozen held-out list or its answer files changed")
        for p in problems:
            print(" -", p)
        return 1
    files = [f for f in frozen_files(record) if f[1]["split"] == args.split]
    progs, _ = programs(ROOT, files)
    meta = {"population": f"the {args.limit} lowest-id distinct programs of the {args.split} saved answers in "
                          f"{rel} (container smoke test; not a measurement)", "credit": ""}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(program_lines(progs, args.limit, meta), encoding="utf-8", newline="\n")
    print(f"wrote {min(args.limit, len(progs))} of {len(progs)} {args.split} programs: {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--worker", choices=("occt", "shim"), help=argparse.SUPPRESS)
    ap.add_argument("--freeze", action="store_true", help="write the held-out list (once; refuses to overwrite)")
    ap.add_argument("--heldout", type=Path, default=HELDOUT, help="frozen held-out list")
    ap.add_argument("--out", type=Path, help="markdown path (default: a new temporary folder)")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--rows", type=Path, help="re-render saved rows (.jsonl) instead of running")
    ap.add_argument("--adjudication", type=Path,
                    help="JSON: program id -> {flag, verdict, truth, review} (ruling L2; flag = the flag id)")
    ap.add_argument("--programs", type=Path, help="replay a program list (.jsonl) instead of the saved answers")
    ap.add_argument("--stop-compared", type=int, help="program list: stop at the shortest prefix with N compared")
    ap.add_argument("--resume", action="store_true", help="program list: continue the rows beside --out")
    ap.add_argument("--min-free-mb", type=int, default=0,
                    help="program list: start no new program while free memory is under N MB (0: no gate)")
    ap.add_argument("--export-programs", type=Path, help="write a program list of held-out programs (smoke test)")
    ap.add_argument("--split", choices=("eval", "train"), default="eval", help="--export-programs: which split")
    ap.add_argument("--limit", type=int, default=10, help="--export-programs: how many (lowest ids)")
    ap.add_argument("--container", help="program list: run each program in a fresh container of this image")
    ap.add_argument("--container-memory", help="--container: each container's cap (default 8192 MB / --jobs)")
    ap.add_argument("--contained", action="store_true", help=argparse.SUPPRESS)  # inside a per-program container
    args = ap.parse_args(argv)
    if args.worker == "occt":
        occt_worker()
        return 0
    if args.worker == "shim":
        shim_worker()
        return 0
    if args.contained:
        sys.stdout.write(TAG + json.dumps(contained(json.loads(sys.stdin.readline()))) + "\n")
        sys.stdout.flush()
        return 0
    if args.programs:
        return main_list(args)
    heldout = args.heldout.resolve()
    if args.export_programs:
        return main_export(args, heldout)
    if args.freeze:
        if heldout.exists():
            print(f"refused: {heldout} exists; a frozen list is never rewritten")
            return 1
        record = freeze()
        heldout.parent.mkdir(parents=True, exist_ok=True)
        with heldout.open("w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(record, indent=1) + "\n")
        print(f"froze {len(record['files'])} files, {record['answers']} answers: {heldout}")
        return 0
    record = json.loads(heldout.read_text(encoding="utf-8"))
    rel = heldout.relative_to(ROOT).as_posix() if heldout.is_relative_to(ROOT) else str(heldout)
    problems = check_manifest(record, rel)
    problems = problems or check_frozen(record)
    if problems:
        print("refused: the frozen held-out list or the decision code changed")
        for p in problems:
            print(" -", p)
        return 1
    from importlib.metadata import version

    engines = {m: version(m) for m in ("cadquery", "cadquery-ocp", "manifold3d")}
    provenance = {"list": git_blobs([rel])[rel], "code": record["code"], "levels": list(LEVELS), "engines": engines}
    label = f"{rel}, blob {provenance['list'][:12]}; " + ", ".join(f"{m} {v}" for m, v in engines.items())
    out = args.out or Path(tempfile.mkdtemp(prefix="answer-replay-")) / "answer-replay.md"
    sidecar = out.with_suffix(".jsonl")
    if out.suffix != ".md" or out.exists() or (sidecar.exists() and not args.rows) or (
            out.resolve().is_relative_to(ROOT / "results")):
        print(f"refused: --out must be a new .md file outside results/ (and {sidecar.name} must not exist)")
        return 1
    adjudication = json.loads(args.adjudication.read_text(encoding="utf-8")) if args.adjudication else {}
    progs, skipped = programs(ROOT, frozen_files(record))
    progs.sort(key=lambda p: p.pid)
    t0 = time.perf_counter()
    if args.rows:
        raw = args.rows.read_bytes()
        rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
        head = rows.pop(0) if rows and "provenance" in rows[0] else {}
        if head.get("provenance") != provenance:
            print("refused: the rows were produced by another list, decision code, levels or engine versions")
            return 1
        want = {p.pid: len(p.answers) for p in progs}
        got = {r["pid"]: r["answers"] for r in rows}
        if len(got) != len(rows) or got != want:
            print("refused: the rows do not match the frozen list (programs or answer counts differ)")
            return 1
        label += f"; rows {args.rows.name} sha256 {hashlib.sha256(raw).hexdigest()[:16]}"
    else:
        static = [{"pid": p.pid, "tier": p.tier, "answers": len(p.answers), "outcome": "refused",
                   "why": f"static: {p.why}"} for p in progs if p.tier == "refused"]
        rows = static + run([p for p in progs if p.tier != "refused"], args.jobs)
    out.parent.mkdir(parents=True, exist_ok=True)
    if not args.rows:
        data = "".join(json.dumps(r) + "\n" for r in [{"provenance": provenance}, *rows]).encode("utf-8")
        sidecar.write_bytes(data)
        label += f"; rows {sidecar.name} sha256 {hashlib.sha256(data).hexdigest()[:16]}"
    with out.open("w", encoding="utf-8", newline="\n") as f:
        f.write(render(rows, progs, label, skipped, adjudication))
    print(" ".join(f"{k}: {v}" for k, v in Counter(r["outcome"] for r in rows).items()),
          f"({len(rows)} programs, {time.perf_counter() - t0:.0f} s)")
    print(f"report: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
