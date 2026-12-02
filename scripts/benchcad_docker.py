"""Build and run the BenchCAD replay container (ruling D14; record docs/experiments/benchcad-replay-sample.md).

The lockdown lives in the `docker run` flags, so they are written once here and checked by
scripts/test_benchcad_docker.py: no network, read-only root filesystem, a 1 GB /tmp, memory capped at
8 GB with swap capped at the same 8 GB (no swap beyond the cap), a process limit, every capability dropped,
no privilege gain. The data goes in read-only; the only writable mount is the output folder, which must
lie outside the repository (as must the data: dataset files are never committed).

Without --execute the command is printed, not run. Run nothing until Bilal says go: lane 2's heavy job
must not overlap (ruling D14.4; the handoff of 2 December 2026).

    python scripts/benchcad_docker.py build
    python scripts/answer_replay.py --export-programs DEV10.jsonl --split eval --limit 10
    python scripts/benchcad_docker.py smoke --programs DEV10.jsonl --out OUT_DIR       # 10 dev programs
    python scripts/benchcad_sample.py --download DATA_DIR                             # host, network
    python scripts/benchcad_docker.py run --data DATA_DIR --out OUT_DIR [--resume]     # the BenchCAD walk

Add --execute to any of them to run the printed command. The walk writes OUT_DIR/benchcad-replay.md and,
as programs finish, OUT_DIR/benchcad-replay.jsonl; after a crash, --resume continues that file.
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = "cad-spec-benchcad"
DOCKERFILE = "Dockerfile.benchcad"
STOP = 3688  # compared programs: the record's amendment of 2 December 2026
JOBS = 2  # programs at a time: two worker processes each, inside the 8 GB cap
LOCKDOWN = ("--network", "none", "--read-only", "--tmpfs", "/tmp:rw,size=1g,mode=1777", "--memory", "8g",
            "--memory-swap", "8g", "--pids-limit", "1024", "--cap-drop", "ALL", "--security-opt",
            "no-new-privileges")


def _overlap(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _outside_repo(path: Path, what: str) -> Path:
    """The folder, refused when it overlaps the repository (inside it, or holding it: a writable /out over
    the repository's parent would expose the sealed splits; Codex review of this PR)."""
    p = path.resolve()
    if _overlap(p, ROOT):
        raise ValueError(f"{what} {p} overlaps the repository; use a folder apart from it")
    return p


def _user() -> list[str]:
    """On POSIX the container runs as the caller, so the output folder the caller owns is writable inside it
    (the image's own user, uid 10001, usually cannot write there; Codex review). Docker Desktop on Windows
    maps bind mounts for any user."""
    import os

    return ["--user", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []


def _bind(source: Path, target: str, readonly: bool) -> list[str]:
    return ["--mount", f"type=bind,source={source},target={target}" + (",readonly" if readonly else "")]


def command(kind: str, data: Path | None = None, out: Path | None = None, programs: Path | None = None,
            jobs: int = JOBS, resume: bool = False) -> list[str]:
    """The docker argv for `build`, `smoke` (a program list, e.g. 10 dev programs) or `run` (the BenchCAD
    walk). Raises ValueError for a missing or misplaced folder."""
    if kind == "build":
        return ["docker", "build", "-f", str(ROOT / DOCKERFILE), "-t", IMAGE, str(ROOT)]
    if out is None:
        raise ValueError("--out is required")
    out = _outside_repo(out, "--out")
    mounts = _bind(out, "/out", readonly=False)
    replay = ["python", "scripts/answer_replay.py", "--jobs", str(jobs)]
    if kind == "smoke":
        if programs is None:
            raise ValueError("smoke needs --programs (python scripts/answer_replay.py --export-programs ...)")
        mounts += _bind(programs.resolve(), "/in/programs.jsonl", readonly=True)
        inner = [*replay, "--programs", "/in/programs.jsonl", "--out", "/out/smoke.md"]
    elif kind == "run":
        if data is None:
            raise ValueError("run needs --data (python scripts/benchcad_sample.py --download DATA_DIR)")
        data = _outside_repo(data, "--data")
        if _overlap(out, data):
            raise ValueError("--out and --data overlap: the shards would be writable through /out")
        mounts += _bind(data, "/data", readonly=True)
        walk = [*replay, "--programs", "/tmp/programs.jsonl", "--stop-compared", str(STOP),
                "--out", "/out/benchcad-replay.md", *(["--resume"] if resume else [])]
        prep = ["python", "scripts/benchcad_sample.py", "--programs", "/tmp/programs.jsonl", "--data", "/data"]
        inner = ["sh", "-c", f"{shlex.join(prep)} && {shlex.join(walk)}"]
    else:
        raise ValueError(f"unknown command {kind!r}")
    return ["docker", "run", "--rm", *LOCKDOWN, *_user(), *mounts, IMAGE, *inner]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=("build", "smoke", "run"))
    ap.add_argument("--data", type=Path, help="run: folder with the shards (mounted read-only)")
    ap.add_argument("--out", type=Path, help="smoke, run: output folder outside the repository (writable)")
    ap.add_argument("--programs", type=Path, help="smoke: program list (mounted read-only)")
    ap.add_argument("--jobs", type=int, default=JOBS)
    ap.add_argument("--resume", action="store_true", help="run: continue OUT/benchcad-replay.jsonl")
    ap.add_argument("--execute", action="store_true", help="run the command (only after Bilal's go)")
    a = ap.parse_args(argv)
    try:
        cmd = command(a.kind, a.data, a.out, a.programs, a.jobs, a.resume)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(shlex.join(cmd))
    if not a.execute:
        return 0
    if a.out is not None:  # a bind mount needs an existing source; on Linux uid 10001 must be able to write it
        a.out.mkdir(parents=True, exist_ok=True)
    return subprocess.run(cmd).returncode


if __name__ == "__main__":
    sys.exit(main())
