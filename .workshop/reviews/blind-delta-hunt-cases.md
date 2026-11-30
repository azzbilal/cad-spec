# Blind delta review: fix round on hunt cases (feat/hunt-cases)

- Reviewer: agent-workshop blind-checker, fresh context, 30 November 2026, static reading only.
- Inputs: the two earlier reviews (`codex-hunt-cases.md`, `blind-hunt-cases.md`), the interdiff between
  the reviewed patch and the fixed one, the current full patch, and the changed files.

## Verdict: FIX FIRST (wording only; the code is sound)

Every code finding of both reviews is fixed in code, and the SDF truth arithmetic checks out. No fix
introduces a material defect. One claim is wrong: the CHANGELOG ("can no longer change a verdict, even
by crashing") and design note 8.9 ("cannot change a verdict") say the additivity prototype cannot change
a verdict. It still can: the companion runs in the child before the primary record is emitted, so a
crash under its breadcrumb discards the primary result and the case becomes "harness error" (a failing
verdict). The fix only stops it being labelled `kernel_crash`. Correct the wording or emit first.

## Prior findings

| Finding | Status | Evidence |
|---|---|---|
| Codex P1, untracked helper | fixed (packaging) | not ignored; must be `git add`ed before the commit |
| Codex P2 / blind 2, additivity isolation | partly | exceptions leave the call unchecked; a crash is a harness error, not `kernel_crash`; a crash or timeout still loses the primary call |
| Codex P2, shell observed before it builds | fixed | `MakeThickSolidByJoin` runs inside `make()`, within breadcrumb and timing |
| Codex P2, null result lost in cast | fixed | `_keep` raises before the cast; `chain_record` returns a final null record |
| Codex P2, earlier path mismatch hidden | fixed | path check before the loud-failure branch; test would fail under the old order |
| Codex P2, calls lost on later crash | fixed | calls emitted as they finish, kept by `parse_child`, shown as events and in the walk |
| Codex P3 / blind 3, inexact triplet | fixed | VA = 0, VB = 1: residual and tolerance are the same double; `nextafter` either side |
| Blind 1, SDF pairing | fixed | leaf 0.05 paired with \|V(0.05) - V(0.1)\| |
| Blind 4, no test for the parts module | fixed | docstring states coverage; `test_real_chains` runs every builder |
| Blind 5, cross-bore hand checks | fixed | all six checked by hand (AGM elliptic integrals) |
| Blind 6, null operand KeyError | fixed | guards plus a test |
| Blind 7, number mismatches | fixed | 8.7 edge tolerances; 8.6 credits the `sph_fuse` catch to its companion |

SDF numbers recomputed: manifold 2.69773 (stated 2.6978), pump 5.30842 (5.3085), bracket 0.19939
(0.1994); OCCT minus truth -0.0751, +0.0096, -0.1374. The pump's 5.3085 does not follow from the
printed V(0.1) = 166866.3078 (which gives 5.3084); print it in full or round from the printed value.
The pump's differences grow (4.50, then 5.31): say it shows no sign of convergence.

## New findings

1. Low (docs honesty): the "cannot change a verdict" wording, as above.
2. Nit: when the companion raises, its `enter()` breadcrumb is never closed; a later crash outside any
   breadcrumb would be blamed on the prototype (harness error instead of unlabelled wrong; both fail).
   Fix: `leave` in a `finally`.
3. Nit: on a crashed chain, an earlier path mismatch in `calls_before` is not checked. No current case
   expects a crash.
4. Nit (tests): "the shell is observed" checks only the label (undoing the `make()` fix still passes);
   the child-side null branch and `_keep` emission are covered only by synthetic records; the parts'
   `is_correct` uses SDF slack (0.2 to 2.7 mm3), so builder errors below that pass.
5. Nit (stale text): design note line 458 still says the SDF truth is "copied".

## Not checked

The self-test and suite runs, measured numbers and timings, and line-for-line match with occt-hunt.
