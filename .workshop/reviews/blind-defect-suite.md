Review start: Sun 29 Nov 2026 6:29:06 PM (local). Review end: Sun 29 Nov 2026 6:43:51 PM (local).

# Blind review: kernel defect suite (PR 1) and OCCT 8 lane (PR 5)

Inputs: the patch `defect-suite.patch`, the design note `docs/design/trust-check.md`
(2.1, 4, 5, 7 items 1 and 5), and `measure.py` read only for `_boundary_consistent` and its top-level
imports. Reviewed the scripts AS ON DISK. The patch is stale: its copy of
`test_kernel_defect_suite.py` (patch line 1205) holds a literal em dash where the disk file has
`chr(0x2014)`. Everything else in the patch matches the disk files byte for byte (CR stripped).

## Verdict: FIX FIRST

The suite runs and all 15 cases pass on Windows, OCCT 7.9.3. No outcome I could construct lets a wrong
boolean result pass without a label. Two passing verdicts are still wider than the design allows:
"loud failure" accepts any exception, and "correct (structure only)" accepts any valid single solid.
The reference classifier also breaks one rule of 2.1 (a null result counts as a kernel fault even when
the kernel said not done). One claimed check is never made (`cadquery_volume`). The DR-KERNEL-TOL-JUMP
value is not pinned by evidence, although the design asks for that and the CHANGELOG says it is done.

## Checklist

| # | Item | Result | Evidence |
|---|---|---|---|
| 1 | Goal met | PASS on Windows; Linux CANNOT CHECK | `python scripts/kernel_defect_suite.py --out <scratch>/occt.md`: 15 of 15 pass, exit 0, 19 s; table has the columns case, truth, OCCT result, done?, verdict; default `--out` goes to `mkdtemp` |
| 2 | Completeness | PASS for the owner's list; design 4.2 extras missing (see N3) | sph_cut/common/fuse, fillet_3, cyl_* x5, tilt_fuse, cyl_cutrev, tilt_cut are present, plus tilt_common, fuse_disjoint, fillet_input and crash_lookalike |
| 3 | Branches preserved | n/a | new code, no refactor |
| 4 | Evidence is real | PASS with gaps | self-test exit 0 (1.4 s); it really spawns a crashing child. It cannot catch F2 (null without done), F1 (broad except), F3 (unused comparison) or a wrong threshold value (F4) |
| 5 | Slop patterns | FAIL | `cadquery_volume` is recorded and never read (F3); `fuzzy` is read by the classifier but no child ever writes it (N5) |
| 6 | Irreversible actions | PASS | nothing pushes, deletes or sends. CI writes only to `/tmp` |
| 7 | Codebase fit | PASS | same self-test pattern and `check()` style as other scripts; steps added to `pinned-validation` with `working-directory: .`; ruff clean; `check_release.py` exit 0; YAML parses, job `occt8` has `continue-on-error: true` |

## Confirmed findings (most severe first)

### F1. should-fix (high): every exception in `fillet_3` becomes a passing "loud failure"

`scripts/kernel_defect_suite.py:535-539` catches `Exception`. `verdict()` at 344-345 then turns any
`status == "raised"` on a kernel case into "loud failure", which passes. Design 2.1 keeps only "says
not done" (`StdFail_NotDone`) out of the taxonomy.

Confirmed with synthetic records passed to `verdict()`, which all returned `('loud failure', None)`:
- `AttributeError: 'Workplane' object has no attribute 'fillet'`: a harness or API-drift error;
- `ValueError: Null TopoDS_Shape object`: design O1 names this `kernel_null_result`;
- `Standard_Failure: OSD_SIGSEGV`: an access violation that OCCT turned into an exception.

Failure scenario: the OCCT 8 lane installs CadQuery master. A selector or `fillet` signature change
there raises `TypeError` or `AttributeError`, and `fillet_3` reports "loud failure", so the lane stays
green. Or a kernel built with signal handlers (`OSD::SetSignal`) turns the #270 crash into
`Standard_Failure`, and a kernel crash reads as an honest "not done".

