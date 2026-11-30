# Kernel trust check: design note

Status: reviewed 29 November 2026; rulings D1 and D2 recorded in section 2.3, D3 and D4 on
30 November 2026 (same section). PR 1 and PR 5 are built on branch
`feat/kernel-defect-suite`; the probes below predate them. Every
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
| `kernel_invalid_shape` | result fails `BRepCheck` while every operand passed (O3) | an operation on an operand the model had already made invalid: not attributed | not produced by any probe |
| `kernel_solid_count` | fuse of two single solids that overlap with positive volume (V(result) < V(A) + V(B) - slack) gives more than one solid; or any fuse gives more solids than its operands hold together. No rule for cut or common | cut of a box by its 0.01 degree turned copy: 4 solids, correct (`tilt_cut`); fuse of two disjoint boxes: 2 solids, correct (`fuse_disjoint`) | not produced by any probe |
| `kernel_tolerance_inconsistent` | result fails `_boundary_consistent` while every operand passed, with no fuzzy value set, AND result max tolerance above `DR-KERNEL-TOL-JUMP` (1e-5 mm, 100 times the form tolerance; provisional per ruling D3) | a loft and `cutThruAll` (the #270 part before its fillet): valid, max tolerance 9.0e-7 mm, fails `_boundary_consistent`, and is correct B-spline geometry. Below the threshold (provisional, ruling D3) | yes: sphere common and fuse with a 1e-4 offset, max tolerance 9.17e-5 mm |
| `kernel_warning` (diagnostic, not a failure class) | O6 reported a warning on an operation that said done | none needed: it never decides a verdict on its own (section 2.3) | yes: 16 warnings on each sphere case, 0 on 159 operations of 20 real answers |

Not in the taxonomy: an operation that says not done (fillet r = 1.5 raised
`StdFail_NotDone`). The kernel told the truth; that is a loud failure and
stays a model failure, as today.

Not used as a detector: the measure-theory volume bounds (fuse between
max(VA, VB) and VA + VB, and so on). They held on every probe, including the
wrong sphere results, so they discriminated nothing here. They remain only
inside the `kernel_empty_result` rule (a), where they make some empties
impossible.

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
keeping the controls.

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
