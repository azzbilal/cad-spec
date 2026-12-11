"""Self-test for scripts/benchcad_docker.py, Dockerfile.benchcad and the CI build job, without Docker
(nothing is built or run).

Expected values come from the record and the rulings, not from the code under test:
- one container per program (ruling 6 on PR #51): the docker argv has stdin open, a name (to kill it on a
  timeout), no mount of any kind, `--network none`, `--read-only`, memory and swap capped at the same
  value, `--cap-drop ALL`, `no-new-privileges`, all before the image, and runs `answer_replay.py
  --contained`; with 2 jobs each container gets 8192 / 2 = 4096 MB (ruling 4);
- host commands: smoke runs the list on the host and then with --container; run builds the program list
  from the shards on the host, then walks with --container and --stop-compared 3688; a resume reuses the
  list; output and data folders that overlap the repository or each other are refused;
- the smoke summary: PASS only when every program has the same outcome on the host and in its container;
  the extra wall time is the mean of the per-program differences, set by hand here;
- the image: every COPY source exists, is allowed by Dockerfile.benchcad.dockerignore, none lies under
  results/; every decision file of answer_replay.CODE_FILES is copied; engines pinned with ==;
- CI (ruling 7): a job builds Dockerfile.benchcad and never runs the image;
- without --execute the commands are printed and nothing is run.

    python scripts/test_benchcad_docker.py
"""

from __future__ import annotations

import fnmatch
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import answer_replay as ar
import benchcad_docker as bd
import benchcad_sample as bs

FAILURES: list[str] = []
ROOT = Path(__file__).resolve().parents[1]


def check(name: str, condition: bool, detail: Any = "") -> None:
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def pair(argv: list[str], flag: str, value: str) -> bool:
    return any(argv[i] == flag and argv[i + 1] == value for i in range(len(argv) - 1))


def test_contained_command() -> None:
    argv = bd.contained_command("sha256:abc", "cad-spec-replay-x", "4096m", "0123456789abcdef", 1830)
    image = argv.index("sha256:abc")
    flags = argv[:image]
    for flag, value in (("--network", "none"), ("--memory", "4096m"), ("--memory-swap", "4096m"),
                        ("--cap-drop", "ALL"), ("--security-opt", "no-new-privileges"),
                        ("--name", "cad-spec-replay-x"), ("--label", "cad-spec.run=0123456789abcdef")):
        check(f"container: {flag} {value} before the image", pair(flags, flag, value), flags)
    check("container: read-only root, stdin open, removed", {"--read-only", "-i", "--rm"} <= set(flags), flags)
    check("container: no mount of any kind", not any(f in ("--mount", "-v", "--volume") for f in flags), flags)
    check("container: the contained entry under a hard kill limit", argv[image + 1:] == [
        "timeout", "--signal=KILL", "1830", "python", "scripts/answer_replay.py", "--contained"], argv)
    check("hard limit inside the container at least the controller's own",
          ar.CONTAINER_HARD_LIMIT_S >= ar.CONTAINER_TIMEOUT_S, ar.CONTAINER_HARD_LIMIT_S)
    check("4 GB each for 2 jobs (8 GB in all)", bd.container_memory(2) == "4096m", bd.container_memory(2))


