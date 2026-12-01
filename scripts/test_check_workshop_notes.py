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
    eleven = "".join(GOOD_LESSON.replace("L-001", f"L-{i:03d}") for i in range(1, 12))
    p = run({"LESSONS.md": eleven, "NOW.md": now(30, [f"L-{i:03d}" for i in range(1, 12)])})
    check("11 traps fail", len(p) == 1 and "11 active traps" in p[0])
    for mark in ("*", "+", "1."):
        body = "## Active traps\n" + "".join(f"{mark} L-{i:03d}\n" for i in range(1, 12))
        p = run({"LESSONS.md": eleven, "NOW.md": body})
        check(f"11 traps with {mark!r} bullets fail", len(p) == 1 and "11 active traps" in p[0])
    body = "### Active traps\n" + "".join(f"- L-{i:03d}\n" for i in range(1, 12))
    p = run({"LESSONS.md": eleven, "NOW.md": body})
    check("11 traps under a level-3 heading fail", len(p) == 1 and "11 active traps" in p[0])
    p = run({"LESSONS.md": GOOD_LESSON, "NOW.md": now(20, ["no id here"])})
    check("trap without a lesson id fails", len(p) == 1 and "no lesson id" in p[0])
    guarded = GOOD_LESSON.replace("Guard: none (active trap).", "Guard: scripts/test_x.py.")
    p = run({"LESSONS.md": guarded, "NOW.md": now(20, ["L-001 x"])})
    check("trap naming a guarded lesson fails", len(p) == 1 and "drop the trap" in p[0])
    p = run({"NOW.md": now(20, ["L-001 x"])})
    check("trap with LESSONS.md missing fails", len(p) == 1 and "L-001" in p[0])
    p = run({"LESSONS.md": GOOD_LESSON.replace("Guard: none (active trap).", "Guard:")})
    check("empty Guard fails", len(p) == 1 and "'Guard:'" in p[0])
    p = run({"LESSONS.md": "### L-001 [ci] x\nCause: a\nFix: b\nGuard: c\n"})
    check("level-3 lesson heading fails", len(p) == 1 and "level 2" in p[0])
    p = run({"LESSONS.md": "  ## L-001 [ci] x\nCause: a\nFix: b\n"})
    check("indented lesson heading fails", len(p) == 1 and "level 2" in p[0])
    p = run({"NOW.md": "x" * 5990 + "\n"})
    check("NOW of 5991 characters passes", p == [])
    p = run({"NOW.md": "x" * 6000 + "\n"})
    check("NOW of 6001 characters fails", len(p) == 1 and "6001 characters" in p[0])
    body = "## Active traps\n- L-001 a\n#45 is open\n" + "".join(f"- L-{i:03d}\n" for i in range(2, 12))
    p = run({"LESSONS.md": eleven, "NOW.md": body})
    check("a '#45' line does not end the traps section", len(p) == 1 and "11 active traps" in p[0])
    body = "  ## Active traps\n" + "".join(f"- L-{i:03d}\n" for i in range(1, 12))
    p = run({"LESSONS.md": eleven, "NOW.md": body})
    check("indented traps heading still counts", len(p) == 1 and "11 active traps" in p[0])
    nonempty = GOOD_LESSON.replace("Guard: none (active trap).", "Guard: nonempty-input check in CI.")
    p = run({"LESSONS.md": nonempty, "NOW.md": now(20, ["L-001 x"])})
    check("'Guard: nonempty...' counts as guarded", len(p) == 1 and "drop the trap" in p[0])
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
    homes = (f"C:\\{USERS}\\someone\\x", f"C:/{USERS}/someone/x", f"/c/{USERS}/someone/x",
             "c:\\users\\someone\\x", "/C/USERS/someone/x")
    for path in (*homes, "/home/someone/x", f"/{USERS}/someone/x"):
        p = run({"NOW.md": f"see {path}\n"})
        check(f"home path {path!r} fails", p == ["NOW.md:1: home-folder path"])
    p = run({"NOW.md": "see ~/cadspec.sh, scripts/home/x, D:/10_PROJECTS/a, /home/runner/work/x, api/users/7\n"
                        "and /home/runner, src/a/users/list, https://x.org/v/users/42\n"})
    check("non-home paths pass", p == [])
    p = run({"local.md": f"C:/{USERS}/someone {EM}\n"})
    check("local.md is not checked", p == [])
    check("the real script holds no em dash", EM not in Path(cwn.__file__).read_text(encoding="utf-8"))
    print(f"\n{FAILS} failure(s)")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
