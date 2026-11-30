Review start Mon Nov 30 2026 15:28:41, end Mon Nov 30 2026 15:40:10 (local time, from `date`).

# Blind review of the defect suite fix round (delta base-v1 to cur-v2)

Inputs used: `delta.patch` (six files), the current files on disk, design note
`docs/design/trust-check.md` sections 2.1, 2.3 (D3, D4), 4, 5 and 7. No other
review file and no PR description were read. No repository file was written
except this review.

## Verdict

FIX FIRST, limited to the should-fix list below. There are no blockers. The
suite and self-test reproduce, and no wrong result passes without a label.
The should-fix items are a parent crash on a null boolean result, a D4
wording mismatch, uneven breadcrumbs on `fillet_3`, recorded fields missing
from the report, and self-test gaps (five mutations survive).

## Checklist

1. Goal met: PASS. `scripts/kernel_defect_suite.py --out <scratch>` gave 15 of 15, exit 0, in three runs. "CadQuery path agrees" was "yes" on every boolean row in all three runs. The self-test exited 0 (2.7 s).
2. Completeness: PASS. All ten claimed fixes are present in code. Two are partial (see S3, S4).
3. Branches preserved: PASS. `correct (structure only)` was removed on purpose: D4 replaces it, and the self-test asserts that the old string now fails. `fatal_exit` became `crash_exit`. Every other verdict branch is still there and reached.
4. Evidence is real: FAIL (partial). Five plausible wrong implementations still pass the self-test (S5). The CHANGELOG claims for 8.0.1 and WSL cannot be checked here.
5. Slop patterns: PASS. `pristine` repeats the one-line copy from `measure.py:616`; that is acceptable, since the measure one is private package code. No dead code, timers or special-case conditions.
6. Irreversible actions: PASS. Nothing pushes, deploys or sends. The self-test deletes only its own temp folder, guarded by the `kernel-defect-suite-` prefix.
7. Codebase fit: PASS. The CI step follows the existing pattern, and citing review files in the CHANGELOG follows the v0.6.0 precedent (those files are tracked).

Repo rules, checked:
- No U+2013 or U+2014 in any of the six files (byte check).
- Both scripts are LF (Python byte count: 0 CRLF). The tracked files are `i/lf`; their CRLF on disk comes from `core.autocrlf=true` at checkout.
- No change under `environments/cad_spec/cad_spec/`.
- No file under `docs/experiments/` or `results/` touched.
- No "uncertainty" wording.
- Test expected values come from construction or hand derivation: land 10 - 7 = 3 mm, and the `fillet_input` frustum minus four 7 x 7 x 100 prisms.

## Confirmed findings (most severe first)

### S1 (should-fix): a null boolean result crashes the parent or hides `kernel_null_result`
`scripts/kernel_defect_suite.py:394` and `:423-424`. `path_agrees` reads `obs["result"]["volume"]`. A done builder that returns null produces `{"null": True}`, which has no volume.
- **Scenario:** a future kernel returns a null from `sph_cut`, and CadQuery's public path returns any float. The parent raises `KeyError: 'volume'` inside `evaluate`. `run_suite` dies, and no report is written for any case.
- If the public path raises instead, the path-mismatch check (`:423`) runs before `is_correct`. The verdict becomes "path mismatch" and the `kernel_null_result` label never becomes a named failure.
- **Confirmed by probe:**
  - with no public run: `('named failure', 'kernel_null_result')`;
  - with `cadquery_volume=None`: `('path mismatch', 'kernel_null_result')`;
  - with `cadquery_volume=0.0`: `KeyError 'volume'`.
- **Fix:** return None from `path_agrees` when `result` is null, or compare nulls explicitly, and add a self-test row for it.

### S2 (should-fix): the D4 text says "error", the code accepts only `StdFail_NotDone`
How "error" is worded in each place:
- **D4 (design note 2.3):** "the only correct kernel outcome is an error" and "the kernel's own 'not done' is its correct answer".
- **`CHANGELOG.md:34` and the report's Limits section:** "The kernel's own error is its correct outcome".
- **The code:** the child re-raises anything that is not `StdFail_NotDone` (`kernel_defect_suite.py`, fillet branch just before `:649`), and `honest_not_done` (`:397-403`) accepts only `StdFail_NotDone...` or `...IsDone() is false`.

**Scenario:** on Linux or OCCT 8, `BRepFilletAPI_MakeFillet` throws `Standard_Failure` or `Standard_ConstructionError` for `fillet_3`. The child exits 1, and the case is reported as "harness error" and FAILS, although D4 calls a kernel error correct. On Linux CI this is hidden by `continue-on-error`.

Confirmed:
- By probe on 7.9.3, r 1.5 and r 2 on this part both raise a class whose `__name__` is `StdFail_NotDone` (text `BRep_API: command not done`), so the filter is right for the kernel observed today.
- `honest_not_done` test case: `Standard_Failure: BRepFilletAPI` gives `('harness error', None)` for `fillet_3`.

