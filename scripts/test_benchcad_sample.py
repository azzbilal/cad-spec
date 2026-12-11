"""Self-test for scripts/benchcad_sample.py, on synthetic rows only (no network).

Every expected value comes from the rule's definition, never from a run of the code under test:
- key(): sha256 of the seed string followed by the stem, in hex, written out here from the definition;
- select(): kept rows are the generator form `<family>_<index>_s<seed>` of their own family; a row naming
  Fusion 360 Gallery or DeepCAD (in its family or its stem), a stem of another family's form, a stem
  without the form, and both copies of a repeated stem are excluded with their reason; the kept stems
  come out in ascending key order, which the test sorts itself;
- order_text(): one stem per line, LF only, a final newline;
- the pinned source: 18 shards, each with a 64-hex sha256, at a 40-hex revision;
- program_list() on synthetic parquet shards (pyarrow): programs come out in the frozen order with their own
  code and the CC-BY-4.0 credit; an order file with another sha256, an order missing a kept stem, a missing
  shard and a changed shard are refused; the order sha256 pinned in the script is the record's and the
  committed order file's.

    python scripts/test_benchcad_sample.py
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import benchcad_sample as bs

FAILURES: list[str] = []
SEED = "cad-spec D14 BenchCAD seed 20261202\n"


def check(name: str, condition: bool, detail: Any = "") -> None:
    if not condition:
        FAILURES.append(f"{name}: {detail}")


def row(stem: str, family: str) -> dict[str, Any]:
    return {"stem": stem, "family": family, "standard": None}


def test_key() -> None:
    check("seed string pinned", bs.SEED == SEED, repr(bs.SEED))
    for stem in ("bolt_000008_s20260505", "hex_nut_000006_s20260505"):
        want = hashlib.sha256((SEED + stem).encode("utf-8")).hexdigest()
        check(f"key of {stem}", bs.key(stem) == want, bs.key(stem))


def test_select() -> None:
    good = ["bolt_000008_s20260505", "hex_nut_000006_s20260505", "spacer_ring_000007_s20260505",
            "washer_000001_s20260505", "pipe_elbow_000123_s4420"]
    rows = [row(s, re.sub(r"_\d+_s\d+$", "", s)) for s in good]
    bad = {
        "fusion360_bracket_000001_s1": ("fusion360_bracket", "names Fusion 360 Gallery or DeepCAD"),
        "deepcad_part_000002_s1": ("deepcad_part", "names Fusion 360 Gallery or DeepCAD"),
        "washer_000003_s1": ("bolt", "stem is not the generator form <family>_<index>_s<seed>"),
        "bolt-7": ("bolt", "stem is not the generator form <family>_<index>_s<seed>"),
        "bolt_000009": ("bolt", "stem is not the generator form <family>_<index>_s<seed>"),
    }
    rows += [row(s, f) for s, (f, _) in bad.items()]
    rows += [row("nut_000010_s1", "nut"), row("nut_000010_s1", "nut")]
    rows.append(row("gear_000011_s1", "F360_gear"))
    kept, excluded = bs.select(rows)
    want_kept = sorted(good, key=lambda s: hashlib.sha256((SEED + s).encode("utf-8")).hexdigest())
    check("kept: the generator-form rows in key order", kept == want_kept, kept)
    want_excluded = sorted([(s, w) for s, (_, w) in bad.items()]
                           + [("nut_000010_s1", "stem occurs more than once")] * 2
                           + [("gear_000011_s1", "names Fusion 360 Gallery or DeepCAD")])
    check("excluded with reasons", excluded == want_excluded, excluded)
    check("nothing lost", len(kept) + len(excluded) == len(rows), (len(kept), len(excluded), len(rows)))


def test_order_text() -> None:
    text = bs.order_text(["a_1_s1", "b_2_s2"])
    check("order text", text == "a_1_s1\nb_2_s2\n", repr(text))
    check("no CR", "\r" not in text)


def test_pinned_source() -> None:
    check("revision is 40 hex", re.fullmatch(r"[0-9a-f]{40}", bs.REVISION) is not None, bs.REVISION)
    check("18 shards", len(bs.SHARDS) == 18, len(bs.SHARDS))
    names = [f"code_gen/data/code_gen-{i:05d}-of-00018.parquet" for i in range(18)]
    check("shard names", list(bs.SHARDS) == names, list(bs.SHARDS))
    check("shard sha256s", all(re.fullmatch(r"[0-9a-f]{64}", h) for h in bs.SHARDS.values()), bs.SHARDS)
    check("code column never read", "code" not in bs.COLUMNS, bs.COLUMNS)


def write_shard(path: Path, rows: list[tuple[str, str, str]]) -> str:
    """A parquet shard with the stem, family and code columns; returns its sha256 (hashlib, not the code
    under test)."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"stem": [r[0] for r in rows], "family": [r[1] for r in rows],
                             "code": [r[2] for r in rows]}), path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_program_list() -> None:
    """The program list: frozen order, pinned shards, every kept stem once, credit in the meta line."""
    rows1 = [("bolt_000001_s7", "bolt", "result = 1\n"), ("deepcad_x_000002_s7", "deepcad_x", "result = 2\n")]
    rows2 = [("nut_000003_s7", "nut", "result = 3\n"), ("washer_000004_s7", "washer", "result = 4\n")]
    kept = ["bolt_000001_s7", "nut_000003_s7", "washer_000004_s7"]  # the DeepCAD row is excluded
    order = sorted(kept, key=lambda s: hashlib.sha256((SEED + s).encode("utf-8")).hexdigest())
    code = {r[0]: r[2] for r in rows1 + rows2}
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        shards = {"code_gen/data/a.parquet": write_shard(data / "code_gen/data/a.parquet", rows1),
                  "code_gen/data/b.parquet": write_shard(data / "code_gen/data/b.parquet", rows2)}
        order_path = Path(tmp) / "order.txt"
        order_path.write_bytes("".join(s + "\n" for s in order).encode("utf-8"))
        order_sha = hashlib.sha256(order_path.read_bytes()).hexdigest()
        text = bs.program_list(data, order_path, shards, order_sha)
        lines = [json.loads(x) for x in text.splitlines()]
        meta = lines[0].get("meta", {})
        check("meta: credit names the licence and revision", "CC-BY-4.0" in meta.get("credit", "")
              and bs.REVISION in meta.get("credit", ""), meta)
        check("meta: population says reference programs", "reference programs" in meta.get("population", ""), meta)
        check("programs in the frozen order", [x["id"] for x in lines[1:]] == order, lines[1:])
        check("each program's own code", all(x["code"] == code[x["id"]] for x in lines[1:]), lines[1:])
        check("LF only", "\r" not in text)

        def refused(name: str, *args: object) -> None:
            try:
                bs.program_list(*args)  # type: ignore[arg-type]
                check(f"refused: {name}", False, "accepted")
            except ValueError:
                pass

        refused("order file with another sha256", data, order_path, shards, "0" * 64)
        bad_order = Path(tmp) / "short.txt"
        bad_order.write_bytes("".join(s + "\n" for s in order[:2]).encode("utf-8"))
        short_sha = hashlib.sha256(bad_order.read_bytes()).hexdigest()
        refused("order missing a kept stem", data, bad_order, shards, short_sha)
        refused("a shard missing", data, order_path, {**shards, "code_gen/data/c.parquet": "0" * 64}, order_sha)
        with (data / "code_gen/data/b.parquet").open("ab") as f:
            f.write(b"x")
        refused("a shard changed", data, order_path, shards, order_sha)
        check("shard problems name the shard", any("b.parquet" in x for x in bs.shard_problems(data, shards)),
              bs.shard_problems(data, shards))


