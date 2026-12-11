"""Seeded order of BenchCAD programs for the twin-fixed replay (ruling D14, as changed 2 December 2026).

The population is the `code_gen` config of the Hugging Face dataset BenchCAD/BenchCAD at one pinned
revision (17,900 CadQuery programs, CC-BY-4.0). This script reads only the `stem`, `family` and
`standard` columns of its parquet shards, by column projection over HTTP range requests: the `code`
column is never read, so the order is fixed before any program is seen.

Rule (record: docs/experiments/benchcad-replay-sample.md):
1. A row is excluded when its family or stem names Fusion 360 Gallery or DeepCAD, or when its source
   cannot be traced: its stem is not the generator form `<family>_<index>_s<seed>` of its own family,
   or the stem occurs more than once.
2. Every kept stem gets the key sha256(SEED + stem) in hex; the order is the keys ascending (a tie,
   impossible in practice, breaks by stem).
3. The replay walks this order and stops after the 3,688th compared program (the record's amendment of 2 December 2026);
   which programs are compared depends on the shim's refusals only, never on a flag.

Run time (after the order was frozen, PR #50): `--download DIR` fetches the 18 shards on the host and
keeps each only if its sha256 is the pinned one. `--programs LIST.jsonl --data DIR` needs no network
(it runs in the container, docs: Dockerfile.benchcad): it checks every shard's sha256 again, rebuilds the
order from the shards' own `stem` and `family` columns and requires it to equal the frozen order file
byte for byte, then writes the program list `answer_replay.py --programs` reads: a meta line with the
population and the CC-BY-4.0 credit, then {"id": stem, "code": code} in the frozen order. This is the
first step that reads the `code` column.

    python scripts/benchcad_sample.py --out DIR   # network: writes DIR/order.txt and DIR/summary.json
    python scripts/benchcad_sample.py --download DATA_DIR                      # network, host side
    python scripts/benchcad_sample.py --programs LIST.jsonl --data DATA_DIR    # offline, in the container
    python scripts/benchcad_sample.py --programs LIST.jsonl --data DATA_DIR --positions 3988-5987   # a cut
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO = "BenchCAD/BenchCAD"
REVISION = "5919f578ab09ec283603a082fab07c7639ab56eb"  # lastModified 2026-06-28T09:31:03Z
SEED = "cad-spec D14 BenchCAD seed 20261202\n"
FAMILIES = 106  # the paper and the dataset card: 106 named families
# LFS sha256 of every code_gen shard at REVISION, from the Hugging Face tree API (2 December 2026).
SHARDS = {
    "code_gen/data/code_gen-00000-of-00018.parquet": "e5ec5483b22d53909d058b0024656c471bfe0080025905b65fe64466a884a43f",
    "code_gen/data/code_gen-00001-of-00018.parquet": "d19a35b82c40eeef6924c0ca66f2624819d9fb0c1ac2d621a9486805e7ca52d6",
    "code_gen/data/code_gen-00002-of-00018.parquet": "bc9a05e2db94e233cca48f1cc09e88bf4f9d8d949bfb9bd3dd96b20dbf297e76",
    "code_gen/data/code_gen-00003-of-00018.parquet": "9d97f8ff248a1c25d2f2319beece8caef36852295d733de3c5cc6a827ebffc7c",
    "code_gen/data/code_gen-00004-of-00018.parquet": "6b6dba61f030a2c7466a9723d33468834f74b29fec07159cd3f7a42af991d1f5",
    "code_gen/data/code_gen-00005-of-00018.parquet": "155514fa0946cabe375088850c864f76f40550c0d90dff4eff6a6861c710782a",
    "code_gen/data/code_gen-00006-of-00018.parquet": "045113b8bc8eca206c6ac165cdf4f71618ddb02c76dc834be0b4ce1e6a8bbab8",
    "code_gen/data/code_gen-00007-of-00018.parquet": "36213c603c72ba6ca924573e0d6f8f837c9ee3ce921d18f16f78652c69010647",
    "code_gen/data/code_gen-00008-of-00018.parquet": "88ea457d6e7ef57cd4a7d3e408e5cfcff9355c44960af617d0c2aa16a9bd1a58",
    "code_gen/data/code_gen-00009-of-00018.parquet": "979aca1abe7bf06f1c103f25c948468eb0396cf23fd996ed06bdd3b83d1e0d1b",
    "code_gen/data/code_gen-00010-of-00018.parquet": "0d7eb5e0e6e6c662ec2b64da4386e76d2309e489dc303d4e5818c444aa7fb551",
    "code_gen/data/code_gen-00011-of-00018.parquet": "b61bbaac172a9fc137ba7cc77fea5ebf1878ed926d223fd6b78524de3277bc77",
    "code_gen/data/code_gen-00012-of-00018.parquet": "4dbbf1eea097564b8f4428526aebaccc37eb0599c6f5fe7180fcab34815cab33",
    "code_gen/data/code_gen-00013-of-00018.parquet": "47282a45d463cdb4c615ab7e2a4d918e177f67e63f9c2c3f266153c43dbd7725",
    "code_gen/data/code_gen-00014-of-00018.parquet": "e61e5effcf515e6dcd44b6f80b359ee974aab23ac5d8425cecc3948c65bfbb79",
    "code_gen/data/code_gen-00015-of-00018.parquet": "5852cc88f0c05b3d84372b00501a5af594c79f958923a6b837fa08286c675e6e",
    "code_gen/data/code_gen-00016-of-00018.parquet": "6a292758b996d2e15bfa579b08df65a8f1862bb81b0912d340c545ca303857d3",
    "code_gen/data/code_gen-00017-of-00018.parquet": "8b1a15b5d94990de539fd08c28ecb330e10b071175be28408a2d52800878f363",
}
COLUMNS = ("stem", "family", "standard")
ROOT = Path(__file__).resolve().parents[1]
ORDER_FILE = ROOT / "docs" / "experiments" / "benchcad-replay-sample-order.txt"
ORDER_SHA256 = "c4a498e0cb8687aa17fc3d086c083b96add23eaf6e88e88ab9aed3976ad62fc1"  # the record, "The order"
CREDIT = ("BenchCAD Authors, \"BenchCAD: A Comprehensive, Industry-Standard Benchmark for Programmatic CAD\", "
          f"arXiv:2605.10865; dataset {REPO}, config code_gen, revision {REVISION}; CC-BY-4.0")
POPULATION = ("BenchCAD code_gen reference programs (generator-written, not model answers) in the frozen order "
              "of docs/experiments/benchcad-replay-sample.md; a different population from the saved-answer replay")
THIRD_PARTY = re.compile(r"fusion|f360|deepcad", re.IGNORECASE)


def key(stem: str) -> str:
    return hashlib.sha256((SEED + stem).encode("utf-8")).hexdigest()


def exclusion(stem: str, family: str, seen: Counter[str]) -> str:
    """Why a row is excluded, or "" when it is kept."""
    if THIRD_PARTY.search(stem) or THIRD_PARTY.search(family):
        return "names Fusion 360 Gallery or DeepCAD"
    if seen[stem] > 1:
        return "stem occurs more than once"
    if not re.fullmatch(re.escape(family) + r"_\d+_s\d+", stem):
        return "stem is not the generator form <family>_<index>_s<seed>"
    return ""


def select(rows: list[dict[str, Any]]) -> tuple[list[str], list[tuple[str, str]]]:
    """The kept stems in key order, and every excluded (stem, reason)."""
    seen = Counter(str(r["stem"]) for r in rows)
    kept, excluded = [], []
    for r in rows:
        why = exclusion(str(r["stem"]), str(r["family"]), seen)
        if why:
            excluded.append((str(r["stem"]), why))
        else:
            kept.append(str(r["stem"]))
    kept.sort(key=lambda s: (key(s), s))
    return kept, sorted(excluded)


def order_text(stems: list[str]) -> str:
    return "".join(s + "\n" for s in stems)


def fetch() -> list[dict[str, Any]]:
    """The projected columns of every shard at REVISION (network; never the `code` column)."""
    import fsspec
    import pyarrow.parquet as pq

    rows: list[dict[str, Any]] = []
    for name in SHARDS:
        url = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/{name}"
        with fsspec.open(url, "rb", block_size=1 << 20) as f:
            table = pq.ParquetFile(f).read(columns=list(COLUMNS))
        rows.extend({**r, "shard": name} for r in table.to_pylist())
    return rows


def summary(rows: list[dict[str, Any]], kept: list[str], excluded: list[tuple[str, str]]) -> dict[str, Any]:
    families = Counter(str(r["family"]) for r in rows)
    with_std = {str(r["family"]) for r in rows if r.get("standard") and r["standard"] != "N/A (open-source)"}
    return {
        "repo": REPO, "revision": REVISION, "seed": SEED, "shards": SHARDS, "rows": len(rows),
        "families": len(families), "families_expected": FAMILIES,
        "standards": sorted({str(r["standard"]) for r in rows if r.get("standard")}),
        "families_with_a_standard": len(with_std),
        "open_source_standard_families": sorted({str(r["family"]) for r in rows
                                                 if r.get("standard") == "N/A (open-source)"}),
        "kept": len(kept), "excluded": len(excluded), "exclusions": Counter(w for _, w in excluded),
        "excluded_stems": excluded,
        "order_sha256": hashlib.sha256(order_text(kept).encode("utf-8")).hexdigest(),
        "first_10": kept[:10],
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def shard_problems(data: Path, shards: dict[str, str] | None = None) -> list[str]:
    """Every pinned shard missing under `data`, or whose sha256 is not the pinned one."""
    shards = SHARDS if shards is None else shards
    problems = []
    for name, want in shards.items():
        path = data / name
        if not path.is_file():
            problems.append(f"{name}: missing")
        elif (got := sha256_file(path)) != want:
            problems.append(f"{name}: sha256 {got[:12]} is not the pinned {want[:12]}")
    return problems


def download(data: Path) -> list[str]:
    """Fetch every shard at REVISION into `data` (host side, network). A shard is kept only when its sha256 is
    the pinned one; a shard already present with that sha256 is not fetched again. Returns the problems."""
    import shutil
    import urllib.request

    problems = []
    for name, want in SHARDS.items():
        path = data / name
        if path.is_file() and sha256_file(path) == want:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")
        url = f"https://huggingface.co/datasets/{REPO}/resolve/{REVISION}/{name}"
        with urllib.request.urlopen(url, timeout=120) as r, part.open("wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        if (got := sha256_file(part)) != want:
            part.unlink()
            problems.append(f"{name}: downloaded sha256 {got[:12]} is not the pinned {want[:12]}; not kept")
        else:
            part.replace(path)
    return problems


def parse_positions(text: str) -> tuple[int, int]:
    """`FIRST-LAST`, 1-based and inclusive, FIRST at least 1 and at most LAST (ValueError otherwise)."""
    parts = text.split("-")
    if len(parts) != 2 or not all(x.isdigit() for x in parts):
        raise ValueError(f"--positions {text!r} is not FIRST-LAST")
    first, last = int(parts[0]), int(parts[1])
    if not 1 <= first <= last:
        raise ValueError(f"--positions {text!r}: need 1 <= FIRST <= LAST")
    return first, last


def program_list(data: Path, order_path: Path = ORDER_FILE, shards: dict[str, str] | None = None,
                 order_sha256: str = ORDER_SHA256, positions: tuple[int, int] | None = None) -> str:
    """The program list for `answer_replay.py --programs` (offline). Refuses (ValueError) unless the order file
    has the recorded sha256, every shard has its pinned sha256, and the order rebuilt from the shards' own
    `stem` and `family` columns equals the order file byte for byte (so every stem is present once).
    `positions` (first, last), 1-based and inclusive, writes only that part of the order (record amendment of
    11 December 2026); the meta line names the range and the population line maps list position k to order
    position k + first - 1."""
    import pyarrow.parquet as pq

    shards = SHARDS if shards is None else shards
    if positions is not None and not 1 <= positions[0] <= positions[1]:
        raise ValueError(f"positions {positions}: need 1 <= first <= last")
    order = order_path.read_bytes()
    if hashlib.sha256(order).hexdigest() != order_sha256:
        raise ValueError(f"{order_path.name}: sha256 is not the recorded {order_sha256[:12]}")
    problems = shard_problems(data, shards)
    if problems:
        raise ValueError("; ".join(problems))
    rows: list[dict[str, Any]] = []
    for name in shards:
        rows.extend(pq.read_table(data / name, columns=["stem", "family"]).to_pylist())
    kept, _ = select(rows)
    if order_text(kept).encode("utf-8") != order:
        raise ValueError("the order rebuilt from the shards differs from the frozen order file")
    meta: dict[str, Any] = {"population": POPULATION, "credit": CREDIT, "revision": REVISION,
                            "order_sha256": order_sha256}
    if positions is not None:
        first, last = positions
        if last > len(kept):
            raise ValueError(f"positions {first} to {last}: the order holds {len(kept)}")
        kept = kept[first - 1:last]
        meta["positions"] = [first, last]
        meta["population"] = (f"{POPULATION}; positions {first} to {last} of that order only (list position k is "
                              f"order position k + {first - 1})")
    # The code column is read last and only for the listed stems (Codex r1: a cut reads no other program's
    # code); stems are unique, select() excludes repeats.
    want = set(kept)
    code: dict[str, Any] = {}
    for name in shards:
        for r in pq.read_table(data / name, columns=["stem", "code"], filters=[("stem", "in", sorted(want))]
                               ).to_pylist():
            code[str(r["stem"])] = r["code"]
    if set(code) != want:
        raise ValueError("the shards do not hold the code of every listed program once")
    return "".join(json.dumps(r) + "\n" for r in [{"meta": meta}, *({"id": s, "code": code[s]} for s in kept)])


def publish(text: str, dest: Path) -> None:
    """Write `text` to `dest` so that the file appears only when complete (Codex r1) and never replaces a file
    already there (FileExistsError; Codex r2: two preparations into one folder). Each writer stages in its own
    file. Windows' rename refuses an existing destination; elsewhere a hard link does (exFAT has no links)."""
    import os
    import tempfile

    fd, tmp = tempfile.mkstemp(prefix=dest.name + ".", suffix=".part", dir=dest.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if os.name == "nt":
            os.rename(tmp, dest)
        else:
            os.link(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", help="output folder for the order rebuild (a temporary one for a check)")
    mode.add_argument("--download", type=Path, help="fetch the pinned shards into this folder (network)")
    mode.add_argument("--programs", type=Path, help="write the program list here (offline; needs --data)")
    ap.add_argument("--data", type=Path, help="folder holding the shards (as --download writes them)")
    ap.add_argument("--positions", help="--programs: write only positions FIRST-LAST of the order (1-based)")
    a = ap.parse_args(argv)
    if a.download:
        problems = download(a.download)
        for p in problems:
            print("refused:", p, file=sys.stderr)
        return 1 if problems else 0
    if a.programs:
        if a.data is None or a.programs.exists():
            print("refused: --programs needs --data and a path that does not exist yet", file=sys.stderr)
            return 1
        try:
            cut = parse_positions(a.positions) if a.positions is not None else None
            text = program_list(a.data, positions=cut)
        except ValueError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        try:
            publish(text, a.programs)
        except FileExistsError:
            print(f"refused: {a.programs} appeared while the list was built", file=sys.stderr)
            return 1
        where = f", positions {cut[0]} to {cut[1]}" if cut else ""
        print(f"wrote {text.count(chr(10)) - 1} programs in the frozen order{where}: {a.programs}")
        return 0
    rows = fetch()
    kept, excluded = select(rows)
    s = summary(rows, kept, excluded)
    if s["families"] != FAMILIES:
        print(f"stop: {s['families']} families, the paper and card say {FAMILIES}", file=sys.stderr)
        return 1
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "order.txt").write_text(order_text(kept), encoding="utf-8", newline="\n")
    (out / "summary.json").write_text(json.dumps(s, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in s.items() if k not in ("shards", "excluded_stems", "standards")},
                     indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
