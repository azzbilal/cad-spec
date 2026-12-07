# Claude review of the Codex build of L1-10 (twin add() keeps vals() live)

Branch loop/codex-l1-10-twin-gap-found-during, builder codex (72d0c15 tests, a305e58 fix), reviewer claude, 7 December 2026.

Skills consulted: cad-spec-numerical-validation (new twin tests). P31: the expected counts come from the
construction (top of a 20 x 20 x 6 box: one edge at +X, two parallel to X, so 2 and 3 stack entries).
P09 / FP26: each new branch needs a test that can see it, which found row 2.

Checks of the build:
- New tests fail on origin/main's twin: 10 failures (retained 1 entry, no refusal through `before`), for both
  `add(edges)` and `add(edges.vals())`; the one-entry case passes there, as 3491546 already fixed it.
- Real CadQuery 2.8.0 (repo venv), probe outside the tree: `>X` gives retained 2, `|X` gives retained 3,
  same list, first entry the box, for the Workplane and the list argument. Matches the trust-check entry.
- PR #61 (loop/twin-chamfer) adds no `_Unordered` or `.objects` use, so the rename to `_Stack` leaves it
  no stale name.

Findings:
- 1 Approach (mark kept on the stack list, set in place, not on the Workplane): differs from the item's example, same effect; a reference taken before the add is guarded too. Over-refusal only (`before[0]` is the box in CadQuery and is refused), allowed by D19: known limit (D19)
- 2 The new refusal branch in add() (stack list replaced by a plain list) had no test; without the guard it would raise AttributeError, not a refusal: fixed in 8e2c89c
- 3 trust-check L1-10 entry did not name that refusal: fixed in 5ec6c8d
