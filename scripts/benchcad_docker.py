"""Build the BenchCAD replay image and drive the replay with one fresh container per program
(ruling D14; record docs/experiments/benchcad-replay-sample.md and its amendment of 3 December 2026).

Ruling 6 on PR #51 (Bilal, 3 December 2026): the controller (answer_replay.py: the walk, the comparison,
the rows file, the report) runs on the host, and every program runs in its own fresh container that gets
only that program's code on stdin. A container has no mount at all, so no program can reach the rows
file, the shards or another program. The lockdown flags are written once here and checked by
scripts/test_benchcad_docker.py: no network, read-only root filesystem, a 512 MB /tmp, memory capped with
swap capped at the same value, a process limit, every capability dropped, no privilege gain. With
--jobs 2 each container gets 4 GB, so the replay stays within 8 GB (ruling 4).

Without --execute the commands are printed, not run. Run nothing until Bilal says go (ruling 1: after
lane 2's regression).

    python scripts/benchcad_docker.py build
    python scripts/answer_replay.py --export-programs DEV10.jsonl --split eval --limit 10
    python scripts/benchcad_docker.py smoke --programs DEV10.jsonl --out OUT_DIR   # host run, container run
    python scripts/benchcad_docker.py smoke-summary --out OUT_DIR                  # outcomes and extra time
    python scripts/benchcad_sample.py --download DATA_DIR                          # host, network
    python scripts/benchcad_docker.py run --data DATA_DIR --out OUT_DIR [--resume]  # the BenchCAD walk
    python scripts/benchcad_docker.py run --data DATA_DIR --out OUT_DIR --jobs 1 --positions 3988-5987  # a cut

Add --execute to build, smoke or run to run the printed commands in order. The smoke test passes when
every program has the same outcome on the host and in its container; the summary also gives the extra
wall time per program that the container costs (ruling 6).
"""

from __future__ import annotations

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "cad-spec-benchcad"
DOCKERFILE = "Dockerfile.benchcad"
STOP = 3688  # compared programs: the record's amendment of 2 December 2026
JOBS = 2  # programs at a time (ruling 4)
TOTAL_MEMORY_MB = 8192  # all containers together (ruling D14 as changed 2 December 2026; ruling 4)
MIN_FREE_MB = 3072  # the walk starts no new program while the host has less free memory (Bilal, 3 Dec 2026)


def lockdown(memory: str) -> list[str]:
    return ["--network", "none", "--read-only", "--tmpfs", "/tmp:rw,size=512m,mode=1777", "--memory", memory,
            "--memory-swap", memory, "--pids-limit", "512", "--cap-drop", "ALL", "--security-opt",
            "no-new-privileges"]


def container_memory(jobs: int) -> str:
    """Each container's cap, so that `jobs` containers at once stay within TOTAL_MEMORY_MB."""
    return f"{TOTAL_MEMORY_MB // max(1, jobs)}m"


RUN_LABEL = "cad-spec.run"  # every container of a run carries its run id (record amendment, 3 Dec, 2nd part)


def contained_command(image: str, name: str, memory: str, run_id: str, limit_s: int) -> list[str]:
    """The docker argv for one program: stdin open for its code, no mounts, removed when it exits, labelled
    with the run id, and killed from inside after `limit_s` seconds even if the controller died (Codex review
    of PR #51, round 2, item 4). `timeout` is the container's first process, so when it ends the container
    ends with every worker in it (the workers run in their own sessions)."""
    return ["docker", "run", "--rm", "-i", "--name", name, "--label", f"{RUN_LABEL}={run_id}", *lockdown(memory),
            image, "timeout", "--signal=KILL", str(limit_s), "python", "scripts/answer_replay.py", "--contained"]


