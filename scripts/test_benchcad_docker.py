"""Self-test for scripts/benchcad_docker.py and Dockerfile.benchcad, without Docker (nothing is built or run).

Expected values come from the record and the ruling, not from the code under test:
- the lockdown (ruling D14 as changed 2 December 2026: no network, data read-only, memory capped at 8 GB):
  `--network none`, `--read-only`, `--memory 8g` with `--memory-swap 8g` (no swap beyond the cap),
  `--cap-drop ALL`, `--security-opt no-new-privileges`, all before the image name;
- mounts: the data read-only at /data, the program list read-only at /in, the output folder the only
  writable mount; data and output inside the repository are refused;
- the walk stops at 3,688 compared programs (the record's amendment of 2 December 2026) and builds the
  program list offline from /data first; --resume reaches answer_replay;
- the image: every COPY source exists, is allowed by Dockerfile.benchcad.dockerignore, and none lies under
  results/; every decision file of answer_replay.CODE_FILES and the frozen order file are copied; the
  engines are pinned with ==;
- without --execute the command is printed and nothing is run.

    python scripts/test_benchcad_docker.py
"""

from __future__ import annotations

import fnmatch
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import answer_replay as ar
import benchcad_docker as bd

FAILURES: list[str] = []
ROOT = Path(__file__).resolve().parents[1]


def check(name: str, condition: bool, detail: Any = "") -> None:
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def pair(argv: list[str], flag: str, value: str) -> bool:
    return any(argv[i] == flag and argv[i + 1] == value for i in range(len(argv) - 1))


def mounts(argv: list[str]) -> list[str]:
    return [argv[i + 1] for i in range(len(argv) - 1) if argv[i] == "--mount"]


def test_run_command() -> None:
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as o:
        argv = bd.command("run", data=Path(d), out=Path(o))
        image = argv.index(bd.IMAGE)
        flags = argv[:image]
        for flag, value in (("--network", "none"), ("--memory", "8g"), ("--memory-swap", "8g"),
                            ("--cap-drop", "ALL"), ("--security-opt", "no-new-privileges")):
            check(f"run: {flag} {value} before the image", pair(flags, flag, value), flags)
        check("run: read-only root", "--read-only" in flags, flags)
        m = mounts(flags)
        data = [x for x in m if "target=/data" in x]
        check("run: data mounted read-only", len(data) == 1 and data[0].endswith(",readonly")
              and f"source={Path(d).resolve()}" in data[0], m)
        writable = [x for x in m if not x.endswith(",readonly")]
        check("run: the output folder is the only writable mount", len(writable) == 1 and "target=/out" in writable[0],
              m)
        inner = " ".join(argv[image + 1:])
        check("run: stops at 3,688 compared", "--stop-compared 3688" in inner, inner)
        check("run: program list built offline from /data first", inner.index("benchcad_sample.py --programs")
              < inner.index("answer_replay.py") and "--data /data" in inner, inner)
        check("run: no resume by default", "--resume" not in inner, inner)
        import os

        if hasattr(os, "getuid"):  # POSIX: the caller's uid, so the caller's output folder is writable
            check("run: as the caller on POSIX", pair(flags, "--user", f"{os.getuid()}:{os.getgid()}"), flags)
        check("run: resume reaches answer_replay", "--resume" in " ".join(bd.command("run", Path(d), Path(o),
                                                                                     resume=True)))


def test_smoke_and_build() -> None:
    with tempfile.TemporaryDirectory() as o:
        lst = Path(o) / "dev10.jsonl"
        argv = bd.command("smoke", out=Path(o) / "out", programs=lst)
        image = argv.index(bd.IMAGE)
        m = mounts(argv[:image])
        check("smoke: list mounted read-only", any("target=/in/programs.jsonl" in x and x.endswith(",readonly")
                                                   for x in m), m)
        check("smoke: no /data mount", not any("target=/data" in x for x in m), m)
        check("smoke: network none", pair(argv[:image], "--network", "none"), argv)
        check("smoke: replays the list", "/in/programs.jsonl" in argv[image + 1:], argv)
    build = bd.command("build")
    check("build: the BenchCAD Dockerfile, not the scoring sandbox",
          pair(build, "-f", str(ROOT / "Dockerfile.benchcad")) and pair(build, "-t", bd.IMAGE), build)


