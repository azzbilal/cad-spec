# Kernel trust check: design note

Status: reviewed 29 November 2026; rulings D1 and D2 recorded in section 2.3, D3 and D4 on
30 November 2026 (same section). PR 1 and PR 5 are built on branch
`feat/kernel-defect-suite`; the probes below predate them. Section 8
(30 November 2026, branch `feat/hunt-cases`) adds the occt-hunt cases and
correct part controls, and proposes a corrected `DR-KERNEL-TOL-JUMP`
awaiting a ruling. Section 9 (1 December 2026, branch `feat/dual-engine-probe`)
measures a dual-engine cross-check with manifold3d and proposes how a scorer
could use it; it has its own measurement conditions. Rulings D9 to D12
(1 December 2026) are in section 2.3 and 9.9. Every
number below was observed on this machine (Windows 11, Python 3.12.10,
cadquery 2.8.0, cadquery-ocp 7.9.3.1.1, in-process as in `reuse` mode)
with throwaway probe scripts that were deleted afterwards. Their raw output
is copied into the appendix.

```text
Skills consulted:
- cad-spec-metrology-router: the task touches measure.py, gates and a defect suite
- cad-spec-conformity-decision: kernel failures become verdicts and labels
- cad-spec-geometric-observation: a shape the kernel cannot vouch for is refused, not measured
- cad-spec-uncertainty-and-error: kernel tolerance growth is a kernel tolerance quantity, not slack or uncertainty
- cad-spec-numerical-validation: the defect suite, its truth source and its controls
Relevant principles:
- P30 (false pass costs more than false reject): per-operation data comes from the
  untrusted process, so it may add a failure or name one, never make a part pass.
  Excluding kernel failures from scoring is rejected because a policy could provoke them.
- Precondition of conformity-decision (observation `ok` before any predicate): a
  kernel failure stops evaluation before the requirements, like a build failure.
- FP07 / refusal over guessing: "the kernel said done" is not evidence that the shape
  is the one the code asked for; when a check fails the answer gets a reason, not a number.
- EDR-006: max tolerance and boundary consistency are kernel geometric tolerance
  (1e-7 mm, form decisions only). No field in this design is called "uncertainty".
- P31: probe truth comes from construction (analytic volumes, polygon clipping in plain
  Python), never from OCCT. P09 / FP26: every class gets a kernel-wrong case AND a
  negative control with the same symptom. P26 / FP24: zero flags on 20 real answers
  is coverage evidence for that sample, not proof.
Domain: exact_brep_analytic
```

## 1. What "trust" means here

The scorer measures a solid and believes the numbers. Trust is the claim
that the solid it measures is the one the kernel says it built:

> A shape is trusted when it is not null, holds at least one solid, passes
> the kernel's own validity check, has edges that lie on its faces at the
> form tolerance (1e-7 mm), and, for every modelling operation we can watch,
> did not come out of an operation that broke an invariant every correct
> result must satisfy.

Trust is not correctness. A trusted shape can still be the wrong plate; that
is the requirements' job. Trust failure is "the measurement cannot be relied
on", and the conformity rule says nothing is evaluated on such a shape.

Two layers, with different roles:

| Layer | Runs where | Role | Can change a reward? |
|---|---|---|---|
| Final-shape checks | trusted side, on the BREP after `load_brep` | authority: decides whether the shape is measured at all | yes (it already does, through the gates and R9) |
| Per-operation checks | untrusted side, inside the model's run | attribution: says whether a defect came from a kernel operation on good inputs | only towards failure, never towards a pass (section 2.3) |

### 1.1 Final-shape checks, in order (cheap first)

Costs are medians over 20 real answers (section 3).

| # | Check | Reuses | Cost |
|---|---|---|---|
| F1 | BREP not null after reading | `load_brep` (`measure.py:462`, "result geometry could not be read") | in `load_brep` |
| F2 | at least one solid, counted BEFORE the bounding box | `_count(topo, TopAbs_SOLID)` (`measure.py:897`). Today the box comes first and an empty compound fails as "shape could not be measured: Bnd_Box is void" (observed) | 0.01 ms |
| F3 | solid, shell and loose counts | `solid_count`, `shell_count`, `loose_count`; gates `single_solid` and `clean_solid` (`rubric.py:170-180`) | in `measure` |
| F4 | kernel validity at stored tolerances | `valid` (`BRepCheck_Analyzer`, `measure.py:956`) | 0.91 ms |
| F5 | volume > 0 | `measure.py:903` | 0.33 ms |
| F6 | max stored tolerance (new, diagnostic) | new: `ShapeAnalysis_ShapeTolerance().Tolerance(shape, 1)` | 0.01 ms |
| F7 | valid with every tolerance forced to 1e-7 mm | `_boundary_consistent` (`measure.py:600`); feeds R9 through `form_verdict` | 1.66 ms |

F1 to F5 and F7 already exist in the strict measurement, so the final layer
adds 0.02 ms per answer (F2 reorder and F6). What it adds is not detection
but a NAME: today every one of these failures is reported as a model
failure. On its own the final layer cannot tell a kernel fault from a model
mistake; only the per-operation layer can.

### 1.2 Per-operation checks, in order (cheap first)

Run after each watched kernel call, on its operands and its result:

| # | Check | Reuses | Measured cost |
|---|---|---|---|
| O0 | breadcrumb: name of the operation being entered, written before the call | new | negligible |
| O1 | null result: the watched call raised `ValueError("Null TopoDS_Shape object")` from CadQuery's `shapetype` (`shapes.py:396`). `_bool_op` ends with `Shape.cast(op.Shape())`, so a null never comes back as a value; the hook catches the exception inside the watched call and re-raises it with the label | CadQuery `shapetype` | negligible |
| O2 | solid count and volume of operands and result | `_count`, GProp volume | included in O-total |
| O3 | result valid when every operand was valid | `BRepCheck_Analyzer` as in `measure` | included |
| O4 | result boundary consistent when every operand was | `_boundary_consistent` | included |
| O5 | max tolerance of result against operands | F6 | included |
| O-total for O1 to O5 | | | 1.34 ms per operation |
| O6 | OCCT warning report of the boolean (optional) | new, see 1.3 | 0.57 ms per watched operation (mean over all ops) |

### 1.3 A fact that shapes the design: OCCT warnings are hidden

CadQuery 2.8.0 `Shape._bool_op` (`cadquery/occ_impl/shapes.py:1385`) calls
`op.Build()` then `op.Shape()`. It never reads the operation's report. In
OCP 7.9.3.1.1 it could not: `BRepAlgoAPI_Cut`, `_Fuse` and `_Common` expose
only `IsDone`, `FuzzyValue` and `SetFuzzyValue` (observed with `dir()` and
the class MRO; the likely cause, not verified, is that OCCT inherits
`BOPAlgo_Options` as a protected base). `BOPAlgo_BOP`, `BOPAlgo_PaveFiller`
and `BRepAlgoAPI_Check` do expose `HasWarnings` and `GetReport`. O6
therefore RE-RUNS the boolean as PaveFiller plus `BOPAlgo_BOP` to read the
warnings. That is a second execution of the same algorithm on the same
inputs, not a reading of the first one; the design must say so wherever O6
is used. `BRepAlgoAPI_Check` on the operand pair (argument analysis) said
"valid" on every probe, including the ones that failed, so it is not used.

## 2. Failure taxonomy

### 2.1 Classes

Every class states the invariant that separates a kernel fault from correct
geometry, and the negative control that has the same symptom but is correct.
A class without such an invariant would name a symptom, not a fault.

| Label | Invariant broken (detection) | Negative control (same symptom, correct) | Observed on OCCT 7.9.3? |
|---|---|---|---|
| `kernel_crash` | the process died with an access violation or a fatal signal while a breadcrumb (O0) was open: a correct kernel never ends the process | model code that calls `os._exit` or kills its own process: no breadcrumb open, keeps today's label | yes: CQ-editor #270 fillet r = 3 ends with 0xC0000005 |
| `kernel_null_result` | a watched operation produced a null shape after reporting done (O1: the null raises inside the watched call). A done builder never returns null | model code that builds `TopoDS_Shape()` itself, outside any watched operation: stays a model failure | simulated only (see 4.3) |
| `kernel_empty_result` | a watched operation returned no solid AND either (a) the result must hold material (fuse of non-empty operands; cut with V(A) - V(B) above slack) or (b) O6 reported warnings | cut of a solid by a strictly larger coaxial one: empty, correct, no warnings (`cyl_cutrev`) | yes: sphere cut with a 1e-4 offset |
| `kernel_invalid_shape` | result fails `BRepCheck` while every operand passed (O3) | an operation on an operand the model had already made invalid: not attributed | not produced by any probe; since 30 November, yes: occt-hunt case 1 (section 8.2) |
| `kernel_solid_count` | fuse of two single solids that overlap with positive volume (V(result) < V(A) + V(B) - slack) gives more than one solid; or any fuse gives more solids than its operands hold together. No rule for cut or common | cut of a box by its 0.01 degree turned copy: 4 solids, correct (`tilt_cut`); fuse of two disjoint boxes: 2 solids, correct (`fuse_disjoint`) | not produced by any probe |
| `kernel_tolerance_inconsistent` | result fails `_boundary_consistent` while every operand passed, with no fuzzy value set, AND the call raised the largest stored tolerance by more than `DR-KERNEL-TOL-JUMP` (1e-5 mm, 100 times the form tolerance; rulings D3 and D5) over the largest operand tolerance (until ruling D5, 30 November 2026: result max tolerance above 1e-5 mm) | a loft and `cutThruAll` (the #270 part before its fillet): valid, max tolerance 9.0e-7 mm, fails `_boundary_consistent`, and is correct B-spline geometry. Below the threshold (provisional, ruling D3) | yes: sphere common and fuse with a 1e-4 offset, max tolerance 9.17e-5 mm |
| `kernel_warning` (diagnostic, not a failure class) | O6 reported a warning on an operation that said done | none needed: it never decides a verdict on its own (section 2.3) | yes: 16 warnings on each sphere case, 0 on 159 operations of 20 real answers |

Not in the taxonomy: an operation that says not done (fillet r = 1.5 raised
`StdFail_NotDone`). The kernel told the truth; that is a loud failure and
stays a model failure, as today.

Not used as a detector: the measure-theory volume bounds (fuse between
max(VA, VB) and VA + VB, and so on). They held on every probe, including the
wrong sphere results, so they discriminated nothing here. They remain only
inside the `kernel_empty_result` rule (a), where they make some empties
impossible. (30 November 2026: re-measured on every case as a prototype under
ruling D6. Same result on every probe; the bounds caught only a result fed by an
already invalid shape (occt-hunt case 1). Why, in section 8.10.)

### 2.2 Which check discriminated, on the probes that failed

| Probe | Truth (construction) | OCCT result | What separated it from correct |
|---|---|---|---|
| `sph_cut` | 0.0314159 mm3 | empty, valid, done | only O6 warnings: same symptom as `cyl_cutrev` otherwise |
| `sph_common` | 4188.7588 mm3 | 4188.7902 mm3 (all of A), valid, done | O4 (boundary consistency) and O5 (tolerance 1e-7 to 9.17e-5), plus O6 |
| `sph_fuse` | 4188.8216 mm3 | 4188.8215 mm3 (1.4e-4 low), valid, done | O4, O5, O6 |

Both sphere operands were measured too: valid, boundary consistent, max
tolerance 1e-7 mm, 1 solid each. The jump to 9.17e-5 mm therefore came from
the operation, which is what the O4 and O5 attribution rules need.

### 2.3 Verdicts

Fail closed means reward 0, never a pass and never "not scored".

| Class | Today (observed or read) | Proposed | Retry |
|---|---|---|---|
| `kernel_crash` | reuse: "scorer worker died while executing model code", retried once, then 0 (observed). Fork: "rollout process exited without a result", not in `_RETRY_PREFIXES`, 0 (from reading `measure.py:1217`, not observed) | fail closed, label with the operation name from the breadcrumb | once, on a fresh worker (already the case in reuse; to add in fork) |
| `kernel_null_result` | "execution failed [raised in cadquery: shapetype]: ValueError: Null TopoDS_Shape object", 0, counted as a model failure (observed with a simulated null) | fail closed with the label | once, on a fresh worker: the memory-pressure null of 27 November was transient |
| `kernel_empty_result` | "shape could not be measured: Bnd_Box is void", 0 (observed) | fail closed with the label | no: deterministic |
| `kernel_invalid_shape` | gate `clean_solid` fails, 0 | fail closed with the label | no |
| `kernel_solid_count` | gate `single_solid` fails, 0 | fail closed with the label | no |
| `kernel_tolerance_inconsistent` | R9 fails, partial credit (8 of 9 if the rest passes) | partial R9 score kept, label added (ruling D2 below) | no |
| `kernel_warning` | not seen | recorded in the report only | no |

Rules common to all classes:

1. Labels live in a NEW report field (`kernel_failure`, plus a list
   `kernel_events` for diagnostics). Recorded rows keep their error text, and
   old scorer versions produce exactly the text they produce today.
2. Per-operation findings never make a part pass. A model can bypass the
   hooks (call OCP directly) or overwrite them (the `null_bool` probe
   replaced `_bool_op` itself), so they cannot be a security gate. Forging a
   kernel label gains nothing because no label ever raises a reward.
3. Masking kernel failures out of a training batch instead of scoring 0 is
   rejected: that would let a policy provoke a kernel label to avoid a zero.
4. In L5, a kernel failure is a G1 (build) failure with the label as its
   reason. It is not `out_of_scope`: the observation was never reached.

Rulings (Bilal, 29 November 2026):

- **D1. Per-operation flags on an answer whose final shape passes every
  trusted check: no score change.** The flags are recorded in
  `kernel_events` only. This holds until PR 2 has measured the false-flag
  rate on the saved dev and train answers. Promoting any class to a score
  change after that is a new decision, taken with that rate in hand, and
  needs a new scorer version.
  Options that were weighed: (a) record only, (b) fail closed. Reason for
  (a): the final layer is the authority, and the per-operation symptoms have
  known correct look-alikes (B-spline tolerance; warnings not yet measured
  at scale).
- **D2. `kernel_tolerance_inconsistent` attributed to a kernel operation:
  keep the partial R9 score and add the kernel label.** The reward is the
  one the delivered part earns today (R9 fails, the other requirements are
  scored as usual); `kernel_failure` names the class.
  Options that were weighed: (a) fail closed, reward 0, (b) partial R9
  score plus label. Reason for (b): the argument for (a) applies to every
  boundary-inconsistent shape, attributed or not, and the 0.5.0 limits are
  0.1 mm, so a 9e-5 mm effect moves a dimension verdict only within 9e-5 mm
  of a limit. Making only attributed cases stricter would treat two
  identical shapes differently. If this matters, R9 itself is revisited, not
  the trust check.
- **Eval summaries count kernel-labelled answers separately.** Every summary
  that reports a pass rate or a mean reward also reports the number of
  answers with a non-empty `kernel_failure`, per class, and the same pass
  rate and mean reward computed with those answers excluded. The headline
  figure stays the one over all answers. The exclusion exists so that a
  benchmark can drop kernel-labelled answers; training rewards never
  exclude them (rule 3 above). Answers that only carry `kernel_events`
  (D1) are counted in their own line, not excluded.

With these rulings, the verdict column for `kernel_tolerance_inconsistent`
is "partial R9 score plus label", and `kernel_warning` stays a recorded
event.

Rulings (Bilal, 30 November 2026):

- **D3. `DR-KERNEL-TOL-JUMP` stays at 1e-5 mm, provisional.** It is
  revisited after PR 2's replay of saved answers. No score depends on it
  (D1, D2). The PR 1 self-test pins the comparison (strictly above: just
  under and at are not flagged, just over is); the value itself rests on two
  data points only (9.0e-7 mm on a correct part, 9.17e-5 mm on the wrong
  sphere results).
  Note added 30 November 2026 (section 8.7), the ruling itself unchanged:
  the suite now observes twelve boundary flips, and at 1e-5 mm the rule
  flags two correct parts (inherited 3.34e-5 mm vertex tolerance). A
  corrected rule is proposed in 8.7 and awaits a ruling.
- **D4. `fillet_3` has no valid result.** On the #270 part the land between
  adjacent slots is 3 mm (slot pitch 10 mm, slots 7 mm); a 3 mm fillet on
  the slot rims cannot fit it, so the only correct kernel outcome is an
  error. If OCCT ever returns a shape for `fillet_3`, the verdict is
  `kernel_invalid_shape`, never "correct" and never judged by volume. A
  crash stays `kernel_crash`. In the defect suite the case allows exactly
  those two labels (a crash must happen inside the fillet), and the
  kernel's own "not done" (`StdFail_NotDone`) is its correct answer. Any
  other exception is a harness error until it has been seen and ruled on:
  none has been observed (r 1.5 and r 2 give `StdFail_NotDone`, r 3
  crashes).
  This attribution comes from construction knowledge the suite has; a
  scorer hook cannot know it for an arbitrary answer.

Rulings (Bilal, 30 November 2026, after section 8; results in 8.10):

- **D5. `DR-KERNEL-TOL-JUMP` is relative.** A boundary flip is attributed
  to the kernel when the call raises the largest stored tolerance by more
  than 1e-5 mm over the largest operand tolerance (O5). The value stays
  1e-5 mm (D3).
- **D6. Volume bounds, prototype.** A cut removes at most the tool, a common
  is no larger than either operand, a fuse lies between the larger operand
  and the sum. They use the operands' own volumes only, with a tolerance
  from the volume computation's own precision. They would become
  `kernel_volume_bound` if they caught occt-hunt case 3 with no false flag;
  otherwise case 3 is a documented known miss. They did not catch it, so
  case 3 stays a known miss in the suite's expectations: missed by
  single-engine checks, caught by the dual-engine prototype (section 9).
  (Wording ruled 1 December 2026, D12.)
- **D7. Additivity is removed as a detector.** Its negative result stays
  in 8.6.
- **D8. Resolution floor.** The smallest coaxial step R9 resolves lies
  between 4e-7 and 5e-7 mm (8.5). That is cad-spec's resolution floor, with no scorer
  change. Task and spec generators never produce a feature smaller than
  1e-6 mm (rule in 8.10 and CLAUDE.md).

Rulings (Bilal, 1 December 2026, after section 9; encoded in 9.9):

- **D9. A dual-engine disagreement is logged only.** It changes no verdict
  and no reward until zero false flags are confirmed on held-out data: the
  saved-answer replay (PR 2) and the real-designs pilot in occt-hunt/real.
- **D10. The Euler characteristic is recorded only.** The volume change and
  the solid count are the deciding quantities of the dual-engine check.
- **D11. Truths of the three occt-hunt parts.** The SDF truths stay. The
  twins' volumes are added alongside them as a second, independent truth.
  Nothing is replaced.
- **D12. D6 reworded.** Case 3 keeps its suite expectation as a known miss;
  D6 now says it is missed by single-engine checks and caught by the
  dual-engine prototype (section 9).

## 3. Where it hooks in, and what it costs

Measured on 20 real answers: the saved Qwen3.5-9B screening run on the dev
split (`results/training/screening/qwen3.5-9b-t0.7-x8-2k.jsonl`, split
"eval"), 5 built answers per tier L1 to L4, rewards 0 to 1. In-process,
median of 3 repetitions per answer, 32 logical CPUs.

| Stage | Median per answer | Max | Sum over 20 |
|---|---|---|---|
| build (exec model code and write BREP) | 14.81 ms | 19.26 | 295.5 ms |
| load BREP | 1.99 ms | 2.46 | 41.0 ms |
| strict measure | 55.58 ms | 80.70 | 1023.6 ms |
| **baseline total** | | | **1360.0 ms** |
| final checks F1 to F7, run standalone | 2.93 ms | 4.51 | 57.5 ms (4.2%) |
| final checks, NEW work only (F2 reorder, F6) | 0.02 ms | 0.03 | 0.4 ms (0.03%) |
| per-operation O1 to O5 | 10.13 ms | 17.89 | 212.3 ms (15.6%) |
| per-operation O6 (warning re-run) | 4.82 ms | 6.31 | 90.2 ms (6.6%) |
| watched operations per answer | 7 | 27 | 159 |

Coverage of the per-operation figure: four patched entry points only,
`Shape._bool_op` (covers `Workplane.cut`, `union`, `intersect`, `hole`,
`cutThruAll`, `Shape` and `Compound` booleans), `Shape.clean`,
`Mixin3D.fillet` and `Mixin3D.chamfer`. NOT watched: the free-function
boolean API (`shapes.py:6612`), loft, extrude, revolve, sweep and shell
builders, and any direct OCP call. The 15.6% is a lower bound for that
coverage. Flags raised on the 20 answers: none, by any check, including O6.

| Option | Cost | Coverage | Trust | Gives attribution? |
|---|---|---|---|---|
| Final shape only | +0.02 ms per answer | every answer, every construction route | trusted side | no: every failure still reads as a model failure |
| Per operation only | +10 ms (+15 ms with O6) per answer, about +16% (+22%) | lower bound above; a model can bypass it | untrusted side | yes |
| **Both (recommended)** | as per operation | final layer complete, per-operation layer best effort | final layer decides, per-operation layer names | yes |

For scale: 15 ms per answer is 1.5 s per 100 answers, against about 7 s of
baseline build and measure for the same 100.

## 4. Defect suite

### 4.1 Design

- One script, `scripts/kernel_defect_suite.py`, each case in its own
  subprocess (a crash must not end the suite), with a self-test on synthetic
  data and a CI step.
- Every case is a pair: a kernel-wrong case and its negative control, both
  built from construction parameters with the truth computed in plain Python.
- Expectations are written as "correct result, OR the named failure". A case
  never asserts "OCCT fails": the same suite runs on an OCCT 8 lane (section
  5), where a fixed bug must make the case pass, not break the suite. What
  must never happen is the third outcome: wrong result with no label.
- Accuracy: volumes by `BRepGProp` at 1e-10; a probe counts as correct when
  |V - V_true| <= 1e-9 x max(VA, VB) mm3.
- The report lists every case by ID with the OCCT version, the observed
  outcome and the label, as P38 asks.

### 4.2 Cases and what OCCT 7.9.3 did today

In the last column, "signal observed" means the probe measured the quantity
the check would use; "by design, not run" means the check itself (hooks,
breadcrumbs) does not exist yet and the cell states what it is designed to do.

| Case | Class it tests | OCCT says done? | Shape valid? | Solids | Truth vs result | Silent failure today? | Proposed check catches it? |
|---|---|---|---|---|---|---|---|
| `cyl_cut` r 1.00001 minus r 1, h 10 | empty, tolerance | yes | yes | 1 | 6.283217e-4 vs 6.283217e-4 mm3 (error -1.3e-14) | no | nothing to catch, no false flag |
| `cyl_cutrev` r 1 minus r 1.00001 (control) | empty | yes | yes (empty) | 0 | 0 vs 0 | no | correctly NOT flagged (no warnings) |
| `cyl_fuse` | solid count | yes | yes | 1 | error +3.6e-15 mm3 | no | no false flag |
| `cyl_common` | empty | yes | yes | 1 | error 0 | no | no false flag |
| `cyl_cutthru` tool taller, only side faces near-coincident | tolerance | yes | yes | 1 | error -1.3e-14 mm3 | no | no false flag |
| `sph_cut` r 10, offset 1e-4 | empty | yes | yes (empty) | 0 | 0 vs 0.0314159 mm3 | **yes** | yes, signal observed: 16 O6 warnings (TooSmallEdge, UnableToOrientTheShape) give `kernel_empty_result` by rule (b). Volume bounds: no. Today's scorer: 0, "Bnd_Box is void", blamed on the model |
| `sph_common` | tolerance | yes | yes | 1 | 4188.7902 vs 4188.7588 mm3 (+0.0314, all of A) | **yes** | yes, signal observed: O4 false and tolerance 9.17e-5 mm on consistent operands give `kernel_tolerance_inconsistent`; O6 warnings. Volume bounds: no |
| `sph_fuse` | tolerance | yes | yes | 1 | 4188.82148 vs 4188.82162 mm3 (-1.4e-4) | **yes** | yes, signal observed: same as `sph_common` |
| `tilt_fuse` box 10, turned 0.01 degree | solid count | yes | yes | 1 | error -1.1e-13 mm3 | no | no false flag |
| `tilt_cut` (control) | solid count | yes | yes | 4 | error -1.1e-13 mm3; 4 slivers are correct | no | correctly NOT flagged (no count rule for cut) |
| `tilt_common` | | yes | yes | 1 | error +3.4e-13 mm3 | no | no false flag |
| `fuse_disjoint` two boxes 10, 10 mm apart (control) | solid count | yes | yes | 2 | 2000.0 vs 2000 mm3; 2 solids are correct | no | correctly NOT flagged (no overlap, so the one-solid rule does not apply) |
| `fillet_3` CQ-editor #270 | crash | no answer: process ends with 0xC0000005 | n/a | n/a | n/a | crash, not silent | by design, not run: `kernel_crash` through the breadcrumb. Observed today: 0, "scorer worker died while executing model code" after one retry. Ruling D4: infeasible (3 mm fillet on a 3 mm land), so a kernel error is correct and any returned shape is `kernel_invalid_shape` |
| `fillet_1.5` same part | not done | no: `StdFail_NotDone` | n/a | n/a | n/a | no (loud) | out of scope, stays a model failure |
| `fillet_1` same part | | yes | yes | 1 | no analytic truth | unknown | no symptom raised |
| `fillet_input` loft + cutThruAll (control) | tolerance | yes | yes | 1 | max tolerance 9.0e-7 mm, fails `_boundary_consistent` | no (correct B-spline geometry) | not flagged under the 1e-5 mm threshold (provisional, ruling D3), which sits between the only two data points (9.0e-7 correct, 9.17e-5 wrong) |
| `null_bool` (simulated kernel null inside `_bool_op`) | null | n/a | null | n/a | n/a | misattributed | by design, not run: `kernel_null_result` (the null raises inside the watched call). Observed today: "execution failed [raised in cadquery: shapetype]: ValueError: Null TopoDS_Shape object", blamed on the model |
| `null_cast` (control: model builds the null) | null | n/a | null | n/a | n/a | correct attribution | by design, not run: stays a model failure (null made outside a watched operation). Observed today: same label as `null_bool` |

Summary of today's behaviour: the near-equal cylinders and the 0.01 degree
tilt are handled correctly by OCCT 7.9.3. The 1e-4 sphere offset fails
silently in all three booleans. The #270 fillet still crashes the process.
`kernel_invalid_shape` and `kernel_solid_count` have no failing probe yet;
PR 1 must either find one or record them as "no known trigger on 7.9.3",
keeping the controls. (30 November 2026: occt-hunt case 1 now triggers
`kernel_invalid_shape`; see section 8.2.)

### 4.3 What was not observed

- The null shape was simulated by replacing `_bool_op`, not reproduced under
  memory pressure. The real event (commit denial, 27 November 2026) gave the
  same label as the simulation: "execution failed [raised in cadquery:
  shapetype]: ValueError: Null TopoDS". Reproducing it needs the commit-margin
  setup and must not run while other heavy jobs run (NOW.md).