def test_program_list_positions() -> None:
    """A cut of the frozen order (record amendment of 11 December 2026): only positions first to last, in
    order, with the range and the position map in the meta line; the order checks run as for the full list."""
    rows = [(f"part_{i:06d}_s7", "part", f"result = {i}\n") for i in range(1, 7)]
    stems = [r[0] for r in rows]
    order = sorted(stems, key=lambda s: hashlib.sha256((SEED + s).encode("utf-8")).hexdigest())
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        shards = {"code_gen/data/a.parquet": write_shard(data / "code_gen/data/a.parquet", rows)}
        order_path = Path(tmp) / "order.txt"
        order_path.write_bytes("".join(s + "\n" for s in order).encode("utf-8"))
        order_sha = hashlib.sha256(order_path.read_bytes()).hexdigest()
        text = bs.program_list(data, order_path, shards, order_sha, positions=(3, 5))
        lines = [json.loads(x) for x in text.splitlines()]
        meta = lines[0].get("meta", {})
        check("cut: positions 3 to 5 of the order, in order", [x["id"] for x in lines[1:]] == order[2:5], lines[1:])
        check("cut: the range in the meta line", meta.get("positions") == [3, 5], meta)
        check("cut: population maps list position k to order position k + 2",
              "positions 3 to 5" in meta.get("population", "") and "k + 2" in meta.get("population", ""), meta)
        check("cut: credit kept", "CC-BY-4.0" in meta.get("credit", ""), meta)
        import pyarrow.parquet as pq

        real_read, seen = pq.read_table, []

        def spy(*args: Any, **kwargs: Any) -> Any:
            table = real_read(*args, **kwargs)
            if "code" in table.column_names:
                seen.extend(table.column("code").to_pylist())
            return table

        pq.read_table = spy
        try:
            bs.program_list(data, order_path, shards, order_sha, positions=(3, 5))
        finally:
            pq.read_table = real_read
        want = sorted(f"result = {int(s.split('_')[1])}\n" for s in order[2:5])
        check("cut (Codex r1): only the sample's code is read from the shards", sorted(seen) == want, seen)
        whole = bs.program_list(data, order_path, shards, order_sha, positions=(1, 6))
        check("cut of the whole order: same programs as no cut",
              whole.splitlines()[1:] == bs.program_list(data, order_path, shards, order_sha).splitlines()[1:])
        for bad in ((0, 2), (4, 3), (5, 7), (2, 0)):
            try:
                bs.program_list(data, order_path, shards, order_sha, positions=bad)
                check(f"refused: positions {bad}", False, "accepted")
            except ValueError:
                pass
        check("--positions parses FIRST-LAST", bs.parse_positions("3988-5987") == (3988, 5987))
        for bad_text in ("", "3988", "5987-3988", "0-5", "a-b", "3988-", "-5", "1-2-3"):
            try:
                bs.parse_positions(bad_text)
                check(f"--positions refused: {bad_text!r}", False, "accepted")
            except ValueError:
                pass
        out = Path(tmp) / "cut.jsonl"
        check("--positions with a bad range refused before reading", bs.main(
            ["--programs", str(out), "--data", str(data), "--positions", "5-3"]) == 1 and not out.exists())
        dest = Path(tmp) / "pub" / "programs.jsonl"
        dest.parent.mkdir()
        bs.publish("first\n", dest)
        check("publish: the list appears whole", dest.read_bytes() == b"first\n", dest.read_bytes())
        try:
            bs.publish("second\n", dest)
            check("publish (Codex r2): an existing list is never overwritten", False, "overwritten")
        except FileExistsError:
            pass
        check("publish: the list kept, no staging file left", dest.read_bytes() == b"first\n"
              and sorted(x.name for x in dest.parent.iterdir()) == ["programs.jsonl"],
              sorted(x.name for x in dest.parent.iterdir()))
        real_list, calls = bs.program_list, []
        bs.program_list = lambda *a, **k: calls.append(k) or "{}\n"  # type: ignore[assignment]
        try:
            code_empty = bs.main(["--programs", str(out), "--data", str(data), "--positions", ""])
        finally:
            bs.program_list = real_list
        check("--positions with an empty range refused, not taken as the whole order (Codex r1)",
              code_empty == 1 and not calls and not out.exists(), (code_empty, calls))