Fix: treat only `StdFail_NotDone` (by type name) as "raised". Record any other exception as `error`
(harness error). Add a self-test row for each of the three cases above.

### F2. should-fix: a not-done boolean is classified `kernel_null_result`, or ends as "harness error"

- `classify()` at 288-289 never reads `obs["done"]`, and the child at 484 records a not-done result as
  `{"null": True}`. Design 2.1 defines `kernel_null_result` as a null "after reporting done", and puts
  not-done out of the taxonomy.
- Confirmed: `classify({..., "done": False, "result": {"null": True}})` returns `kernel_null_result`.
  `verdict` then gives "wrong label" for `sph_cut` and also for the look-alike `cyl_cutrev`.
- In the real child this branch is mostly unreachable. After recording the result, `boolean()` calls the
  public `a.cut(b)` at 487 with no guard. Reading CadQuery's `_bool_op` (design 1.3: `Build()` then
  `Shape()`), a not-done operation raises there. The child then dies with a traceback and no record, and
  the case is reported as "harness error". Not run.
- So a kernel that honestly says "not done" on a boolean is never reported as "loud failure". The suite
  calls it either a null fault or a harness error.
- Both outcomes fail the suite (they are not silent), but this classifier is the "reference
  implementation" that PR 3 and 4 are meant to follow.

Fix:
- Return the null label only when `done` is true.
- Give a not-done boolean `status: "raised"` (loud).
- Guard the public call.
- Add `done=False` rows to the self-test. It has none today.

### F3. should-fix: the CadQuery-path agreement check is claimed and never made

At 486-488 the comment says "The scorer path goes through the public CadQuery API; record that it
agrees". `rec["cadquery_volume"]` is written there and nowhere else: no comparison, and it is not in the
report. `grep -n cadquery_volume scripts/*.py` finds only line 488. Every verdict judges the direct
`BRepAlgoAPI` call that the suite builds itself, not the path the scorer uses.

Failure scenario: CadQuery master (OCCT 8 lane) changes `Shape._bool_op`, for example by setting a fuzzy
value, glue, or a `clean()` step. The scorer path then gives a different solid, and the suite stays
green because it never looks at `cadquery_volume`.

Fix: judge `cadquery_volume` against the truth too, or at least fail or flag when it differs from the
direct volume by more than the slack. Show it in the Observations table.

### F4. should-fix: DR-KERNEL-TOL-JUMP is not "pinned with boundary pairs"

- Design 7 item 1 says PR 1 "Pins `DR-KERNEL-TOL-JUMP` with boundary pairs (just under, at, just
  over)". Section 2.1 says the value is "to be pinned by boundary pairs in PR 1". The 4.2 `fillet_input`
  row says it "still needs boundary pairs" between the two data points 9.0e-7 and 9.17e-5.
- The self-test triplet (`test_kernel_defect_suite.py:162-173`) is built from `k.KERNEL_TOL_JUMP_MM`
  itself with `math.nextafter`. It pins only the comparison operator (`>` and not `>=`), which it does
  correctly. Any threshold value would pass it, so the value 1e-5 rests on no evidence.
- The code and the report still say "PROPOSED".
- The CHANGELOG ("is pinned in the self-test by a boundary triplet") reads as if the design item were
  done.

Failure scenario: a correct B-spline part with max tolerance 2e-5 mm, boundary-inconsistent but correct,
would be flagged. Nothing in the suite would have warned about it.

Fix (owner decision):
- Add construction cases whose kernel tolerance falls just under, at and just over 1e-5, for example a
  sweep of the sphere offset d with a correct and a wrong look-alike on each side.
- Or record the item as open, and change the CHANGELOG to "comparison pinned; value still proposed".

### F5. should-fix: "correct (structure only)" is a passing verdict that cannot see a wrong result

At 347-350 and 361, when `fillet_3` completes, the only checks are 1 solid, valid and no label. The
Limits section says so honestly. It is still the one built-in route for the outcome that design 4.1 says
"must never happen" (wrong result, no label).