- Which operation produced the 27 November null is unknown. Primitive
  builders (`box`, `cylinder`, `extrude`, `loft`) are not watched, so a null
  from one of them would keep today's model-failure label. Whether the
  design covers the motivating event is therefore unverified.
- The crash was observed in Windows `reuse` mode and standalone. The fork-mode
  label comes from reading the code.
- Rule (a) of `kernel_empty_result` (an empty result where material is
  required) was never triggered. Its controls held (`cyl_cut`: material
  required and present).
- None of the hooks, breadcrumbs or labels exist. Every "by design" cell in
  4.2 is a design statement, not a test result.
- O6 warnings were measured on 159 operations of 20 answers. Their rate on
  correct parts at scale is unknown until PR 2.

## 5. OCCT 8.0.1

Facts, checked 29 November 2026:

| Fact | Source |
|---|---|
| CadQuery/OCP release 8.0.0.0 (27 Aug 2026) "Major OCP release wrapping OCCT 8.0.0"; 8.0.1.0 (4 Sep 2026) "Minor OCP release wrapping OCCT 8.0.1"; 8.0.1.1 (24 Sep 2026) "Tweak release fixing regression with respect to OCP 7.9.3" | https://github.com/CadQuery/OCP/releases |
| PyPI `cadquery-ocp` 8.0.1.0.0 uploaded 5 Sep 2026 and 8.0.1.1.0 uploaded 5 Oct 2026, wheels for CPython 3.11 to 3.14 on win_amd64, manylinux_2_28 x86_64 and aarch64, macOS 11 arm64 and x86_64; requires `cadquery-ocp-proxy==8.0.1.1.0` and `vtk==9.6.2` | https://pypi.org/project/cadquery-ocp/ (JSON API `https://pypi.org/pypi/cadquery-ocp/json`) |
| A VTK-free build `cadquery-ocp-novtk` 8.0.1.0.0 exists | https://pypi.org/project/cadquery-ocp-novtk/8.0.1.0.0/ |
| The latest released CadQuery, 2.8.0 (21 Jun 2026), requires `cadquery-ocp<8.0,>=7.9.3.1` | local `cadquery-2.8.0.dist-info/METADATA`; https://pypi.org/project/cadquery/ |
| CadQuery master is `2.9.0dev` and pins `cadquery-ocp==8.0.1.1` (commit 9a6a705fe, 7 Oct 2026, "Use OCP 8.0.1.1 (#2099)"); its conda `environment.yml` pins `ocp=8.0.1.1`; nightly wheels are built in CI since commit 759fe56e7 (27 Nov 2026, #2139) | https://github.com/CadQuery/cadquery/blob/master/setup.py |

Feasibility of a second CI lane: possible, not tested. No released CadQuery
accepts OCCT 8, so the lane must install CadQuery from git (pinned to a
commit) or from a nightly wheel, with `cadquery-ocp==8.0.1.1.0`. That stack
is unreleased, so the lane:

- runs the kernel defect suite and reports, per case, "correct", "named
  failure" or one of the failing verdicts ("unlabelled wrong", the outcome
  the suite exists to catch; "false flag", "path mismatch", "wrong label"
  and "harness error" as built in PR 1);
- may replay saved answers for information (count of reward differences),
  never as a pass or fail gate: recorded verdicts belong to OCCT 7.9.3 (P-03);
- is non-blocking (`continue-on-error`) until a CadQuery release supports
  OCCT 8;
- re-checked 29 November (appendix): OCP 8.0.1.1 still does not bind the
  BRepAlgoAPI report (`hasattr(BRepAlgoAPI_Cut(), "HasWarnings")` is false),
  so O6 still needs the re-run on OCCT 8;
- must import the OCP list type from either place: `TopTools_ListOfShape`
  is gone from `OCP.TopTools` in OCP 8 and CadQuery master imports it as
  `List_TopoDS_Shape` from `OCP.collections`. The 21 single-line OCP imports
  in `cad_spec/` all resolve on OCP 8 (import check only, the scorer was not
  run there).

Local probe on OCCT 8.0.1 (29 November 2026, throwaway venv, deleted): the
1e-4 sphere cut, common and fuse give the same wrong volumes as on 7.9.3,
identical to the last printed digit, and the CQ-editor #270 fillet at r = 3
still ends the process with 0xC0000005. OCCT 8.0.1 fixes none of the four
silent or crashing cases, so the suite's "unfixed" expectations hold on both
kernels for now.

The package pins (`cadquery-ocp 7.9.3.1.1`) do not change, so P-05 (score
from a plain checkout) is untouched.

## 6. Rule impact

| Part | Touches | Rule consequence |
|---|---|---|
| Defect suite (section 4) | `scripts/` only, new self-test, CI step, CHANGELOG | none beyond the new-script checklist. Committed before any scorer change (rule 5) |
| Offline replay of saved answers with hooks (PR 2) | `scripts/` only; reads saved dev and train answers | rule 2: local deterministic code may read every split, but thresholds and D1 promotions are chosen on dev and train only |
| Final-shape reorder, labels, report field | `measure.py`, `rubric.py` | rule 5: package change, new release with version bump. New scorer version (named at release; 0.7.0 if it ships with package 0.7.0). 0.4.0 and 0.5.0 stay selectable and byte-identical: the reorder and labels apply only under the new version, as `strict` does today. Rule 4: no recorded verdict is replaced |
| Retry for `kernel_null_result` and fork-mode crash | `measure.py` (`_RETRY_PREFIXES`, fork path) | package change. A model can provoke one rerun, bounded at two runs per answer as in the 0.6.0 policy |
| Per-operation hooks | `measure.py` untrusted build path (`_exec_result`, `build_brep`) | package change. In fork mode the hooks run in the hardened child; the event log crosses the pipe as untrusted data next to the BREP |
| D1 and D2 as ruled | `rubric.py` | no reward changes: D1 records only, D2 keeps the partial R9 score. Only the new report fields are added, under the new scorer version. Verdict replays of recorded runs must keep 0 mismatches (P-01 to P-03) |
| Separate kernel-labelled counts in eval summaries | `scripts/summarize_results.py` and other non-frozen summary scripts | `scripts/` only. Rule 4: the frozen `compare_training.py`, `compare_replication.py` and `bridge_check.py` are not touched; recorded summaries under `results/` are not rewritten (rule 3). Rows scored before the new fields exist count as "no label" |
| L5 G1 reason | `cad_spec/l5/` | allowed before the next release (rule 5 exception); CHANGELOG "Unreleased"; bump `OBSERVATION_VERSION` only if an observation can change |
| OCCT 8 lane | `.github/workflows/ci.yml` | CI only, non-blocking; no pin changes |
| This note | `docs/design/` | not a registered record (rule 3 does not apply) |

No money is involved in any part. No used split was touched by this note:
the timing used the dev split only.

## 7. Pull-request plan

Smallest ordered PRs. Each is one branch and leaves `main` green.

1. **Kernel defect suite** (`scripts/kernel_defect_suite.py`,
   `scripts/test_kernel_defect_suite.py`, CI step, CHANGELOG). The pairs in
   4.2, run in subprocesses, expectations "correct or named failure",
   per-case report with the OCCT version. Pins the `DR-KERNEL-TOL-JUMP`
   comparison with a boundary triplet (just under, at, just over); the value
   stays provisional (ruling D3). In this PR the classifier is
   a reference implementation inside the script; no package change.
2. **Offline attribution replay** (`scripts/kernel_replay.py` and its
   self-test). Re-runs saved dev and train answers with the hooks and reports
   every kernel event, per class, with the answer ID. Free and deterministic.
   This is the false-flag rate that ruling D1 waits for, including O6.
3. **Trusted final layer** (release branch). F2 reorder and F6 under the new
   scorer version only; the `kernel_failure` and `kernel_events` report
   fields; `kernel_null_result` added to the retry prefixes; fork-mode crash
   retried. Defect suite and verdict replays green, 0.4.0 and 0.5.0
   byte-identical. The summary scripts gain the separate kernel-labelled
   counts and the "excluding kernel-labelled" figures (ruling on summaries).
4. **Per-operation attribution** (same release). Hooks on the four entry
   points of section 3, breadcrumbs, the event log across the pipe, L5 G1
   reason. Per rulings D1 and D2, no reward changes: flags go to
   `kernel_events`, and an attributed tolerance failure keeps its partial R9
   score with the label.
5. **OCCT 8 lane** (CI only, after PR 1, independent of 3 and 4).
   Non-blocking job on CadQuery master pinned to a commit and
   `cadquery-ocp==8.0.1.1.0`, running the defect suite and an informational
   replay.

## 8. Hunt cases, cross-bore controls and the tolerance rule (30 November 2026)

Added on branch `feat/hunt-cases`, scripts only. Measured on this machine,
OCCT 7.9.3 (cadquery-ocp 7.9.3.1.1, CadQuery 2.8.0, Python 3.12.10), with
`scripts/kernel_defect_suite.py` (34 cases, 30 pass). The full report is
generated output; the numbers below are copied from the run of 30 November.

```text
Skills consulted:
- cad-spec-numerical-validation: new kernel cases and controls, their truth sources, a new check's catch rate
- cad-spec-uncertainty-and-error: DR-KERNEL-TOL-JUMP and the additivity tolerance are kernel-tolerance and slack constants
- cad-spec-conformity-decision: false flag against unlabelled wrong, which layer names what
Relevant principles:
- P31: every hunt and cross-bore truth is a closed form in plain Python (Pappus by edges, bicylinder
  quadrature checked against elliptic integrals); the copied manifold3d values are a cross-check only.
  The three occt-hunt parts have no closed form: their truth is occt-hunt's SDF integration, run here at
  leaf 0.05 mm with occt-hunt's own code, with provenance and an accuracy estimate.
- P32: each truth states its accuracy; VOLUME_REL_SLACK is not widened.
- FP24 / P26: occt-hunt case 3 is kept as "unlabelled wrong"; no label is invented for it.
- EDR-006 / P24: the additivity tolerance was fixed before measuring; the threshold below is a proposal.
Domain: exact_brep_analytic
```

### 8.1 What was added

- The three occt-hunt silent failures (occt-hunt commit
  `cfad5330fc3b43a5aff9d3397733fcd8bd14b3a8`, `repro/case1..3`), each as the
  defective call on correct operands and as the delivered part, each with a
  nominal twin (same build, nominal parameter). Construction is vendored in
  `scripts/kernel_suite_parts.py`.
- Correct controls: six cross-bore parts and the occt-hunt nominal manifold,
  pump housing and bracket.
- These cases are chains: every kernel call of the build is observed and
  classified, as the per-operation hooks of PR 4 would see it. The
  delivered shape is compared with the truth.
- A prototype check, boolean volume additivity, run on every boolean and
  reported, never part of a verdict.

Truth sources. Hunt cases: Pappus by edges on the drilling profiles, clipped
to the block; case 1's crossover shares a full bicylinder (radii 5 and 3)
with the T bore and half of one (8 and 3) plus its drill point with the R
cavity; case 2 adds half a bicylinder and A's drill point; case 3 is
occt-hunt's own Pappus form. Every closed form agrees with the copied
manifold3d value (`verify/manifold3d_truth.py`, Richardson-extrapolated,
values from `README.md` and `REPORT.md`) within its stated meshing error. Example:
case 1 final part 223026.61596 against 223026.616 +- 0.026 mm3. The
self-test checks that. Cross-bores: block minus bores plus the shared
volume, a perpendicular bicylinder divided by sin(angle), halved for a blind
bore ending on the other axis; quadrature checked against the
elliptic-integral form, and every cross-bore truth derived by hand in the
self-test. The occt-hunt parts: occt-hunt recorded only an SDF volume at
leaf 0.2 mm (`results.csv`) with no error. Its own code was run here at
leaves 0.1 and 0.05 mm, and the truth is the finest value with its own
estimate |V(0.05) - V(0.1)|. The series is not monotone:

