# Blind check, release/v0.6.0 against main

- Reviewer: agent-workshop blind-checker (fresh context, no author reasoning)
- Inputs: the full diff (17 files, +871/-40), the spec (owner's task, rulings and the
  project rules that apply) and a read-only scratch clone of the final tree. Nothing else.
- Run: launched about 15:52 CET (GMT+1) on 2026-11-28, right after codex started; 872 s (43 tool calls).
- It reviewed the tree before the codex fixes (findings 1 and 2 below duplicate codex's
  P3 and P2 findings).

## Report (lightly edited: line numbers pointing into the old scratch clone removed, and one sentence about scratch files that were not its inputs dropped; findings and verdicts unchanged)

Verdict: FIX FIRST

Skills consulted:
- cad-spec-conformity-decision: the retry decides which failures count as model failures. P30 (a false pass costs more than a false rejection) was the lens for every finding below.
- cad-spec-numerical-validation: every expected value in a test must come from construction, not from the code under test. This drives finding 4.

Checklist
1. Goal met: PASS, with gaps. The retry is in measure.py and is reached through rubric.score, the L5 observe path and failure_modes (all go through build_and_measure, checked by grep). The v1 adapter, the lazy exports, the 0.4 ImportError, the 0.6.0 bump and the NOW.md lines are all there.
2. Completeness: PASS. All 4 ordered commits (step1: tests only, then step2 to step4) and all 3 NOW.md items are present.
3. Branches preserved: PASS. load_environment's reward-list code moved into reward_functions unchanged. The _WorkerLostError respawn and the "isolated scorer failed" wrap are kept.
4. Evidence is real: FAIL. The "fresh worker" requirement is untested (finding 1). The v1 equivalence test is plumbing only (finding 4).
5. Slop: FAIL, minor. conftest._has_v0_api duplicates environment.has_v0_api.
6. Irreversible actions: PASS. No push, deploy, data deletion or secrets.
7. Codebase fit: PASS. No em dashes in added lines, no CR in stored text. rubric.py, the frozen scripts and results/ are untouched. 0 of the 183 tracked results files contain a fault label, and 62 do contain model-failure texts, so that grep is meaningful.

Confirmed findings (most severe first)

1. tests/test_measure.py (test_worker_fault_is_retried_once_on_a_fresh_worker) passes with the fresh-worker requirement broken.
   - In reuse mode, a "worker fault:" leaves the worker alive.
   - The stub tests set shutdown_worker to a no-op.
   - Nothing checks the worker PID.
   - I ran the fault_runs=1 reuse scenario from the clone with measure.shutdown_worker patched to a no-op. Output: "runs 2 holes 4 same worker True".
   - So deleting the shutdown_worker() line in build_and_measure would keep every retry test green. A worker left in a bad state (memory pressure) would then run the retry, which is the case the fix exists for.
   - Confidence: confirmed by running.

2. cad_spec/v1.py: "one build per rollout" is false when rollouts run concurrently.
   - _cache holds a single slot on the task instance.
   - In verifiers 0.4.1, env.slots() returns [RunSlot(task) for _ in range(n)], so every rollout of an example shares one task. grading_task returns self.
   - Task.score awaits the metrics, then separately awaits the rewards.
   - So rollout B's diagnostics replace A's cache entry before A's reward runs, and A is built again. With num_rollouts > 1 that is about 2 builds per rollout, run one at a time behind _SCORING.
   - The reward and the diagnostics can then come from different builds: a run near the time budget, the retry, or model code that counts its own runs.
   - test_one_build_per_trace scores one trace at a time, so it cannot see this. The CHANGELOG and the v1 docstring both claim one build.
   - Fix: key the cache by trace id (a dict), or store the report in the trace's state.
   - Confidence: confirmed by reading the verifiers 0.4.1 source.

