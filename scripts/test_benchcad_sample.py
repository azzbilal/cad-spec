"""Self-test for scripts/benchcad_sample.py, on synthetic rows only (no network).

Every expected value comes from the rule's definition, never from a run of the code under test:
- key(): sha256 of the seed string followed by the stem, in hex, written out here from the definition;
- select(): kept rows are the generator form `<family>_<index>_s<seed>` of their own family; a row naming
  Fusion 360 Gallery or DeepCAD (in its family or its stem), a stem of another family's form, a stem
  without the form, and both copies of a repeated stem are excluded with their reason; the kept stems
  come out in ascending key order, which the test sorts itself;
- order_text(): one stem per line, LF only, a final newline;
- the pinned source: 18 shards, each with a 64-hex sha256, at a 40-hex revision.

    python scripts/test_benchcad_sample.py
"""

from __future__ import annotations

import hashlib
import re
import sys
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


def main() -> int:
    for t in (test_key, test_select, test_order_text, test_pinned_source):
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