Failure scenario: an OCCT 8.x release stops crashing and returns a valid single solid with a wrong
fillet volume. The non-blocking lane turns green, and nothing shows that the case changed behaviour.

Fix: make it a separate non-passing (or at least highlighted) "undecided" verdict. Or bound the volume
from construction: the fillets on concave edges add at most (1 - pi/4) r^2 per unit length, and the
fillets on convex edges remove at most the same. That catches gross errors.

### F6. should-fix: a blocking CI step rests on Windows-only evidence

- The patch adds `python scripts/kernel_defect_suite.py` as a blocking step in `pinned-validation`
  (ubuntu-latest). The CHANGELOG says "On OCCT 7.9.3 all 15 cases pass". The only evidence, the design
  note's probes and my run, is from Windows 11. The #270 crash was observed only on Windows.
- If `fillet_3` behaves differently on Linux 7.9.3, `pinned-validation` goes red on `main`. Possible
  outcomes:
  - it completes but returns an invalid shape: `kernel_invalid_shape`, "wrong label";
  - it hangs past 180 s: "harness error";
  - it raises an exception other than not-done: "loud failure", which passes wrongly per F1;
  - a boolean volume differs by more than 1e-9 relative.
- I could not run it (see Linux below).

Fix: run the job once on a branch before merge, or run the step with `continue-on-error` until one Linux
run is recorded. Change the CHANGELOG claim to name the platform it was observed on.

### Nits (each confirmed, none lets a wrong result pass)

- N1 `parse_child` 601-606: a child that emits a correct record and then crashes at interpreter exit
  (OCCT static destructors) is reported "crashed" with no breadcrumb. Confirmed: synthetic `cyl_fuse`
  record plus exit 0xC0000005 gives "unlabelled wrong". It fails loudly, but the diagnosis is wrong.
- N2 `fatal_exit` 573-575: Windows `abort()` (exit 3) counts as "error", while POSIX abort (-6) counts as
  "crashed". Confirmed: `parse_child(<fillet open>, 3)` returns `error`. The two platforms label the same
  event differently.
- N3 Coverage of design 4.2:
  - `null_bool`/`null_cast` (a simulated pair) and `fillet_1.5` (the only real `StdFail_NotDone`, and
    the only real exercise of "loud failure") are not run.
  - The owner's list did not require them.
  - `UNCOVERED` says "no reproduction" for null although the design had a simulated pair.
  - `kernel_invalid_shape` has no real negative control, only synthetic rows.
- N4 Breadcrumbs wrap only `api.Build()`, `cutThruAll` and `fillet` (479-481, 495-498, 534-541). A crash
  in any of these has no breadcrumb open and reads as "unlabelled wrong" (loud, misnamed):
  - the warning re-run, which is a second kernel boolean (`warning_rerun`);
  - `describe()` (`BRepCheck`, `ShapeFix`);
  - the public CadQuery call;
  - the loft.
- N5 `classify` reads `obs.get("fuzzy")` (311), but no child writes it. Record `api.FuzzyValue()` so the
  "no fuzzy value set" condition is observed, not assumed.
- N6 `fillet_input` record (527-530):
  - `done` is hardcoded true.
  - Operand B is a rebuilt four-box compound, not the tool that `cutThruAll` used.
  - Its warnings come from a re-run of that rebuilt cut.
  - Checked: both operands are boundary consistent (max_tol 1e-7, `--child fillet_input`), so the
    look-alike does reach the threshold rule (result 9.0e-7 < 1e-5). The look-alike is valid.
- N7 `_versions` 553-558: the OCCT version is inferred from the OCP version string, not read from the
  kernel. The report prints one version header, while design 4.1 asks for every case "with the OCCT
  version".
- N8 `alert_names` 436-442 catches only `TypeError`. If the alert API changes on OCP 8, warnings become
  None. Rule (b) is `sph_cut`'s only route (VA = VB), so it turns into "unlabelled wrong" (confirmed with
  a synthetic record). That is the right loud outcome, but the non-blocking lane hides it apart from the
  job summary.