| Part | Leaf 0.2 | Leaf 0.1 | Leaf 0.05 (truth) | Estimate | OCCT | OCCT - truth |
|---|---|---|---|---|---|---|
| manifold | 208496.94 | 208489.42 | 208492.12 | 2.70 | 208492.05 | -0.08 |
| pump housing | 166870.81 | 166866.31 | 166871.62 | 5.31 | 166871.63 | +0.01 |
| bracket | 61963.66 | 61962.82 | 61963.02 | 0.20 | 61962.88 | -0.14 |

The pump's differences grow (4.50, then 5.31): it shows no sign of
convergence yet, so its estimate is the weakest of the three. That is an
estimate, not a bound. It resolves the hunt-size errors (63 to
447 mm3), not small ones. (A first version paired the leaf-0.2 value with
the 0.1/0.2 difference; the blind review showed that pairing is unsound.)

### 8.2 The hunt cases at scoring time

"Per operation" is the reference classifier on each observed call (first
label). "Final layer" is F2, F4 and F7 on the delivered shape (section
1.1). Neither uses the truth.

| Case | Truth (mm3) | OCCT (mm3) | Per operation | Final layer | Additivity | Max tolerance, delivered (mm) |
|---|---|---|---|---|---|---|
| case 1, cartridge cut (`hunt1_cartridge`) | 225851.4648 | 225851.4648, invalid | `kernel_invalid_shape` | F4 invalid (gate clean_solid) | holds | 24.2 (edge 24.0) |
| case 1, delivered (`hunt1_full`) | 223026.6159 | 0, no solid | `kernel_invalid_shape` (cartridge cut), then `kernel_empty_result` (M3 cut) | F2 no solid | fails, but only downstream of the invalid shape (crossover -250 mm3, M3 cut) | 0 (32 on the crossover result) |
| case 2 (`hunt2`) | 233965.2621 | 233553.2762, valid | `kernel_tolerance_inconsistent` (at the provisional 1e-5 mm) | F7 boundary inconsistent (R9 fails) | holds | 2.59e-4 (edge 2.59e-4) |
| case 3, first hole (`hunt3_hole1`) | 514789.7362 | 514726.1190, valid | **none** | **passes F2, F4, F7** | holds | 9.16e-4 (edge 9.16e-4) |
| case 3, delivered (`hunt3_full`) | 511608.8737 | 511227.1702, valid | **none** | **passes F2, F4, F7** | holds | 9.16e-4 (edge 9.16e-4) |

Case 1 is caught by validity (F4 and O3) before any tolerance rule.
Case 2 is caught by boundary consistency plus the tolerance rule. **No
existing class and no final-layer check catches case 3.** It is valid,
boundary consistent and one solid, with phantom faces and 63.6 mm3 too
little per hole. The suite reports it as "unlabelled wrong" and exits 1.

### 8.3 Correct controls (never to be flagged)

| Control | Truth (mm3) | OCCT (mm3) | Label (any call) | Final layer | Additivity | Max tolerance | Max edge tolerance | Flagged by the 1e-5 mm rule? |
|---|---|---|---|---|---|---|---|---|
| `xb_p1` d10 x d8, perpendicular | 136729.9837 | 136729.9837 | none | F7 fails | holds | 2e-7 | 1.85e-7 | no |
| `xb_p2` d10 x d10 | 135241.8887 | 135241.8887 | none | passes | holds | 1e-7 | 1e-7 | no |
| `xb_p3` d10 x d6, axis 2 above | 137830.8974 | 137830.8974 | none | passes | holds | 1e-7 | 1e-7 | no |
| `xb_p4` d10 x d8 at 45 degrees | 138663.0987 | 138663.0987 | none | F7 fails | holds | 2e-7 | 1.86e-7 | no |
| `xb_p5` d10, blind d6 tee to the axis | 140144.8625 | 140144.8625 | none | F7 fails | holds | 1.12e-7 | 1.12e-7 | no |
| `xb_p6` d10, blind d6 at 30 degrees | 175249.0786 | 175249.0786 | none | passes | holds | 1e-7 | 1e-7 | no |
| `part_manifold` | 208492.12 +- 2.70 | 208492.0452 | **`kernel_tolerance_inconsistent`** at the A cut | F7 fails | holds | 3.34e-5 | 2.09e-7 | **yes** |
| `part_pump` | 166871.62 +- 5.31 | 166871.6258 | none | F7 fails | holds | 4.76e-7 | 4.76e-7 | no |
| `part_bracket` | 61963.02 +- 0.20 | 61962.8837 | none | passes | holds | 1.5e-7 | 1.5e-7 | no |
| `hunt1_full_nom` (nominal twin, also correct) | 223026.6160 | 223026.6160 | **`kernel_tolerance_inconsistent`** at the crossover cut | F7 fails | holds | 3.34e-5 | 1.54e-7 | **yes** |

The provisional 1e-5 mm rule flags **two correct parts**: the nominal
manifold and the nominal case 1 part. Both flips have the same cause. The
R cut leaves a vertex tolerance of 3.34e-5 mm where the R and T chamfer
outlines touch (edges stay at 1e-7). A later call (the A cut, or the
crossover) flips boundary consistency through ordinary B-spline
intersection edges, 2.09e-7 and 1.54e-7 mm. The rule then reads the
inherited 3.34e-5 mm, because it compares the whole-shape maximum. The other
four nominal twins are correct and unflagged. Case 3's nominal twin also
carries a 2.9e-5 mm vertex tolerance, but it never flips.

### 8.4 Cross-bore evidence

The six parts of the 30 November diagnosis were throwaway scripts and are
gone; only their names and a summary of their results survive (diagnosis
notes, not raw output): boundary check failed on P1, P3, P5, P6 (edge
tolerances 2.09e-7, 2.53e-7, 1.12e-7, 1.98e-7 mm) and passed on P2 and P4;
all six scored 0 through the `simple_through_holes` gate, which is the
plate task refusing a part with extra bores, not the boundary check. So
"6 correct cross-bore parts fail `_boundary_consistent`" is 4 of 6.

The parts were rebuilt from their names with closed-form truths
(`kernel_suite_parts.CROSS_BORE`). The rebuilt parts differ from the deleted ones:

| Part | Diagnosis (summary) | Rebuilt today |
|---|---|---|
| P1 d10 x d8 perpendicular | fails, 2.09e-7 | fails, 2e-7 (edge 1.85e-7) |
| P2 d10 x d10 | passes, 1e-7 | passes, 1e-7 |
| P3 d10 x d6, offset 2 | fails, 2.53e-7 | passes, 1e-7 |
| P4 d10 x d8 at 45 degrees | passes, 1e-7 | fails, 2e-7 (edge 1.86e-7) |
| P5 blind tee d6 to the axis | fails, 1.12e-7 | fails, 1.12e-7 |
| P6 blind d6 at 30 degrees | fails, 1.98e-7 | passes, 1e-7 |

Firm in both: correct curved-intersection parts fail F7 at edge tolerances
of 1.1e-7 to 2.6e-7 mm, every one of them correct to 1e-9 relative in volume. No
part in either set crosses 1e-5 mm, so none is flagged by the tolerance
rule. A first version of P4 was wrong by +5.44 mm3: its through tool
overshot the faces by 1.9 mm along its axis, and the tilted end disc dipped
2.8 mm back into the block. The suite reported it as unlabelled wrong; the
tool was lengthened.

### 8.5 Side finding: R9's real resolution on coaxial counterbores

Reference plate 80 x 60 x 6 (four d6.5 holes), minus a cylinder of radius
3.25 + rho at (30, 20) from z = 3 - delta up through the top face, scored
with scorer 0.5.0 (`score(code, spec, "0.5.0")`). Every delta of 1.5e-7 mm
or more is a step deeper than the form tolerance (1e-7 mm), so under
`DR-FORM-KERNEL` R9 should fail. Raw output, 30 November 2026:

```text
spec Spec(id='plate-01', length=80.0, width=60.0, thickness=6.0, hole_diameter=6.5, edge_margin=10.0, hole_count=4)
rho=4e-7  delta=1.00e-07: R9 PASS  reward 1.000  gates failed []
rho=4e-7  delta=1.50e-07: R9 PASS  reward 0.000  gates failed ['gate:clean_solid']
rho=4e-7  delta=2.00e-07: R9 PASS  reward 0.000  gates failed ['gate:clean_solid']
rho=4e-7  delta=2.50e-07: R9 PASS  reward 0.000  gates failed ['gate:clean_solid']
rho=4e-7  delta=3.00e-07: R9 PASS  reward 0.000  gates failed ['gate:clean_solid']
rho=4e-7  delta=4.00e-07: R9 PASS  reward 0.000  gates failed ['gate:clean_solid']
rho=4e-7  delta=5.00e-07: R9 FAIL  reward 0.000  gates failed ['gate:clean_solid']
rho=4e-7  delta=8.00e-07: R9 FAIL  reward 0.900  gates failed []
rho=4e-7  delta=1.20e-06: R9 FAIL  reward 0.900  gates failed []
rho=delta delta=1.00e-07: R9 PASS  reward 1.000  gates failed []
rho=delta delta=1.50e-07: R9 PASS  reward 1.000  gates failed []
rho=delta delta=2.00e-07: R9 PASS  reward 1.000  gates failed []
rho=delta delta=2.50e-07: R9 PASS  reward 0.000  gates failed ['gate:clean_solid']
rho=delta delta=3.00e-07: R9 PASS  reward 0.000  gates failed ['gate:clean_solid']
rho=delta delta=4.00e-07: R9 PASS  reward 0.000  gates failed ['gate:clean_solid']
rho=delta delta=5.00e-07: R9 FAIL  reward 0.000  gates failed ['gate:clean_solid']
rho=delta delta=8.00e-07: R9 FAIL  reward 0.900  gates failed []
rho=delta delta=1.20e-06: R9 FAIL  reward 0.900  gates failed []
```

R9 alone resolves a coaxial counterbore from between 4e-7 and 5e-7 mm deep,
not from 1e-7 mm. The earlier sweep had no 4e-7 point and bracketed it at 3e-7
to 5e-7. Between 1.5e-7 and 4e-7 mm the `clean_solid` gate (kernel validity)
usually catches the part first. But with rho = delta, steps of 1.5e-7 and 2e-7 mm
score **full reward**. The effect is at most 2e-7 mm, far below any 0.5.0
dimension limit (0.1 mm). It belongs with the scorer-path defects deferred
to the next scorer version (`docs/design/L5-amendments.md` section 4); no
scorer code was changed.

### 8.6 Additivity prototype

For a cut, vol(A - B) + vol(A and B) = vol(A). For a fuse, vol(A or B) = vol(A) +
vol(B) - vol(A and B). For a common (an extension, not in the brief), the cut
identity is read the other way with A - B as the companion. The tolerance is
1e-9 x max(VA, VB) (three BRepGProp volumes at 1e-10), fixed before
measuring. The companion runs on fresh copies of the operands.

- Caught: `sph_fuse` (+0.0313 mm3), and `hunt1_full` only at calls downstream of
  the invalid cartridge result, where `kernel_invalid_shape` has already fired.
  Silent at the defective call of all three hunt cases and on `sph_cut` and
  `sph_common`. The `sph_fuse` catch comes from its companion rather than from the
  fuse. The fuse is only 1.4e-4 mm3 low; the identity fails because the
  companion common returns all of A, +0.0314 mm3, the same error as
  `sph_common`. Wrong delivered shapes caught: 2 of 8; defective calls caught
  on valid operands: 1 of 6 (`sph_fuse`).
- False flags: 0 of 23 correct delivered shapes, 0 of 78 calls on correct shapes.
- Cost: the companion boolean plus its volume, median 8.5 to 10.1 ms per
  call over three full runs (max 112 to 121 ms over 100 calls). The checked
  call itself has a median of 9.5 to 11.4 ms,
  so the check about doubles the cost of each watched boolean. Section 3's
  1.34 ms per operation was measured on small plates; these parts are
  larger, so the two figures do not compare directly.
- Why it is mostly blind, as a hypothesis (not verified in the kernel
  source): BRepAlgoAPI cut and common select pieces from the same General
  Fuse split. When the split itself is wrong, the two selections stay
  complementary and the identity holds. In case 2 the common reads 3228.57
  mm3 instead of the true overlap. In case 3 it reads 699.79 mm3 for a hole
  holding 636.17. Only the fuse, which merges pieces, disagreed once.
  Not recommended as a detector in this form. Removed from the suite by
  ruling D7 (8.10); these numbers are the record of why.

### 8.7 Proposed DR-KERNEL-TOL-JUMP (not applied; awaits a ruling)

