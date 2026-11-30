# Codex review: hunt cases and cross-bore controls (feat/hunt-cases)

- Command: `codex review --base main -c 'sandbox_mode="read-only"' -c 'approval_policy="never"'`
- Started 2026-11-30 17:24:17, finished 2026-11-30 17:27:49 (local time), exit 0.
- Scope seen: the tracked diff against main (ci.yml, CHANGELOG.md, the design note, the suite and its self-test)
  plus the untracked `scripts/kernel_suite_parts.py`, which Codex listed in `git status` and imported when it ran the
  self-test in the read-only sandbox. Nothing was committed at review time.
- Full log (5742 lines) kept in the session scratchpad, not committed.

## Final review message

The blocking self-test passes locally with the untracked helper present, but the submitted diff cannot run in a clean checkout. The new chain runner also loses or misclassifies observations on several failure paths.

Full review comments:

- [P1] Include the construction module in the patch - D:/10_PROJECTS/cad-engineering/cad-spec-env/scripts/kernel_defect_suite.py:77-77
  `scripts/kernel_suite_parts.py` exists locally but is untracked and absent from the requested diff. A clean checkout will raise `ModuleNotFoundError` at this import, before either the suite or its blocking CI self-test can run. Include the helper in the patch.

- [P2] Isolate additivity failures from the primary verdict - D:/10_PROJECTS/cad-engineering/cad-spec-env/scripts/kernel_defect_suite.py:919-919
  If a companion boolean raises, crashes, or times out, the child never emits the primary boolean's result. A simulated companion exception reproduced this on `cyl_cut`: the cut returned, but the report received no record. Run the prototype in a separate failure boundary so an unavailable companion is reported as unchecked and cannot change the verdict ([design contract](docs/design/trust-check.md#L477-L478)).

- [P2] Observe the shell operation before it builds - D:/10_PROJECTS/cad-engineering/cad-spec-env/scripts/kernel_defect_suite.py:985-987
  `MakeThickSolidByJoin` completes the shell before `_observe` takes the operand snapshot, opens the breadcrumb, or starts timing. On OCP 7.9.3, `IsDone()` was already true immediately after `MakeThickSolidByJoin`; the later `Build()` was effectively a no-op. Wrap the actual shell call so the report measures the right operation and can attribute a crash to it ([O0 invariant](docs/design/trust-check.md#L86)).

- [P2] Preserve the null-result label when a chain stops - D:/10_PROJECTS/cad-engineering/cad-spec-env/scripts/kernel_defect_suite.py:943-947
  When a builder reports done but returns a null shape, the chain records the null and then passes it to `cq.Shape.cast()`. An injected null result in `xb_p2` raised `ValueError` before any chain record was emitted, so the parent saw a harness error instead of `kernel_null_result`. Stop before casting or cleaning and emit the terminal observation for classification ([null-result rule](docs/design/trust-check.md#L121)).

- [P2] Check earlier path mismatches before accepting a loud failure - D:/10_PROJECTS/cad-engineering/cad-spec-env/scripts/kernel_defect_suite.py:651-653
  If a completed call disagrees with the public CadQuery path and a later call reports not done, `path_agrees()` returns `False` but `verdict()` accepts the chain as a passing `loud failure`. Check completed calls for a path mismatch before accepting the later not-done result; the suite treats public-path disagreement as a failing verdict ([verdict contract](docs/design/trust-check.md#L367-L370)).

- [P2] Keep completed chain observations if a later call crashes - D:/10_PROJECTS/cad-engineering/cad-spec-env/scripts/kernel_defect_suite.py:989-998
  Completed calls are buffered in `ch.ops` until the chain ends. If a later call crashes or times out, the parent gets only the last open breadcrumb and loses the earlier results and labels, including any fault that preceded the terminal event. Emit completed observations incrementally and retain them alongside the terminal status so the report can show the observed prefix ([chain contract](docs/design/trust-check.md#L474-L476)).

- [P3] Test additivity at an exactly representable limit - D:/10_PROJECTS/cad-engineering/cad-spec-env/scripts/test_kernel_defect_suite.py:464-465
  The nominal at-limit input computes a residual of `9.999999974752427e-7`, strictly below the `1.0000000000000002e-6` tolerance. The test therefore still passes if `<=` is changed to `<`. Choose operands that produce an exactly representable tolerance and residual, and assert equality before checking acceptance ([boundary-triplet rule](.claude/skills/cad-spec-numerical-validation/SKILL.md#L59-L60)).
