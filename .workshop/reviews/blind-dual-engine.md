# Blind review: dual-engine probe (branch feat/dual-engine-probe, uncommitted)

Verdict: FIX FIRST

Scope read: `git diff` (ci.yml, CHANGELOG.md, docs/design/trust-check.md, scripts/kernel_defect_suite.py,
scripts/test_kernel_defect_suite.py), the four new scripts, and the `build_cross_bore`, `build_hunt3`,
`hunt1_steps`/`hunt2_steps` builders of `kernel_suite_parts.py`. Evidence read: run1 to run4, occt8, cov, suite
reports under `%TEMP%\dep`.

Reruns (all free; outputs to my scratchpad, nothing tracked written):
- `dual_engine_probe.py --out <scratch>`: exit 0. Verdict, Summary, decomposition and per-call tables
  (cost columns excluded) are identical to the author's run2. Cost: median 109.6 ms, worst 1342 ms.
- `shim_coverage.py --out <scratch>`: byte-identical to the author's cov report.
- `kernel_defect_suite.py --out <scratch>`: "34 of 34 cases pass".
- `test_dual_engine_probe.py`, `test_shim_coverage.py`, `test_kernel_defect_suite.py`: exit 0.
- `ruff check scripts`: clean. `check_release.py`: exit 0.
- Ad hoc scratch scripts: all 32 twins against `kds.truth_for`; cost with and without forced evaluation of
  fillet constructions; a dedup pass over the coverage input; the OCCT Euler count with wires of a face
  merged when they share a vertex; synthetic `CaseCheck` objects for the final-shape precedence.

```text
Skills consulted:
- cad-spec-metrology-router: the change adds observations (solids, cavities, Euler characteristic), a
  tolerance (3 E + slack) and a decision proposal; triggers observation, tolerance and tests
- cad-spec-geometric-observation: the Euler characteristic is a new observation; its operator must give
  one value per surface topology
- cad-spec-numerical-validation: self-test truths must come from construction or hand derivation
- cad-spec-uncertainty-and-error: E is a discretisation error, not an uncertainty (checked: the new text
  uses "uncertainty" only to say so)
Relevant principles:
- P10 / FP10 (operator named, wrong operator): finding 1. The B-rep count V - E + 2F - L is the operator;
  it changes value with how a face's loops touch, while the surface it describes does not change.
- FP12 (topological fragmentation): same finding; a face whose loops share a vertex is counted as if the
  loops were disjoint.
- P31 (truth from construction): finding 1 (the -16 "hand" expectation pins the operator, not the genus),
  finding 4 (11 of 32 twins under test).
Domain: exact_brep_analytic (OCCT) against mesh (manifold3d twin built from construction)
```

## Checklist

