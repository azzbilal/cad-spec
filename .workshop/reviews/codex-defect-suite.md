# Codex review: kernel defect suite (feat/kernel-defect-suite)

- Command: `codex review --base main -c 'sandbox_mode="read-only"' -c 'approval_policy="never"'`
- Started 2026-11-29 18:28:58, finished 2026-11-29 18:32:34 (local time), exit 0.
- Scope seen: the tracked diff against main (ci.yml, CHANGELOG.md, the design note) and the two untracked
  scripts, which Codex read and exercised in the working tree (read-only sandbox).
- Full log (4138 lines) kept in the session scratchpad, not committed.

## Final review message

A clean checkout cannot run the new blocking CI steps because both scripts are missing from the patch. Focused checks on the local copies and pinned kernel also confirmed several ways the suite could accept or misattribute a failure.

Full review comments:

- [P1] Include both kernel suite scripts in the patch - D:/10_PROJECTS/cad-engineering/cad-spec-env/.github/workflows/ci.yml:119-124
  Both scripts invoked here are untracked and absent from the diff against `main`. In a clean GitHub Actions checkout, `pinned-validation` will stop at the missing self-test and skip the remaining validation steps; the OCCT 8 lane cannot run the suite either. Include both files so the new CI steps exercise the suite and its self-test as required by [CLAUDE.md:135-136](CLAUDE.md#L135-L136).

- [P2] Check builder completion before labeling a null result - D:/10_PROJECTS/cad-engineering/cad-spec-env/docs/design/trust-check.md:81-82
  The proposed O1 hook treats CadQuery's null-shape exception as proof that a completed builder returned null. On pinned OCCT 7.9.3, calling `box.cut()` with no tool raises the same `ValueError`, but the underlying builder reports `IsDone() == False`. The proposed hook would turn an ordinary rejected operation into `kernel_null_result` and retry it. Read the builder's completion state before the CadQuery cast and cover both done-null and not-done-null.

- [P2] Preserve the original operands for the warning replay - D:/10_PROJECTS/cad-engineering/cad-spec-env/docs/design/trust-check.md:98-101
  OCCT can mutate the operands during `Build()`. On the pinned stack, the sphere cut raised one input's stored tolerance from `1e-7` to `5e-5` mm before the suite sampled it and handed it to O6. The post-call observations therefore do not describe what went in, and the warning replay is not guaranteed to reproduce the original operation. Capture operand diagnostics before the build and replay against independent copies of the pre-build operands.

- [P2] Fail the gate on unexpected fillet exceptions - D:/10_PROJECTS/cad-engineering/cad-spec-env/.github/workflows/ci.yml:122-124
  The local suite catches every `Exception` around the fillet chain and treats it as a passing `loud failure`. An `AttributeError` from a missing CadQuery binding therefore passes the gate without testing the kernel operation. Accept only an explicit kernel not-done outcome and let unexpected selection, API, or harness errors fail the case.

- [P2] Require evidence that a completed fillet changed the part - D:/10_PROJECTS/cad-engineering/cad-spec-env/docs/design/trust-check.md:254-257
  The local `fillet_3` oracle accepts any valid single solid with no label, including the original, unfilleted input. A kernel that stops crashing by silently returning the input would pass as `correct (structure only)`, even though it never made the requested fillet. Add a construction-derived check on the affected edges or faces that rejects an unchanged part, as required by the defect-detection principle in [numerical validation:47-48](.claude/skills/cad-spec-numerical-validation/SKILL.md#L47-L48).

- [P2] Do not count an external kill as a kernel crash - D:/10_PROJECTS/cad-engineering/cad-spec-env/docs/design/trust-check.md:115-115
  The local suite treats every negative POSIX return code as a crash. If the OS kills the `fillet_3` child under memory pressure after it emits its breadcrumb, `SIGKILL` is accepted as the expected `kernel_crash`, even though it establishes nothing about the fillet. Distinguish crash-class exits from external termination and report the latter as a harness failure.

## Triage (author, 29 November 2026, after the review)

Verbatim above except that em dashes in the Codex text were replaced by hyphens (repo rule 7).

| Finding | Verdict | Action |
|---|---|---|
| P1 scripts missing from the diff against main | not a defect | Nothing is staged by rule of the task; the commit command stages both scripts. Codex did read and run them from the working tree. |
| P2 null result needs builder completion (design O1) | confirmed for the suite, out of scope for the design | Suite fixed: `classify` names `kernel_null_result` only when the builder said done; a not-done boolean is reported as "raised" (loud). Self-test rows added. The O1 hook in the design note (PR 3/4) still has to read `IsDone()` before CadQuery's cast: listed for PR 3/4, the note is not changed here. |
| P2 operands mutated by `Build()` | confirmed (reproduced: operand A tolerance 1e-7 to 5.0e-5 mm on the sphere cut, OCCT 7.9.3) | Fixed: operands described before the build; the warning re-run and the public-API run use `BRepBuilderAPI_Copy` copies taken before the build. Re-run: 16 warnings on each sphere case, unchanged; every appendix value unchanged. |
| P2 every fillet exception passes as "loud failure" | confirmed | Fixed: only `StdFail_NotDone` is "raised"; any other exception ends the child with a traceback (harness error, fails). Edge selection moved out of the breadcrumb. |
| P2 completed fillet returning the unchanged part passes | confirmed | Fixed: `fillet_3` truth is now an open interval from construction: the volume must drop by more than the slack and by at most r^2 x 538.16 mm (edges of the top and bottom faces, all convex). Self-test rows for unchanged, inside and beyond. |
| P2 external kill counted as kernel crash | confirmed | Fixed: only crash-class exits count (SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGABRT; NTSTATUS access violation, stack overflow, fail fast, heap corruption, illegal instruction, divide by zero, assertion; Windows abort exit 3). SIGKILL, SIGTERM and other codes are harness errors. |

Found while fixing (not raised by either review): after recording the builder's fuzzy value, the classifier
treated OCCT's own default (1e-7 mm, `Precision::Confusion`) as "a fuzzy value set" and the sphere common and
fuse became "unlabelled wrong". The suite failed loudly; fixed by comparing with `Precision.Confusion_s()`.

The fix round was not re-reviewed by codex. Verified by the author only (see the blind review file).
