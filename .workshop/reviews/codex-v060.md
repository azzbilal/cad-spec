# Codex review, release/v0.6.0 against main

- Command: `codex review --base main -c 'sandbox_mode="read-only"' -c 'approval_policy="never"'` (codex-cli 0.172.0, owner's ChatGPT subscription)
- Run: 2026-11-28 15:51:01 CET (GMT+1) to 15:55:39 (278 s)
- Input: branch release/v0.6.0 in a scratch clone holding the four steps as local commits (17 files, +871/-40), identical file for file to the uncommitted working tree at review time (the fix round below came after).

## Verdict and findings (verbatim, except that em dashes in the finding titles were replaced by colons, per the repository text rule)

Concurrent v1 rollouts can build twice and record a reward and diagnostics from different builds. Ruff, mypy, and 12 targeted tests passed locally; the full suite and Linux v1 integration were not run.

Full review comments:

- [P2] Scope the scoring cache to each rollout : C:/Users/bgare/AppData/Local/Temp/claude/5263f15eea5c4961/2e9b87dc-9826-47f4-8d94-b36a839b1159/scratchpad/clone/environments/cad_spec/cad_spec/v1.py:83-86
  When Verifiers scores multiple rollouts of the same task concurrently, one rollout’s diagnostics can overwrite `self._cache` before another reads it for its reward. The first rollout then builds again, and a transient fault or nondeterministic build can make its reward disagree with its diagnostics. Keep the result for the lifetime of each trace’s scoring call and test overlapping rollouts on one task. This preserves the project’s [verdict independence rule](.claude/skills/cad-spec-conformity-decision/SKILL.md#L52-L53).

- [P3] Exclude unavailable v1 names from the package exports : C:/Users/bgare/AppData/Local/Temp/claude/5263f15eea5c4961/2e9b87dc-9826-47f4-8d94-b36a839b1159/scratchpad/clone/environments/cad_spec/cad_spec/__init__.py:19-19
  On Windows with verifiers 0.3.1, `from cad_spec import *` now raises `AttributeError`: `__all__` advertises the v1 classes, but resolving them fails because `fcntl` is unavailable. The same import previously exposed the working v0 loader and version. Keep those exports usable without advertising unavailable v1 classes.

- [P3] Use the v1 CLI in the taskset example : C:/Users/bgare/AppData/Local/Temp/claude/5263f15eea5c4961/2e9b87dc-9826-47f4-8d94-b36a839b1159/scratchpad/clone/environments/cad_spec/cad_spec/v1.py:14-14
  A fresh verifiers 0.4.1 install provides `vf-run`, not `vf-eval`. In 0.3.1, `vf-eval` is the legacy entry point and does not accept these v1 taskset flags. Use the supported v1 command so the example actually loads the taskset.

- [P3] Assert that fault recovery replaces the worker : C:/Users/bgare/AppData/Local/Temp/claude/5263f15eea5c4961/2e9b87dc-9826-47f4-8d94-b36a839b1159/scratchpad/clone/environments/cad_spec/tests/test_measure.py:579-583
  The first fault in this test leaves the worker alive, and the file counter makes the second build succeed even if it runs on that same worker. Removing `shutdown_worker()` would therefore leave the test green while breaking the recovery behavior it names. Assert that the scorer worker changes identity, as called for by the project’s [fault-detectability principle](.claude/skills/cad-spec-numerical-validation/SKILL.md#L47-L48).

## Triage (author, after the review)

| Finding | Status | Change |
|---|---|---|
| P2 scoring cache shared by concurrent rollouts | fixed | per-rollout store keyed by trace id (diagnostics leave the signals, the reward takes them); `test_interleaved_rollouts_of_one_task_build_once_each` reproduces the interleaving: 2 builds for 2 rollouts |
| P3 `from cad_spec import *` fails on Windows | fixed | `__all__` lists the v1 names only where `fcntl` and verifiers are importable (find_spec, imports nothing); star-import tests on every platform |
| P3 `vf-eval` in the docstring | fixed | `vf-run` and `vf-validate` (the 0.4.1 console scripts) |
| P3 fresh worker not asserted | fixed | worker pid must change across the rerun; stub records `shutdown` before the second `call`; a mutant without the restart fails 4 tests (reuse, fork, two stub labels) |