Data: the 12 boundary flips the suite observes (report section "Boundary
flips"). These are calls whose operands were all boundary consistent and
whose result is not. Only such calls can be flagged.

| Flip | Delivered | Result max tolerance | Result max edge tolerance | Largest operand tolerance | Increase |
|---|---|---|---|---|---|
| `xb_p5` B cut | correct | 1.12e-7 | 1.12e-7 | 1e-7 | 1.2e-8 |
| `xb_p1`, `xb_p4` B cut | correct | 2e-7 | 1.85e-7, 1.86e-7 | 1e-7 | 1e-7 |
| `part_pump` outlet boss fuse | correct | 4.76e-7 | 4.76e-7 | 1e-7 | 3.76e-7 |
| `fillet_input` cutThruAll | correct | 9e-7 | 9e-7 | 1e-7 | 8e-7 |
| `hunt1_full_nom` crossover cut | correct | 3.34e-5 | 1.54e-7 | 3.34e-5 | 0 |
| `part_manifold` A cut | correct | 3.34e-5 | 2.09e-7 | 3.34e-5 | 0 |
| `sph_common`, `sph_fuse` | wrong | 9.17e-5 | 5e-5 | 1e-7 | 9.16e-5 |
| `hunt2` A cut | wrong | 2.59e-4 | 2.59e-4 | 1e-7 | 2.59e-4 |
| `hunt1_cartridge` R cut | wrong (named `kernel_invalid_shape` first) | 24.2 | 24.0 | 1e-7 | 24.2 |

The 24 mm of case 1 does not bound anything, because validity names that case first.
The lowest wrong value the rule must catch is 9.17e-5 mm (spheres).

- **Recommended: keep the value, change the quantity.** Flag a boundary flip
  when the result's largest stored tolerance exceeds the largest operand
  tolerance by more than 1e-5 mm. Section 1.2 already describes this check
  (O5, "max tolerance of result against operands"), and it is what the rule's
  name says. Increases on correct flips reach 8e-7 mm, and on wrong ones
  start at 9.16e-5 mm, a window of 114. The value 1e-5 mm sits 12.5 times
  above the largest correct increase and 9.2 times below the smallest
  wrong one. It flags neither correct manifold.
- If the quantity must stay the whole-shape maximum: only values between
  3.34e-5 and 9.17e-5 mm separate today's data, for example 5e-5 mm. That
  leaves margins of 1.5 and 1.8. Not recommended. The 3.34e-5 is a vertex
  tolerance at a tangency, which correct CAD produces freely (case 3's
  nominal twin carries 2.9e-5 mm), and the next correct part can exceed it.
- Seen in the data, beyond the brief: an edges-only increase greater than
  1e-5 mm, without the boundary-flip condition, separates every case that
  no other class already names. That includes case 3 (9.16e-4 mm). Correct
  calls reach at most 8e-7 mm; wrong ones start at 4.99e-5 mm (spheres). That
  would be a new class resting on one hunt case, to be measured by PR 2's
  replay before anyone relies on it.

### 8.8 Open for a ruling

1. `DR-KERNEL-TOL-JUMP` (8.7). Until a ruling, the suite exits 1 on the
   two false flags.
2. Case 3 has no class. The suite exits 1 on it ("unlabelled wrong", twice)
   until a class names it or a kernel fixes it. Options: keep it failing (the
   OCCT 7.9.3 lane is already non-blocking), add the edges-only class of 8.7,
   or rule it a known gap with a new verdict.
3. The counterbore false full credit of 8.5, for the next scorer version.

All three were ruled the same day (D5 to D8, section 2.3); results in 8.10.

### 8.9 Review round (30 November 2026)

Codex (`codex review --base main`, read-only) and the blind-checker
(`.workshop/reviews/codex-hunt-cases.md`, `blind-hunt-cases.md`) were triaged
and fixed in the same branch:

- The SDF truths were re-paired (8.1).
- (Superseded by ruling D7, which removed the prototype.) The additivity
  prototype could no longer produce a kernel label. An
  exception in it leaves the call unchecked. A crash or timeout in it makes
  the case a harness error, a failing verdict: the companion runs before
  the record is emitted, so such a crash is visible, never hidden and never
  `kernel_crash` (delta review).
- The shell is observed at `MakeThickSolidByJoin`, the call that does the
  work, not at a later no-op `Build()`.
- A null result after done ends a chain and is judged as
  `kernel_null_result`, not lost in a later cast.
- Completed calls are emitted as they finish, so a crash or timeout keeps
  the observed prefix and its labels.
- An earlier public-path mismatch is not hidden by a later not-done call.
- The additivity boundary triplet is now exact in binary.
- The self-test derives every cross-bore truth by hand and runs every
  builder end to end.

Codex's P1 (the new `scripts/kernel_suite_parts.py` is untracked) is a
packaging point: the file goes into the commit.

Also found during the review: when Codex ran the self-test under its sandbox
account, the deliberate crash child raised blocking Windows hard-error
dialogs. The child now calls `SetErrorMode` (no fault dialogs); exit codes
are unchanged. Checked under `codex sandbox`: exit 0xC0000005, no popup.

### 8.10 Rulings D5 to D8 encoded (30 November 2026)

```text
Skills consulted:
- cad-spec-uncertainty-and-error: D5 changes the quantity a kernel-tolerance rule reads; D6 states a slack
- cad-spec-conformity-decision: false flag against named failure; a known miss is a visible, ruled verdict
- cad-spec-numerical-validation: D6 judged on every case before deciding; triplets exact in binary
Relevant principles:
- P24: the bounds and the rule are evaluated in one place (the suite's classifier and prototype); what a
  failure means is the ruling's, not the code's.
- P32 / EDR-006: the D6 tolerance is numerical slack of the volume integral, stated, not tuned.
- FP24 / P26: case 3 passes only as "known miss", printed on every run, never as "correct".
Domain: exact_brep_analytic
```

**D5, relative `DR-KERNEL-TOL-JUMP`.** `classify` now compares
`tolerance_increase` (result max tolerance minus the largest operand
tolerance) with 1e-5 mm. The self-test pins it with an exact triplet
(operand tolerances 0), an inherited 3.34e-5 mm (not flagged), and an
increase on top of it (flagged). On OCCT 7.9.3:

| Case | Increase (mm) | Before D5 | After D5 |
|---|---|---|---|
| `part_manifold` (correct), A cut | 0 (3.34e-5 inherited) | false flag | correct |
| `hunt1_full_nom` (correct), crossover cut | 0 (3.34e-5 inherited) | false flag | correct |
| `sph_common` (wrong) | 9.16e-5 | `kernel_tolerance_inconsistent` | `kernel_tolerance_inconsistent` |
| `sph_fuse` (wrong) | 9.16e-5 | `kernel_tolerance_inconsistent` | `kernel_tolerance_inconsistent` |
| `hunt2` (wrong), A cut | 2.59e-4 | `kernel_tolerance_inconsistent` | `kernel_tolerance_inconsistent` |
| `hunt1_cartridge`, `hunt1_full` (wrong) | 24.2 | `kernel_invalid_shape` (first) | `kernel_invalid_shape` (first) |

Both false flags clear, and every wrong case caught before is still caught
by the same class.

**D6, volume bounds.** Evaluated in the parent on every observed boolean,
from the volumes the suite already measures (no extra kernel work):

- cut: vol(A) - vol(A - B) <= vol(B)
- common: vol(A and B) <= min(vol(A), vol(B))
- fuse: max(vol(A), vol(B)) <= vol(A or B) <= vol(A) + vol(B)

The tolerance is 1e-9 x max(VA, VB), the suite's volume accuracy. Every
volume is BRepGProp at relative 1e-10, and a bound compares at most three
of them. The margin is the signed distance to the nearest bound.
Each row below is the call with the smallest margin in its case.

| Case | Delivered | Bound | Margin (mm3) | Verdict |
|---|---|---|---|---|
| `sph_cut` | wrong | cut | +0 | holds |
| `sph_common` | wrong | common | +5.2e-8 | holds |
| `sph_fuse` | wrong | fuse | +0.0313 | holds |
| `hunt1_cartridge` | wrong | cut | +762.36 | holds |
| `hunt1_full` | wrong | cut (M3, after the invalid shape) | -222278 | **fails** |
| `hunt2` | wrong | cut | +488.66 | holds |
| `hunt3_hole1` | wrong | cut | +63.62 | holds |
| `hunt3_full` | wrong | cut | +63.62 | holds |
| `cyl_cutrev` | correct | cut | +6.3e-4 | holds |
| `fillet_input` | correct | cut | -6.5e-6 (tolerance 2.0e-4) | holds |
| `tilt_cut`, `tilt_fuse`, `tilt_common` | correct | cut, fuse, common | +0.0873 | holds |
| `fuse_disjoint` | correct | fuse | +2.3e-13 | holds |
| `cyl_cut`, `cyl_fuse`, `cyl_common` | correct | cut, fuse, common | -7.1e-15, +7.1e-15, 0 | holds |
| `cyl_cutthru` | correct | cut | +6.28 | holds |
| `hunt1_cartridge_nom` | correct | cut | +762.36 | holds |
| `hunt1_full_nom` | correct | cut | +301.77 | holds |
| `hunt2_nom` | correct | cut | +762.36 | holds |
| `hunt3_hole1_nom`, `hunt3_full_nom` | correct | cut | +127.24 | holds |
| `xb_p1` to `xb_p6` | correct | cut | +1936 to +4712 | holds |
| `part_manifold` | correct | cut | +224.28 | holds |
| `part_pump` | correct | fuse (inlet boss, sum bound) | -1.5e-10 | holds |
| `part_bracket` | correct | cut | +64.34 | holds |

False flags: 0 of 24 correct delivered shapes and 0 of 79 calls on correct
shapes. That is one more of each than the 23 and 78 of the additivity
round, because `fillet_input`'s recorded cut has two operand volumes but no
companion. Catches: 1 of 8 wrong delivered shapes (`hunt1_full`), and only
at a call whose operand is already invalid. **Case 3 is not caught:**
removed 699.79 mm3 against a tool of 763.41 mm3, margin +63.62 mm3. Per D6,
`kernel_volume_bound` is not added. `hunt3_hole1` and `hunt3_full` carry
`known_miss`: they pass as "known miss" and are listed under "Known misses"
in every report. The case pins the ruled observation (one solid, the
observed volume within the numerical slack, identical on 8.0.1 per occt-hunt).
A crash or any other wrong result stays "unlabelled wrong" (blind review 2). A known-miss case that comes out right is "correct", and
one that gets an unexpected label is a "wrong label". The tolerance is
load-bearing only on correct parts where a bound is met with equality: the
#270 slots lie wholly inside the loft (-6.5e-6 mm3, 3% of its tolerance),
the inlet boss sits face to face on the pump (-1.5e-10).

Why the design round found that the bounds "caught nothing" on the sphere
probes, and whether this is the same check: it is the same set of
inequalities (section 2.1, and occt-hunt's `volume_inconsistent` in
`parts/common.py`, with a looser 1e-6 relative tolerance). It catches
nothing for a structural reason. The bounds are necessary conditions: they
fail only when no relative position of the two operands could give that
volume. Each wrong answer here is a geometrically possible volume, most of
them the exact volume of a nearby, legal configuration:

- `sph_cut`: empty is the cut of two coincident spheres. Removed = VA = VB,
  margin 0.
- `sph_common`: all of A is their common. Margin 5e-8.
- `sph_fuse`: a fuse 1.4e-4 low sits deep inside [max, sum] (+0.031).
- Case 3: the cut removes pi x 4.5^2 x 11 = 699.79 mm3, an 11 mm tall hole
  in a 10 mm flange (the phantom lid at z = 11). That is 63.6 mm3 too much,
  inside the 127.2 mm3 of tool that lies outside the part.
- Case 2: the overlap is counted twice, 412 mm3, inside a 488.7 mm3 margin.

A kernel that misjudges where surfaces meet produces a geometrically
possible volume for the wrong topology. The bounds see only impossible
volumes, which here means a result fed by an already invalid shape
(`hunt1_full`, M3 cut, -222278 mm3).

**D7, additivity removed.** The child no longer runs a companion boolean.
The prototype's crash handling went with it. The report and self-test
no longer mention it except to check it is gone. The negative result stays
in 8.6: 2 of 8 caught, 0 of 23 false flags, about 9 ms per call, likely
reason a shared General Fuse split.

**D8, resolution floor (rule).** The smallest coaxial step cad-spec's form
check (R9 through `_boundary_consistent`) resolves lies between 4e-7 and
5e-7 mm (8.5), and that is cad-spec's resolution floor; the scorer is not changed.
Rule: **task and spec generators (plate sampling, L4 change orders, L5
items, any script that writes specs) never produce a feature, step, offset,
gap or dimension change smaller than 1e-6 mm.** Today they comply. Plate
dimensions sit on a 0.5 mm grid (`tasks.py`, `sample_spec`), and L4 change
orders move a dimension in steps of at least 0.5 mm (`tasks.py`, ECO
targets). L5 has no item generator yet; the rule binds M2 from the start.
The same rule is in CLAUDE.md. Model answers are not bound by it: a
nanometre feature in an answer is the counterbore case of 8.5, kept for the
next scorer version.

Suite on OCCT 7.9.3 after D5 to D8: **34 of 34 pass, exit 0**. That is 7
named failures, 2 known misses (case 3), and 25 correct.

### 8.11 OCCT 8.0.1 lane (30 November 2026)

PR #43's non-blocking `occt8` job (CadQuery master d10fbbb,
`cadquery-ocp==8.0.1.1.0`) failed with 32 of 34. `part_pump` and
`part_bracket` were harness errors. The cause was the vendored edge and
face helpers in `scripts/kernel_suite_parts.py`, which called
`TopoDS.Edge_s` and `TopoDS.Face_s`. OCCT 8 made `TopoDS` a namespace, so
OCP 8 binds the functions `TopoDS.Edge` and `TopoDS.Face`; the builders
raised `AttributeError` before any kernel call. This is not a kernel
difference. A downcast helper now picks whichever the binding has.

Reproduced and rerun locally in a throwaway venv with the same pins: OCCT
8.0.1 gives 34 of 34, and OCCT 7.9.3 gives 34 of 34. Across all 34 cases,
the verdict, delivered volume (to 1e-9 relative) and max tolerance are
identical on both kernels. The only change is the last printed digit of
`hunt3_full`'s volume, 511227.170156131 against 511227.17015613103. That
includes the case 3 known miss: its pinned volume holds on both, so no
per-version expectation is needed. The self-test also passes on 8.0.1.

## 9. Dual-engine cross-check with manifold3d (1 December 2026)

Added on branch `feat/dual-engine-probe`, scripts only: `scripts/dual_engine_probe.py`,
`scripts/shim_coverage.py`, their self-tests, and two record-only topology fields in the
suite's child (`shells`, `euler`). No change to `measure.py`, `rubric.py`,
`environment.py`, any scorer version or any recorded result. Measured on this machine:
OCCT 7.9.3 (cadquery-ocp 7.9.3.1.1, CadQuery 2.8.0, Python 3.12.10) in three full runs,
and once on OCCT 8.0.1 (a throwaway venv with the CI pins, CadQuery master d10fbbb).
The verdict tables of all four runs are identical. All four were generated by the final
code of this branch. manifold3d 3.5.5 was installed into the repo venv
(`pip install manifold3d==3.5.5`); it is a script-side dependency only. Sections 9.5
to 9.8 are a proposal; nothing in the scorer uses this.

```text
Skills consulted:
- cad-spec-metrology-router: a new comparison of what the kernel returned, a new tolerance, a mesh input
- cad-spec-numerical-validation: a second engine as reference, its truth, its catch and false-flag rates
- cad-spec-uncertainty-and-error: the meshing error E and the tolerance 3 E + slack are a discretisation
  error of the twin and numerical slack; neither is an uncertainty
- cad-spec-conformity-decision: what a disagreement may do to a verdict; refusal against agreement
- cad-spec-geometric-observation: solid count, cavities and Euler characteristic are new observations of
  the solid, each with its operator; a quantity that cannot be established is refused
- cad-spec-geometric-fitting: read; no fit happens (the twin is built from construction, not fitted to
  data), so its criteria are not engaged
Relevant principles:
- P31: twins are built from the construction parameters, never from an OCCT mesh, and every twin is checked
  against the suite's construction truth in the self-test (9.1). Self-test expectations are hand
  derivations: the inscribed n-gon factor, chord-polygon areas, hand Euler counts.
- P27: an inscribed polygon underestimates a convex volume, a signed bias. It is corrected by Richardson
  extrapolation, not absorbed into a symmetric tolerance; only the residual E is a tolerance.
- P32 / EDR-006: E is stated for every comparison. The rule (3 E + 1e-9 x volume, refusal when the
  observed order is below 1) was in the code before the first run and was not changed after it.
- P30: a disagreement may withhold credit, never grant it; "not supported" is a refusal, never agreement.
- P10 (an observation is an operator): the Euler characteristic needs its operator stated for each engine;
  the first OCCT operator was wrong at tangent loops (9.3, correction).
- FP24 / P26: 32 cases with booleans are coverage evidence, not proof.
Domain: exact_brep_analytic (OCCT) against mesh (the manifold3d twin, built from construction, no fit)
```

### 9.1 What was built

For every case with a boolean (32 of 34; `fillet_3` and `crash_lookalike` have none), a
twin is built in manifold3d from the parameters the suite's builders use: the drilling
profiles and constants of `kernel_suite_parts.py` and the suite's own constants, with
the same frame (vertex 0 where OCCT puts its seam). The twin runs the same booleans in
the same order with the same labels. Fillets and the shell are not booleans: the twin
rebuilds their result by construction, and nothing is compared at those steps. The
pump's R8 rim fillet and 4 mm shell become one revolved wall (the R8 offset 4 inward is
a concentric R4). Concave fillets are revolved or extruded spandrels; convex ones are
removed corner pieces. The bracket's pocket floor fillet is four extruded spandrels plus
four quarter revolves. 101 booleans are compared: 79 on correct delivered shapes, 7
correct calls before the defect in wrong chains, 8 defective calls, 7 downstream calls.

Every twin is checked against the suite's truth by the self-test, all 32 of them. Each
delivered volume matches its closed form, or its SDF truth within the stated accuracy,
inside 3 E. The delivered volumes converge at ratio 4.00, the 1/n^2 of an inscribed
polygon. Per call the observed ratios lie between 3.65 and 4.01. 8 calls are reported
"exact": 4 are polyhedral (the three tilt cases and `fuse_disjoint`), and in 4 both
level differences are within the numerical slack (`sph_common`, `sph_fuse`,
`fillet_input`, `cyl_common`). The pump, bracket and manifold twins land on
OCCT's volumes: 166871.6258, 61962.8837 and 208492.0452 mm3, with E 1.05, 0.019 and
0.19 mm3. Their SDF truths are looser (+-5.3, +-0.20, +-2.7). Per D11 the twins' volumes
stand alongside the SDF truths as a second, independent truth (9.9); nothing is
replaced.

Compared per call:

- the volume change, V(result) - V(first operand). The meshing error of surfaces the
  call does not touch cancels. This is what resolves the 0.0314 mm3 sphere crescent
  next to a 4189 mm3 sphere;
- the result's solid count, cavity count (shells minus solids; negative components in
  manifold3d) and Euler characteristic of the boundary. For manifold3d it is V - E + T.
  For OCCT it is V - E + sum over faces of (2 - loops), degenerated edges left out. A
  face's loops are its wires, but wires that share a vertex count as one loop (9.3).
  That is exact when the touching wires form a tree (one contact between any two
  wires), which holds in every case here;
- the tool, as a check of the twin itself: a tool that does not match OCCT's is a
  harness error of the script, not a kernel finding. There were none.

Per case, the delivered shape is compared in absolute volume and topology.

Meshing error. Every twin quantity Q is computed at 256, 512 and 1024 segments per full
circle (quarter arcs at the same angular step). Q_ext = Q(4n) + (Q(4n) - Q(2n))/3 and
E = |Q(4n) - Q(2n)|/3. OCCT agrees when |Q_occt - Q_ext| <= 3 E + 1e-9 x the call's
largest volume. The factor 3 covers any convergence order p >= 1: for p = 1 the
extrapolated value is still off by 2 E. A quantity is refused, on a call or on the
delivered shape, when its observed ratio (Q(2n) - Q(n))/(Q(4n) - Q(2n)) is below 2, when
the twin's topology changes between levels, or when OCCT recorded no topology. A refused
case is never counted as agreeing. No quantity was refused in any run. For a cylinder or
a revolve alone the deficit is exact, V_true x n sin(2 pi/n)/(2 pi); the self-test pins
it.

### 9.2 Results

The rule flags a case when any compared quantity disagrees. Delivered shape, OCCT 7.9.3;
identical on 8.0.1:

| Case | Truth | OCCT (mm3, solids, chi) | manifold3d (mm3 extrapolated, E, solids, chi) | Dual engine | What disagrees |
|---|---|---|---|---|---|
| `sph_cut` | wrong | 0, 0, 0 | 0.0314, 2e-7, 1, 2 | caught | solids, delivered volume, chi |
| `sph_common` | wrong | 4188.7902, 1, 2 | 4188.7588, 0.093, 1, 2 | caught | volume change (0 vs -0.0314) |
| `sph_fuse` | wrong | 4188.8215, 1, 2 | 4188.8216, 0.093, 1, 2 | caught | volume change (+0.03128 vs +0.03142) |
| `cyl_cut`, `cyl_cutrev`, `cyl_fuse`, `cyl_common`, `cyl_cutthru` | correct | as manifold3d | 6.3e-4, 0, 31.4166, 31.4159, 6.3e-4 | agrees | none |
| `tilt_cut`, `tilt_fuse`, `tilt_common`, `fuse_disjoint` | correct | as manifold3d | exact (polyhedral, E 0) | agrees | none |
| `fillet_input` | correct | 179367.5347, 1, -6 | 179367.5347, 1.25, 1, -6 | agrees | none |
| `hunt1_cartridge` | wrong | 225851.4648 (invalid), 1, 2 | 225851.4648, 0.089, 1, 2 | **missed** | none: right volume and topology, invalid shape |
| `hunt1_cartridge_nom` | correct | 225851.4649, 1, 2 | 225851.4649, 0.089, 1, 2 | agrees | none |
| `hunt1_full` | wrong | 0, 0, 0 | 223026.6159, 0.105, 1, -4 | caught | volume, solids, chi (downstream of the invalid cut) |
| `hunt1_full_nom` | correct | 223026.6160, 1, -4 | 223026.6160, 0.105, 1, -4 | agrees | none |
| `hunt2` | wrong | 233553.2762, 1, 1 | 233965.2621, 0.037, 1, 0 | caught | volume change (-3228.57 vs -2816.59), chi |
| `hunt2_nom` | correct | 233965.2626, 1, 0 | 233965.2626, 0.037, 1, 0 | agrees | none |
| `hunt3_hole1` | wrong | 514726.1190, 1, 1 | 514789.7362, 3.21, 1, 0 | caught | volume change (-699.79 vs -636.17), chi |
| `hunt3_hole1_nom` | correct | 514789.7362, 1, 0 | 514789.7362, 3.21, 1, 0 | agrees | none |
| `hunt3_full` | wrong | 511227.1702, 1, -4 | 511608.8736, 3.19, 1, -10 | caught | volume change and chi at all six holes |
| `hunt3_full_nom` | correct | 511608.8737, 1, -10 | 511608.8736, 3.19, 1, -10 | agrees | none |
| `xb_p1` to `xb_p6` | correct | as manifold3d | E 0.024 to 0.053; chi -4, -4, -4, -4, -2, -2 | agrees | none |
| `part_manifold` | correct | 208492.0452, 1, -26 | 208492.0452, 0.193, 1, -26 | agrees | none |
| `part_pump` | correct | 166871.6258, 1, -14 | 166871.6258, 1.05, 1, -14 | agrees | none |
| `part_bracket` | correct | 61962.8837, 1, -14 | 61962.8837, 0.019, 1, -14 | agrees | none |

### 9.3 Catches and false flags

**7 of 8 wrong delivered shapes caught, 6 of 8 defective calls; false flags on 0 of 24
correct shapes and 0 of 79 calls on correct shapes, and on none of the 7 correct calls
before a defect.** No refusals, no harness errors. Identical in three runs and on 8.0.1.
The zero was reached after the OCCT Euler count was corrected on these same 24 shapes
(correction below); the comparison rule itself was not changed.

**Warning.** The zero false-flag result was reached after fixing a bug found on these
same parts. It is therefore not yet evidence about unseen data. Ruling D9 makes the
check log-only until zero false flags are confirmed on held-out data.

The miss is case 1. Its cartridge cut returns the right volume and the right topology,
with an invalid shape. That cut is both missed defective calls (`hunt1_cartridge` and
`hunt1_full`). Validity names it (F4, section 8.2). `hunt1_full` is still caught, at the
calls downstream of the invalid shape.

**It is the first check in this design that sees case 3** (D6 known miss), twice over:

- the volume: each bad hole changes the volume by -699.79 mm3 against -636.17, with a
  tolerance of 0.0125 mm3;
- the topology: after the first bad hole OCCT's Euler characteristic is 1 where the twin
  has 0. A through hole makes the flange genus 1 (0). An odd count cannot come from a
  closed orientable boundary, so OCCT's result is not a clean solid with that hole. Which
  face or edge makes it odd was not established.

Case 2 is likewise seen twice: -3228.57 against -2816.59 mm3, and 1 against 0 (the A
drilling does not open into P, as occt-hunt found). The three sphere cases are caught by
volume or solid count. The smallest error caught is `sph_fuse`'s 1.4e-4 mm3, 29 times
its tolerance (4.8e-6 mm3).

What each quantity alone flags (from the same runs):