**Fix:** either word every place as "`StdFail_NotDone` only" (the narrow reading), or ask the owner whether other OCCT `Standard_Failure` subclasses raised while the "fillet" breadcrumb is open also count.

### S3 (should-fix): breadcrumbs on `fillet_3` are uneven
`kernel_defect_suite.py:652-654` and `:330`.
- **Fillet result:** a fillet that returns runs `leave("fillet")` and only then `describe(filleted.wrapped)`, outside any breadcrumb. The boolean path now wraps the description of its result.
  - **Scenario:** a kernel returns a broken fillet shape, and `BRepCheck`, `_boundary_consistent` or `BRepGProp` crashes on it. `open_breadcrumb` is None, so the verdict is "unlabelled wrong" instead of `kernel_crash` or the D4 `kernel_invalid_shape`. It still fails, but under the wrong name.
- **Construction crashes:** `classify` accepts any open breadcrumb, so for `fillet_3` a crash in "loft" or "cutThruAll" is accepted as its named failure `kernel_crash`. Probe: `('named failure', 'kernel_crash')` for both. This is mitigated because `fillet_input` builds the same part and would then fail.
- **Fix:**
  - wrap the fillet result's description in its own breadcrumb;
  - for `fillet_3`, require `open_breadcrumb` to be one of the fillet steps.

### S4 (should-fix): recorded fields never reach the report
`fuzzy_value` (`:579`), `cadquery_error` (`:591`) and `exit_after_record` (`:718`) are set in the observation, but `render_markdown` does not print them, and the report has no raw observation dump. A grep of the generated report finds no `fuzzy` text.
- **Scenario:** a "path mismatch" row shows "CadQuery path agrees: no" without the exception text.
- **Scenario:** a record that stood after a crash at exit shows no exit code.
- **Scenario:** the claim that the fuzzy value is recorded and compared with 1e-7 cannot be checked from any output.

`FuzzyValue()` of a fresh `BRepAlgoAPI_Cut` is 1e-7 on OCP 7.9.3 (probed), so the comparison itself is right.

### S5 (should-fix): the self-test does not catch these wrong implementations
I mutated scratch copies of both scripts one change at a time and reran the self-test. Five mutations still pass (exit 0):

| Mutation | Self-test |
|---|---|
| drop `obs.get("done") is False` from `honest_not_done` | passes |
| `text.startswith("StdFail_NotDone")` changed to `"StdFail_NotDone" in text` | passes |
| a record stands on any exit code (`if record is not None:`) | passes |
| `KERNEL_TOL_JUMP_MM = 5e-5` | passes |
| `fillet_fits` with `<` instead of `<=` | passes |

These three were caught:
- a null gets the label whatever `done` says;
- the path check removed;
- every negative or NTSTATUS code counted as a crash.

The D3 row matters most. `test_kernel_defect_suite.py:190` takes the boundary from the code under test (`jump = k.KERNEL_TOL_JUMP_MM`), so the ruled value of 1e-5 mm is asserted nowhere. Any value between 9.0e-7 and 9.168e-5 passes. **Fix:**
- assert `KERNEL_TOL_JUMP_MM == 1e-5` as a value from the ruling;
- add a raised record with `done` True or missing;
- add a record followed by exit -9.

### N1 (nit): stale wording in the design note
- `docs/design/trust-check.md:122` still ends with "Below the proposed threshold" in the row that this delta edited for D3.
- `:356` (section 5, outside the delta) still calls "unlabelled wrong" "the only failing outcome". Path mismatch, false flag, wrong label and harness error also fail now.

### N2 (nit): the script docstring was not fully updated
- `kernel_defect_suite.py:25` lists the failing verdicts as "wrong label, harness error" and omits "path mismatch".
- The D4 sentence sits under "loud failure", although the verdict it produces is "correct".

### N3 (nit): the "killed from outside" text is too broad
`kernel_defect_suite.py:726` prints that text for every unlisted signal or NTSTATUS. Probe:
- 0xC000008E (float divide by zero) gives "killed from outside";
- -5 (SIGTRAP) does too, and 0xC0000017 (no memory) would.

These are not outside kills. The verdict (harness error) is still right. `CRASH_SIGNALS` (`:92`) uses Linux numbering (SIGBUS is 10 on macOS), which is acceptable while macOS is not a target.

### N4 (nit): `fillet_input` operands are described after the build
`kernel_defect_suite.py:636` describes the `fillet_input` operands after `cutThruAll` has built, which goes against "operands are described before the build". On 7.9.3 this is harmless (probe: loft max tolerance 1.0e-7 mm and boundary consistent, both before and after the cut). Splitting `number_270_part` would make it hold on any kernel.

### N5 (nit): `fillet_fits` says yes at the boundary, OCCT says no
`fillet_fits(1.5)` returns True (2 r equals the land), and its docstring says such fillets "can exist as a valid solid". On 7.9.3, r 1.5 raises `StdFail_NotDone` (probed). No case uses that boundary, and the owner has not ruled on it. Either word the docstring as "fit by width" or rule on the equality case.