def test_run_time_pins() -> None:
    check("order sha256 is the record's", bs.ORDER_SHA256
          == "c4a498e0cb8687aa17fc3d086c083b96add23eaf6e88e88ab9aed3976ad62fc1", bs.ORDER_SHA256)
    check("the committed order file has it", hashlib.sha256(bs.ORDER_FILE.read_bytes()).hexdigest() == bs.ORDER_SHA256)
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "l.jsonl"
        check("--programs without --data refused", bs.main(["--programs", str(out)]) == 1 and not out.exists())


def test_download() -> None:
    """download() with a stubbed urlopen: a shard with its pinned sha256 is kept, a shard with another is
    deleted and reported, a shard already present with its sha256 is not fetched again."""
    import io
    import urllib.request

    content = {"x/good.parquet": b"good bytes", "x/bad.parquet": b"tampered", "x/have.parquet": b"have bytes"}
    pins = {"x/good.parquet": hashlib.sha256(b"good bytes").hexdigest(),
            "x/bad.parquet": hashlib.sha256(b"the real bytes").hexdigest(),
            "x/have.parquet": hashlib.sha256(b"have bytes").hexdigest()}
    fetched: list[str] = []

    def fake_urlopen(url: str, timeout: float = 0) -> io.BytesIO:
        name = url.split(f"/resolve/{bs.REVISION}/", 1)[1]
        fetched.append(name)
        return io.BytesIO(content[name])

    real_open, real_shards = urllib.request.urlopen, bs.SHARDS
    urllib.request.urlopen = fake_urlopen  # type: ignore[assignment]
    bs.SHARDS = pins
    try:
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "x").mkdir()
            (data / "x/have.parquet").write_bytes(b"have bytes")
            problems = bs.download(data)
            check("good shard kept", (data / "x/good.parquet").read_bytes() == b"good bytes")
            check("bad shard deleted and reported", not (data / "x/bad.parquet").exists()
                  and not (data / "x/bad.parquet.part").exists()
                  and len(problems) == 1 and "bad.parquet" in problems[0], problems)
            check("present shard not fetched again", "x/have.parquet" not in fetched, fetched)
    finally:
        urllib.request.urlopen = real_open
        bs.SHARDS = real_shards


def main() -> int:
    for t in (test_key, test_select, test_order_text, test_pinned_source, test_program_list,
              test_program_list_positions, test_run_time_pins, test_download):
        try:
            t()
        except BaseException as exc:  # a crash in one test is a failure, not the end of the run
            FAILURES.append(f"{t.__name__} raised {type(exc).__name__}: {exc}")
    if FAILURES:
        print("FAILED")
        for f in FAILURES:
            print(" -", f)
        return 1
    print("benchcad_sample self-test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