| Quantities compared | Wrong shapes caught | Defective calls caught | False flags, shapes | False flags, calls |
|---|---|---|---|---|
| volume change and delivered volume | 7 of 8 | 5 of 8 | 0 of 24 | 0 of 79 |
| solid and cavity counts | 2 of 8 | 1 of 8 | 0 of 24 | 0 of 79 |
| Euler characteristic | 5 of 8 | 4 of 8 | 0 of 24 | 0 of 79 |
| all (the rule) | 7 of 8 | 6 of 8 | 0 of 24 | 0 of 79 |

Volume alone misses the defective `sph_cut` call. Removing a whole sphere carries the
whole sphere's E, so its volume change is within its 0.278 mm3 tolerance. The solid
count catches it.

Correction (blind review, same day). The first version counted OCCT's Euler
characteristic as V - E + 2F - L, with L every wire of every face. That assumes each
face is a disc with L - 1 separate holes. Where two hole outlines are tangent at a point
(the R chamfer touching P's and T's, each nominal bolt hole of case 3 touching the
fillet foot circle, `xb_p3`'s d6 bore touching the d10 wall), OCCT keeps two wires that
share a vertex. They bound one hole, not two: the face is a disc minus one connected
set. The count was 1 too low per contact. That produced 27 false flags on 6 correct
shapes, and a spurious catch of `hunt1_cartridge`. The first draft of this section
explained them as a limitation of the twin; that explanation was wrong. With wires that
share a vertex counted as one loop, every correct shape agrees. The self-tests now pin
-4 for `xb_p3` (one tangency) and -10 for `hunt3_full_nom` (six holes, six tangencies).
The comparison rule did not change; the OCCT observation was corrected.

Detection floor. On the 86 correct-role calls the volume tolerance has a median of
0.017 mm3 and a maximum of 1.30 mm3 (the flange union of case 3, E 0.43). On delivered
shapes it reaches 9.6 mm3 (case 3, whose fillet arcs carry E 3.2). A wrong call is not
seen if it moves volume by less than its tolerance and leaves solids, cavities and the
Euler characteristic alone.

### 9.4 Cost

The cost of a compared boolean is: its tool's construction, the boolean, and the
result's volume and topology. Operand checks and fillet and shell constructions are
excluded. manifold3d is lazy, so each construction is forced before the clock restarts.
The first call of a case also includes building its stock. Three runs on OCCT 7.9.3, one
on 8.0.1:

| | Median | Worst |
|---|---|---|
| twin, three levels (what the rule needs) | 112 to 119 ms | 0.67 to 0.75 s (pump bolt holes) |
| twin, finest level alone | 61 to 69 ms | 0.48 to 0.54 s |
| OCCT's own build of the same call | 7.5 to 9.0 ms | 49 to 66 ms |

The check costs about 13 times OCCT's own boolean at three levels, and 7 to 8 times at
the finest level alone. The worst calls are on the pump: its mesh carries every fillet
arc at 1024 segments. Plate answers were not measured, and section 3's 1.34 ms per
operation (small plates) does not compare directly. The two coarse levels could be
dropped where the deficit is known in closed form (a cylinder or a revolve alone), but
not for a general result. An earlier, unforced version of the timing also counted
fillet construction in the next boolean (worst cases up to 1.55 s); those numbers are
superseded.

### 9.5 Design question: the scorer has only the model's code

The probe had the construction parameters. A scorer has the model's CadQuery program
and the solid it built in the sandbox. Proposal (not built):

1. **Re-execute the same program against a shim.** In the sandbox, in a second
   process with the same limits, `import cadquery as cq` resolves to a shim module with
   the same names. Its methods build manifold3d geometry at the three levels and log
   every boolean in order: the operation, the tool, the volume change and the result's
   solid count, cavity count and Euler characteristic. Only these numbers cross the
   trust boundary. The comparison runs in the trusted process, against OCCT's delivered
   solid, and against OCCT's per-call log where the per-operation hooks of PR 4 exist
   (calls paired by order and operation). Any call the shim cannot map raises
   `NotSupported`, and the whole check is refused.
2. **What a result may do (P30).** (Superseded for now by D9: a disagreement is logged
   only, with no verdict or reward change, until zero false flags are confirmed on
   held-out data. The rest of this item is the proposal for after that.)
   Agreement changes nothing: the answer is scored as
   today. A refusal also changes nothing, and it is never reported or counted as
   agreement. A disagreement may only withhold credit: the answer cannot pass, and it
   gets a named label, for example `kernel_engines_disagree`, like the other kernel
   labels (section 2).

   The shim run is untrusted. A program that detects the shim (its type names, a
   missing `wrapped`, timing) can at most make itself refused or flagged; it can never
   earn credit it would not earn today. A policy cannot use a disagreement to escape a
   failure, because a disagreement is itself a failure. Section 2.3 rejected excluding
   kernel failures from scoring for this reason.
3. **Shim fidelity is the main false-flag risk.** On a correct answer, any difference
   between the shim and CadQuery's semantics (a workplane origin, a hole depth, a
   selector tie) is a false flag. Before any scorer used it, the shim would need its
   own defect suite: every saved correct dev and train answer is run through both. On a
   correct answer, any disagreement is a shim bug to fix, or an operation to move to
   "refused". The Euler characteristic needs the same care on the OCCT side: it is only
   meaningful with the loop rule of 9.3, and a tangency the suite has not seen may hide
   another counting subtlety.
4. **The same meshing rule.** The levels, the Richardson value, 3 E and refusal below
   order 1 stay. Hole-sized volume changes keep E small (9.3), and the rule needs no
   extra tolerance.
5. **Place in the design.** It would be a new trust-check layer, behind validity (F4)
   and boundary consistency (F7). It sees case 3, which they miss, and misses case 1,
   which F4 names. It would ship in a new scorer version, with its defect-suite cases
   first (CLAUDE.md rules 4 and 5).

Which CadQuery operations a shim could support. The main ones are listed below; the full
lists are `CORE` and `PLANAR` in `scripts/shim_coverage.py`.