def test_host_commands() -> None:
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as o:
        cmds = bd.commands("run", data=Path(d), out=Path(o))
        check("run: two host commands", len(cmds) == 2, cmds)
        prep, walk = (" ".join(c) for c in cmds)
        check("run: program list from the shards, on the host", "benchcad_sample.py --programs" in prep
              and str(Path(d).resolve()) in prep, prep)
        check("run: one container per program", "--container cad-spec-benchcad --container-memory 4096m" in walk,
              walk)
        check("run: stops at 3,688 compared", "--stop-compared 3688" in walk, walk)
        check("run: no new program under 3 GB free (Bilal, 3 Dec)", "--min-free-mb 3072" in walk, walk)
        check("run: no docker command on the host side", all(c[0] != "docker" for c in cmds), cmds)
        resumed = bd.commands("run", Path(d), Path(o), resume=True)
        check("resume: reuses the list, continues the rows", len(resumed) == 1 and "--resume" in resumed[0], resumed)
        (Path(o) / "programs.jsonl").write_text("{}\n", encoding="utf-8")
        again = bd.commands("run", Path(d), Path(o))
        check("a built list is reused by a fresh run (stopped before its first row)", len(again) == 1
              and "--resume" not in again[0], again)
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as o:
        cut = bd.commands("run", Path(d), Path(o), jobs=1, positions=(3988, 5987))
        prep, walk = (" ".join(c) for c in cut)
        check("cut run: the list holds positions 3,988 to 5,987 only", "--positions 3988-5987" in prep, prep)
        check("cut run: no stop on compared programs, the walk ends with the list", "--stop-compared" not in walk,
              walk)
        check("cut run: one program at a time, the whole 8 GB", "--jobs 1" in walk
              and "--container-memory 8192m" in walk, walk)
        lst = Path(o) / "programs.jsonl"
        stems = bs.ORDER_FILE.read_text(encoding="utf-8").splitlines()[3987:5987]  # order lines 3,988 to 5,987
        head = json.dumps({"meta": {"positions": [3988, 5987]}}) + "\n"
        lst.write_text(head + "".join(json.dumps({"id": s, "code": ""}) + "\n" for s in stems), encoding="utf-8")
        check("cut run: a built list of the same range is reused",
              len(bd.commands("run", Path(d), Path(o), jobs=1, positions=(3988, 5987))) == 1)
        for name, ids in (("cut short (Codex r1)", stems[:-1]), ("no programs", []),
                          ("another program in place", [*stems[:-1], "x_000001_s1"])):
            lst.write_text(head + "".join(json.dumps({"id": s, "code": ""}) + "\n" for s in ids), encoding="utf-8")
            try:
                bd.commands("run", Path(d), Path(o), jobs=1, positions=(3988, 5987))
                check(f"cut run refused: a built list {name}", False, "accepted")
            except ValueError:
                pass
        for name, meta in (("another range", {"positions": [1, 2000]}), ("no range", {})):
            lst.write_text(json.dumps({"meta": meta}) + "\n", encoding="utf-8")
            try:
                bd.commands("run", Path(d), Path(o), jobs=1, positions=(3988, 5987))
                check(f"cut run refused: a built list with {name}", False, "accepted")
            except ValueError:
                pass
        lst.write_text(json.dumps({"meta": {"positions": [3988, 5987]}}) + "\n", encoding="utf-8")
        try:
            bd.commands("run", Path(d), Path(o))
            check("full run refused: a built list holding a cut", False, "accepted")
        except ValueError:
            pass
    check("--positions parsed on the command line", bd.main(
        ["run", "--data", str(Path(tempfile.gettempdir()) / "cad-spec-no-data"), "--out",
         str(Path(tempfile.gettempdir()) / "cad-spec-no-out"), "--positions", "9-3"]) == 1)
    check("an empty --positions refused, not taken as the whole order (Codex r1)", bd.main(
        ["run", "--data", str(Path(tempfile.gettempdir()) / "cad-spec-no-data"), "--out",
         str(Path(tempfile.gettempdir()) / "cad-spec-no-out"), "--positions", ""]) == 1)
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as o:
        dev = Path(o) / "dev10.jsonl"
        dev.write_text(json.dumps({"meta": {"population": "the 10 lowest-id ... (container smoke test; not a "
                                            "measurement)", "credit": ""}}) + "\n", encoding="utf-8")
        smoke = bd.commands("smoke", out=Path(o) / "out", programs=dev)
        check("smoke: host run, then container run", len(smoke) == 2 and "--container" not in smoke[0]
              and "--container" in smoke[1], smoke)
        bench = Path(o) / "bench.jsonl"
        bench.write_text(json.dumps({"meta": {"population": "BenchCAD code_gen reference programs",
                                              "credit": "BenchCAD Authors; CC-BY-4.0"}}) + "\n", encoding="utf-8")
        try:
            bd.commands("smoke", out=Path(o) / "out", programs=bench)
            check("smoke refuses a BenchCAD list (it would run on the host)", False, "accepted")
        except ValueError:
            pass
    for jobs in (1, 2, 3, 4):
        check(f"launcher and controller agree on the cap for {jobs} jobs",
              bd.container_memory(jobs) == ar.container_memory(None, jobs), (jobs, bd.container_memory(jobs)))
    check("build: the BenchCAD Dockerfile", pair(bd.commands("build")[0], "-f", str(ROOT / "Dockerfile.benchcad")))
    with tempfile.TemporaryDirectory() as o:
        for name, kwargs in (("output inside the repo", {"data": Path(o), "out": ROOT / "tmp-out"}),
                             ("output holding the repo", {"data": Path(o), "out": ROOT.parent}),
                             ("data inside the repo", {"data": ROOT / "data", "out": Path(o)}),
                             ("output equal to the data", {"data": Path(o), "out": Path(o)}),
                             ("data inside the output", {"data": Path(o) / "shards", "out": Path(o)}),
                             ("run without data", {"out": Path(o)}),
                             ("run without output", {"data": Path(o)})):
            try:
                bd.commands("run", **kwargs)
                check(f"refused: {name}", False, "accepted")
            except ValueError:
                pass


