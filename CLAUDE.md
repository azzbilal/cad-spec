# cad-spec: instructions for Claude Code

Read this before doing anything. It is short on purpose. The details are in
`README.md`, `ROADMAP.md`, `CHANGELOG.md` and `docs/experiments/`.

## What this project is

An RL reward environment. A model writes CadQuery code for a rectangular
mounting plate with four corner holes; the code runs in a sandbox, the solid
is measured in a trusted process and scored on 9 requirements behind 5 gates.
Tiers L1 to L4 (L4 is an engineering change order). The owner, Bilal Azzouzi,
is an aerospace structures and CAD engineer building this as a portfolio
piece for RL-environment and evaluation work.

## State on 27 November 2026

- Released as `v0.5.0`. Package cad-spec 0.5.0, scorer 0.5.0 (strict
  contract, reviewed in four external rounds before merge). Scorer 0.4.0 is
  kept selectable: everything published before 4 October 2026 was scored
  under it. The Prime Hub copy was 0.4.5 on 5 October (not rechecked since).
- Training run 1 (Qwen3.5-9B LoRA) and its replication are done, registered
  and audited: +40.0 and +39.2 points on L2 + L4, under scorer 0.4.0.
- The story in one document: `docs/REPORT.md`.
- Next work is in `ROADMAP.md`, section "After the external audit of
  3 October 2026". Items 1 (scorer 0.5) and 2 (L4 parser baseline) are done.
  Item 3 is being built as L5 v1 (region-graded change orders). Governing
  design and amendments: `docs/design/`. Milestone M1 (observation map,
  `cad_spec/l5/`) is merged (PR #35) and counted as audited after a fourth
  review round (`audit/l5-m1-v4-audit.md`, 27 November 2026). M2
  (contract compiler) may start. Deferred: the scope-scan probe point
  (M3) and two scorer-path defects (next scorer version), listed in
  `docs/design/L5-amendments.md` section 4. Do not reopen the
  architecture of the design note.
- Since v0.5.0, merged and unreleased: L5 M1 and the metrology reasoning
  layer (`research/`, `.claude/skills/cad-spec-*`, PR #36). See CHANGELOG
  "Unreleased".
- Working notes for agents, in `.workshop/`. `NOW.md` is the handoff: the
  agent-workshop plugin loads it at session start. It is git-ignored, at most
  60 lines, and rewritten (never appended) at the end of every task.
  Sections: Now (branch, task, next step; at most 5 lines), Open PRs,
  Waiting on Bilal, Done (last 5; older ones go to LOG.md), Active traps
  (at most 10 one-liners naming LESSONS.md ids), Updated. Branches cut
  before 1 December 2026 still track NOW.md: checking one out overwrites
  the local copy and leaving it deletes it, so copy NOW.md out of the tree
  before such a checkout and restore it after (L-020).
  `LESSONS.md` is tracked, one entry of at most 4 lines per problem (Cause,
  Fix, Guard). Never read it in full: search it by keyword when something
  fails. `LOG.md` is the archive, not read at start. `PROMISES.md` holds the
  confirmed promises. A lesson is an active trap in NOW.md only while nothing
  enforces it. `python scripts/check_workshop_notes.py` checks the notes.

## Rules that are never broken

1. **Money.** Never run anything that can cost money without Bilal's
   explicit go in the same session, after stating a worst-case bound: no
   model API call, no `prime` command that creates, deploys, trains, pushes
   or deletes. Read-only `prime` commands are fine. Deterministic providers
   (`reference`, `rev-a`, `parser-*`) are free.
2. **Used splits.** The test split and the replication split have each been
   evaluated once. Never run a model on them, and never use them to choose a
   prompt, a threshold, a tolerance, a checkpoint or a task. Local
   deterministic code may read them. Develop on train and dev only.
   Sealed (ruling L4, 1 December 2026): no new evaluation, replay, count
   or scan opens the test or replication answers until the final honest
   score. Existing record checks (manifest hashes, release checks, the
   frozen comparison scripts) keep reading them unchanged.
3. **Registered documents and results.** Files under `docs/experiments/` and
   `results/` are records. Never rewrite them. A correction is a dated
   section appended below, with the original text kept. Any change to a
   plan, a budget or an analysis is a dated amendment written before the
   outcome it could influence. One exception (ruled 27 November 2026):
   `results/l5/m1-observation-suite.md` is generated output of the L5 gate.
   `scripts/test_l5_observation.py --out results/l5/m1-observation-suite.md`
   rewrites it in place, and the file says so in its header. No other file
   under `results/` is covered.
4. **Frozen code.** Do not edit `scripts/compare_training.py`,
   `scripts/compare_replication.py`, `scripts/bridge_check.py` or
   `scripts/replication_split.py`. Recorded verdicts are historical: a new
   scorer gets a new version, the old one stays selectable in `rubric.py`,
   and a recorded verdict is never replaced.
5. **The package.** Do not change anything under
   `environments/cad_spec/cad_spec/` unless the task is explicitly a new
   release with a version bump. A scorer change starts with the defect suite
   (`scripts/validate_scorer.py`), committed before the scorer. New evaluation logic goes in `scripts/`.
   One exception (ruled 27 November 2026): `cad_spec/l5/` (the L5
   observation map, not yet released) may change before the next package
   release, which ships it. Each change is listed under "Unreleased" in
   `CHANGELOG.md`, and a change in meaning bumps `OBSERVATION_VERSION`. The
   exception does not cover `measure.py`, `rubric.py`, `environment.py`,
   `tasks.py` or any scorer version.
6. **Git.** One branch per task, never commit on `main`, never merge, rebase
   or force anything, never push to `main`. A loop may push its `loop/*`
   branches and open the pull request (ruling L0, 1 December 2026); Bilal
   or autopilot\merge-gate.ps1 merges (merge commits only, never delete
   branches). Any other branch: Bilal pushes and opens the pull request. Leave
   these untracked paths alone: `audit/scratch/run1-breps/`,
   `audit/scratch/run1-perturbations/`, `results/baselines.md`,
   `results/superseded/`.
7. **Text.** No em dashes anywhere: code, comments, docs, commit messages.
   Write files with LF line endings (`newline="\n"` in Python).
8. **Verification writes to a temporary folder**, never over a tracked file.
   One exception (ruled 27 November 2026): regenerating
   `results/l5/m1-observation-suite.md` with the command named in rule 3 is
   not verification and writes over that file on purpose. Verification runs
   of the gate write `--out` to a temporary folder.
9. **Feature floor.** Task and spec generators (plate sampling, L4 change
   orders, L5 items, any script that writes specs) never produce a
   feature, step, offset, gap or dimension change smaller than 1e-6 mm.
   The smallest coaxial step the form check (R9) resolves lies between
   4e-7 and 5e-7 mm, cad-spec's resolution floor (ruling D8, 30 November 2026;
   `docs/design/trust-check.md` 8.5 and 8.10).

## Expert skills (metrology reasoning layer)

Before modifying or reviewing anything that measures, compares or decides
(measurement, the L5 observation map, contracts and change orders,
feasibility and conflict sets, tolerances and slack, gates and the reward,
tests and artefacts, datums, GD&T, meshes or scans), read
`.claude/skills/cad-spec-metrology-router/SKILL.md` and every skill it
selects. Then state, before the first substantial decision:

```text
Skills consulted:
- <skill>: <why>
Relevant principles:
- <P-id or FP-id>: <how it changes this task>
```

If none applies: `Skills consulted: none. Reason: ...`. A skill counts as
used only if a principle visibly changes a decision, the code or a test.
The research behind the skills is in `research/` (start with
`research/expert-corpus-index.md`). Two rules from it apply to every test
already: expected values come from construction or hand derivation, never
from running the code under test; and no field or doc calls numerical slack
an "uncertainty".

## Environment (Windows, Git Bash)

```bash
source $HOME/cadspec.sh          # cd to the repo, repo-root .venv, CadQuery check
cd /d/10_PROJECTS/cad-engineering/cad-spec-env
export PYTHONIOENCODING=utf-8 PRIME_DISABLE_VERSION_CHECK=1
```

Prefix every `prime` command with `env -u SSLKEYLOGFILE`. Git checks text
files out with CRLF and stores LF. On Windows the scorer runs in `reuse`
mode; the hardened `fork` mode exists only on Linux (CI).

## Checks before every commit

```bash
ruff check scripts
(cd environments/cad_spec && ruff check . && mypy cad_spec && pytest -q)
python scripts/test_rubric.py
for t in scripts/test_*.py; do python "$t" > /dev/null || echo "FAILED $t"; done
python scripts/check_release.py
python scripts/check_workshop_notes.py
```

A new script gets a self-test `scripts/test_<name>.py` that uses synthetic
data, and a step in `.github/workflows/ci.yml`. Every user-visible change
gets a `CHANGELOG.md` entry under "Unreleased".

## Session budget

- Plan each task to fit under 200k tokens of context.
- At 250k: finish the current step, rewrite `.workshop/NOW.md`, send the
  ping "lane1: clear me" (command in `.workshop/local.md`), and stop.
- At 350k: stop at once.
- Never compact.
- If D: disappears or the usage limit hits, write the state to NOW.md (or,
  if D: is gone, into the reply) and stop.

## Map

| Path | What |
|---|---|
| `environments/cad_spec/cad_spec/` | package: `tasks.py` (specs, prompts), `measure.py`, `rubric.py` (scorer), `environment.py` |
| `scripts/run_baseline.py` | evaluation runner and deterministic providers |
| `scripts/replay_eval.py`, `validate_scorer.py`, `test_rubric.py` | re-scoring and scorer validation |
| `docs/experiments/` | pre-registrations, amendments, results |
| `results/` | saved answers and verdicts (about 12,000 answers) |
| `audit/` | external audits; `state-and-roadmap-audit.md` lists the known weaknesses |

## Working with Bilal

- **Fast mode.** Work autonomously inside the rules above. Start each task
  with a plan of at most ten lines, then build without waiting, unless the
  prompt says to stop for a decision. Do not ask questions you can answer by
  reading the repository.
- Stop and ask only when: a rule above would be broken, money would be
  spent, a registered file would have to change, or the task's "Done when"
  list cannot be met.
- He is an expert in CAD geometry, tolerances and engineering drawings.
  Decisions about what a correct part is belong to him.
- Small commits with clear messages. When the task is finished, report in
  this order: what changed (five lines at most), the checks you ran and
  their results, anything that is not done, then the pull-request title and
  description each in its own code block, then the commands he must run to
  push.
- If a request conflicts with a rule above, stop and say so. Do not look for
  a way around the rule.
