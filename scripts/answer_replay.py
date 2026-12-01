"""Saved-answer replay of the dual-engine check: does manifold3d agree with OCCT on real cad-spec answers?

Design note docs/design/trust-check.md, section 9 and ruling D9: a dual-engine disagreement is logged only,
until zero false flags are confirmed on held-out data. This script is that measurement. It changes no
verdict, no reward and no recorded result: it reads saved answers and writes a report to a temporary
folder (or --out).

For every distinct program among the saved answers of the dev ("eval") and train splits (CLAUDE.md rule 2:
test and replication files are skipped past their meta line), two worker processes run the same code:

- OCCT: real CadQuery, as the scorer runs it (`cad_spec.measure._exec_result`, `_result_topods`), with
  `Shape._bool_op` wrapped to record every boolean call (kind, argument volume, result volume, solid count);
- the shim: `scripts/cq_shim.py` installed as `cadquery`, at the three meshing levels of the probe.

The comparison rule is the probe's, unchanged (scripts/dual_engine_probe.py, section 9.1): Richardson
extrapolation over 256, 512 and 1024 segments, tolerance 3 E + 1e-9 x volume, refusal when the observed
convergence ratio is below 2 or the twin's topology or selections change between levels. Per ruling D10
the deciding quantities are the volume change of each paired boolean call, the delivered volume, and the
solid counts; the Euler characteristic and cavities are recorded only. Calls are paired by order and
kind; if the two call lists differ, the per-call comparison is refused and the delivered shape is still
compared. A refusal is never counted as agreement.

    python scripts/answer_replay.py --set tune               # report to a new temporary folder
    python scripts/answer_replay.py --set holdout --out FILE.md --jobs 8

Which programs are in "tune" and "holdout" (a hash of the code text) and how flags are counted are open
rulings (.workshop/DECISIONS.md, L1 to L3); see `bucket` and `render`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import queue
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
HOLDOUT_BUCKETS = 5     # pending ruling L1: one bucket in five is the tune set


# --------------------------------------------------------------------------
# Answers and programs
# --------------------------------------------------------------------------

@dataclass
class Program:
    code: str
    tier: str
    answers: list[dict[str, Any]] = field(default_factory=list)

    @property
    def pid(self) -> str:
        return hashlib.sha256(self.code.encode("utf-8")).hexdigest()[:16]


def bucket(code: str) -> str:
    """Pending ruling L1: "tune" for one hash bucket in HOLDOUT_BUCKETS, else "holdout"."""
    h = int(hashlib.sha256(code.encode("utf-8")).hexdigest()[:8], 16)
    return "tune" if h % HOLDOUT_BUCKETS == 0 else "holdout"


def programs(root: Path = ROOT) -> tuple[list[Program], Counter[str]]:
    """Distinct programs of the built dev and train answers, each answer once (as shim_coverage counts)."""
    import shim_coverage as sc

    api = sc.cadquery_names()
    seen: set[tuple[str, ...]] = set()
    by_code: dict[str, Program] = {}
    skipped: Counter[str] = Counter()
    files = sorted(sc.answer_files(root), key=lambda f: "rescored" in f[0].parts)
    for path, meta in files:
        for r in sc.answers(path):
            key = sc.answer_key(r)
            if key in seen:
                skipped["re-scored copy"] += 1
                continue
            seen.add(key)
            if not sc.built(r):
                skipped["did not build in the scorer"] += 1
                continue
            code = sc.code_of(str(r.get("completion") or ""))
            prog = by_code.get(code)
            if prog is None:
                tier, _ = sc.classify(code, api)
                prog = by_code[code] = Program(code, tier)
            prog.answers.append({"split": meta.get("split", ""), "provider": meta.get("provider", ""),
                                 "file": path.relative_to(root).as_posix(), "key": list(key),
                                 "reward": r.get("reward"), "tier": r.get("tier"), "spec_id": r.get("spec_id")})
    return list(by_code.values()), skipped


# --------------------------------------------------------------------------
# Workers (one process per engine; one JSON line in, one tagged JSON line out)
# --------------------------------------------------------------------------

def _quiet_crash_dialogs() -> None:
    if os.name == "nt":
        import ctypes

        k = ctypes.windll.kernel32
        k.SetErrorMode(k.GetErrorMode() | 0x0001 | 0x0002)


def occt_worker() -> None:
    _quiet_crash_dialogs()
    import io

    import cadquery as cq
    from cad_spec.measure import _exec_result, _result_topods
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    shapes = cq.occ_impl.shapes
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
        r = orig_bool(self, args, tools, op, parallel)
        log.append({"kind": names.get(type(op).__name__, type(op).__name__), "va": va,
                    "vr": volume(r.wrapped), "solids": count(r.wrapped, TopAbs_SOLID)})
        return r

    shapes.Shape._bool_op = bool_op
    orig_dprism = shapes.Mixin3D.dprism

    def dprism(self: Any, *a: Any, **k: Any) -> Any:
        log.append({"kind": "dprism"})
        return orig_dprism(self, *a, **k)

    shapes.Mixin3D.dprism = dprism
    out = sys.stdout
    for line in sys.stdin:
        job = json.loads(line)
        log.clear()
        t0 = time.perf_counter()
        rec: dict[str, Any] = {"id": job["id"]}
        sys.stdout = io.StringIO()
        try:
            s = _result_topods(_exec_result(job["code"]))
            rec.update({"ok": True, "volume": volume(s), "solids": count(s, TopAbs_SOLID),
                        "shells": count(s, TopAbs_SHELL)})
        except BaseException as exc:
            rec.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]})
        finally:
            sys.stdout = out
        # dprism logs once per call it makes, including CadQuery's own wire-to-face re-dispatch.
        rec["calls"] = [c for i, c in enumerate(log) if not (c["kind"] == "dprism" and i and
                                                               log[i - 1]["kind"] == "dprism")]
        rec["seconds"] = time.perf_counter() - t0
        out.write(TAG + json.dumps(rec) + "\n")
        out.flush()


def shim_worker() -> None:
    _quiet_crash_dialogs()
    import io
    import types

    import cq_shim
    from dual_engine_probe import mtopo

    sys.modules["cadquery"] = cq_shim  # type: ignore[assignment]
    blocked = types.ModuleType("OCP")

    def no_ocp(name: str) -> Any:
        raise cq_shim.NotSupported("OCP")

    blocked.__getattr__ = no_ocp  # type: ignore[method-assign]
    sys.modules["OCP"] = blocked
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
                res = ns.get("result")
                items = res.vals() if isinstance(res, cq_shim.Workplane) else [res]
                solids = [o for o in items if isinstance(o, cq_shim.Solid)]
                if not solids or any(isinstance(o, cq_shim.Shape) and not isinstance(o, cq_shim.Solid)
                                     for o in items):
                    raise cq_shim.NotSupported("delivered shape is not solids only")
                parts = [p for s in solids for p in s.parts]
                m = parts[0] if len(parts) == 1 else cq_shim._mf().Manifold.compose(parts)
                s_, c_, e_ = mtopo(m)
                lev.update({"ok": True, "volume": float(sum(p.volume() for p in parts)), "solids": s_,
                            "cavities": c_, "euler": e_})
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


class Worker:
    """A persistent child process; a job that exceeds its timeout kills and restarts the child."""

    def __init__(self, engine: str) -> None:
        self.engine = engine
        self.proc: subprocess.Popen[str] | None = None
        self.lines: queue.Queue[str | None] = queue.Queue()

    def _start(self) -> None:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8",
               "PYTHONPATH": os.pathsep.join([str(ROOT / "environments" / "cad_spec"), str(ROOT / "scripts")])}
        self.proc = subprocess.Popen([sys.executable, __file__, "--worker", self.engine], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                     encoding="utf-8", env=env, cwd=tempfile.gettempdir())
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
            self.proc.kill()
            self.proc.wait()
            self.proc = None


# --------------------------------------------------------------------------
# Comparison (the probe's rule)
# --------------------------------------------------------------------------

def compare(occt: dict[str, Any], shim: dict[str, Any]) -> dict[str, Any]:
    """Outcome of one program: agree, flag, or a refusal / failure with its reason."""
    from dual_engine_probe import Quantity

    if occt.get("harness") or shim.get("harness"):
        return {"outcome": "harness", "why": occt.get("harness") or shim.get("harness")}
    if not occt.get("ok"):
        return {"outcome": "occt failed", "why": occt.get("error")}
    levels = shim.get("levels", [])
    bad = next((lv for lv in levels if not lv.get("ok")), None)
    if bad is not None:
        if "refused" in bad:
            return {"outcome": "refused", "why": f"shim: {bad['refused']}"}
        return {"outcome": "shim failed", "why": bad.get("error")}
    if len(levels) != 3:
        return {"outcome": "harness", "why": "missing levels"}
    if len({tuple(lv["selections"]) for lv in levels}) != 1:
        return {"outcome": "refused", "why": "selections change between levels"}
    if len({(lv["solids"], lv["cavities"]) for lv in levels}) != 1:
        return {"outcome": "refused", "why": "twin topology changes between levels"}
    quantities: list[tuple[str, Quantity]] = []
    vmax = max([occt["volume"], *[lv["volume"] for lv in levels]])
    quantities.append(("delivered volume", Quantity(occt["volume"], tuple(lv["volume"] for lv in levels),
                                                    1e-9 * vmax)))
    disagree: list[str] = []
    if occt["solids"] != levels[2]["solids"]:
        disagree.append(f"delivered solids {occt['solids']} vs {levels[2]['solids']}")
    oc, sc_ = occt.get("calls", []), [lv["calls"] for lv in levels]
    paired = (len({len(c) for c in sc_}) == 1 and len(oc) == len(sc_[0])
              and all(o["kind"] == s["kind"] for o, s in zip(oc, sc_[0], strict=True))
              and all(o["kind"] in ("cut", "fuse") and "unpaired" not in s for o, s in zip(oc, sc_[0], strict=True)))
    if paired:
        for i, o in enumerate(oc):
            per = [c[i] for c in sc_]
            big = max(o["va"], o["vr"], *[p["va"] for p in per], *[p["vr"] for p in per])
            quantities.append((f"call {i + 1} {o['kind']} volume change",
                               Quantity(o["vr"] - o["va"], tuple(p["vr"] - p["va"] for p in per), 1e-9 * big)))
            if len({p["solids"] for p in per}) != 1:
                return {"outcome": "refused", "why": f"twin solid count changes between levels at call {i + 1}"}
            if o["solids"] != per[2]["solids"]:
                disagree.append(f"call {i + 1} {o['kind']} solids {o['solids']} vs {per[2]['solids']}")
    for name, q in quantities:
        if not q.established:
            return {"outcome": "refused", "why": f"{name}: convergence ratio {q.ratio}"}
        if not q.agrees:
            disagree.append(f"{name}: OCCT {q.occt:.6f}, twin {q.ext:.6f} (E {q.err:.2e}, tol {q.tol:.2e})")
    return {"outcome": "flag" if disagree else "agree", "why": "; ".join(disagree), "paired": paired,
            "calls": len(oc) if paired else 0, "euler": levels[2]["euler"],
            "e_volume": quantities[0][1].err, "diff_volume": quantities[0][1].diff}


# --------------------------------------------------------------------------
# Interval (pending ruling L3: exact Clopper-Pearson)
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

def run(progs: list[Program], jobs: int, levels: tuple[int, ...] = LEVELS) -> list[dict[str, Any]]:
    from concurrent.futures import ThreadPoolExecutor

    pool: queue.Queue[tuple[Worker, Worker]] = queue.Queue()
    for _ in range(jobs):
        pool.put((Worker("occt"), Worker("shim")))

    def one(p: Program) -> dict[str, Any]:
        wo, ws = pool.get()
        try:
            occt = wo.run({"id": p.pid, "code": p.code})
            shim = ws.run({"id": p.pid, "code": p.code, "levels": list(levels)}) if occt.get("ok") else {}
        finally:
            pool.put((wo, ws))
        res = compare(occt, shim) if occt.get("ok") else {"outcome": "occt failed",
                                                          "why": occt.get("error") or occt.get("harness")}
        return {"pid": p.pid, "tier": p.tier, "answers": len(p.answers), **res,
                "occt_seconds": occt.get("seconds"), "shim_seconds": shim.get("seconds")}

    try:
        with ThreadPoolExecutor(jobs) as ex:
            return list(ex.map(one, progs))
    finally:
        while not pool.empty():
            for w in pool.get():
                w.close()


def render(rows: list[dict[str, Any]], progs: list[Program], label: str, skipped: Counter[str]) -> str:
    by_pid = {p.pid: p for p in progs}
    out = Counter(r["outcome"] for r in rows)
    compared = [r for r in rows if r["outcome"] in ("agree", "flag")]
    flags = [r for r in compared if r["outcome"] == "flag"]
    n_ans = sum(r["answers"] for r in compared)
    k_ans = sum(r["answers"] for r in flags)
    n_calls = sum(r.get("calls", 0) for r in compared)
    lines = [
        "# Dual-engine replay of saved answers",
        "",
        "Generated by `scripts/answer_replay.py` (design note `docs/design/trust-check.md`, section 9; ruling D9:",
        "log only). Saved answers of the dev and train splits that built in the scorer; each distinct program",
        f"run once by OCCT and by the manifold3d shim at {LEVELS} segments. Set: {label}.",
        "",
        "| Outcome | Programs | Answers |",
        "|---|---|---|",
    ]
    for name in ("agree", "flag", "refused", "shim failed", "occt failed", "harness"):
        rs = [r for r in rows if r["outcome"] == name]
        lines.append(f"| {name} | {len(rs)} | {sum(r['answers'] for r in rs)} |")
    lines += ["", "Flags among compared programs (exact Clopper-Pearson, 95%; pending ruling L3). Unadjudicated",
              "flags are counted as false flags (pending ruling L2), so the rate is an upper bound.", "",
              "| Unit | Flags | Compared | Rate | 95% interval |", "|---|---|---|---|---|"]
    for unit, k, n in (("distinct program", len(flags), len(compared)), ("answer", k_ans, n_ans)):
        lo, hi = clopper_pearson(k, n)
        rate = f"{k / n:.4f}" if n else "n/a"
        lines.append(f"| {unit} | {k} | {n} | {rate} | {lo:.4f} to {hi:.4f} |")
    lines += ["", f"Paired boolean calls compared: {n_calls}; programs with calls paired: "
              f"{sum(1 for r in compared if r.get('paired'))} of {len(compared)}.", ""]
    for name in ("flag", "refused", "shim failed", "occt failed", "harness"):
        rs = [r for r in rows if r["outcome"] == name]
        if not rs:
            continue
        lines += [f"## {name} ({len(rs)})", ""]
        if name == "flag":
            lines += ["| Program | Answers | First answer | What disagrees |", "|---|---|---|---|"]
            for r in rs:
                a = by_pid[r["pid"]].answers[0]
                lines.append(f"| `{r['pid']}` | {r['answers']} | {a['file']} {a['spec_id']} r{a['key'][3]} | "
                             f"{r['why']} |")
        else:
            reasons = Counter(str(r["why"])[:120] for r in rs)
            lines += ["| Reason | Programs |", "|---|---|"]
            lines += [f"| {why} | {n} |" for why, n in reasons.most_common(25)]
        lines.append("")
    lines += [f"Answers not replayed: {dict(skipped)}. Outcome counts: {dict(out)}.", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--worker", choices=("occt", "shim"), help=argparse.SUPPRESS)
    ap.add_argument("--set", choices=("tune", "holdout"), help="which hash bucket to run (ruling L1)")
    ap.add_argument("--out", type=Path, help="markdown path (default: a new temporary folder)")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="first N programs only (development)")
    args = ap.parse_args(argv)
    if args.worker == "occt":
        occt_worker()
        return 0
    if args.worker == "shim":
        shim_worker()
        return 0
    if args.set is None:
        ap.error("--set is required")
    progs, skipped = programs()
    static_refused = [p for p in progs if p.tier == "refused"]
    chosen = [p for p in progs if p.tier != "refused" and bucket(p.code) == args.set]
    chosen.sort(key=lambda p: p.pid)
    if args.limit:
        chosen = chosen[:args.limit]
    skipped["statically refused programs (all sets)"] = len(static_refused)
    t0 = time.perf_counter()
    rows = run(chosen, args.jobs)
    out = args.out or Path(tempfile.mkdtemp(prefix="answer-replay-")) / "answer-replay.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as f:
        f.write(render(rows, chosen, args.set, skipped))
    with out.with_suffix(".jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(" ".join(f"{k}: {v}" for k, v in Counter(r["outcome"] for r in rows).items()),
          f"({len(rows)} programs, {time.perf_counter() - t0:.0f} s)")
    print(f"report: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
