# Claude review of loop/codex-l1-04-fix-the-wrong-answer (L1-04, built by Codex)

Reviewed 7 December 2026 against origin/main d677da6 (Codex commits cefe4db test, 0092eff fix).

Skills consulted:
- cad-spec-geometric-observation: the twin answers a measurement of the model's part; a pick it cannot
  reproduce must refuse, never guess.
- cad-spec-numerical-validation: what the tests must show and which pick paths they cannot see.
Relevant principles:
- Refusal over guessing / FP07 (silent wrong number): every multi-face pick path the mark reaches must raise
  NotSupported; checked 16 paths, and recorded the iteration paths it does not reach (below).
- P31 (expected value from construction): the plate's top face is z = 6 / 2 = 3 mm and polyline edge 2 has
  centre (12, 3, 0) from its end points; both confirmed in real CadQuery 2.8.0 by script files outside the
  tree, never from the twin.
- P09 / P26 (a test set is a sampling plan): the build added answered paths (`item(i)`, `w[i]`) tested only
  at index 0; added index 1, slice and sequence checks (c87fe48).
Domain: exact_brep_analytic (the twin's own B-rep model; no mesh or point data).

Verified:
- CadQuery 2.8.0: `faces("|Z")` of the twice-drilled plate holds 2 faces; `val()` is the top face, z = 3.0;
  `last()` and `item(-1)` give z = -3.0. The old twin's `val()` gave z = -3: a wrong number.
- The new tests run against origin/main's cq_shim.py fail (val() returns z = -3, 10 pick paths not refused,
  indexing and item() not mirrored). On the branch they pass.
- Full check list green at the branch head: ruff (scripts, package), mypy, pytest 157 passed / 18 skipped,
  test_rubric, every scripts/test_*.py, check_release; check_workshop_notes in the main tree. No em dashes,
  no non-ASCII in the diff, no protected file, record or package file touched.

Findings:
- CHANGELOG entry did not name the newly mirrored `Workplane.item()` / `Workplane[i]` or the still-open pick through iteration: fixed in 0789320.
- `item(i)` and `w[i]` / `w[a:b]` / `w[[i]]` were new answered paths tested only at index 0: fixed in c87fe48 (index 1, slice and sequence on an ordered polyline, hand value (12, 3, 0), fails on origin/main).
- A pick through iteration (`list(f.vals())[0]`, unpacking, `next(iter(...))`, a loop with `break`) still returns a face unrefused: refused (outside the picks the item lists; closing it would refuse order-free iteration such as sums, a change of approach; open in trust-check.md 9.12 and listed for Bilal under D19).
- Conflicts with PR #57 (loop/twin-edges-v2) in cq_shim.py, 5 hunks (imports, `_Unordered`, `Solid.Faces`, `add()`, `faces()`), and CHANGELOG.md; merges cleanly into main: refused (the item rules that a conflict with #57 needs Bilal; recipe in the PR body; label needs-bilal).
- `item()` and `__getitem__` on Workplane go beyond the item text: refused (no change needed: they mirror CadQuery 2.8, checked against CadQuery, and the refusal covers them).
- `workplane()` on several faces takes the first face's normal from a plain list: refused (order matters only for coplanar faces with opposite normals; no single selector of the shim yields those, and an `add()` stack keeps the program's own order).
