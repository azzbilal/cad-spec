"""Self-test for scripts/check_workshop_notes.py on synthetic notes folders.

Every expected outcome is fixed by how the synthetic notes are written, not by
running the check first.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_workshop_notes as cwn

FAILS = 0
EM = chr(0x2014)
USERS = "Us" + "ers"

GOOD_LESSON = (
    "## L-001 [ci] A green step hid a failure\n"
    "Cause: continue-on-error.\n"
    "Fix: read the job log.\n"
    "Guard: none (active trap).\n"
)


def check(name: str, cond: bool) -> None:
    global FAILS
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        FAILS += 1


def run(files: dict[str, str]) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        for name, text in files.items():
            (d / name).write_text(text, encoding="utf-8", newline="\n")
        return cwn.check_dir(d)


def now(lines: int, traps: list[str] | None = None) -> str:
    body = ["# Now", "## Active traps"] + [f"- {t}" for t in (traps or [])] + ["## Updated", "x"]
    body += ["filler"] * (lines - len(body))
    return "\n".join(body) + "\n"


def main() -> int:
    check("empty folder is clean", run({}) == [])
    clean = run({"LESSONS.md": GOOD_LESSON, "NOW.md": now(60, ["L-001 x"])})
    check("good lesson and 60-line NOW is clean", clean == [])
    p = run({"NOW.md": now(61)})
    check("61-line NOW fails once", len(p) == 1 and "61 lines" in p[0])
    p = run({"NOW.md": now(30, [f"t{i}" for i in range(11)])})
    check("11 traps fail", len(p) == 1 and "11 active traps" in p[0])
    p = run({"LESSONS.md": GOOD_LESSON, "NOW.md": now(20, ["see L-002"])})
    check("trap naming a missing lesson fails", len(p) == 1 and "L-002" in p[0])
    p = run({"LESSONS.md": GOOD_LESSON.replace("Guard: none (active trap).\n", "")})
    check("lesson without Guard fails", len(p) == 1 and "'Guard:'" in p[0])
    p = run({"LESSONS.md": GOOD_LESSON + "Note: a fifth line.\n"})
    check("five-line lesson fails", len(p) == 1 and "5 lines" in p[0])
    p = run({"LESSONS.md": GOOD_LESSON + "\n" + GOOD_LESSON})
    check("duplicate id fails", len(p) == 1 and "duplicate" in p[0])
    p = run({"LESSONS.md": "## L-1 bad heading\nCause: a\nFix: b\nGuard: c\n"})
    check("malformed heading fails", len(p) == 1 and "heading" in p[0])
    p = run({"LOG.md": f"- a {EM} b\n"})
    check("em dash fails", p == ["LOG.md:1: em dash"])
    homes = (f"C:\\{USERS}\\someone\\x", f"C:/{USERS}/someone/x", f"/c/{USERS}/someone/x")
    for path in (*homes, "/home/someone/x", f"/{USERS}/someone/x"):
        p = run({"NOW.md": f"see {path}\n"})
        check(f"home path {path!r} fails", p == ["NOW.md:1: home-folder path"])
    p = run({"NOW.md": "see ~/cadspec.sh and scripts/home/x and D:/10_PROJECTS/a\n"})
    check("non-home paths pass", p == [])
    p = run({"local.md": f"C:/{USERS}/someone {EM}\n"})
    check("local.md is not checked", p == [])
    check("the real script holds no em dash", EM not in Path(cwn.__file__).read_text(encoding="utf-8"))
    print(f"\n{FAILS} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