3. cad_spec/v1.py: no fail-fast check at load.
   - v0 calls require_cadquery() in load_environment. The test for that (test_gl_fallback) is skipped under 0.4 and has no v1 equivalent.
   - In v1, a ScorerUnavailableError inside a reward hook becomes a TaskError after the model has already been called.
   - The seeded rewards stay None, and Trace.reward sums the non-None values, so the trace reports 0.0.
   - Whether a trainer drops errored traces is outside this repo. If it does not, this is a false model failure.
   - Confidence: plausible.

4. tests/test_v1.py: the equivalence oracle is weak.
   - _v0(trace.last_reply, ...) feeds the adapter's own extracted text to the same shared functions.
   - last_reply strips whitespace and takes root_reply or the last assistant message. v0 joins every completion message with _completion_text, unstripped.
   - A difference between those two input paths cannot be detected. Today it only matters in edge cases, such as unfenced code with a leading indent.
   - The CHANGELOG line "called with the same arguments" overstates this.
   - Confidence: confirmed by reading.

5. measure.py: the retry covers fault labels only.
   - Out of scope for this spec, but worth knowing.
   - A commit-exhaustion MemoryError raised inside exec becomes "execution failed [raised in model code]: MemoryError" and is not rerun.
   - In fork mode, a MemoryError on the trusted measuring side becomes "result geometry could not be measured: MemoryError" and is not rerun.
   - Both still blame the model. The CHANGELOG only names the OCCT null-shape case as not covered.
   - Confidence: confirmed by reading.

6. Low:
   - tests/conftest.py duplicates the API probe.
   - Under 0.4, the score(...,"0.3.0") refusal assertion in test_unknown_version_is_refused is skipped together with its load_environment half (the marker is correct; the 0.3.1 lane still covers it).
   - .workshop/NOW.md still says "Released v0.5.0".

Checked and fine:
- Retry logic: only the 3 labels are rerun, by prefix, and _clean_error keeps the prefix. A second failure raises its own text unchanged. ScorerUnavailableError is never turned into a score. The model code runs at most 2 times (_WorkerLostError means the code was never sent).
- Model failures, budget overruns, the memory budget and "exited without a result" are pinned to one run.
- The _Faulty `.wrapped` property really does escape the exec wrapper: getattr only swallows AttributeError.
- The reuse-mode retry suite passes from the clone on Windows: 15 passed, 7 skipped (fork), exit 0.
- import cad_spec and the scorer work with verifiers and datasets blocked. hasattr(cad_spec, "CadSpecTaskset") returns False there.
- Under 0.4.1, has_v0_api returns False cleanly, because the root package has no __getattr__.

Spec items not delivered or only partly delivered
- Item 2: "kill the worker and run once more on a fresh one" is in the code but no test pins it (finding 1).
- Item 3: delivered, but the claims "same signals, one build per rollout" do not hold for concurrent rollouts (finding 2), and v1 drops v0's fail-fast check at load (finding 3).
- Item 1: "fails on main" holds for reuse mode by reading (main has no retry). Fork mode on main cannot be checked here.
- Item 4 and the NOW.md items: delivered.

Not checked
- Fork mode, the memory-bomb tests, the Linux v1 tests and both new CI lanes. I had no Linux machine and no CI output.
- How `prime env push` or Hosted Training treats a package that exports a v1 taskset. The CHANGELOG admits this is unverified.

## Triage (author, after the report)

| Finding | Status | Change |
|---|---|---|
| 1 fresh worker untested | fixed (also codex P3) | identity test (worker pid changes) and stub event order; mutant without the restart fails 4 tests in WSL |
| 2 cache shared across rollouts | fixed (also codex P2) | per-rollout store keyed by trace id; interleaved-rollouts test |
| 3 no fail-fast in v1 | fixed | `CadSpecTaskset.__init__` calls `require_cadquery()`; test |
| 4 weak equivalence oracle | fixed | adapter reads `_completion_text(trace.assistant_messages)`; oracle gets the raw completion in v0 message form; unfenced indented case added |
| 5 retry covers fault labels only | not changed (outside the ruling) | CHANGELOG "not covered" now lists all three cases |
| 6 low | listed for the owner | conftest probe kept (conftest must not import cad_spec.environment, which needs verifiers); NOW.md mode line left as the owner wrote it |
