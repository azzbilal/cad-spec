# Blind delta check, release/v0.6.0 fix round

- Reviewer: agent-workshop blind-checker (fresh context, no author reasoning)
- Inputs: the release spec, the findings of `codex-v060.md` and `blind-v060.md`, the
  code delta of the fix round (7 files), the docs delta (CHANGELOG, README), a read-only
  scratch clone of the final tree and the verifiers 0.4.1 source.
- Run: 2026-11-28, about 16:21 to 16:25 CET (GMT+1), 196 s (17 tool calls). It ran
  nothing: verifiers.v1 does not import on Windows. The Linux runs are in the release
  report (WSL Ubuntu 24.04, Python 3.12).

## Report (verbatim)

Verdict: OK. All five claimed fixes work. I found no defect that should block the tag, only three low items.

Checklist
1. Goal met: PASS. Each finding is fixed in code and has a test that discriminates (details below).
2. Completeness: PASS. Codex: 4 of 4 findings handled. Blind: findings 1 to 5 handled (5 as a docs note). Leftovers from blind 6 were not in this delta's claims.
3. Branches preserved: PASS. The retry path in measure.py is unchanged. `diagnostics=False` still builds once, in the reward. `validate` uses keep=False and never touches `_PENDING`.
4. Evidence is real: PASS for the tests, by reading. I ran nothing because verifiers.v1 does not import on Windows.
5. Slop: one minor item (L2).
6. Irreversible actions: PASS. None.
7. Codebase fit: PASS. No em dashes or CR in the added lines. The CLI name was checked: 0.4.1's entry_points.txt has `vf-run` and `vf-validate`.

Claimed fixes, checked
- **Codex P2 / blind 2 (shared cache):** fixed. `_PENDING` is keyed by `trace.id`, which is `uuid4().hex` in both 0.4.1 (trace.py:578) and 0.3.1 (repo .venv, trace.py:378), so keys from different rollouts cannot collide. Every pop and insert happens under `_SCORING`, so it is safe under concurrency.
  - It relies on metrics being scored before rewards. Confirmed in 0.4.1 task.py (`metric_results`, then `reward_results`) and in 0.3.1 task.py:220/227.
  - `test_one_build_per_trace` goes through the real `Task.score`, so a future reversal of that order would fail it (2 calls).
  - `test_interleaved_...` would count 4 builds under the old single-slot cache, so it discriminates.
  - Leaks happen only if scoring is cancelled between the metric and the reward. They are bounded at 4096 entries, removed oldest first.
- **Codex P3 (`__all__` on Windows):** fixed. `find_spec("fcntl")` is None on Windows. The new test_environment test fails with the old `__all__` on Windows, but proves nothing on Linux.
- **Codex P3 (`vf-run`):** fixed.
- **Codex P3 / blind 1 (retry tests):** fixed.
  - In reuse mode, the PID check fails if the shutdown at measure.py:1438 is removed.
  - In the stub tests, `events[-2:]` catches that removal for worker-fault and worker-died. For isolated-scorer-failed it does not, because the shutdown at line 1416 already precedes the rerun. Two of three cases catching it is enough.
- **Blind 4 (stripped input):** fixed. `_completion_text(trace.assistant_messages)` returns the reply unstripped. In 0.3.1 and 0.4.1, `last_reply` strips and prefers `root_reply`.
  - In the `indented_unfenced` case, the expected value comes from the v0 functions on the raw message list, plus `== 1.0` from construction (the reference part).
  - The old `last_reply` path would leave the first line flush and the rest indented, so the build fails and the test fails.
- **Blind 3 (fail-fast):** fixed. 0.4.1 `Taskset.__init__(self, config)` matches the override, and `loaders.py:206` calls `taskset_class(id)(config)`. The test patches `v1_mod.require_cadquery`, which is the name that is actually called, and it fails if the check is removed.

Findings (most severe first, all low)
- **L1** `cad_spec/__init__.py:26`: the guard checks `find_spec("verifiers")`, not whether verifiers.v1 can load.
  - Failure: on Linux with a pre-0.3.1 verifiers (pyproject leaves it unpinned with no lower bound), or with verifiers.v1 present but failing on a missing dependency, `__all__` still lists the v1 names and `from cad_spec import *` raises AttributeError.
  - Confidence: plausible. This is narrower than before the fix.
- **L2** `tests/test_v1.py:220`: `_trace` duplicates the trace construction in `_scored`. `_scored` could call it. Confirmed by reading.
- **L3** `v1.py:96`: if a scoring call dies after the diagnostics stored their entry, a later `Task.rescore` of the same trace reuses that stored build instead of rebuilding.
  - Same text and same configuration, so the effect is negligible.
  - Confidence: confirmed by reading.

Docs
- CHANGELOG matches the code on every point: concurrent rollouts build once, the unstripped flattened completion, the taskset refusing to load like `load_environment`, "tested on Linux, macOS untested", and the three cases not covered by the retry.
- README matches.
- `CadSpecHarness` answers in one turn, so joining all assistant turns equals v0 for the default harness, as the comment at `v1.py:116` says.

Not checked
- No tests were run: Linux and verifiers.v1 are needed.
- Fork-mode PID behaviour.
- How a 0.3.x install without v1 handles the star import.

## Triage (author)

| Finding | Status |
|---|---|
| L1 guard checks verifiers, not verifiers.v1 | listed for the owner (a stronger probe would import verifiers at `import cad_spec`) |
| L2 duplicated trace helper | fixed: `_scored` calls `_trace` |
| L3 rescore after a dead scoring call reuses the stored build | listed for the owner (same text and configuration) |
| Not checked: fork-mode PID behaviour | run in WSL: the identity test passes in fork mode, and fails in fork mode when the restart is removed |
