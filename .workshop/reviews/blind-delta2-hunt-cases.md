# Blind delta review 2: rulings D5 to D8 (feat/hunt-cases)

- Reviewer: agent-workshop blind-checker, fresh context, 30 November 2026, static reading only.
- Inputs: this round's interdiff (rulings D5 to D8 plus the Windows `SetErrorMode` change; its baseline
  also predates three small fixes reviewed in the previous round), the current full patch, and the
  changed files. Checklist: the four rulings as written by the project owner.

## Verdict: FIX FIRST (one medium finding; the rest are low)

The four rulings are encoded and the code matches the claims. No additivity code is left; ruff passes;
no em dashes; nothing changed under `environments/cad_spec/cad_spec/`, `results/` or
`docs/experiments/`. One finding: the known-miss verdict is wider than ruling D6 states; any
unlabelled wrong outcome of `hunt3_*` passes, including a process crash. The 34/34 run and the 8.10
numbers were not checked (no run output supplied, suite not run by instruction).

| Ruling | Status | Evidence |
|---|---|---|
| D5 relative tolerance rule | met | `tolerance_increase` and its use in `classify`; exact triplet with zero operand tolerances, "no absolute form left", inherited 3.34e-5; real-chain "no kernel label" on the two former false flags |
| D6 volume bounds, known miss | partly | bounds correct in sign and direction, tolerance stated; sphere explanation in 8.10; gap: finding 1 |
| D7 additivity removed | met | only report text mentions it; `hasattr` guard in the self-test; negative result kept in 8.6 |
| D8 resolution floor | met | design note D8 and 8.10, CLAUDE.md rule 9; generators comply (`tasks.py` 0.5 mm grid and 0.5 rounding) |
| SetErrorMode | met | guarded by `os.name == "nt"` |

## Findings

1. **Medium: a crash or a different wrong result passes as "known miss".** If a `hunt3_*` child dies
   while no breadcrumb is open (operand `describe`, `pristine` copies, `.clean()`, primitive building),
   `classify` returns None and `is_correct` is False, so the verdict is "known miss" and the run passes;
   before this round it was "unlabelled wrong". On OCCT 8.0.1 any other wrong returned volume or solid
   count would also pass, although D6 covers only the observed miss. No self-test covers it. Fix:
   require `status == "returned"`, pin the ruled wrong volume (checked within slack), and test a crash
   and a different wrong volume.
2. **Low.** Design note 2.1 table row keeps "AND result max tolerance above DR-KERNEL-TOL-JUMP" and
   appends the D5 condition; the code applies only the relative one. Rewrite as the single D5 condition.
3. **Low.** "Every wrong answer there is the exact volume of a nearby legal configuration" is not shown
   for `sph_fuse` (only inside [max, sum]); 2.1 says the re-measurement gave "the same result" though D6
   caught `hunt1_full` downstream of its invalid shape. Say "a geometrically possible volume" and
   "caught only downstream of an invalid shape".
4. **Low.** CHANGELOG says "the known-miss verdict (exact triplets)"; the known-miss checks are plain
   cases. Drop it from the triplet clause.
5. **Low.** "resolves a coaxial step only from 4e-7 to 5e-7 mm" (CLAUDE.md rule 9, CHANGELOG) can read as
   "only steps in that range". Say "the smallest coaxial step R9 resolves lies between 4e-7 and 5e-7 mm".
6. **Low.** `SetErrorMode` replaces the inherited mode; usual pattern `GetErrorMode() | 0x0003`. Cosmetic.
7. **Low.** Section 8.9 still describes the removed prototype's crash handling as current; tag it
   "superseded by D7".

## Not checked

The 34/34 run and its counts, every margin and increase in 8.10, that the self-test passes, the
`codex sandbox` popup claim, and occt-hunt's `volume_inconsistent`.