| Support | Operations |
|---|---|
| Directly (core) | `Workplane("XY"/"YZ"/"XZ")`, `workplane(offset)`, `transformed`, `copyWorkplane`, `center`, `moveTo`, `move`, `pushPoints`, `rarray`, `box`, `cylinder`, `sphere`, `rect`, `circle`, `polygon`, `polyline`, `line`, `lineTo`, `hLine`, `vLine`, `hLineTo`, `vLineTo`, `close`, `extrude` (straight, no taper), `revolve`, `cut`, `union`, `intersect`, `combine`, `translate`, `rotate`, `mirror`, `val`, `vals`, `first`, `last`, `end`, `item`, `size`, `add`, `solids`, `findSolid`, `Vector`, `Location`, `Solid.makeBox`, `Solid.makeCylinder` |
| With face emulation (planar selectors) | `faces`, `edges`, `vertices` with an axis string (`>Z`, `<Z`, `\|Z`, `#Z` and X, Y), `workplane()` on a selected planar face (CadQuery's default centre option, the projected origin), `rect(..., forConstruction=True).vertices()`, `hole`, `cboreHole`, `cskHole` (revolved profiles), `cutThruAll`, `cutBlind`, `tag`, `workplaneFromTagged` |
| Refused (never a pass) | `fillet`, `chamfer`, `shell`, `loft`, `sweep`, splines, `text`, `offset2D`, the Sketch API, selector objects and compound selector strings, `extrude` with taper or twist, `Assembly`, BREP or STEP import, any use of `wrapped` or direct OCP calls, and anything not listed above |

Face emulation is tractable for the plate task. Its faces are planar and axis-aligned.
An axis selector picks the planar mesh region with the extreme centre along that axis.
`workplane()` needs only that plane and the projected origin of the current workplane.
`hole(d)` is a cylinder along the workplane's -normal, through all. A fillet or chamfer
on a general edge has no such construction: the probe built them by hand from
construction parameters a scorer does not have.

### 9.6 Coverage on the cad-spec answers (static)

`scripts/shim_coverage.py` parses every saved answer of the dev ("eval") and train
splits with `ast`, without running anything, and puts each answer in one tier by the
CadQuery calls it makes. The test and replication files are skipped past their meta line
(rule 2). Each answer is counted once: originals are read first, the 4260 re-scored copies
under `results/rescored/` are skipped, and footer records are not answers. 73 files, 7010 answers:

| Answers | Count | Core | Planar selectors | Refused |
|---|---|---|---|---|
| all | 7010 | 227 (3.2%) | 6173 (88.1%) | 610 (8.7%) |
| built in CadQuery | 5618 | 107 (1.9%) | 5483 (97.6%) | 28 (0.5%) |
| dev, model answers (openai provider) | 5670 | 227 (4.0%) | 5163 (91.1%) | 280 (4.9%) |
| dev, reference answers | 300 | 0 | 300 (100%) | 0 |

The refusals are mostly code that does not parse (482 answers, which fail G1 anyway),
then `fillet` (34), a non-axis selector (18) and `chamfer` (13).

- A core-only shim covers 1.9% of the answers that build.
- A shim with planar face emulation covers up to 99.5% of them.

The task is a box with a selected top face and holes, so selector and workplane
emulation is the whole job, not an extra. The count is an upper bound. It reads method
names, not arguments, so an answer in the planar tier may still use an argument the shim
does not emulate (a `centerOption`, a hole depth). The shim's refusal at run time is the
real coverage.

### 9.7 Recommendation

The cross-check belongs in the trust check as a candidate layer, under four conditions:

1. **Keep it next to validity, not instead of it.** It sees case 3 (by volume and by
   topology), case 2 and the sphere cases. No other layer sees case 3. It cannot see
   case 1, whose volume and topology are right and whose shape is invalid; F4 names
   that one. On this suite: 7 of 8 wrong shapes, 0 of 24 false flags, with all three
   quantities compared.
2. **Confirm the zero false flags beyond this suite.** The 24 correct shapes include
   tangencies, but only a few kinds. Run PR 2's replay of saved answers and new hunt
   cases before relying on it; the Euler count in particular has already needed one
   correction.
3. **Build the shim's own defect suite first** (9.5, item 3). It needs planar face
   emulation, because 97.6% of the answers that build use it. On real answers, shim
   fidelity, not manifold3d, decides the false-flag rate.
4. **Measure the cost on plate answers** before deciding on training throughput. On
   these parts it is 61 to 119 ms per boolean (median), about 7 to 13 times OCCT's own
   boolean.

### 9.8 Open for a ruling (ruled 1 December 2026: D9 to D12, see 9.9)

1. May a disagreement fail an answer with a named label (9.5, item 2), or only be logged?
2. Should the Euler characteristic decide, or only the volume change and the solid and
   cavity counts? It adds no catch the volume does not make here. It does give a
   second, independent sign of case 2 and case 3, but it depends on the loop-counting
   rule of 9.3.
3. Should the twins' volumes replace the SDF truths of the three occt-hunt parts? Their
   E is 0.02 to 1.05 mm3, against the SDF's stated +-0.2 to +-5.3.
4. D6 (case 3 a known miss) stands. This check catches it, but nothing in the suite's
   verdicts uses this check.

### 9.9 Rulings D9 to D12 encoded (1 December 2026)

Bilal's rulings on 9.8, recorded in section 2.3 with the earlier ones.

- **D9 (item 1).** A disagreement is logged only. It changes no verdict and no reward
  until zero false flags are confirmed on held-out data: the saved-answer replay (PR 2)
  and the real-designs pilot in occt-hunt/real. The recommendation of 9.7 holds with
  that order: confirm first, then decide what a disagreement may do.
- **D10 (item 2).** The Euler characteristic is recorded only. The deciding quantities
  are the volume change and the solid count. On this suite that rule gives the same
  result as the full comparison: 7 of 8 wrong shapes, 6 of 8 defective calls, 0 of 24
  correct shapes flagged (9.3, rows "volume change and delivered volume" and "solid and
  cavity counts"). The Euler characteristic's independent sign of cases 2 and 3 stays in
  the record.
- **D11 (item 3).** The SDF truths of the three occt-hunt parts stay. The twins' volumes
  are added alongside them as a second, independent truth; nothing is replaced. The twin
  is manifold3d, built from the construction (9.1), extrapolated over 256, 512 and 1024
  segments; its tolerance is 3 E as in 9.1. The two truths agree within their stated
  accuracies:

| Part | SDF truth (leaf 0.05 mm, 8.1), mm3 | Twin truth (manifold3d, 9.1), mm3 | Twin minus SDF, mm3 |
|---|---|---|---|
| `part_manifold` | 208492.12 +- 2.70 | 208492.0452 (E 0.193, 3 E 0.58) | -0.08 |
| `part_pump` | 166871.62 +- 5.31 | 166871.6258 (E 1.05, 3 E 3.15) | +0.01 |
| `part_bracket` | 61963.02 +- 0.20 | 61962.8837 (E 0.019, 3 E 0.058) | -0.14 |

- **D12 (item 4).** Case 3 keeps its suite expectation as a known miss. D6 (section 2.3)
  now reads: missed by single-engine checks, caught by the dual-engine prototype
  (section 9).

Limits. The twins were written by hand for these 32 cases, and the role of each call
(`DEFECTIVE_CALL`) is a hand ruling. E is an estimate from three levels, not a bound.
The numbers come from one Windows machine.

### 9.10 Replay rulings L1 to L4 encoded (1 December 2026)

Bilal's rulings for the saved-answer replay (D9's held-out confirmation), encoded in
`scripts/answer_replay.py` before its first run.

- **L1 (held out).** Every saved answer that was not used to build, tune or fix the
  dual-engine check. The 34 suite cases and the three occt-hunt parts are not saved
  answers, and no saved answer was run through the shim or the replay before the list
  was frozen (self-tests use synthetic programs only). One disclosure:
  `scripts/shim_coverage.py` read the dev and train answers' code with `ast`, never ran
  it, to count which CadQuery calls the shim must cover (9.6). The list is frozen in
  `docs/experiments/answer-replay-heldout.json`: each tracked answer file by its git blob
  id and answer count, plus the blob ids of the decision code (`answer_replay.py`,
  `cq_shim.py`, `dual_engine_probe.py`, `shim_coverage.py`, `measure.py`). It is
  committed and pushed before the first run; a run refuses to start if any blob id
  differs, so the rule cannot change after the outcome is seen.
- **L2 (false flag).** A flag is a false flag when a third truth (an exact volume or an
  SDF volume) and a blind-checker review say the answer's shape, as OCCT built it, is
  right. When the third truth says OCCT's shape is wrong, the flag is a true flag. A flag
  that cannot be settled is unresolved: reported on its own line and counted neither
  way (out of the numerator and the denominator). Until every flag is adjudicated the
  report says NOT FINAL and counts pending flags as false (an upper bound).
- **L3 (interval).** The headline is the false-flag rate per saved answer with its exact
  95% Clopper-Pearson interval. Per-operation counts (paired cut and fuse calls,
  compared and flagged) are a secondary line. Answers that share a program are not
  independent; the report states how many distinct programs carry the answers.
- **L4 (splits).** Held out means dev and train only. The test and replication splits
  stay sealed: never used for anything until the final honest score. The freeze reads
  only the meta line of a test or replication file, to leave it out; a run opens only
  the files in the frozen list.

Review round 1 (blind checker and Codex, before the freeze) changed how outcomes are
decided, not what the tolerance is:

- As in the probe, a flag outranks a refusal: every quantity that can be compared is
  compared, and a disagreement is not hidden because another quantity is not established.
- Calls pair by index when both engines logged the same kinds in the same order; a
  `dprism` entry is skipped on its own, and a fuse whose base is a several-part compound
  is not compared (CadQuery passes only its first child as the argument). When the call
  lists differ, only the delivered shape is compared; the probe never meets this case.
- A verdict counts only with its third truth and its blind review written down; until
  then the flag is pending. Re-rendered rows must match the frozen programs and answer
  counts, and the report prints the rows' sha256 and the cadquery, OCP and manifold3d
  versions.
- The run checks that the list is committed and unchanged since HEAD, names every
  decision file, and that each entry's meta line says dev or train.
- The shim refuses what it would build differently from OCCT: an enclosed cavity, a
  translated selection that is not solids, several disjoint profiles in one extrude,
  and an extrusion off the profile's plane. Programs are extracted with the scorer's
  `extract_code`.
- Trust: the workers run saved model code in plain subprocesses (no sandbox on Windows).
  Each program already ran on this machine when the scorer built it.

Review round 2 (the last; blind checker SHIP, Codex findings fixed after it and not
reviewed again):

- The slack scale is the probe's: the largest of argument, tool and result volumes per
  call, and of the final and operand volumes for the delivered shape.
- A call counts as compared only if one of its deciding quantities was compared.
  Selections are compared by face kind and centroid within 0.05 mm, not as strings.
- Rows carry their provenance (list blob, decision-code blobs, levels, engine versions)
  and a re-render refuses rows from another run. The run stops on a bad list before it
  hashes any listed file. Evidence must be non-blank strings.
- The OCCT log keeps one `dprism` entry per call. Workers get a minimal environment, not
  the caller's.
- The shim refuses `first()`/`last()` of several faces, the legacy positional taper of
  `cutBlind`, and outlines closer than 1e-3 mm; `union()` of one solid logs no fuse.
- Left as is: a change of selections between levels refuses before the delivered solid
  counts are compared (the twin built different geometry at each level); workers are not
  sandboxed (see the trust note above).

Coverage is part of the result. A refused or failed program says nothing about false
flags, so the report gives compared answers over all held-out answers (unbuilt ones
included) beside the rate.
Zero false flags on this set is evidence about plate answers of these splits, not about
every part (P26).

### 9.11 Replay result (2 December 2026)

One run on the frozen list (`docs/experiments/answer-replay-heldout.json`, committed in
5dde094 before the run), cadquery 2.8.0, cadquery-ocp 7.9.3.1.1, manifold3d 3.5.5,
`--jobs 2`, 1277 s, run by Bilal in his own terminal. An earlier start (`--jobs 3`) was
stopped by Claude Code for low system memory before it wrote anything; the code and the
list did not change between the two.

| Outcome | Programs | Answers |
|---|---|---|
| agree | 3169 | 5366 |
| flag | 31 | 31 |
| refused | 181 | 187 |
| shim failed | 29 | 31 |
| harness | 2 | 3 |

Coverage: 5397 of 7010 held-out answers compared (77.0%); 1392 did not build in the
scorer. Adjudication (L2): 0 true flags, 31 false flags, 0 unresolved. False-flag rate per
saved answer (L3): 31 of 5397 = 0.0057, exact 95% interval 0.0039 to 0.0081.
Per operation: cut 0 flagged of 4641 paired calls, fuse 0 of 81.

All 31 flags have one cause, in the twin. Each program leaves N separate solids on the
stack with `.add(...)` (N from 2 to 37), unfused and overlapping. OCCT counts N; the twin
composes the stack (`Manifold.compose`, which unions overlapping inputs) and counts 1.
Third truth: the count read from the source and the exact volume derived by hand, which
equals OCCT's volume to a relative 5.4e-15 or better in all 31; a blind-checker review
confirmed each one. Codex raised this exact defect in review round 1 ("count delivered
stack solids without fusing them"); the fix was planned and left out of the patch by
mistake, and the round-2 notes above did not list it. It is not fixed here: the code is
frozen, and a fix chosen after seeing these flags would be fitted to the same parts
(9.3). A next run on fresh held-out data should count the twin's delivered solids per
stack object.

Evidence: `docs/experiments/answer-replay-run1/` holds the run's report, its rows
(`answer-replay.jsonl`, sha256 d7f99243483a48e2 in its LF form as stored by git), the
adjudication file and the adjudicated report (`--rows` plus `--adjudication`). The
hand-derived volumes are in the blind-checker review, summarised above.

Review of the PR (Codex, after the run) found more twin defects of the same family, open
for the next run and not fixed here: cuts on an unfused stack union the base first;
`.solids().first()` on unordered results; per-operation totals drop decided calls of
refused programs; vertex deduplication uses a relative tolerance; adjudications bind to
the program id, not to the flagged discrepancy; and the workers are not sandboxed.

What the claim covers. The 181 refused programs (86 with selections that change between
mesh levels, the rest calls the shim does not model) and the 29 shim failures (25 CadQuery
features the shim lacks, such as iterating or adding Workplanes, and 4 MemoryErrors while
another job used the machine) were not compared; they are neither flags nor agreements.
The rate is a statement about the 77% of held-out answers the twin could compare, which
are not a random sample of all answers: programs the shim cannot model may behave
differently. No real OCCT failure was found in this set.

### 9.12 Twin fixes after run 1 (2 December 2026)

Ruling D14 (Bilal, 2 December 2026): fix every twin defect listed in 9.11 on a new branch, tested only
on hand-built cases, never on the 31 flagged answers or any saved answer, then measure on fresh
programs (BenchCAD, on Bilal's word only). Branch `loop/twin-fixes`. Each new test failed on the code of
run 1 before its fix. The expected values come from construction: box volumes, counts read from the
program, and the flag id computed in the test from its definition.

Status of every finding in the Codex review of PR #47 (L-023):

| Finding | Status | Change | Hand-built test |
|---|---|---|---|
| P2 delivered solids of an unfused stack counted as their union | fixed | `answer_replay.shim_delivered` counts every solid of every stack object and adds volumes, as OCCT measures the compound `_result_topods` builds | two 10 x 10 x 4 boxes added without fusing, overlapping, touching or 10 mm apart: 2 solids, 800 mm3, at 256 and 1024 segments |
| P2 a cut on an unfused stack unions the base first | fixed by refusal where the twin cannot follow OCCT | `cq_shim._separate_union`: a cut argument or a shape query (`cutThruAll`, `hole`, `Faces`, `Center`) on several solids is refused when the union holds fewer solids than its inputs (two of them overlap or touch); solids that stand clear are unioned as before. OCCT never merges stacked solids in a cut or a face query (a fuse merges them): in the blind check, two overlapping boxes cut by a 2 x 2 tool gave 3 solids and 584 mm3 in OCCT 7.9, which the shim does not model | overlapping and touching stacks: `cut`, `cutThruAll` and `findSolid().Faces()` refused; clear stack cut by a 2 x 2 x 10 tool: 784 mm3, 2 solids; `faces('>Z')` per stack object: 2 top faces at z = 2 |
| P2 `.solids().first()` on an unordered result | partly fixed | `Solid.Solids()` and `Workplane.solids()` return an `_Unordered` list for a boolean result with several solids; a positional pick among several by `first`, `last`, `val`, `[i]`, slices or `pop` is refused, and `copy` keeps the mark; counting, summing and iterating stay allowed; `newObject` and `translate` keep the mark | a 20 x 4 x 4 bar cut into two 9 x 4 x 4 bars: `first`, `last`, `val`, `vals()[0]`, `val().Solids()[0]`, `vals().pop()`, `vals().copy()[0]` refused; size 2; summed volume 288 mm3; a stack (ordered) still picks its first box |
| P2 per-operation totals drop decided calls of refused programs | fixed | `render` adds the decided calls of every row; refused programs stay out of the answer rate | one compared cut plus a refused program with a decided cut and fuse: "cut 0 flagged of 2, fuse 0 flagged of 1", rate 1 of 2 |
| P3 vertex deduplication uses a relative tolerance | fixed | absolute 1e-9 mm (`rtol=0`) in `Wire.Vertices` and `Workplane.vertices` | an 8 x 8 construction rectangle centred at (1e6, 1e6): 4 vertices by both routes |
| P2 adjudications bind to the program id only | fixed | an entry settles a flag only when its `flag` field equals `flag_id` (sha256 of program id and discrepancy text, 16 hex); the report prints the id | a bound entry settles; the same entry for another discrepancy, or without a flag id, stays pending |
| P1 saved model code runs in persistent, unisolated workers | partly fixed | every program runs in fresh worker processes, each with its own temporary folder (working and temp directory, deleted afterwards; on Windows the deletion is retried until the dead process releases its handles) and a scrubbed environment; on POSIX its own session, killed whole, and rlimits the worker sets on itself before any model code (CPU time, file size, open files, address space as current size plus 4 GiB) | a program that marks the shim's `Workplane` class no longer changes the next program (it built a 3 mm cube instead of 2 mm on run 1's code); a program that writes a file leaves no folder behind |
| P2 publish the evidence behind the 31 adjudications | fixed in PR #47 (2e06c4c) | `docs/experiments/answer-replay-run1/` | none (records) |

Status of every finding in the Codex review of PR #49 (c849d4c, 2 December 2026; L-023). Each new test
failed on c849d4c before its fix (the rlimit and undeleted-folder tests call functions that did not exist).
A blind check of the first fix (be5d236) returned FIX; its defects are fixed in the next commit, and
each of their tests failed on be5d236:

| Finding | Status | Change | Hand-built test |
|---|---|---|---|
| P2 meshes of a stack can stand clear while the true solids overlap | fixed by refusal | `cq_shim._separate_union` also refuses unless every two solids of the stack stand more than twice the facet depth apart. The shim's only curves are circles meshed as inscribed n-gons, whose facets lie at most 2 r sin^2(pi / 2n) inside the circle; r is the largest circle meshed in the run. The bias is known, so it is refused, never folded into a tolerance (P27). The blind check found the same gap in a fuse (the two cylinders fused: OCCT 1 solid, the shim 2, a false flag), so every boolean result (`fuse`, `cut`, `cutThruAll`) whose pieces stand within twice the facet depth is refused too | two cylinders r = 10, 4 mm tall, axes 20 - 1e-4 mm apart along the direction pi/256: the meshes stand 20 (1 - cos(pi/256)) - 1e-4 = 1.406e-3 mm apart while the solids overlap by 1e-4 mm; the cut is refused. At 20 + 0.01 mm the cut gives two 256-gon prisms less the 2 x 2 x 4 tool. The same pair fused: refused at 20 - 1e-4 mm, two prisms at 20 + 0.01 mm |
| P2 a second `.solids()` drops the unordered mark | fixed | `Workplane.solids()` keeps its input stack's mark, and `findSolid` on an unordered stack builds an unordered compound | on the two-bar split: `.solids().solids().first()` and `.solids().findSolid().Solids()[0]` refused; `.solids().solids()` still counts 2 |
| P2 worker rlimits above the inherited hard limit stop the worker | fixed | `answer_replay._capped`: each limit is the smallest of the wanted value and both inherited limits, so a stricter launcher, soft or hard, stays stricter | the function on constructed limits: 256 under a hard 128 gives 128, under a soft 64 gives 64, under no limit 256. The POSIX call itself runs only on Linux (CI) |
| P3 a worker folder that cannot be deleted is dropped in silence | fixed | `_remove_tree` makes read-only entries writable before unlinking them. Only a failed unlink or rmdir is retried; rmtree also reports failed `os.open`, `os.scandir` and `os.lstat` calls, which now raise their OSError instead of a TypeError that ended the run on POSIX (blind check). A folder still present after the 10 s of retries is named on stderr and in the report | a program that leaves a read-only file: its folder is deleted (it stayed on Windows before the fix); a remover made to fail: the folder is listed and the report names it; an rmtree failure reported for `os.open`, `os.scandir` or `os.lstat` raises PermissionError (on be5d236: a TypeError and two silent passes) |

Still open, stated so the next run's claim does not overreach:
- Isolation (P1). The workers are not a sandbox: they run as the user, can read what the user can read
  and can reach the network, and on Windows there are no rlimits. That was acceptable for saved answers,
  which already ran on this machine when the scorer built them. BenchCAD programs are third-party code:
  where they run (the container of the Dockerfile, a Linux machine, or this one) is Bilal's decision
  before the BenchCAD run.
- Positional picks the mark does not follow: a pick made through iteration (unpacking `a, b = ...vals()`,
  `next(iter(...))`, a loop with `break`, `list(...)[0]`), and a stack copied by `workplaneFromTagged` or
  moved to another Workplane by `add`. In the blind check, seven such picks on asymmetric two- and
  three-piece splits all agreed with OCCT, because OCCT's order happened to match the shim's. Such a pick can still choose another solid than OCCT: a false
  flag, or an agreement only when the two solids give the same compared volumes and counts. The mark
  does follow a second `.solids()` and `findSolid` (Codex review of PR #49).
- The facet-depth refusal costs coverage: a boolean result, or a cut or face query on an unfused stack,
  whose solids stand within twice the facet depth of the run's largest circle is refused (0.0015 mm for r = 10 and
  0.15 mm for r = 1000 at 256 segments), even when the true solids stand clear.
- The POSIX path (session kill, rlimits) has not run yet: it needs a Linux run of
  `scripts/test_answer_replay.py` (CI) before the BenchCAD run.
- `cq.Workplane().union(split_result)` is now refused with the positional-pick message: the shim takes
  the first solid as the fuse argument, and OCCT's logged argument volume depends on its solid order.
- The shim's other refusals and its coverage are unchanged.

Consequences for the records. Run 1 stays as recorded: its rows, report and adjudication are not
rewritten, and its adjudication file is not given flag ids. `scripts/answer_replay.py` and
`scripts/cq_shim.py` are decision code frozen with run 1's list, so on this branch a run or a `--rows`
re-render of run 1 is refused; run 1 re-renders from commit 2e06c4c. Every fresh worker imports its
engine, so a run takes longer than run 1 (the self-test took about 2.5 times as long: 9.3 s on main and 23.8 to 25.3 s on this branch in the
blind check, on this machine). A worker's timeout now includes its interpreter start and engine import. The next run needs its
own frozen list (ruling D14: 5,000 seeded BenchCAD programs, committed before any is opened).

### 9.13 Twin fixes after the BenchCAD walk (3 December 2026)

Bilal, 3 December 2026: fix the twin causes of the walk's 17 false flags
(`docs/experiments/benchcad-replay-2000/`), in order: solids that touch on a face, then the box
tolerance. Branch `loop/twin-weld`. As in 9.12, every test is hand-built (no BenchCAD program ran on
the host), its expected value comes from construction, and each new test failed on main (05f16bd)
before its fix. Nothing was re-run on BenchCAD: the 17 flags are explained and their mechanisms
reproduced on own parts, not re-measured. Domain: the twin is a mesh, OCCT an exact B-rep (P44).

| Flags | Cause (measured) | Change | Hand-built test |
|---|---|---|---|
| 3 parallel keys (boxes) | manifold3d's CrossSection rounds every vertex to a grid at most 2^-28 mm (3.7e-9 mm) away per axis (5.3e-9 mm in all), at every size from 0.1 to 10,000 mm (2,400 rectangles); a 39.56 x 3.96 x 3.96 box came out 9.9e-7 mm3 small, above its 6.2e-7 tolerance. A known bias (P27): corrected, not folded into a tolerance | `cq_shim._prism` moves every vertex back onto the input point it came from (within 2^-27 mm) and onto z0 and z1; a vertex with no input point (crossing outlines) is refused. The tolerance stays 3 E + 1e-9 x volume, so the "tolerance floor" asked for is not needed | boxes 39.56 x 3.96 x 3.96, 12.345 x 6.789 x 3.21, 100.1 x 0.3 x 0.7 and a 12.345 x 6.789 plate with an r = 1.234 hole: volume within 1e-13 relative of L x W x H (or L x W - A_n(r) times H), faces exactly on the input coordinates; crossing outlines refused |
| 14 tables, chairs, phone stands | OCCT 7.9 makes one solid of two boxes stacked with a gap g for g <= 2e-7 mm (and fills the gap: the volume grows by g x area) and two from 5e-7 mm; edge contact stays two solids at any sign. manifold3d keeps a gap of any size apart, so the twin's count followed the sign of a 1e-15 rounding of the contact plane | `cq_shim._weld_groups`: within one boolean result (or one stack object in `shim_delivered`), components 1e-9 mm apart or less (WELD_GAP, the numerical slack) that share a face strip wider than 1e-6 mm (two opposed triangles whose overlap has a mean width 2 x area / perimeter above REFUSE_GAP, computed relative to one vertex) are one solid, in the call log, `Solids()`, the delivered count and the facet-depth refusal. A pair from 1e-9 to 1e-6 mm apart (REFUSE_GAP), or touching on an edge, a point or a strip at most 1e-6 mm wide (OCCT 7.9 keeps a 3e-7 mm strip as two solids and joins at 1e-6 mm, blind check), is refused: the twin does not model OCCT's tolerance (FP07). A face query on a joined solid is refused (OCCT removes the contact faces, the twin keeps them). An unfused stack whose solids touch is now refused in a cut also when the contact plane rounds to a gap, as its rule says (before, only at exact contact or a rounding overlap) | two 10.3 x 10.3 boxes stacked at fl(5.765 + g): one solid and the boxes' volume for g = 0, +1e-15 (a gap of 8.9e-16), -1e-15, 5e-10; refused for 2e-9, 5e-8, 9e-7; two solids for 1.1e-6; edge contact and strips 1e-14, 1e-10 and 1e-7 mm wide refused, a 1e-5 mm strip one solid; a round hole through a joined pair keeps one solid; `faces('>Z')` on the pair refused; a 2 x 2 hole through the pair keeps one solid; a box on a plane tilted 21.3 degrees: one solid; a touching unfused stack cut: refused; delivered count of two boxes fused across a rounding gap: 1 solid, 800 mm3 |
| 1 hollow tube 0867 | unresolved; its tolerance is 1e-9 x the largest volume the program met (the outer box before the bore, 32810 mm3), the probe's scale by design (`compare`), not a defect | none | none |

Open, so the next measurement's claim does not overreach:
- OCCT's join limit was measured on fresh boxes. After operations that raise OCCT's shape tolerances it
  may join larger gaps; a gap above 1e-6 mm that OCCT still joins would flag again.
- manifold3d's own union merges two boxes at exact contact (g = 0) that share a strip from 1e-10 to 1e-6
  mm wide into one component before the weld runs; OCCT keeps them as two up to 3e-7 mm (blind check).
  Wrong on main from about 5e-9 mm up; below about 4e-9 mm it is new here, because exact coordinates
  keep strips that main's 2^-28 mm grid collapsed. It cannot be fixed in the weld. (Closed by the
  Codex round 1 fixes below: such a fuse is now refused on its operands.)
- The weld is planar contact found on the meshes. Curved contact (a cylinder on a face, or coaxial
  faceted surfaces that do not coincide) is still decided by the facet-depth refusal.

Codex review of PR #53, round 1 (3 December 2026; five findings, statuses in the workshop review file).
Each fix has a hand-built test whose expected value comes from construction and which fails on de1b9f4:

| Finding | Change | Test |
|---|---|---|
| The weld left out the gap fill OCCT adds (0.25 x 0.5 x 10 boxes 6e-10 mm apart: +3e-9 mm3, above the 2.5e-9 tolerance) | `_face_contact` also returns the fill, the overlap area times the larger vertex distance; `_weld_groups` refuses when the total fill exceeds FILL_SHARE = 1e-10 of the components' volume (a known bias is refused, not absorbed, P27) | thin pair at 6e-10 refused, at 0 one solid; the 10.3 pair at 5e-10 still one solid |
| A cylinder's flat facet was taken for a plane (r 0.001, 5e-10 gap) | `_triangles` marks triangles whose source face is a plane; an overlap that involves a triangle of a non-plane face is refused as curved contact (FP07) | facet 5e-10 from a box refused |
| Item 2C above: manifold3d merges an exact-contact strip before the weld | `_refuse_merged_contact` runs on the fuse operands: two components of different operands within WELD_GAP need a real overlap (intersection mean thickness 2 V / A above 1e-6 mm) or a plane strip wider than 1e-6 mm, else the fuse is refused | strips 3e-10 and 1e-7 mm at g = 0 refused, 1e-5 mm one solid |
| `min_gap` ran on every pair | a bounding-box check `_apart` skips far pairs first, in `_weld_groups` and the operand check | none (the timing run was stopped when the laptop froze; Bilal: skip the speed test) |
| The delivered Euler characteristic came from the unwelded mesh (4 where OCCT gives 2) | `shim_delivered` withholds the Euler characteristic when a stack object holds a joined solid (withheld, never a wrong number, P10); it is recorded only, never in the flag rule | welded pair: withheld; two clear boxes: 4 = 2 x (8 - 12 + 6) |
- `faces()`, `workplane()` on a face and the selectors are refused on a joined solid, which costs coverage
  for programs that union and then select faces.
- Only fuse was probed against OCCT. The weld in a cut or thru-all result rests on an argument that is
  already one solid (a cut of a joined pair keeps one solid); a cut that leaves two pieces touching on a
  face, if one exists, would be joined without an OCCT measurement.
- Hand-built parts only: the 17 flagged programs were not re-run. The image built from 05f16bd holds the
  old twin; `container_setup` refuses it ("decision code differs"), so a rebuild, on Bilal's go, comes
  before any run.
- Cost: `_exact_points` and `_weld_groups` add nothing measurable (a 9-hole plate at 1024 segments takes
  7.5 s on main and on this branch; 100 boxes fused, clear or touching, 0.03 s). A plate with 100 holes in
  one extrude at 1024 segments ran past 10 minutes on this branch (the side-face assignment in `_prism`,
  unchanged; main not timed on it), past the shim worker's 180 s, and raised a divide warning in the
  normals of `_prism` that was not traced.
- The next measurement (the unread programs past position 2,000) needs its own dated amendment before it
  runs; this section changes the twin, not any record.

### 9.14 Twin coverage: cylinder, polygon, polyline, lineTo (4 December 2026)

Bilal, 4 December 2026: after #53, the twin coverage fixes in order (cylinder, polyline, lineTo,
polygon; chamfer and fillet after a design step), each with hand-built tests, merged before the next
measurement. Branch `loop/twin-coverage`. In the first 2,000 programs of the walk these four were the only
refusal reason of 299, 116, 87 and 42 programs (`docs/experiments/benchcad-replay-2000/README.md`); a fix
lets them reach the comparison unless a later step refuses, so these are upper bounds. No BenchCAD program
ran for this section. Fix check of #53 the same day, in containers, never held-out: the 17 false flags of
the walk all agree on the image built from main 3500ee7.