def _overlap(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _apart(path: Path, what: str) -> Path:
    """The folder, refused when it overlaps the repository (dataset files and outputs are never committed,
    and nothing here may write into the checkout)."""
    p = path.resolve()
    if _overlap(p, ROOT):
        raise ValueError(f"{what} {p} overlaps the repository; use a folder apart from it")
    return p


SMOKE_MARK = "container smoke test"  # in the meta population answer_replay --export-programs writes


def _smoke_list(programs: Path) -> None:
    """The smoke test runs its list on the host too, so it takes only a dev export of the frozen held-out
    list (programs that already ran here when the scorer built them), never a BenchCAD list (Codex review of
    PR #51, round 2: third-party programs run only in their containers)."""
    with programs.open(encoding="utf-8") as f:
        first = f.readline()
    try:
        meta = json.loads(first).get("meta", {})
    except (json.JSONDecodeError, AttributeError):
        meta = {}
    if not isinstance(meta, dict) or SMOKE_MARK not in str(meta.get("population", "")) or meta.get("credit"):
        raise ValueError(f"{programs.name} is not a dev export (answer_replay.py --export-programs)")


def _list_positions(programs: Path) -> Any:
    """The `positions` of a built program list's meta line (None for a list of the whole order)."""
    with programs.open(encoding="utf-8") as f:
        first = f.readline()
    try:
        meta = json.loads(first).get("meta", {})
    except (json.JSONDecodeError, AttributeError):
        meta = {}
    return meta.get("positions") if isinstance(meta, dict) else None


def _check_cut(programs: Path, positions: tuple[int, int]) -> None:
    """A built cut list is reused only when its programs are exactly lines first to last of the frozen order
    file, in order (Codex r1: a list cut short by a crash would end the walk early)."""
    import benchcad_sample

    first, last = positions
    want = benchcad_sample.ORDER_FILE.read_text(encoding="utf-8").splitlines()[first - 1:last]
    with programs.open(encoding="utf-8") as f:
        f.readline()
        got = [json.loads(line).get("id") for line in f if line.strip()]
    if got != want or len(want) != last - first + 1:
        raise ValueError(f"{programs} does not hold positions {first} to {last} of the frozen order; "
                         "build it again in a new folder")


def commands(kind: str, data: Path | None = None, out: Path | None = None, programs: Path | None = None,
             jobs: int = JOBS, resume: bool = False, positions: tuple[int, int] | None = None) -> list[list[str]]:
    """The host commands, in order, for `build`, `smoke` (a program list on the host, then in one container
    per program) or `run` (the BenchCAD walk). Raises ValueError for a missing or misplaced folder.
    `positions` (first, last) walks only that part of the frozen order, to the end of the list, with no stop
    on compared programs (record amendment of 11 December 2026); a list already built must hold that range."""
    py = sys.executable
    if kind == "build":
        return [["docker", "build", "-f", str(ROOT / DOCKERFILE), "-t", IMAGE, str(ROOT)]]
    if out is None:
        raise ValueError("--out is required")
    out = _apart(out, "--out")
    replay = [py, str(ROOT / "scripts" / "answer_replay.py"), "--jobs", str(jobs)]
    boxed = ["--container", IMAGE, "--container-memory", container_memory(jobs)]
    if kind == "smoke":
        if programs is None:
            raise ValueError("smoke needs --programs (python scripts/answer_replay.py --export-programs ...)")
        _smoke_list(programs)
        lst = str(programs.resolve())
        return [[*replay, "--programs", lst, "--out", str(out / "smoke-host.md")],
                [*replay, *boxed, "--programs", lst, "--out", str(out / "smoke-container.md")]]
    if kind == "run":
        if data is None:
            raise ValueError("run needs --data (python scripts/benchcad_sample.py --download DATA_DIR)")
        data = _apart(data, "--data")
        if _overlap(out, data):
            raise ValueError("--out and --data overlap; keep the shards apart from the outputs")
        lst = str(out / "programs.jsonl")
        cut = ["--positions", f"{positions[0]}-{positions[1]}"] if positions else []
        prep = [py, str(ROOT / "scripts" / "benchcad_sample.py"), "--programs", lst, "--data", str(data), *cut]
        stop = [] if positions else ["--stop-compared", str(STOP)]
        walk = [*replay, *boxed, "--programs", lst, *stop, "--min-free-mb", str(MIN_FREE_MB),
                "--out", str(out / "benchcad-replay.md"), *(["--resume"] if resume else [])]
        if Path(lst).exists() and _list_positions(Path(lst)) != (list(positions) if positions else None):
            raise ValueError(f"{lst} holds positions {_list_positions(Path(lst))}, not the ones asked for")
        if Path(lst).exists() and positions:
            _check_cut(Path(lst), positions)
        # A resume, or a run whose list was built but which stopped before its first row (Codex review,
        # round 2), reuses the list; answer_replay checks it against the rows' provenance on a resume.
        return [walk] if resume or Path(lst).exists() else [prep, walk]
    raise ValueError(f"unknown command {kind!r}")


def smoke_summary(host_rows: Path, container_rows: Path) -> tuple[str, bool]:
    """The smoke test's verdict: every program's outcome in its container equals its outcome on the host;
    and the extra wall time per program the container costs (mean over programs that ran in workers)."""
    import answer_replay as ar

    host_prov, host, _, _ = ar.read_rows(host_rows)
    box_prov, boxed, _, _ = ar.read_rows(container_rows)
    if host_prov.get("programs") != box_prov.get("programs") or any(
            (host.get(i) or {}).get("pid") != (boxed.get(i) or {}).get("pid") for i in set(host) & set(boxed)):
        return "# BenchCAD container smoke test\n\nFAIL: the two runs come from different program lists.\n", False
    ids = sorted(set(host) | set(boxed))
    differ = [i for i in ids if (host.get(i) or {}).get("outcome") != (boxed.get(i) or {}).get("outcome")]
    timed = [i for i in ids if isinstance((host.get(i) or {}).get("wall_seconds"), int | float)
             and isinstance((boxed.get(i) or {}).get("wall_seconds"), int | float)]
    lines = ["# BenchCAD container smoke test", "",
             f"Programs: {len(ids)}; same outcome on the host and in the container: {len(ids) - len(differ)}."]
    for i in differ:
        h, b = host.get(i) or {}, boxed.get(i) or {}
        lines.append(f"- differs: `{h.get('pid') or b.get('pid')}` host {h.get('outcome')!r}, "
                     f"container {b.get('outcome')!r} ({b.get('why', '')})")
    if timed:
        extra = [boxed[i]["wall_seconds"] - host[i]["wall_seconds"] for i in timed]
        lines.append(f"Extra wall time per program in a container: mean {sum(extra) / len(extra):.2f} s, "
                     f"min {min(extra):.2f} s, max {max(extra):.2f} s (over {len(timed)} programs).")
    ok = bool(ids) and not differ
    lines += ["", "PASS" if ok else "FAIL", ""]
    return "\n".join(lines), ok


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=("build", "smoke", "smoke-summary", "run"))
    ap.add_argument("--data", type=Path, help="run: folder with the shards (read on the host only)")
    ap.add_argument("--out", type=Path, help="smoke, smoke-summary, run: output folder apart from the repository")
    ap.add_argument("--programs", type=Path, help="smoke: program list")
    ap.add_argument("--jobs", type=int, default=JOBS)
    ap.add_argument("--resume", action="store_true", help="run: continue OUT/benchcad-replay.jsonl")
    ap.add_argument("--positions", help="run: walk only positions FIRST-LAST of the frozen order (1-based)")
    ap.add_argument("--execute", action="store_true", help="run the commands (only after Bilal's go)")
    a = ap.parse_args(argv)
    if a.kind == "smoke-summary":
        if a.out is None:
            print("refused: --out is required", file=sys.stderr)
            return 1
        text, ok = smoke_summary(a.out / "smoke-host.jsonl", a.out / "smoke-container.jsonl")
        (a.out / "smoke-summary.md").write_text(text, encoding="utf-8", newline="\n")
        print(text)
        return 0 if ok else 1
    try:
        cut = None
        if a.positions is not None:
            import benchcad_sample

            cut = benchcad_sample.parse_positions(a.positions)
        cmds = commands(a.kind, a.data, a.out, a.programs, a.jobs, a.resume, cut)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    for cmd in cmds:
        print(shlex.join(cmd))
    if not a.execute:
        return 0
    if a.out is not None:
        a.out.mkdir(parents=True, exist_ok=True)
    for cmd in cmds:
        code: Any = subprocess.run(cmd).returncode
        if code:
            return int(code)
    return 0


if __name__ == "__main__":
    sys.exit(main())