- N9 Self-test 276: the default-path run leaves a `kernel-defect-suite-*` temp folder behind on every
  run.
- N10 The crash was observed on Windows (0xC0000005), but no CI job runs the suite or the crash
  self-test on Windows. Both run only in Ubuntu jobs.
- N11 The patch is stale (literal em dash at patch line 1205). Commit from disk, or regenerate the patch.

## Checked and found sound

- Classifier against 2.1:
  - `kernel_crash` needs an open breadcrumb.
  - Empty rule (a): a fuse with any non-empty operand, or a cut with VA - VB > slack. Rule (b):
    warnings > 0.
  - `kernel_invalid_shape` needs every operand valid.
  - `kernel_solid_count` applies to fuse only, with overlap V(result) < VA + VB - slack, or more
    solids than the operands hold.
  - The tolerance rule needs every operand consistent, no fuzzy value, and max_tol strictly above
    1e-5.
  - Rule order makes empty results win before the other rules. No rule fires for cut or common
    solid counts.
- Truth is independent of OCCT. The self-test confirms that no OCP or cadquery module is imported.
  Hand-checked:
  - crescent: pi d (r^2 - d^2/12) from the lens formula;
  - `tilt_cut`: 4 corner triangles;
  - #270 slots: corner (8.5, 8.5) is at radius 12.02, inside the top radius 20, so 4 x 49 x 100 is
    exact;
  - frustum.
  - Crescent and square overlap each have a second, independent derivation in the self-test.
- Volume slack is 1e-9 x max(VA, VB) from construction, matching 4.1. The worst real error is
  `fillet_input` at -6.5e-6 against a slack of 1.8e-4.
- Crash isolation:
  - one `subprocess.run` per case;
  - breadcrumbs flushed before the call;
  - POSIX negative codes and Windows NTSTATUS codes (0xC0000000 and above) both handled;
  - a timeout gives "harness error", which fails;
  - partial stdout recovered on a timeout (bytes on POSIX, str on Windows).
  - The real crash look-alike works on Windows: exit 0xC0000005, no breadcrumb, verdict "correct".
- OCCT 8 lane:
  - `cadquery-ocp==8.0.1.1.0` is exact, and CadQuery master pins 8.0.1.1 (equal under PEP 440).
  - The assert step fails if OCP is not 8.0.1, so the lane cannot silently run 7.9.3.
  - Runs from the repo root on Ubuntu with Python 3.12, with job-level `continue-on-error`.
  - `measure.py` imports only the standard library at top level, so the lane needs only CadQuery.
- No "uncertainty" wording. No em dash in the disk files. CRLF in the working copy matches the other
  tracked scripts (autocrlf on).

## Linux (blocking `pinned-validation` step): CANNOT CHECK

I tried to run the self-test and the suite in WSL Ubuntu 24.04 (Python 3.12.3) with cadquery 2.8.0 and
cadquery-ocp 7.9.3.1.1, writing to `/tmp` only.
- Docker Desktop was not running.
- `python3 -m venv` failed because `python3.12-venv` is not installed.
- The permission system denied the next step, bootstrapping pip into a venv. I did not try to get around
  that.

This is the top open risk to "leaves `main` green" (F6).

## Not checked

- OCCT 8.0.1: the suite was not run on OCP 8, so whether `OCP.__version__` exists there, whether alerts
  are iterable, and whether CadQuery master at d10fbbb installs on ubuntu-latest are unverified. Needs
  one run of the `occt8` job, or a throwaway venv.
- GitHub Actions itself: no workflow run was observed. The YAML parses locally.
- Whether CadQuery's public `cut` raises on a not-done boolean (F2) was established by reading the design
  note's description of `_bool_op`, not by running it.

## Triage (author, 29 November 2026, after the review)