| Call | Mirror (CadQuery 2.8 source) | Refused | Hand-built test |
|---|---|---|---|
| `cylinder(h, r, direct, angle, centered, combine, clean)` | a circle prism (the side keeps its cylinder tag, so the facet-depth and curved-contact refusals apply) from offset z to z + h, offset (r if x not centred, r if y not centred, -h/2 if z centred) applied before the turn onto `direct` by Plane(normal=direct), one copy per stack point, combined as `box` | `angle` other than 360, `clean=False`, a height or radius at most 1e-6 mm (OCCT 7.9.3: 2/3 of the volume at h = 1e-7, an invalid solid at r = 1e-7, exact from 5e-7) | volume A_n(r) h; centres for default, `centered=False`, `direct` +X ((0, 0, 2) by hand) and (1, 2, 3) (2 x + 2 y by hand, equal to OCCT's measured centre to 1e-12); a cylinder on a box top: one fuse, one solid; two copies by `rarray`; the x direction of every arm of the gp_Ax3 rule by hand; h = 1e-6 and r = 1e-7 refused, h = 2e-6 built |
| `polygon(n, d, forConstruction, circumscribed)` | the n vertices with CadQuery's own arithmetic (angle x i); CadQuery passes n + 1 points, the last 1e-16 r from the first, which OCCT merges; sides are planes, so no level dependence | fewer than 3 sides, a count that is not an int (CadQuery raises), sides at most 1e-6 mm (OCCT merges 100 sides of 3e-8 mm into 25), a seam (CadQuery's last point against its first) more than 1e-9 mm open, as at d = 1e9 | hexagon prisms at 64 and 1024 segments equal to 3 r^2 sin 60 x h (and to OCCT's 129.903810567666); circumscribed; vertex positions of `polygon(4, 2)` and its circumscribed form; two hexagonal holes cut through; 6 side faces, 2 caps; `polygon(100, 1e-6)` refused, a hexagon with 1.1e-6 mm sides built |
| `polyline`, `lineTo`, `line`, `hLine`, `vLine`, `hLineTo`, `vLineTo`, `close`, `wire` | pending edges and `firstPoint` as in CQContext; `close()` adds a closing segment when the gap is above 1e-6 (CadQuery's literal), then `wire()` makes one wire of every pending edge; extrude reads pending wires only, so an unclosed polyline gives CadQuery's "No pending wires present" | a `close()` gap from the slack to 1e-6 mm; edges that are not one chain in order; a chain that does not close within the slack (1e-12 mm plus 2^-50 of the largest coordinate, the round trip through a plane, capped at 1e-9 mm); joint gaps (closing and internal) whose sum x perimeter is above FILL_SHARE x area (area by the shoelace sum relative to the first vertex; a thin outline: OCCT's bias is about 0.04 to 0.06 x gap x perimeter x height on two measured parts, the tolerance 1e-9 x area x height); a point off the workplane by more than the slack; a segment at most 1e-6 mm; an outline that crosses or touches itself (two segments that are not neighbours within 1e-6 mm, or a triangle's vertex within 1e-6 mm of the opposite side; OCCT builds an invalid solid or another volume there while the mesh stays valid) | an L outline (area 56 by hand) both ways round, with `+X`, `>X` and `#Z` on the clockwise one; a 10 x 4 x 3 prism by each call, on XZ and on a turned plane 1,000 mm out; a square cut through; the gap triplet 5e-13 closed, 2e-12, 5e-10, 9e-7 and 1e-6 refused, (2e-6, 2e-6) closed by a segment (120 - 6 g by the shoelace sum); a 10 x 2e-6 outline 5e-13 short refused, the same gap on 10 x 4 closed; on 10 x 0.001 one internal gap of 4e-14 built, two refused; the area of a square 1e6 mm out against its sides; a collinear segment of 9e-7 refused, of 2e-6 built; an open `wire()` refused, a closed one built; Codex's self-touching outline and a bow tie refused; `line`, `hLine`, `vLine`, `hLineTo`, `vLineTo` on turned, offset planes |

Measured on OCCT 7.9.3 with own parts (4 December 2026), the basis of the gap rule: a polyline 10 x 4
rectangle extruded 3 whose last point is g from the first. CadQuery's `close()` adds no segment for g up to
1e-6 and OCCT closes the wire within its vertex tolerance; the volume is 120 - 5 g from g = 5e-10 to 2e-7
(the exact closed outline gives 120), and the solid is invalid at 5e-7 and 9e-7. A known one-sided bias
(P27), so the band is refused rather than absorbed; within 1e-12 mm (a coordinate's round trip through a
plane) the bias is about 5e-12 mm3. The x direction of Plane(normal=d) followed OCCT's gp_Ax3 rule on 12
directions, then on 9 tie directions, which `_ax3_xdir` implements.

Open:
- The x direction was compared with OCCT on 21 directions (12, then 9 ties such as (1, 1, 1), (-2, 1, -2)
  and (0, 1, -1)): all equal to 1e-15. Other directions rest on the rule.
- A cylinder's facet phase follows its plane's x direction, so two cylinders with different `direct` are
  meshed out of phase; where that matters the extrapolation over levels refuses (convergence ratio).
- Arcs (`threePointArc`, 71 programs as the only reason) and `mirrorY` style outlines stay refused.
- Reviews before the pull request (4 December 2026): a blind check (semantics right on about 35 own parts
  and 342 directions; seven test gaps, each shown by a mutation that still passed) and a Codex review (five
  findings: self-touching outlines, the closure bias on thin outlines, `wire` missing from the static
  classifier `scripts/shim_coverage.py`, and the cylinder and polygon size limits). All fixed; eight
  mutations of the fixed code now fail the self-test. Codex round 2 (six findings: a triangle's apex near
  its opposite side, memory of the contact check, internal joint gaps, 3D points within 1e-9 of the plane,
  the slack far from the origin, the polygon seam at very large diameters): all fixed, the five refusals
  pinned by tests that fail on the round 1 fix; the batching of the contact check is not timed at scale.
- The image built from main 3500ee7 holds the old twin; after this merges the image is rebuilt before any
  run (`container_setup` refuses a differing decision code).

### 9.15 Twin edges and edge selectors, step A of chamfer and fillet (4 December 2026)

`Workplane.edges(selector)` and `Solid.Edges()` (`cq_shim._edges_of`, `_select_edges`), step A of
`docs/design/twin-chamfer-fillet.md`. Nothing consumes the edges yet: `chamfer` and `fillet` stay refused
until steps B and C.

- Edges: the mesh boundary between two twin faces, one edge per connected chain. Two plane faces give a
  straight segment (centre: its midpoint). A plane face perpendicular to a cylinder's axis gives a full
  circle (centre: where the axis meets the plane, analytic, the same at every level). A cylinder face bounded
  by exactly two such circles gets OCCT's seam, a segment along the axis at r along its seam direction: the
  gp_Ax2 x direction of the construction axis, carried on the cylinder tag (`circle()` local +X, `hole()`
  local -X, `cylinder(direct)` as `_ax3_xdir`). Measured against OCCT 7.9.3 on 11 own parts: counts, every
  selector count and every seam position agree.
- Selectors as CadQuery: `>A`, `<A` on centres (`_cluster_pick`, its guard included), `|A` and `#A` on LINE
  edges only (BaseDirSelector skips circles), no selector, and `"S1 or S2"` (union). `shim_coverage` accepts
  "or" for `edges` only. The result refuses positional picks (OCCT's edge order is not reproduced).
- Refused: an edge between two curved faces; a plane-cylinder boundary that is not a full circle across the
  axis (tilted bores, arcs, part cylinders) or strays off the circle; a closed or branching boundary between
  two faces; a cylinder face that is not a band; a seam whose position is not known (two coaxial cylinders
  with different seams merged into one connected twin face); any cylinder face once a boolean of the program
  has met two coaxial cylinders of one radius in operands that do not stand more than 1e-6 mm apart (a bore
  cut again, a stack, `cutBlind(both=True)` of a circle: blind
  check of loop/twin-edges, OCCT keeps the first seam or splits the face, and the mesh keeps only the last
  tool's tag); a chain through a vertex where a third face meets; a mesh that is not two-manifold; a face
  without its solid; `+A`, `-A`, a bare axis and any other syntax (also in `shim_coverage`); and
  `vertices()`, `workplane()` and 2D calls on selected edges.
- Found while measuring, fixed here: OCCT keeps the two half cylinders of `circle().extrude(d, both=True)` as
  two faces through every later operation measured on the extruded solid (translate, union, cut, cutBlind
  into it); the twin merged them (3 faces against OCCT's 4, `faces(">X")` 3 against 4). The second half's
  cylinder tag now never merges. A two-sided cut (`cutBlind(both=True)`) is not covered by this: OCCT merges
  the halves on some workplanes and not on others, so its edges are refused (above).
  Still open, faces only (edges refused): `cylinder()` stacked on an opposed `cylinder(direct=-Z)` is 2
  faces in OCCT and 1 in the twin; on main already, a counterbore of two `hole()` calls (OCCT 9, twin 10),
  a hole on a tilted face (7 against 34), a boss with a hole (9 against 10 at 64 and 1024 segments).
- Codex review r1 (5 December 2026; 6 P2, 2 P3; every part measured in CadQuery 2.8 / OCCT 7.9.3 before the
  fix, `../twin-chamfer-fillet-measure/probe_r1-after.txt`). Fixed: each circle keeps its own wire's seam
  direction (an inner circle on a workplane turned 45 degrees has its seam at (sqrt 2, sqrt 2), not at the
  outer wire's +X); seam conflicts are judged per connected face, not per surface, and coaxial cylinders in
  operands more than 1e-6 mm apart no longer trip the coaxial rule (two separated opposed cylinders: 6 edges,
  seams at +X and -X); an edge's identity is its source shape (`Solid.origin`, shared by a compound's
  `Solids()`) plus its geometry (kind, centre, direction, radius or length), so a shape added twice, or with
  its own faces or solids, counts each edge once (24, not 48 or 32); `add()`, `workplaneFromTagged()` and
  `copyWorkplane()` keep the unordered mark (a tagged `edges(">Z")` refused `val()` and picked another edge
  than OCCT); selector arms split on any whitespace, as in `shim_coverage`; `Solid.Edges` is a planar call
  for `shim_coverage`. The two-sided cut finding was already refused (blind check).
  The half cylinders of `extrude(both=True)` are not kept apart by every later boolean: a coaxial fuse leaves
  one wall (3 faces, the twin had 4) and a box notch across the split leaves 8 faces, not 9 (measured), while
  a box 6 mm clear leaves them apart. So faces of a solid with a half cylinder are refused once any later
  boolean meets it in an operand that does not stand apart (`_SPLIT_UNSURE`).
  Also found while measuring: OCCT shares the edges a boolean leaves untouched with its input (a box and that
  box with a hole on one stack: 15 edges, the twin 27), but not those of a shape built again (two separately
  built equal boxes: 24). `edges()` therefore refuses when two source shapes on the stack give coincident
  edges.
  Known over-refusals, never a wrong answer: the half-cylinder flag is program wide and tests whole operands'
  bounding boxes (a notch on one half only, 9 faces in OCCT, is refused); the coaxial rule also tests bounding
  boxes, and a gap of a few 1e-6 mm is refused earlier by the facet-depth rule; two separately built equal
  shapes on one stack are refused (OCCT 24 edges).
- Codex review r2 (5 December 2026; 4 P2, 2 P3; measured in CadQuery 2.8 / OCCT 7.9.3 before the fix,
  `../twin-chamfer-fillet-measure/probe_r2-before.txt` and `-after.txt`). Two of the fixes also change
  `faces()`, which is on main already: both are new refusals, never a new number.
  Tangency the facets can hide (`_refuse_hidden_tangency`, in `_topology`, so faces and edges): OCCT splits
  faces and edges where a cylinder touches another (two d5 holes 5 mm apart: 10 faces, 23 edges; the twin 8
  and 18; a hole tangent to a side: 9 and 20 against 7 and 15 with the hole's frame turned 10 degrees). The
  inscribed facets make holes and bosses smaller, so a true overlap up to two facet depths looks clear (a
  1.25e-6 overlap: OCCT 24 edges). Refused: a cylinder face whose clearance to another cylinder face on a
  parallel axis (d - (r1 + r2) or |r1 - r2| - d) or to a plane face parallel to its axis (distance minus r),
  read on the analytic surfaces, lies in [-(2 facet depths + 1e-6), 1e-6] mm with the faces' boxes that
  close. Clear by 2e-6 mm: answered and equal to OCCT (8 faces, 18 edges; 7 and 15).
  Uncleaned booleans (`Solid.raw`): `Solid.cut` and `Solid.fuse` do not clean, and OCCT keeps the edges a
  touching tool imprints (a 2 mm cube touching a 10 mm cube's face: 7 faces, 16 edges; two cubes side by
  side: 10 and 20). Their faces and edges are refused, through `Solids()`, `translate()`, compounds and
  `findSolid()`; `clean()` returns a new, clean shape (6 and 12, as OCCT) and leaves its receiver raw.
  Workplane methods clean, as CadQuery's do. Over-refusal: an uncleaned cut that imprints nothing (a through
  hole) is refused too.
  Also fixed: shapes built one per selected edge (`box`, `cylinder`, wires, `vertices`) keep the edges'
  unordered mark (`.edges(">Z").box(1, 1, 1, combine=False).first()` put the box at (0, -5, 5), OCCT at
  (-5, 0, 5)); a fuse hands every original part to the coaxial and half-cylinder guards, so
  `add(a).add(b).union()` is refused where `a.union(b)` is (the twin gave 9 faces, OCCT 8), and the unordered
  branch of a compound fuse runs the contact and coaxial guards; `findSolid()`'s compound keeps its solids'
  identities (`part_origins`), so it and one of its boxes count 24 edges as OCCT, no longer refused;
  `shim_coverage` reads the selector given as `selector=` or as None (`edges(selector="+Z")` is refused,
  `edges(None)` is planar) and refuses `**kwargs`.
  Seen, not changed (on main already): `shim_coverage` admits `vertices(">Z")` while the twin refuses every
  `vertices` selector (a wasted replay, never a wrong answer).
- Codex review r3 (5 December 2026; 2 P2, 1 P3; measured before the fix,
  `../twin-chamfer-fillet-measure/probe_edges_r3-before.txt` and `-after.txt`). The tangency rule also covers
  cylinders on non-parallel axes: they meet when the axis lines stand at most r1 + r2 apart, and perpendicular
  d4 bores 3.999996 mm apart (a 4e-6 overlap the facets hide, workplanes clocked 0.17578125 degrees) give OCCT
  a spline edge, 19 edges against the twin's 18 at every level; refused in the same band, answered and equal
  to OCCT when 2e-6 or 0.5 mm clear. `faces()` of unordered shapes keeps the mark (`val()` of the top faces
  of boxes built on selected edges picked (0, -5, 5.5), OCCT (-5, 0, 5.5)). `union()` cleans on its fast
  paths (a raw solid on the stack or passed to it comes out with 6 faces and 12 edges, as CadQuery's
  `clean=True`); the raw input stays raw.
  Seen, not changed (on main already, a wrong answer): `val()` of several faces on an ordered stack is not
  refused although `first()` is (CadQuery's face order is not reproduced): on a plate drilled twice,
  `faces("|Z").val()` is the top face in OCCT and the bottom face in the twin. Refusing it would cut `faces()`
  coverage on main: for Bilal.
- Codex review r4 (7 December 2026, on b02abe2, 5ca2b72 and the D19 edge-pick tests; 1 P2, 1 P3; both
  measured in CadQuery 2.8 / OCCT 7.9.3 first). A workplane at a point takes only the parent face's normal:
  of several unordered faces, all planar with one normal (the four top faces of boxes built on selected edges,
  then `transformed().workplane(offset=1)`), any one gives the plane OCCT gives (origin (0, 0, 1), normal +Z),
  so it is answered; faces of two normals (`|Z`: OCCT took the -Z face) stay refused (D19). Known limit (D21):
  the non-parallel tangency band tests the infinite axes and bounding boxes, so bores that cannot meet within
  their drilled depth (the r3 cube with the cross cut shortened to 9 mm: OCCT 9 faces, 18 edges) are refused.
  Every single pick on a selection of several edges is refused (D19), tested through `faces().edges()`, a
  second selector and `Solid.Edges()`; a selection of one edge is answered.
- L1-10 (7 December 2026): `add()` extends the original stack and marks its order in place. On a
  20 x 20 x 6 mm box, `edges(">Z").edges("|X")` selects the two top edges parallel to X. CadQuery 2.8.0
  with OCP 7.9.3.1 gave three entries through a `vals()` reference taken before the add, whether the
  argument was the selection Workplane or its list. Both parents of #57's main merge left that
  reference at one entry. The twin now gives three through the same list and refuses indexing,
  slicing and `pop()` through the retained reference under D19. Selecting the single +X edge gives
  two entries, with the box still accessible as the first entry. A stack list the program replaced
  with a plain list cannot carry the mark, so adding several unordered entries to it is refused.

### 9.16 Twin chamfer of one length, step B of chamfer and fillet (7 December 2026)

`Workplane.chamfer(length)` (`cq_shim.Solid._chamfer`, `_chamfer_tools`), step B of
`docs/design/twin-chamfer-fillet.md`. As CadQuery 2.8: the edges on the stack (`edges()`, so
`faces(sel).chamfer` takes every edge of the faces), of the solid `findSolid()` gives, no `clean()`. OCCT's
chamfer is no `_bool_op`, so nothing is logged: the delivered volume and the next boolean's operand volumes
carry it. `shim_coverage` puts a chamfer with one positional argument in the planar tier.

- Removals. A straight edge between two plane faces at 90 degrees: the triangular prism of legs d along it,
  from exact coordinates (the same at every level). A rim where a plane crosses a cylinder (a boss's top rim,
  a bore's mouth): the ring of that section about the axis, built on the rim's own n-gon (every section is the
  rim's polygon scaled about the axis, so the faces are planar and the volume extrapolates over levels like a
  hole). All removals of one call are cut in one boolean; where two chamfered edges meet at a box corner the
  union is OCCT's mitre (measured 4 December 2026). Each tool reaches `band` beyond the faces, so none of its
  faces is coplanar with the solid's.
- Check, per edge, on the solid before any removal, in two one-sided parts (Codex r1 on PR #61, 7 December
  2026). Region (amended 7 December 2026, Codex r3): the square s, t in [g, S], g = CHAMFER_GAP (1e-7 mm),
  S = 2 d + 1e-4 + band, from g to L - g along the edge (for a rim, the ring of that section from g inside the
  plane and the cylinder, its far side at radius (r + S) / cos(pi / n) for a bore so that its polygon reaches
  the circle r + S between vertices) must be all material: nothing of it outside the solid. Exterior: slabs from
  g to `band` off the far side of both faces and past both ends (for a rim, rings across the cylinder and above
  the plane) must hold no material at all. No allowance either way, and no check tool shares a plane with the
  solid: a box turned 30 degrees left 1e-16 mm slivers on shared planes; g lies under the 4e-7 mm resolution
  floor (D8). History: an exterior allowance (a mean thickness of 1e-13 times the largest coordinate over half a
  slab's surface) grew with the slab's area and passed a 0.3 mm boss beside a 2000 mm edge (OCCT
  StdFail_NotDone) and a 45 degree end at x = 6e6 (Codex r2 row 1). A region allowance of 1e-11 of S^2 L
  (CHAMFER_SLACK, region faces on the solid's planes) passed a 1e-3 mm pocket at the bevel line of a 1 mm
  chamfer (5e-10 mm3 against 8e-10; OCCT StdFail_NotDone, Codex r3 row 1) and refused boxes turned 30 or 45
  degrees that OCCT answers (d = 1e-5 at the origin, d = 0.01 at (1000, 1000, 1000) and (1e5, 1e5, 1e5), Codex r3
  row 2), and its noise refused 5 of 42 box chamfers of d up to 1e-4 mm on parts of 200 mm and up (DECISIONS
  D22, now answered on the hand value to 1e-15, `probe_c3_d22-after.txt`). The two parts are not added, so
  missing material at one end cannot cancel excess at the other (Codex r1 row 1, a trapezoid the twin answered
  0.17 mm3 off); a single banded tool reaching past the end faces dropped a slab S^2 band there (Codex r1
  row 3): not used. `band` is two facet depths plus 1e-6 mm (P27: an inscribed facet hides a true intrusion up
  to one depth; refused, not folded into a slack). This refuses a concave edge, rim or end, an end face tilted
  either way, an adjacent face narrower than S (two removals on one face leave a strip of at least 1e-4 mm:
  OCCT 7.9.3 fails on strips of 1e-6 and 1e-5 mm and is exact from 2e-5 mm, `measure_b2.py`, blind check F1),
  a hole, pocket or step within S (two bore cones that touch: OCCT StdFail_NotDone, Codex r1 row 2), and an
  edge ending on an earlier chamfer's mitre (chains). Known limit: a feature inside S but clear of the chamfer
  is refused where OCCT answers (a 1e-3 mm pocket 2 mm from the edge of a 1 mm chamfer, `probe_c3.py`; a
  3e-5 mm channel from the bottom face ending inside S of a bore mouth, which the old allowance passed,
  `probe_c3b.py`). A pocket cut into a bore or boss wall is refused before this check (it breaks the rim's
  full circle or meets the tangency rule: 24 cases of a = 1e-5 to 1e-2 at three offsets; OCCT fails from
  a = 1e-3 and answers the smaller ones). `_swept` takes its orientation
  about the centroid: about the origin a slab 1e-6 mm thick at 1000 mm came out inverted and missed a 45 degree
  end.
- Also refused: faces not at 90 degrees (normals' dot product above 1e-12); a corner where three chamfered edges meet (OCCT adds a corner
  triangle, d^3 / 12 more per corner); a seam; a rim that is not one meshed n-gon; a boss rim with S + band
  not below r; two lengths, a length at most 1e-6 mm or over 1e6 mm, a part with a coordinate over 1e6 mm
  (where rounding nears the gap; d = 1e154 overflowed the region volume to inf, Codex r2 rows 1 and 3, and
  both checks are written to refuse a NaN); a straight edge shorter than 1e-4 mm (OCCT fails at 1e-5 and is
  exact from 1.5e-5; the twin is 5e-7 relative low at 1.5e-5 and 2e-5, `probe_c2.py`, Codex r2 row 2;
  known limit D23); a compound, a raw `Solid.cut`/`fuse` result, edges of
  another shape; and `faces()` or `edges()` of a solid with a chamfered rim (OCCT makes a cone face, which
  the twin does not model; its facets are tagged "cone"). An empty selection raises CadQuery's ValueError.
- Measured in OCCT 7.9.3 on 7 December 2026 (`../twin-chamfer-fillet-measure/measure_b.py`, output beside
  it): the box `>Z` loop gives 10 faces and 20 edges (the twin the same); the box with a d4 through hole,
  `edges(">Z").chamfer(d)` (four lines and the bore mouth), matches 1440 - 24 pi - (32 d^2 - 4/3 d^3) -
  pi d^2 (r + d/3) to 2.3e-13 mm3 at d = 0.5 and 1 (12 faces with one CONE, 25 edges).
- Tests (`test_chamfer`, hand volumes, each failing on main): the `>Z` loop at d = 0.5, 1, 2, through
  `faces(">Z")`, on a box turned 30 degrees, and twice (top then bottom loop); four parallel edges; the face
  width triplet h = 2 d + 1e-4 + 1e-6 (+0 and +1e-6 answered, -0.5e-6 refused); 90 degrees against 90 + 1e-9 rad;
  bore mouth and boss rim at n = 64 and 256, k_n (r d^2 +/- d^3 / 3); a hole 0.5 mm from the edge refused at
  d = 0.5 and answered at d = 0.2; a boss foot (concave rim); edges of another solid; the refusals above. Mutation check (run at 3cd2210,
  before the r1 to r3 reworks; not rerun since): dropping the square, halving S, the band, the region check, the three-edge count or the 90 degree rule, or flipping
  the rim's material side, each fails a test. `test_chamfer_codex_r1` (each failing on 3cd2210): the
  trapezoid of row 1 at n = 64, 256, 1024; 45 degree ends on a 2000 mm edge and at d = 1e-5; two d4 bores
  44 and 44 + 1e-5 mm apart at d = 20 refused at n = 64, 256, 1024, 44.01 answered on its hand value; the box at
  d = 1e-5 and 3e-5 and the 220 mm box at (1000, 1000, 1000), d = 0.1, on their hand values (OCCT agrees,
  `probe_c1*.py`). Rim grid after the fix: bore mouths and boss rims, sizes x0.1 to x100, offsets 0 and 1000,
  n = 64, 256, 1024, d = 0.01 r to 0.4 r, 72 cases on the hand value to 1e-12. `test_chamfer_codex_r3` (each
  failing on 299ac3d): the 1e-3 mm pocket at the bevel line on the top and the side face refused at n = 64, 256,
  1024, the same pocket past the region answered on 1430 - a^3 / 2; a bore wall pocket and a 3e-5 mm channel inside the rim region
  refused (299ac3d answered the channel; OCCT answers it, D24); boxes turned 30
  and 45 degrees at the origin, (1000, 1000, 1000) and (1e5, 1e5, 1e5) on 1440 - (32 d^2 - 4/3 d^3) (1e-11
  relative at 1e5 mm, where OCCT itself is 2e-12 off); `chamfer(10 ** 400)` and `chamfer(-(10 ** 400))` refused
  (the 1e6 mm cap is now compared before `float()`, which raised OverflowError). After the fix every probe row
  (`probe_c2.py`, `probe_c3.py`, 62 twin answers) is on OCCT's value to 1e-9 or refused, and none answers where
  OCCT fails (`cmp_probe.py`).
- Codex r4 (7 December 2026, `probe_c4.py`, outputs beside it). Row 1: Manifold merges within its tolerance,
  1e-12 of the largest coordinate of any operand that built the solid, and a solid keeps the largest tolerance
  of its operands (a 20 mm part cut by a 1.9e6 mm slot: 9.5e-7 mm). A 1.1e-6 mm chamfer of a 2000 x 0.01 x
  0.01 box at x = 989000 (tolerance 9.9e-7) gave 0.19999514636 at every level where OCCT and the hand value give
  0.19999999516, a stable wrong number; right at 2.2 tolerances (x = 5e5). A chamfer is now refused on a solid
  whose tolerance is over CHAMFER_TOLERANCE = 2e-7 mm, a fifth of the 1e-6 mm length floor (in effect parts and
  their building tools within 2e5 mm of the origin; D25). Row 3: a bore's cutter and inner exterior ring
  reached `band` toward the axis, `band` comes from the largest circle of the run (0.301 at n = 256 after a
  2000 mm cylinder), and the rings folded through the axis of a d0.2 bore (refused there; at r = 0.2 the
  folded mesh happened to give the right volume). The padding toward a bore's axis is now min(band, r / 2), the
  bevel line kept at q + z = -d. Row 2 is a known limit (D25): on a cylinder of radius 10, `hole(2)` then
  `edges(">Z").chamfer(0.2)` is answered at n = 256 and 512 on the hand value (removal 1.38216: outer ring
  1.24813 plus bore ring 0.13403) and refused at n = 1024, where the drill's cap coplanar with the top face
  survives in the mesh. A refusal, never a wrong number. `test_chamfer_codex_r4` (each failing on b43f355):
  the 989000 box refused at n = 64, 256, 1024 and the 1.9e6 slot part refused; x = 1e5 and a 1e5 mm slot
  answered on the hand value to 1e-12; bores r = 0.1 and 0.2 with and without a 2000 mm cylinder first on the
  n-gon hand value 16000 - 10 area_n(r) - d^2 (r + d/3) area_n(1). The r2 row at x = 9e5 is refused by the
  tolerance bound first; a row at x = 1.5e5 keeps the region check covered. After the fix no probe row answers
  where OCCT fails (far 48 answered, 24 refused; slot 4 answered, 2 refused), and the bore answers are
  unchanged except the refused case, now on its hand value.

### 9.17 Twin fillet of one radius, step C of chamfer and fillet (11 December 2026)

`Workplane.fillet(radius)` (`cq_shim.Solid._fillet`, `_fillet_tools`), step C of
`docs/design/twin-chamfer-fillet.md`. As CadQuery 2.8: the edges on the stack, of the solid `findSolid()`
gives, then `clean()` (the twin's faces are merged by surface already). OCCT's fillet is no `_bool_op`, so
nothing is logged. The part guards, the straight edge check tools, the region check and the three-edge corner
refusal are the chamfer's (9.16), shared through helpers (a pure refactor, its own commit).

- Removal. A straight edge between two plane faces at 90 degrees: along the edge, the r x r square less the
  quarter disk about the point r below both faces, the arc meshed as SEGMENTS / 4 chords of the SEGMENTS-gon
  with its ends exactly on the two tangent lines (a level not a multiple of 4 is refused). At level n the
  removal per unit length is r^2 - (n / 8) r^2 sin(2 pi / n), which tends to OCCT's (1 - pi / 4) r^2, so the
  volume extrapolates over levels like a hole. Two filleted edges at a box corner: the union of the removals;
  at level n the overlap is the integral of h(w)^2 over the depth w, h linear on each chord. The arc's faces
  are tagged a cylinder about the edge (later booleans see a curved face) and recorded, and `_MAX_R` takes r.
- Check: the chamfer's with d = r (the removal lies in the square s, t < r, as a chamfer's of length r does):
  region square [g, 2 r + 1e-4 + band] all material, exterior slabs empty, no allowance.
- Refused: rims (a torus ring), seams, three filleted edges at a corner (OCCT: 8 sphere patches for
  `edges()`), every face or edge query after a fillet (OCCT gives 4 CYLINDER and 6 PLANE faces after the box
  `|Z` fillet, with CIRCLE edges at the arc ends and ELLIPSE edges after the `>Z` loop; the twin would see a
  cylinder tangent to its planes and refuses with that reason named), and the chamfer's guards (a radius at most
  1e-6 mm or over 1e6 mm, compared before `float()`, a coordinate over 1e6 mm, a boolean tolerance over
  2e-7 mm, an edge under 1e-4 mm, a compound, a raw boolean, edges of another shape). Known limits (D35): a
  bore's seam in the selection (OCCT leaves it alone, measured on one part), chains after a fillet, and strips
  between 1e-6 and 1e-4 mm (OCCT answers them).
- Measured in OCCT 7.9.3 on 11 December 2026 (`../twin-chamfer-fillet-measure/measure_c.py`, output beside
  it), own parts: box `|Z` fillet at r = 0.5, 1, 2 within 2.3e-13 mm3 of (1 - pi / 4) r^2 L; turned 30 and 45
  degrees at the origin, (1000, 1000, 1000) and (1e5, 1e5, 1e5) within 1.7e-9 mm3; `>Z` loop within 1.3e-7 mm3
  of the union hand value (as on 4 December); strip limit: OCCT fails at h = 2 r and is exact from 2 r + 1e-6
  (r = 0.1, 1, 3); short edge: fails at 1e-5 mm, exact from 1.5e-5 (as the chamfer); r = 1e-6 to 1e-3 exact.
- Tests (`test_fillet`, hand values, failing on ad6220f where `Workplane.fillet` is refused): `|Z`, `|X` and
  `>Z` loop of the 20 x 12 x 6 box at n = 64, 256, 1024 and r = 0.5, 1, 2 to 1e-12 relative, through
  `faces(">Z")`, turned 30 and 45 degrees and moved to (1000, 1000, 1000); the hand formulas' limits against
  (1 - pi / 4) r^2 and (5/3 - pi/2) r^3; the face width triplet h = 2 r + 1e-4 + 1e-6 (+0, +1e-6 answered,
  -0.5e-6 refused); 90 degrees against 90 + 1e-8; the refusals above, chains onto a `|X` chamfer and a mitre
  corner, and CadQuery's empty-selection error. Mutation check (11 December 2026, `mutate_fillet.py`):
  dropping the region check, the three-edge refusal or the face record, one arc vertex fewer, and the region for
  r / 2 each fail the test.
- Codex r1 (11 December 2026, `probe_f1.py`, output beside it). Manifold moves the arc's vertices within its
  boolean tolerance (1e-12 of the largest coordinate); the chamfer, with no near-tangent facets, stays exact.
  A 0.0004 x 0.0004 x 1 mm box at (199000, 199000, 199000) with a 1e-4 mm `|Z` fillet passed every guard and
  the replay flagged OCCT's right answer (4.7e-11 mm3 against a tolerance of 4.5e-12). The cut is now checked
  against the removal known by construction (the spandrel's area times the edge lengths, less the chord
  integral at each corner two filleted edges share) and refused when they differ by more than
  FILLET_REMOVAL_CHECK = 1e-10 of the result's volume, a tenth of the replay's 1e-9 x volume term (P27: refused,
  not absorbed). Measured: the 20 x 12 x 6 box at 1e5 mm is 5e-8 mm3 (3.5e-11) off at n = 64 and answered; at
  1e3 to 1.99e5 mm every r = 1 and r = 0.01 row stays under 1.5e-8 mm3. `test_fillet_codex_r1` (refusal rows
  failing on d63b030): the Codex case refused at n = 64, 256, 1024; the box at 1e5 answered within 1e-10 of its
  hand value; the small fillet at the origin to 1e-12.

## Appendix: raw probe output (copied before the probes were deleted)

Boolean probes (`probe_case.py`, one process per case; `done` from
`BRepAlgoAPI`, warnings from the PaveFiller plus `BOPAlgo_BOP` re-run,
`arg_check_valid` from `BRepAlgoAPI_Check`):

```text
case         done  bop_warnings  arg_check  solids  valid  boundary  max_tol      volume               truth
cyl_cut      true  0             valid      1       true   true      1.0e-07      6.283216723019791e-04  6.283216723149884e-04
cyl_cutrev   true  0             valid      0       true   true      0            0.0                  0.0
cyl_fuse     true  0             valid      1       true   true      1.0e-07      31.416554857570247   31.416554857570244
cyl_common   true  0             valid      1       true   true      1.0e-07      31.41592653589793    31.41592653589793
cyl_cutthru  true  0             valid      1       true   true      1.0e-07      6.283216723019791e-04  6.283216723149884e-04
sph_cut      true  16            valid      0       true   true      0            0.0                  0.03141592653537373
sph_common   true  16            valid      1       true   false     9.168e-05    4188.790204734032    4188.7587888598555
sph_fuse     true  16            valid      1       true   false     9.168e-05    4188.821480828728    4188.821620712926
tilt_fuse    true  0             valid      1       true   true      1.657e-07    1000.0872512332793   1000.0872512332794
tilt_cut     true  0             valid      4       true   true      1.657e-07    0.08725123327924027  0.08725123327934625
tilt_common  true  0             valid      1       true   true      1.657e-07    999.9127487667209    999.9127487667206
```

Second short probe (same day, also deleted): sphere operands A and B each
valid, boundary consistent, max tolerance 1e-7, 1 solid, volume
4188.790204786392. Fuse of two disjoint 10 mm boxes 10 mm apart: valid,
boundary consistent, max tolerance 1e-7, 2 solids, volume 1999.9999999999995.

The sphere warnings, each case: 4 x `BOPAlgo_AlertTooSmallEdge`,
12 x `BOPAlgo_AlertUnableToOrientTheShape`. The volume through the public
CadQuery API matched the direct `BRepAlgoAPI` volume in every case.

Fillet (CQ-editor #270 part) and null probes:

```text
fillet_3     exit 0xC0000005 after "before_fillet"
fillet_1.5   StdFail_NotDone: BRep_API: command not done
fillet_1     done, 1 solid, valid, boundary true, max_tol 3.0e-07, volume 179244.916092958
fillet input 1 solid, valid, boundary FALSE, max_tol 9.0e-07, volume 179367.5347208201
null_cast    BuildError: execution failed [raised in cadquery: shapetype]: ValueError: Null TopoDS_Shape object
null_bool    BuildError: execution failed [raised in cadquery: shapetype]: ValueError: Null TopoDS_Shape object
null_stack   BuildError: execution failed [raised in cadquery: shapetype]: ValueError: Null TopoDS_Shape object
```

Through the real scorer (`rubric.score`, scorer 0.5.0, `reuse` mode):

```text
fillet_3     reward 0.0 parsed False error "scorer worker died while executing model code"
sphere_cut   reward 0.0 parsed False error "shape could not be measured: Bnd_Box is void"
null_bool    reward 0.0 parsed False error "execution failed [raised in cadquery: shapetype]: ValueError: Null TopoDS_Shape object"
```

Timing per answer (ms, median of 3), 20 dev-split answers:

```text
tier spec      reward  build  measure  final  ops  per-op  O6
L1   gen-0208  1.0     14     56       3.0    7    10.0    6
L1   gen-0053  1.0     15     81       3.2    7    10.0    5
L1   gen-0057  1.0     14     57       3.1    7    10.0    4
L1   gen-0020  1.0     14     56       3.0    7    10.0    6
L1   gen-0160  0.67    18     18       1.6    7    11.0    4
L2   gen-0208  1.0     13     55       3.0    7    10.0    5
L2   gen-0093  0.78    13     55       2.9    7    10.0    5
L2   gen-0024  1.0     15     56       2.9    7    10.0    5
L2   gen-0004  1.0     15     55       2.9    7    10.0    5
L2   gen-0012  1.0     14     55       2.9    7    10.0    5
L3   gen-0208  0.0     12     8        1.2    27   18.0    2
L3   gen-0053  1.0     15     56       2.9    7    12.0    5
L3   gen-0024  0.67    11     18       1.7    4    6.0     2
L3   gen-0004  0.67    16     29       2.1    7    11.0    4
L3   gen-0012  0.56    10     18       1.6    4    5.0     2
L4   gen-0208  1.0     15     54       2.9    8    10.0    5
L4   gen-0053  0.78    16     74       4.1    8    11.0    5
L4   gen-0057  0.78    19     67       3.7    8    10.0    5
L4   gen-0020  0.78    16     81       4.2    8    12.0    5
L4   gen-0160  0.78    18     75       4.5    8    15.0    6
flags raised on any answer, any check (O1 to O6): none
```

OCCT 8.0.1 rerun (29 November 2026). Throwaway venv in a temp folder,
deleted afterwards: Python 3.12.10, `cadquery-ocp==8.0.1.1.0` (OCP release
notes: wraps OCCT 8.0.1), `cadquery-ocp-proxy==8.0.1.1.0`, CadQuery
2.9.0.dev0 from git commit d10fbbb6cb63020845a86107dd2b88279c06534b (master
on that day). Same construction and truth as above; `_boundary_consistent`
inlined (same three calls). The same script was first run on the repo venv
(OCCT 7.9.3) as a control and reproduced the 7.9.3 rows exactly.

```text
case         OCCT  done  solids  valid  boundary  max_tol    volume              truth               still wrong on 8.0.1?
sph_cut      8.0.1 true  0       true   true      0          0.0                 0.03141592653537373 yes (same as 7.9.3)
sph_common   8.0.1 true  1       true   false     9.168e-05  4188.790204734032   4188.7587888598555  yes (same as 7.9.3)
sph_fuse     8.0.1 true  1       true   false     9.168e-05  4188.821480828728   4188.821620712926   yes (same as 7.9.3)
fillet_3     8.0.1 process ends after "before_fillet", return code 0xC0000005          still crashes: yes
BRepAlgoAPI_Cut has HasWarnings on OCP 8.0.1.1: false
```

The volume through the public CadQuery API matched the direct
`BRepAlgoAPI` volume in all three sphere cases on 8.0.1 as well.
