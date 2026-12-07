# Claude review of loop/codex-l1-04-fix-the-wrong-answer (L1-04, built by Codex)

Reviewed 7 December 2026 against origin/main 8e6c998..0092eff (commits cefe4db test, 0092eff fix).

Skills consulted:
- cad-spec-geometric-observation: the twin answers a measurement of the model's part; FP07 (silent wrong
  number) and "refusal over guessing" are the rule this change applies.
- cad-spec-numerical-validation: P31 (expected value from construction) and FP26 (probe set blind to a
  pattern) set what the tests must show and which bypasses to look for.

Verified:
- CadQuery 2.8.0, by a script file outside the tree: `faces("|Z")` of the twice-drilled plate holds 2 faces,
  `val()` is the top face, z = 3.0 (hand value 6 / 2); `last()` and `item(-1)` give z = -3.0. The old twin's
  `val()` gave z = -3: a wrong number. Polyline edge centres (6, 0, 0) and (12, 3, 0) match CadQuery.
- The new tests run against origin/main's cq_shim.py: 17 checks fail (val() returns z = -3, 10 pick paths
  not refused, indexing and item() not mirrored). On the branch they pass.
- Full check list green in the worktree: ruff (scripts, package), mypy, pytest 157 passed / 18 skipped,
  test_rubric, every scripts/test_*.py, check_release. No em dashes, no non-ASCII in the diff, no protected
  file, record or package file touched.

Findings:
- CHANGELOG entry did not name the newly mirrored `Workplane.item()` / `Workplane[i]` or the pick through
  iteration that stays open: fixed in 0789320.
- A pick made through iteration (`list(f.vals())[0]`, unpacking, `next(iter(...))`, a loop with `break`)
  still returns a face without refusal, a wrong-number path under D19: known limit (D19; trust-check.md 9.12
  lists it open; closing it would also refuse order-free iteration such as sums, a change of approach).
- Conflicts with PR #57 (loop/twin-edges-v2): cq_shim.py, 5 hunks (imports, `_Unordered`, `Solid.Faces`,
  `add()`, `faces()`), and CHANGELOG.md; this branch merges cleanly into main: known limit (the L1-04 item
  text: a conflict with #57 needs Bilal).
- `item()` and `__getitem__` on Workplane go beyond the item text: refused (no change needed; they mirror
  CadQuery 2.8, checked `f[0]` and `item(-1)` against CadQuery, and the refusal covers them).
- `workplane()` on several faces takes the first face's normal from a plain list: refused (the order only
  matters for coplanar faces with opposite normals; one OCCT-ordered selector cannot yield those with the
  shim's selectors, and an `add()` stack keeps the program's own order).
