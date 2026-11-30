# Blind review: hunt cases and cross-bore controls (feat/hunt-cases)

- Reviewer: agent-workshop blind-checker, fresh context, 30 November 2026.
- Inputs: only the full diff (tracked changes plus the untracked `scripts/kernel_suite_parts.py`, 2090 lines)
  and `docs/design/trust-check.md`, with the task's requirements as its checklist. No author reasoning.
- Static reading only: it was told not to run CadQuery while another heavy job ran.
- Triage by the author follows the review.

## Review (verbatim)

## Verdict: FIX FIRST

I read the change statically and ran no CadQuery. The hand-derived truths hold up. I re-derived every
closed form and each is correct: Pappus by edges with slab clipping, the bicylinder integrand, the 118
degree point cone, the spandrel centroid r(10-3pi)/(12-3pi), V/sin(theta) with the sine read off the unit
axis, the half-for-blind rule, the oblique and through lengths, and the disjointness and full-exit claims
in hunt1 and hunt2. Construction matches the truth assumptions. The xb_p4 tool now reaches z = +-42.4,
the xb_p6 bore exits through x = 30 at z <= 20.8 (block top at 25), and the hunt3 tool spans z -1 to 11
against a 1.25e-7 mm fillet sliver. The chain classifier and verdict logic are sound. Scope rules hold:
no change under `environments/cad_spec/cad_spec/`, `results/` or `docs/experiments/`, no em dashes, LF
line endings, and `KERNEL_TOL_JUMP_MM` stays at 1e-5. One real problem remains: the copied SDF truths
pair the coarse value with the fine value's error estimate, so the `part_pump` control is not shown to
be "correct" at its stated accuracy.

**Checklist items met:** 1 (hunt cases, provenance, which class catches each, case 3 stated plainly as
caught by none), 2 (additivity, though the numbers cannot be checked), 3 (controls, max edge tolerance
for each, two false flags stated), 4 (8.4, 8.5, and a proposal not applied), 5 (scope and text rules).
Item 3's "correct controls" is weakened by finding 1.

| # | Check | Result | Evidence |
|---|---|---|---|
| 1 | Goal met | PASS | Sections 8.2, 8.3, 8.6, 8.7 and code cover each item |
| 2 | Completeness | PASS | 19 new cases (10 hunt, 6 xb, 3 parts); 34 total; the 4 failures match the stated ones |
| 3 | Branches preserved | PASS | `boolean()` now takes TopoDS; every old call site was updated to pass `.wrapped` |
| 4 | Evidence is real | CANNOT CHECK | The generated report was not supplied; the R9 sweep script was deleted, only its output is pasted |
| 5 | Slop patterns | PASS, with minor items | Findings 2 and 3 |
| 6 | Irreversible actions | PASS | None |
| 7 | Codebase fit | Minor FAIL | Finding 4 |

### Findings

1. **Major.** `COPIED_TRUTH`, the `part_*` rows; design note 8.1 and 8.3. The truth is V(leaf 0.2), but
   the stated accuracy is |V(0.1) - V(0.2)|, which estimates the error of the finer V(0.1), not of
   V(0.2). All three SDF series fall as the leaf gets finer, yet OCCT's pump volume sits above V(0.2).
   OCCT minus V(0.1): pump 5.32, manifold 2.62, bracket 0.06; minus a Richardson value (p = 2): 6.82,
   5.13, 0.34; (p = 1): 9.82, 10.14, 0.90; stated accuracy 4.50, 7.52, 0.83. With the properly paired
   truth, `part_pump` comes out "unlabelled wrong". The two false-flag conclusions do not depend on this
   (`hunt1_full_nom` has a closed-form truth). Fix: use V(0.1) or a Richardson value with a stated order
   and a matching estimate, run leaf 0.05, or mark the three parts' volume verdict unresolved and count
   them only for false flags.
2. **Minor.** The additivity companion runs inside the observed child under an `enter()` breadcrumb,
   before the record is emitted. A companion crash would label the case `kernel_crash` (false flag on a
   control), and slow companions on a long chain could hit the 180 s case timeout. That contradicts
   "never part of a verdict". Fix: emit first, run it apart, or exclude its breadcrumb from
   `kernel_crash`.
3. **Minor.** The additivity boundary triplet does not hit the limit: (600 + tol) + 400 - 1000 is
   9.99999997e-07 while tol is 1.0000000000000002e-06, so `<=` changed to `<` still passes, and "just
   over" at 2 x tol lets a 2x looser threshold pass. Fix: exactly representable values, test at the
   limit bit for bit and just above it.
4. **Minor.** `scripts/kernel_suite_parts.py` is new without its own `scripts/test_<name>.py` or CI step.
   Only the profiles and `build_cross_bore` (via `xb_p2`) run in a blocking test; the hunt, manifold,
   pump and bracket builders run only in the non-blocking suite lane. Fix: a small test, or state why
   `test_kernel_defect_suite.py` covers it.
5. **Minor.** Only `xb_p2` and `xb_p5` are checked by hand; the 45 degree, blind angled and oblique-length
   truths have no check independent of OCCT. Fix: an independent plain-Python check.
6. **Nit.** `render_walk` and `additivity_of` read `o["volume"]` / `o["max_tol"]` and would raise
   `KeyError` on a null operand (unreachable today: `clean()` of a null raises in the child).
7. **Nit.** Design note 8.7 gives one edge tolerance (1.86e-7) for `xb_p1` and `xb_p4`; 8.3 gives 1.85e-7
   for `xb_p1`. Section 8.6 credits the `sph_fuse` catch (+0.0313 mm3) to the fuse, while the numbers
   say it comes from the companion common's +0.0314 error (the fuse itself is 1.4e-4 low).

### Not checked

Every measured number (needs the generated report), the R9 sweep script (deleted; only its output is
pasted), whether `kernel_suite_parts.py` matches occt-hunt `cfad533` line for line, and the self-test
(not run, per instructions).