def test_refusals() -> None:
    with tempfile.TemporaryDirectory() as o:
        for name, kwargs in (("output inside the repo", {"data": Path(o), "out": ROOT / "tmp-out"}),
                             ("data inside the repo", {"data": ROOT / "data", "out": Path(o)}),
                             ("run without data", {"out": Path(o)}),
                             ("run without output", {"data": Path(o)}),
                             ("output holding the repo", {"data": Path(o), "out": ROOT.parent}),
                             ("output equal to the data", {"data": Path(o), "out": Path(o)}),
                             ("data inside the output", {"data": Path(o) / "shards", "out": Path(o)}),
                             ("output inside the data", {"data": Path(o), "out": Path(o) / "out"})):
            try:
                bd.command("run", **kwargs)
                check(f"refused: {name}", False, "accepted")
            except ValueError:
                pass
        try:
            bd.command("smoke", out=Path(o))
            check("refused: smoke without a list", False, "accepted")
        except ValueError:
            pass


def test_print_only() -> None:
    real = bd.subprocess.run

    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("docker was called")

    bd.subprocess.run = boom  # type: ignore[assignment]
    try:
        check("build without --execute only prints", bd.main(["build"]) == 0)
    finally:
        bd.subprocess.run = real  # type: ignore[assignment]


def ignored(path: str, patterns: list[str]) -> bool:
    """Docker's rule: the last matching pattern wins; `!` re-includes; a directory pattern covers its files."""
    out = False
    for pat in patterns:
        neg = pat.startswith("!")
        p = pat[1:] if neg else pat
        p = p.rstrip("/")
        under_any = p.startswith("**/") and f"/{p[3:]}/" in f"/{path}/"
        if fnmatch.fnmatch(path, p) or path.startswith(p + "/") or under_any:
            out = not neg
    return out


def test_dockerfile() -> None:
    text = (ROOT / "Dockerfile.benchcad").read_text(encoding="utf-8")
    patterns = [ln.strip() for ln in (ROOT / "Dockerfile.benchcad.dockerignore").read_text(encoding="utf-8")
                .splitlines() if ln.strip() and not ln.startswith("#")]
    sources: list[str] = []
    for ln in text.splitlines():
        if ln.startswith("COPY "):
            sources += ln.split()[1:-1]
    check("some COPY lines", len(sources) >= 5, sources)
    for s in sources:
        check(f"COPY source exists: {s}", (ROOT / s).exists(), s)
        check(f"COPY source not under results/: {s}", not s.startswith("results"), s)
        check(f"COPY source in the build context: {s}", not ignored(s, patterns), patterns)
    check("results/ out of the build context", ignored("results/runs/x.jsonl", patterns), patterns)
    copied = set(sources)
    for f in ar.CODE_FILES:
        check(f"decision file copied: {f}", f in copied or any(f.startswith(s.rstrip("/") + "/") for s in copied),
              sources)
    check("frozen order copied", "docs/experiments/benchcad-replay-sample-order.txt" in copied, sources)
    for pkg in ("manifold3d", "numpy", "pyarrow"):
        check(f"{pkg} pinned", re.search(rf"\b{pkg}==\d", text) is not None, pkg)
    check("constraints.txt pins CadQuery", "-c environments/cad_spec/constraints.txt" in text)
    check("not root at run time", re.search(r"^USER (?!root)\w+", text, re.M) is not None)


def main() -> int:
    for t in (test_run_command, test_smoke_and_build, test_refusals, test_print_only, test_dockerfile):
        try:
            t()
        except BaseException as exc:  # a crash in one test is a failure, not the end of the run
            FAILURES.append(f"{t.__name__} raised {type(exc).__name__}: {exc}")
    if FAILURES:
        print("FAILED")
        for f in FAILURES:
            print(" -", f)
        return 1
    print("benchcad_docker self-test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