1. Goal met: FAIL until finding 1 is fixed. The probe, the measurements and section 9 exist and the numbers
   reproduce, but the explanation of every false flag (and of case 1's only catch) is wrong, and so are
   recommendation 9.7 item 1 and ruling question 9.8 item 2 that rest on it.
2. Completeness: PASS. 32 twins + 2 no-boolean = 34 cases (self-test asserts set equality). Call roles
   recount 79 + 7 + 8 + 7 = 101.
3. Branches preserved: PASS. `kernel_defect_suite.py` only adds `shells` and `euler` to `describe`; my suite
   rerun gives 34 of 34. OCP 8 binding compatibility (`Degenerated_s` fallback, `_downcast`) rests on the
   author's occt8 report only (identical OCCT values there).
4. Evidence is real: PARTIAL. Summary numbers recompute and reproduce, but the author's reports were not
   produced by the exact code under review (finding 9), two published claims rest on defective code paths
   (findings 2, 3), and one claim has no artefact (finding 4).
5. Slop patterns: PASS. No dead code found; hash-based dedupe matches the existing
   `kernel_suite_parts._edges_of`.
6. Irreversible actions: PASS. None. See finding 10 for the CI install's scope.
7. Codebase fit / CLAUDE.md: PASS. New files LF, no em or en dashes, no non-ASCII; tracked files are CRLF
   only in the work tree (autocrlf, index LF). No frozen script, package file, `docs/experiments/` or
   `results/` file touched. Both new scripts have a self-test and a CI step; CHANGELOG entry under Unreleased.

Recomputed and confirmed: 8 of 8 caught; 6 of 24 / 27 of 79 false flags; 0 of 7 pre-defect calls; 29 of 32
Euler mismatches "explained"; decomposition rows; sph_fuse 1.4e-4 vs tol 4.78e-6 (x29); hunt3 tol 0.0125;
flange union tol 1.30 (E 0.434); correct-role tol median 0.0171 over 86 calls; delivered tol 9.6; cost ranges
over run2, run3, run4, occt8. Richardson value, E, the p >= 1 argument for the factor 3 (p = 1 leaves 2 E)
and the ratio-2 refusal are correct. All 32 twins match their construction truth at the default levels.

Self-test truths: `test_dual_engine_probe.py` expectations come from binary-exact synthetic series, closed
forms (n-gon factor, chord-fan areas, sphere crescent) and hand-built meshes, not from the code under test,
and each check can fail. Exceptions: the end-to-end xb_p3 check and `test_kernel_defect_suite.py`'s -16 pin
the operator artefact of finding 1. `test_shim_coverage.py` fixtures have no footer record and no duplicate
file, which is why finding 2 passes its tests.

## Findings

1. **blocking**: the OCCT Euler operator is wrong at point contacts. The 27 false flags come from it, not
   from the twin.
   Where: `scripts/kernel_defect_suite.py` `topology()` (diff hunk at about line 872; the docstring says "It
   equals the sum of 2 - 2g over the shells").
   Cause: V - E + 2F - L assumes every face is a disk with L - 1 disjoint holes. At a tangent contact, OCCT
   keeps two loops of one face that share a vertex (hole circle and fillet-foot circle; R and P/T chamfer
   outlines; the two lobes of the xb_p3 bore mouth). That face is an annulus, not a disk with two holes, so
   the formula undercounts by 1 per contact. The boundary is still a closed 2-manifold. For example, near the
   xb_p3 contact the removed set is bounded by the graph z = max(5 - y^2/10, 5 - x^2/6). Its genus is the
   twin's.
   Evidence: I built the cases with `kernel_suite_parts` builders (scratch `euler_check.py`), took the counts
   as written, then merged a face's wires when they share a vertex:

   | Case | As written | Merged | Twin |
   |---|---|---|---|
   | xb_p3 | -5 | -4 | -4 |
   | hunt3_hole1_nom | -1 | 0 | 0 |
   | hunt3_full_nom | -16 | -10 | -10 |
   | hunt1_cartridge_nom | 0 | 2 | 2 |
   | hunt1_full_nom | -6 | -4 | -4 |
   | part_manifold | -28 | -26 | -26 |
   | xb_p1 (control) | -4 | -4 | -4 |

   The "as written" values match the suite, so the builds are the same.
   Consequences:
   - `docs/design/trust-check.md` 9.3 ("OCCT is right, and the twin cannot represent the geometry: a model
     error of the twin") is backwards.
   - The same holds for CHANGELOG lines 19-22, the `POINT_CONTACTS` comment at `dual_engine_probe.py:70-79`,
     9.5 item 2, 9.7 item 1 ("Euler is diagnostic") and 9.8 item 2.
   - `test_kernel_defect_suite.py`'s new -16 expectation ("each a shared vertex that lowers the count by 1")
     pins the artefact: six through holes give genus 6 and -10.
   - With a corrected operator, hunt1_cartridge's single Euler catch also goes away (its one contact gives 2,
     the twin's value).

   Fix:
   - Count loops per face as connected groups of wires that share a vertex, or compute chi from a welded
     triangulation, and rename the field if it stays a formula count.
   - Correct the docstring and the -16 expectation to -10 from genus.
   - Rerun the probe and rewrite 9.3, 9.7 and 9.8 item 2 and the CHANGELOG from the new table. Expect the
     false flags to drop to 0 under the fixed rule, but measure it.
   - Keep the hand `POINT_CONTACTS` only as a cross-check.

2. **blocking**: the published coverage numbers are wrong.
   Where: `scripts/shim_coverage.py:121-128` (`answers`) yields each run file's footer `{"end": {...}}` as an
   answer, and `answer_files` (line 106) reads both the original `results/runs` and `results/archive` files
   and their `results/rescored/0.4.0` copies.
   Evidence:
   - There are 41 footer records. Each has no `completion`, its empty code parses, and it lands in tier
     "core".
   - 4260 answers appear twice: same provider, run_id, tier, spec_id, rollout and seed, and the same
     completion.
   - Unique answers: 7010, not 11311. Built: 5616, not 9075.
   - Built tiers: 107 core (1.9%), 5483 planar (97.6%), 26 refused (0.5%), not 2.4%, 97.1% and 0.6%.
   - The reference row is 300 answers with 0 core. Its 2 "core" are footers.
   - The 692 / 68 / 29 / 26 reason counts are doubled too.

   Affected text: `docs/design/trust-check.md:1155-1170` and `CHANGELOG.md:30-32`. The conclusion still
   holds: planar emulation is the whole job.
   Fix:
   - Skip records without `completion`.
   - Dedupe on (provider, run_id, tier, spec_id, rollout, seed), or skip `results/rescored/`.
   - Add a footer line and a rescored copy to the self-test fixtures.
   - Regenerate the report, then update 9.6 and the CHANGELOG.

3. **should-fix**: the stated cost exclusion is not what the code does.
   Where: `scripts/dual_engine_probe.py:205-209`. `Twin.construct` resets the clock without evaluating the
   result. manifold3d booleans are lazy, so each fillet or shell is built, and timed, inside the next compared
   boolean's `r.volume()`. In the same way, the first call's window includes the first operand's
   construction, because the clock starts in `__init__`.
   Evidence:
   - In every run, both worst calls (pump cut bolt 1, bracket cut lightening hole 1) come straight after a
     `construct`.
   - At n = 1024, as written against `out.num_vert()` forced inside `construct`:

     | Call | As written | Forced |
     |---|---|---|
     | pump cut bolt 1 | 904 ms | 448 ms |
     | bracket cut lightening hole 1 | 864 ms | 316 ms |
     | hunt3_full_nom cut bolt hole 1 | 258 ms | 129 ms |

   - Over all 101 calls, three levels: worst 1230 against 717 ms, median 109 against 101 ms.

   `docs/design/trust-check.md:1080` says fillet constructions are excluded. The 1.36 to 1.55 s and 0.97 to
   1.16 s worst values include them. The bias is upward (conservative), but the text is wrong.
   Fix: force evaluation in `construct` and evaluate the first operand before the first call; rerun; update
   9.4, 9.7 item 4 and the CHANGELOG cost line.

4. **should-fix**: a claim has no artefact.
   Where: `docs/design/trust-check.md:939-940, 967-969` and `CHANGELOG.md:17-18` say each twin was checked
   against the suite's truth. In the change, only `test_dual_engine_probe.py:256-257` does this, and it covers
   11 of 32 twins.
   Evidence: I ran all 32 at 256/512/1024 and all pass, so the claim is true but unrecorded.
   Fix: loop `test_twins_against_truth` over `d.TWINS`, or put a twin-against-truth table in the report.

5. **should-fix**: refusal precedence is not applied to the delivered shape.
   Where: `scripts/dual_engine_probe.py:619-628, 652-654, 668-671`.
   Evidence, reproduced with synthetic `CaseCheck` objects:
   - With the final not established (ratio 1) and the twin topology unstable, `refused` and `flagged` are
     both True, and the outcome is "false flag".
   - With `occt_final_topo` None, the outcome is "false flag" ("delivered topology None vs (1, 0, 0)").

   Per call, the same situations give "refused" (`:576-579`). No present number changes.
   Fix: in `final_disagreements`, skip the volume when it is not established, and skip topology when OCCT's
   is None or the twin's changes between levels. Add both cases to `test_case_outcomes`.

6. **nit**: the ratio claim is too broad.
   Where: `docs/design/trust-check.md:969` says "The convergence ratio is 4.00 in every case".
   Evidence: per call, the reports show 3.65 (pump cut outlet bore), 3.99, 4.01, and 8 calls labelled
   "exact".
   Fix: "4.00 for every curved delivered shape; 3.65 to 4.01 per call".

7. **nit**: the doc's core list and the script's core set differ.
   Where: the 9.5 "Directly (core)" list and `shim_coverage.py:40-46` `CORE`.
   Evidence: `CORE` also contains `line`, `hLineTo`, `vLineTo`, `Vector`, `Location`, `copyWorkplane`,
   `makeBox`, `makeCylinder`, `findSolid`, `solids`, `item`, `size` and `combine`.
   Fix: make the table and the set match.

8. **nit**: one full run is left out of the cited ranges.
   Where: section 9 and 9.4 cite three full 7.9.3 runs.
   Evidence: run1 (same rule and verdicts, median 105 ms, worst 1.26 s) exists and falls outside the quoted
   ranges.
   Fix: cite run1, or say why it is excluded.

9. **nit**: the author's reports came from slightly different code.
   Evidence: every report header reads "manifold3d 3.5.5 (pinned)", but `render` (`:838-839`) prints
   "manifold3d 3.5.5". My rerun reproduces every table, so only the header changed.
   Fix: regenerate the evidence from the final code.

10. **nit**: the CI install outlives its step.
    Where: `.github/workflows/ci.yml`. `pip install "manifold3d==3.5.5"` stays installed for the rest of the
    `pinned-validation` job, including the scoring gates, and runs without `-c constraints.txt`. Today it
    changes nothing: it only needs numpy >= 1.26, and numpy is pinned at 2.5.3.
    Fix: add it to constraints, or install with `-c`, or run the step after the gates or in its own job.

## Not checked

- Linux CI behaviour of `test_dual_engine_probe.py`. Its end-to-end part spawns OCCT child processes; not
  run.
- OCCT 8.0.1. I have no OCP 8 venv, so the OCP 8 claims rest on the author's occt8 report.
- The pump, bracket and manifold builders, read against their twins line by line. The only support is
  runtime label equality, tool agreement per call (no twin mismatch) and delivered volumes that agree to 4
  decimals.
- Whether a corrected Euler operator leaves zero false flags on all 24 correct shapes. I checked the 6
  flagged shapes plus one control, not the full probe with the fix.
- Whether the rule was literally fixed before run1. The file is untracked, so there is no history; run1's
  header and verdicts match later runs.

## Delta review

Verdict: SHIP

### Scope and reruns

Scope: the current working tree, checked against my ten findings. Evidence: `%TEMP%\dep\final` (r1, r2, r3,
occt8, cov, suite).

All reruns were free, wrote only to my scratchpad, and are from the current code:

| Rerun | Result |
|---|---|
| `dual_engine_probe.py` | Exit 0. Verdict and decomposition tables identical to the author's r1. Cost: median 104.3 ms, worst 740 ms. |
| `shim_coverage.py` | Byte-identical to the author's cov report. |
| `kernel_defect_suite.py` | 34 of 34. |
| The three self-tests | Exit 0. |
| `ruff check scripts` | Clean. |
| `check_release.py` | Exit 0. |

The author's evidence agrees across runs. r1, r2, r3 and occt8 have identical verdict and decomposition
tables. Their headers no longer say "(pinned)".

### The ten findings

1. **Fixed.**
   - `boundary_loops()` merges the wires of a face that share a vertex, transitively. It gives the values I
     derived independently:

     | Case | Euler characteristic |
     |---|---|
     | xb_p3 | -4 |
     | hunt3_hole1_nom | 0 |
     | hunt3_full_nom | -10 |
     | hunt1_cartridge_nom | 2 |
     | hunt1_full_nom | -4 |
     | part_manifold | -26 |

   - The suite self-test now pins -10. The probe's end-to-end test pins xb_p3 at -4 and "agree".
   - `POINT_CONTACTS` and the "model error of the twin" text are gone (grep finds nothing).
   - 9.3 carries a dated correction that keeps the history.
   - New result, reproduced by my rerun:
     - 7 of 8 wrong shapes caught, 6 of 8 defective calls.
     - 0 of 24 correct shapes flagged, 0 of 79 calls on them.
     - hunt1_cartridge is now a miss, as it should be.

2. **Fixed.**
   - `answers()` drops records without `completion`.
   - `collect()` dedupes on (run_id, tier, spec_id, rollout, seed).
   - The self-test now has a footer record and a rescored copy.
   - Report: 7010 answers. Of the 5616 that build: 1.9% core, 97.6% planar, 0.5% refused. These match my
     independent dedup exactly.
   - See D2 for a wording issue in the new report text.

3. **Fixed.**
   - `Twin.construct` calls `out.num_vert()` before the clock restarts.
   - The worst cases dropped to 0.67 to 0.75 s (my rerun: 0.74 s). The pump bolt holes are now the worst
     calls, not the calls after a fillet.
   - 9.4 says the first call of a case also includes building its stock. That is disclosed rather than
     excluded, which is acceptable.

4. **Fixed.** `test_twins_against_truth` now loops over `d.TWINS` (all 32), and it passes.

5. **Fixed.**
   - `final_volume_usable` and `final_topo_usable` gate the delivered-shape comparison.
   - `refused` covers the case where either one is unusable.
   - Three new tests (volume at ratio 1, unstable topology, missing OCCT topology) assert "refused".

6. **Partly fixed.** 9.1 now gives the per-call range 3.65 to 4.01. It still says "8 calls are polyhedral
   ('exact', no meshing error)". Only 4 of them are polyhedral: tilt_cut, tilt_fuse, tilt_common and
   fuse_disjoint. The other 4 (sph_common, sph_fuse, fillet_input, cyl_common) are curved, with both level
   differences within slack. Fix: "8 calls are exact within slack (4 polyhedral)".

7. **Fixed.** The 9.5 table lists the `CORE` names and points to `CORE` and `PLANAR` for the full lists.

8. **Fixed.** All four cited runs come from the final code. The earlier timing is called superseded.

9. **Fixed.** The headers come from the current `render`, and my rerun reproduces every table.

10. **Fixed.** CI uses `pip install -c environments/cad_spec/constraints.txt "manifold3d==3.5.5"`, with a
    comment that the package stays installed for the later steps of the job.

### New or remaining

D1. **should-fix: unsupported mechanism claim.**
- Where: `docs/design/trust-check.md` 9.3 says of hunt3_hole1's Euler characteristic of 1: "it is the
  phantom lid of D6 seen in topology".
- "Phantom lid" appears nowhere else in the note. D6 (section 2.3) is the volume-bounds ruling, and
  sections 8.2 and 8.6 describe no lid.
- An extra 63.6 mm3 removed per hole does not obviously fit a lid either.
- The supported statement is the previous sentence: an odd count cannot come from a closed orientable
  manifold boundary, so OCCT's result is not one.
- Fix: drop the lid clause, or say the mechanism is not established.

D2. **nit: the dedupe report names the wrong copy.**
- Where: `shim_coverage.py` `render` and 9.6 both say "4260 re-scored copies under results/rescored/ are
  skipped".
- Files are walked in sorted path order, and `rescored/` sorts before `runs/`. So the rescored copy is kept
  and the 4260 originals under `results/runs/` are skipped.
- `built` differs between the two copies for 2 answers, so the counts are the same within 2.
- Fix: skip `rescored/` explicitly, or word it as "4260 duplicate copies (originals and re-scored) counted
  once".

D3. **nit: the 0-false-flag result is after a correction made on the same shapes.**
- The Euler result is post hoc on these 24 shapes: the operator was corrected after seeing their flags.
- 9.7 item 2 says so. But the 9.3 headline and the decomposition table ("from the same runs") read as if
  the result had been fixed in advance.
- The probe report still labels its decomposition rows as derived after the run, which is right.
- Fix: one clause in 9.3, "after the operator correction, made on these shapes".

D4. **nit: limit of the loop rule.**
- `boundary_loops()` gives the right Euler characteristic when touching wires form a tree: each pair meets
  at one vertex and there are no cycles.
- Two outlines tangent at two points, or three mutually tangent outlines, would enclose a region. Then
  counting the group as one loop is no longer the face's topology.
- None of the 34 cases has this.
- Fix: say so in the docstring, or refuse (record `euler: None`) when a group's wires share more than one
  vertex or form a cycle.

### Docs and CHANGELOG against the new evidence

- The 9.2 table matches the r1 verdict table: volumes, E, solid counts, Euler characteristics and outcomes.
- The 9.3 counts and the decomposition rows match the reports.
- Cost ranges, recomputed from r1, r2, r3 and occt8:

  | Quantity | Median | Worst |
  |---|---|---|
  | Twin, three levels | 112 to 119 ms | 0.67 to 0.75 s |
  | Twin, finest level alone | 61 to 69 ms | 0.48 to 0.54 s |
  | OCCT's own build | 7.5 to 9.0 ms | 49 to 66 ms |

  Every quoted range is correct. "About 13 times" is 12.5 to 14.9 per run, and "7 to 8 times" holds.
- The 9.6 table and refusal counts match the cov report.
- The CHANGELOG matches the reports. It has no em dashes. The new and changed files are LF in the index,
  with no em or en dashes and no non-ASCII.
- No frozen script, package file, `docs/experiments/` or `results/` file is touched.

### Not checked

- Linux CI.
- OCCT 8.0.1 myself: the claim rests on the author's occt8 report.
- The mechanism behind the odd Euler characteristics of hunt2 and hunt3_hole1.