### N6 (nit): the path comparison is narrower than its comment
- `:584` says "The scorer goes through the public CadQuery API". The check runs `Shape.cut/fuse/intersect`, while model code calls `Workplane.cut/union/intersect`, which add `clean()`.
- Only the volume is compared. Solid count and validity on the public path are not.

### N7 (nit): CHANGELOG wording
- `CHANGELOG.md:65-69` cites this review and "their triage" before either existed. Following the v0.6.0 entry, add this review's verdict after triage.
- `:29` says only `StdFail_NotDone` counts as an honest "not done", but the code also accepts a boolean builder whose `IsDone()` is false.

## Not checked

- **OCP 8:** whether `OCP.Precision` imports and `Precision.Confusion_s` exists there. No OCP 8 environment is available here. `BRepBuilderAPI_Copy` is already used by the package at `measure.py:616`, which lowers the risk.
- **Unverifiable CHANGELOG claims:**
  - 15 of 15 on OCCT 8.0.1;
  - the appendix field matches (88 and 22);
  - the WSL Ubuntu 24.04 self-test pass.
- **Windows CI runners:** whether the deliberate access violation in the self-test, now also in the `test` matrix on `windows-latest`, ends promptly there. A Windows Error Reporting dialog would stall it until the 120 s timeout. It also needs the Python 3.11 object layout (`id + 8`), which was run only on 3.12 here.
- **A null fillet result:** whether the child can produce a `fillet_3` record with a null result after done (test row at `test_kernel_defect_suite.py:272`). `Workplane.fillet` calls `clean()` on the result, so a null would probably raise or crash before `describe`. Not probed.
- **Linux:** the suite's behaviour on Linux 7.9.3, the step that is now `continue-on-error`.

## Triage (author, 30 November 2026, after the review)

| Finding | Verdict | Action |
|---|---|---|
| S1 null after done: KeyError, or "path mismatch" instead of `kernel_null_result` | confirmed | Fixed: `path_agrees` returns None for a null result, so it is judged as a null result. Self-test rows for all three public-path states, and a render test. |
| S2 D4 wording ("an error") against the code (`StdFail_NotDone` only) | confirmed | Wording narrowed in the code, report, CHANGELOG and note: the kernel's own not-done (`StdFail_NotDone`) is the correct outcome; any other exception is a harness error until seen and ruled on. Owner question listed: should any other OCCT exception (for example `Standard_Failure`) count as the correct error for `fillet_3`? |
| S3 uneven breadcrumbs on `fillet_3`; crash in loft or cutThruAll accepted | confirmed | Fixed: the description of a returned fillet shape is wrapped; `Case.crash_op` makes a `kernel_crash` count for `fillet_3` only when "fillet" is the open call, otherwise "wrong label". Self-test rows for loft, cutThruAll and describe. |
| S4 `fuzzy_value`, `cadquery_error`, `exit_after_record` never shown | confirmed | Fixed: Notes column in the observations table (also shows the open kernel call). Self-test row. |
| S5 five mutants survive | confirmed | Fixed: rows for `done` must be false, prefix match, record kept only on exit 0 or a crash code, D3 value written from the ruling (1e-5), and the `fillet_fits` boundary (r 1.5 fits, just above does not). All five mutants, plus mutants of the S1 and S3 fixes, now fail the self-test (checked on scratch copies). |
| Nit: note says "proposed threshold" and "the only failing outcome" | confirmed | Fixed in the note. |
| Nit: docstring misses "path mismatch" | confirmed | Fixed. |
| Nit: "killed from outside" for crash codes like 0xC000008E, -5 | confirmed | Added SIGTRAP and the float, divide and privileged-instruction NTSTATUS codes to the crash class. |
| Nit: `fillet_input` operands described after the build | confirmed | Fixed: the loft is copied before `cutThruAll`; appendix fields still match (0 mismatches). |
| Nit: `fillet_fits(1.5)` true while OCCT refuses r 1.5 | accepted as is | 2 r = land is the geometric boundary (the land shrinks to a line); a kernel refusing it is an honest not-done. Documented by the boundary self-test rows. |
| Nit: path check uses `Shape.cut`, model code uses `Workplane` and `clean()` | listed | The check covers the public boolean API only; the Workplane chain and `clean()` are not compared. For PR 2/4. |
| Nit: CHANGELOG cites this review before it existed | resolved by order | The file now exists with this triage. |
| Could not check: `OCP.Precision` on OCP 8 | checked earlier by the author | The 8.0.1 run on 29 November included the `Precision` import (15 of 15). The child changes of this round (fillet-result breadcrumb, loft copy) were not rerun on 8.0.1: the venv was deleted and only 7.9.3 was asked for. |

After the fixes: self-test passes on Windows and Linux (WSL Ubuntu 24.04, Python 3.12.3); suite 15 of 15 on
OCCT 7.9.3; appendix comparison 0 mismatches. These fixes were not re-reviewed.