| Finding | Verdict | Action |
|---|---|---|
| F1 broad except in `fillet_3` | confirmed (same as codex P2) | Fixed at both levels: the child re-raises anything but `StdFail_NotDone`, and `verdict()` accepts a "raised" record as a loud failure only when `done` is false and the text is `StdFail_NotDone` or a builder whose `IsDone()` is false. The three synthetic records of this review (AttributeError, Null TopoDS ValueError, Standard_Failure OSD_SIGSEGV) are self-test rows and give "harness error". The child-side filter has not executed on a real kernel: `fillet_3` crashes on both. |
| F2 not-done null labelled `kernel_null_result`; unguarded public call | confirmed | Fixed: null labelled only after done; not-done boolean reported as "raised"; public call wrapped and its exception recorded (judged as "path mismatch"). Self-test rows added. |
| F3 `cadquery_volume` never compared | confirmed | Fixed: compared with the direct volume at the case slack; disagreement or a raise gives the failing verdict "path mismatch"; shown in the observations table. |
| F4 DR-KERNEL-TOL-JUMP value not pinned by evidence | confirmed | Not fixed in this PR (owner decision): finding construction pairs with kernel tolerance near 1e-5 mm is research. CHANGELOG and report now say "comparison pinned, value still proposed". |
| F5 "correct (structure only)" passes any valid solid | confirmed | Fixed: verdict removed; `fillet_3` judged against construction bounds (must lose material, at most r^2 x edge length). |
| F6 blocking Linux step on Windows-only evidence | confirmed | Fixed: the suite step in `pinned-validation` has `continue-on-error` until one Linux run is recorded; the self-test stays blocking; CHANGELOG names the platform. |
| N1 record then crash at exit | confirmed | Fixed: a complete record stands, with `exit_after_record`. |
| N2 Windows abort exit 3 | confirmed | Fixed: crash-class on Windows. |
| N3 null pair, `fillet_1.5`, invalid-shape control not run | not required by the task | Listed. `UNCOVERED` wording for the null pair corrected. |
| N4 breadcrumbs miss re-run, describe, public call, loft | confirmed | Partly fixed: the warning re-run, the public CadQuery run, the loft and the description of each boolean result are wrapped. The descriptions of the operands and of the #270 shapes are not. |
| N5 `fuzzy` never written | confirmed | Fixed: the builder's `FuzzyValue()` is recorded and compared with OCCT's default (see the note below). |
| N6 `fillet_input` done hardcoded, tool rebuilt | confirmed | `done` is now "not exposed (CadQuery chain)"; the rebuilt tool is documented in the code. |
| N7 OCCT version inferred, one header | partly | OCCT column added per case in the observations table; inference from the OCP version string stated in the report's limits. |
| N8 `alert_names` catches only TypeError | accepted as is | An unreadable report gives `warnings: None`, which makes `sph_cut` fail loudly ("unlabelled wrong"). Seen readable on OCP 7.9.3 and 8.0.1. |
| N9 temp folder left by the self-test | confirmed | Fixed: removed after the check. |
| N10 no Windows CI run of the crash path | confirmed | Fixed: the self-test (with its real crash child) runs in the `test` matrix on Windows and Ubuntu. |
| N11 stale patch | confirmed | The commit is made from the working tree. |
| Not checked: OCCT 8.0.1 | done by the author | Throwaway venv (cadquery-ocp 8.0.1.1.0, CadQuery d10fbbb): 15 of 15 pass, alerts iterable, `OCP.__version__` present (8.0.1.1). Venv deleted. |

Found while fixing: OCCT's default fuzzy value is 1e-7 mm, not 0; the first N5 fix counted it as "set" and the
suite failed the two sphere cases loudly. Fixed by comparing with `Precision.Confusion_s()`.

The fix round was not re-reviewed by either reviewer. Verified by the author only: self-test on Windows and on
Linux (WSL Ubuntu 24.04, Python 3.12.3), the suite on OCCT 7.9.3 and 8.0.1 (15 of 15 each), and the full
commit checks.
