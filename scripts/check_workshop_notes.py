"""End-of-turn check of the agent notes in `.workshop/`.

The notes are the handoff between sessions. They only work while they stay
short and clean, so this check fails when:

- `NOW.md` (the hot shelf, git-ignored) is over 60 lines or 6000 characters
  (what the session-start hook loads), or its "Active
  traps" section has more than 10 entries, or a trap names no lesson id, an
  id that `LESSONS.md` does not hold, or a lesson whose Guard is not "none"
  (an enforced lesson is no longer a trap);
- a `LESSONS.md` entry is over 4 lines, has a malformed heading, or lacks a
  non-empty Cause, Fix or Guard line;
- any note holds an em dash or a home-folder path (any letter case; the CI
  runner's /home/runner is not private).

Notes checked: every `*.md` directly in `.workshop/`, except `local.md`
(machine notes, git-ignored, may name local paths by design). The `reviews/`
folder is not checked. A missing `NOW.md` is fine (CI has none).

Usage: python scripts/check_workshop_notes.py [--dir .workshop]
Exit 0 when clean, 1 with one line per problem otherwise.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

NOW_MAX_LINES = 60
# The agent-workshop session-start hook loads only the first 6000 characters
# of NOW.md (hooks/session-start.mjs), about the 1,500-token handoff budget.
NOW_MAX_CHARS = 6000
TRAPS_MAX = 10
LESSON_MAX_LINES = 4
EXCLUDED = {"local.md"}

# Built from parts so this file never holds the characters it rejects.
EM_DASH = chr(0x2014)
_USERS = "Us" + "ers"
HOME_PATH = re.compile(
    r"(?:\b[A-Z]:[\\/]+" + _USERS + r"[\\/]+[^\\/\s]+"  # C:\Users\name, C:/Users/name
    r"|(?<![\w./])/[a-z]/" + _USERS + r"/[^/\s]+"  # /c/Users/name (Git Bash)
    r"|(?<![\w.])/home/(?!runner\b)[^/\s]+"  # /home/name (not the CI runner)
    r"|(?<![\w.])/" + _USERS + r"/[^/\s]+)",  # /Users/name (macOS)
    re.IGNORECASE,
)
LESSON_HEAD = re.compile(r"^## (L-\d{3}) \[[^\]]+\] \S")
LESSON_LIKE = re.compile(r"^\s*#+\s*L-\d")
HEADING = re.compile(r"^ {0,3}#{1,6}\s")
GUARD_NONE = re.compile(r"^none\b", re.IGNORECASE)
TRAP_ID = re.compile(r"\bL-\d{3}\b")
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")


def _lesson_entries(lines: list[str]) -> list[tuple[int, list[str]]]:
    """Split LESSONS.md into entries: (line number of the heading, entry lines)."""
    entries: list[tuple[int, list[str]]] = []
    for i, line in enumerate(lines, 1):
        if line.startswith("## "):
            entries.append((i, [line]))
        elif entries and line.strip():
            entries[-1][1].append(line)
    return entries


def check_lessons(path: Path) -> tuple[list[str], dict[str, bool]]:
    """Problems, and each lesson id mapped to True when its Guard is "none" (an active trap)."""
    problems: list[str] = []
    ids: dict[str, bool] = {}
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines, 1):
        if LESSON_LIKE.match(line) and not line.startswith("## "):
            problems.append(f"{path.name}:{i}: lesson heading must be level 2 ('## L-NNN [tags] problem')")
    for start, entry in _lesson_entries(lines):
        head = LESSON_HEAD.match(entry[0])
        where = f"{path.name}:{start}"
        if not head:
            problems.append(f"{where}: heading must read '## L-NNN [tags] problem'")
            continue
        lid = head.group(1)
        if lid in ids:
            problems.append(f"{where}: duplicate id {lid}")
        guard = next((line[len("Guard:"):].strip() for line in entry[1:] if line.startswith("Guard:")), "")
        ids[lid] = bool(GUARD_NONE.match(guard))
        if len(entry) > LESSON_MAX_LINES:
            problems.append(f"{where}: {lid} has {len(entry)} lines (max {LESSON_MAX_LINES})")
        for field in ("Cause:", "Fix:", "Guard:"):
            if not any(line.startswith(field) and line[len(field):].strip() for line in entry[1:]):
                problems.append(f"{where}: {lid} has no '{field}' line with text")
    return problems, ids


def _section(lines: list[str], title: str) -> list[str]:
    out: list[str] = []
    inside = False
    for line in lines:
        if HEADING.match(line):
            inside = line.strip().lstrip("#").strip().lower().startswith(title.lower())
            continue
        if inside and line.strip():
            out.append(line)
    return out


def check_now(path: Path, lessons: dict[str, bool]) -> list[str]:
    problems: list[str] = []
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) > NOW_MAX_LINES:
        problems.append(f"{path.name}: {len(lines)} lines (max {NOW_MAX_LINES})")
    if len(text) > NOW_MAX_CHARS:
        problems.append(f"{path.name}: {len(text)} characters (max {NOW_MAX_CHARS}, the session-start load)")
    traps = [line for line in _section(lines, "Active traps") if BULLET.match(line)]
    if len(traps) > TRAPS_MAX:
        problems.append(f"{path.name}: {len(traps)} active traps (max {TRAPS_MAX})")
    for line in traps:
        found = TRAP_ID.findall(line)
        if not found:
            problems.append(f"{path.name}: trap names no lesson id: {line.strip()}")
        for lid in found:
            if lid not in lessons:
                problems.append(f"{path.name}: trap names {lid}, which LESSONS.md does not hold")
            elif not lessons[lid]:
                problems.append(f"{path.name}: trap names {lid}, whose Guard is set; drop the trap")
    return problems


def check_text(path: Path) -> list[str]:
    problems: list[str] = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if EM_DASH in line:
            problems.append(f"{path.name}:{i}: em dash")
        if HOME_PATH.search(line):
            problems.append(f"{path.name}:{i}: home-folder path")
    return problems


def check_dir(notes: Path) -> list[str]:
    problems: list[str] = []
    lessons: dict[str, bool] = {}
    lessons_path = notes / "LESSONS.md"
    if lessons_path.is_file():
        found, lessons = check_lessons(lessons_path)
        problems += found
    now = notes / "NOW.md"
    if now.is_file():
        problems += check_now(now, lessons)
    for path in sorted(notes.glob("*.md")):
        if path.name not in EXCLUDED:
            problems += check_text(path)
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    root = Path(__file__).resolve().parent.parent
    parser.add_argument("--dir", type=Path, default=root / ".workshop")
    args = parser.parse_args(argv)
    if not args.dir.is_dir():
        print(f"no notes folder at {args.dir}; nothing to check")
        return 0
    problems = check_dir(args.dir)
    for problem in problems:
        print(f"FAIL {problem}")
    if not problems:
        print("workshop notes: ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