def rows_file(path: Path, rows: list[dict[str, Any]]) -> Path:
    lines = [{"provenance": {}}] + [{"i": i, **r} for i, r in enumerate(rows)]
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8", newline="\n")
    return path


def test_smoke_summary() -> None:
    with tempfile.TemporaryDirectory() as t:
        host = rows_file(Path(t) / "h.jsonl", [{"pid": "a", "outcome": "agree", "wall_seconds": 10.0},
                                               {"pid": "b", "outcome": "refused", "why": "static: x"},
                                               {"pid": "c", "outcome": "flag", "wall_seconds": 20.0}])
        same = rows_file(Path(t) / "s.jsonl", [{"pid": "a", "outcome": "agree", "wall_seconds": 12.5},
                                               {"pid": "b", "outcome": "refused", "why": "static: x"},
                                               {"pid": "c", "outcome": "flag", "wall_seconds": 21.5}])
        text, ok = bd.smoke_summary(host, same)
        # Extra time: (12.5 - 10) and (21.5 - 20): mean 2.00, min 1.50, max 2.50 over 2 timed programs.
        check("same outcomes: PASS", ok and "PASS" in text, text)
        check("extra time by hand", "mean 2.00 s, min 1.50 s, max 2.50 s (over 2 programs)" in text, text)
        other = rows_file(Path(t) / "o.jsonl", [{"pid": "a", "outcome": "harness", "why": "container exit 137"},
                                                {"pid": "b", "outcome": "refused"}, {"pid": "c", "outcome": "flag"}])
        text, ok = bd.smoke_summary(host, other)
        check("an outcome differs: FAIL naming the program", not ok and "FAIL" in text and "`a`" in text, text)
        lines = (Path(t) / "s.jsonl").read_text(encoding="utf-8").splitlines()
        (Path(t) / "x.jsonl").write_text("\n".join([json.dumps({"provenance": {"programs": "f00"}}), *lines[1:]])
                                         + "\n", encoding="utf-8")
        text, ok = bd.smoke_summary(host, Path(t) / "x.jsonl")
        check("rows of another list: FAIL", not ok and "different program lists" in text, text)


def test_print_only() -> None:
    real = bd.subprocess.run

    def boom(*a: Any, **k: Any) -> Any:
        raise AssertionError("a command was run")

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
        p = (pat[1:] if neg else pat).rstrip("/")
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
    for f in ar.CODE_FILES:
        check(f"decision file copied: {f}", f in sources or any(f.startswith(s.rstrip("/") + "/") for s in sources),
              sources)
    # Every repository module a copied script imports at module level is copied too (Codex review, round 2:
    # the shim's helpers were missing, so every shim run would have failed inside the image).
    import ast

    for s in [x for x in sources if x.startswith("scripts/") and x.endswith(".py")]:
        tree = ast.parse((ROOT / s).read_text(encoding="utf-8"))
        names = [a.name for n in tree.body if isinstance(n, ast.Import) for a in n.names]
        names += [n.module for n in tree.body if isinstance(n, ast.ImportFrom) and n.module]
        for m in names:
            if (ROOT / "scripts" / f"{m}.py").is_file():
                check(f"{s} imports {m}: copied", f"scripts/{m}.py" in sources, sources)
    for pkg in ("manifold3d", "numpy"):
        check(f"{pkg} pinned", re.search(rf"\b{pkg}==\d", text) is not None, pkg)
    check("constraints.txt pins CadQuery", "-c environments/cad_spec/constraints.txt" in text)
    check("not root at run time", re.search(r"^USER (?!root)\w+", text, re.M) is not None)
    check("the build checks `timeout` (the hard limit inside each container)", "timeout --version" in text)


def test_ci_job() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    check("CI builds the BenchCAD image", re.search(r"docker build[^\n]*-f Dockerfile\.benchcad", ci) is not None)
    check("CI never runs the BenchCAD image", re.search(r"docker run[^\n]*cad-spec-benchcad", ci) is None)


def main() -> int:
    for t in (test_contained_command, test_host_commands, test_smoke_summary, test_print_only, test_dockerfile,
              test_ci_job):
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
