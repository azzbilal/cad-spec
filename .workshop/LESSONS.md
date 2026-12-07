# Lessons

<!-- One entry per problem. Heading: "## L-NNN [tags] problem", then Cause, Fix, Guard (4 lines max).
     Never read in full: search by keyword (grep -n -i "<word>" .workshop/LESSONS.md) when something fails.
     A lesson is an active trap in NOW.md only while Guard is "none". Once a check, test, CI job or
     CLAUDE.md rule enforces it, name that in Guard and drop the trap. Seen twice: add a guard.
     Checked by scripts/check_workshop_notes.py. -->

## L-001 [env, disk] D: is a USB SSD that can disconnect mid-session
Cause: external drive; it dropped on 2026-11-26 and the session lost its working directory.
Fix: stop, write the state to NOW.md (or say it in the reply if D: is gone), check cable and USB power saving.
Guard: CLAUDE.md "Session budget" (if D: disappears, write state and stop).

## L-002 [windows, memory, scorer] Rare worker MemoryError under load
Cause: Windows system commit limit reached while the pagefile grows, not a Python leak.
Fix: fixed-size pagefile (2026-11-28); measure.py retries once on a fresh worker (v0.6.0).
Guard: `_RETRY_PREFIXES` retry in measure.py and its tests; the pagefile is a machine setting.

## L-003 [windows, occt, scorer] Under commit pressure OCCT once returned a null shape; the scorer blamed the model
Cause: memory exhaustion inside OCCT; the result is not a worker fault, so retry-once does not cover it.
Fix: keep heavy jobs apart (L-004); candidate for the OCCT failure map.
Guard: none (active trap).

## L-004 [windows, process] Two heavy commands in one repo at once starve each other
Cause: scorer workers, CadQuery and training share commit memory and the D: drive.
Fix: one heavy command at a time per repo; never score on Windows while training or other heavy jobs run.
Guard: none (active trap).

## L-005 [uv, mcp] `uv cache prune` hangs
Cause: uvx MCP servers hold files in the uv cache while they run.
Fix: stop the uvx MCP servers first, or skip the prune.
Guard: none (active trap).

## L-006 [git-bash, shell] A command that starts with "!" misbehaves in Git Bash
Cause: not established in the repo (Bilal's note).
Fix: never start a shell command with "!"; use `if ! cmd; then ...` or `test` forms.
Guard: none (active trap).

## L-007 [windows, crash, unattended] Crash dialogs block unattended runs
Cause: a native crash in a child process opens a Windows error dialog that waits for a click.
Fix: SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX) in the child, as in kernel_defect_suite.py.
Guard: scripts/kernel_defect_suite.py; test_kernel_defect_suite.py runs a real crash case on Windows CI.

## L-008 [ci, verifiers, numpy] A verifiers release broke the unpinned CI test job
Cause: verifiers 0.4 removed the v0 API; constraints.txt cannot pin the job because numpy 2.5.3 needs Python 3.12.
Fix: pin only verifiers==0.3.1 in the test job; full pins in pinned-validation; 0.4+ in test-newest-verifiers.
Guard: the three CI lanes and the comment in .github/workflows/ci.yml (job `test`).

## L-009 [occt8, ocp] OCP 8 renamed the TopoDS cast functions
Cause: OCP 8 changed the static cast names (TopoDS.Edge_s and friends).
Fix: cast through `_downcast` in scripts/kernel_suite_parts.py, never call the casts directly.
Guard: the `_downcast` helper; the occt8 lane runs it but is non-blocking, so read its log (L-012).

## L-010 [git, gh, pr] Pushing a branch with nothing committed opens an empty PR
Cause: `gh pr create` accepts a branch with no commits over main.
Fix: check `git log --oneline origin/main..HEAD` is not empty before push and PR.
Guard: none (active trap).

## L-011 [method, evidence] A cause was claimed before it was measured
Cause: a plausible story was taken for a finding.
Fix: measure first (reproduce, isolate, count), then name the cause; say "not established" otherwise.
Guard: none (active trap).

## L-012 [ci, github-actions] A step with continue-on-error shows green even when it fails
Cause: GitHub marks the step and job successful whatever the exit code.
Fix: read the job log for the pass line ("N of N cases pass") and FAIL lines.
Guard: none (active trap) while ci.yml holds continue-on-error steps.

## L-013 [occt, trust-check] OCCT wrong answers look plausible
Cause: a wrong boolean returns a valid-looking solid with a wrong volume or topology.
Fix: only an independent engine catches it (rulings D7 and D9, trust-check.md section 9).
Guard: scripts/dual_engine_probe.py and its self-test (CI); D9 keeps it log-only.

## L-014 [evaluation, held-out] Zero false flags after a fix on the same parts is not evidence
Cause: the fix was fitted to the parts it was then scored on (trust-check.md 9.3).
Fix: freeze a held-out list by file hash and commit it before the first run (ruling L1).
Guard: scripts/answer_replay.py refuses a run unless the list is committed, unchanged and matches every blob (check_manifest, check_frozen; self-test).

## L-015 [topology, euler] Euler characteristic gave 27 false flags
Cause: V - E + 2F - L over all wires undercounts by 1 per tangency (wires sharing a vertex bound one hole).
Fix: count a face's wires that share a vertex as one loop; Euler is recorded only (ruling D10).
Guard: test_dual_engine_probe.py tangent-bore case (Euler -4 in both engines); D10.

## L-016 [occt, tolerance] Tolerance jump read as an absolute value
Cause: OCCT raises stored tolerances during a boolean; the absolute level says nothing about the call.
Fix: DR-KERNEL-TOL-JUMP reads the increase over the largest operand tolerance (ruling D5).
Guard: test_kernel_defect_suite.py "increase is result minus the largest operand".

## L-017 [specs, resolution] Features below the form-check resolution
Cause: R9 resolves coaxial steps only down to between 4e-7 and 5e-7 mm (ruling D8).
Fix: generators never produce a feature, step, offset, gap or change under 1e-6 mm.
Guard: CLAUDE.md rule 9.

## L-018 [results, verification] Regenerating the L5 gate file was taken for verification
Cause: `--out results/l5/m1-observation-suite.md` rewrites a tracked file on purpose.
Fix: verification runs write `--out` to a temporary folder.
Guard: CLAUDE.md rules 3 and 8.

## L-019 [manifold3d, numpy] manifold3d Mesh64 rejects views and mismatched dtypes
Cause: Mesh64 needs owned float64 arrays and a uint64 face_id; numpy views fail.
Fix: pass `np.array(..., copy=True)` copies with the right dtypes.
Guard: scripts/test_cq_shim.py in CI (merged in #47) builds every shim primitive through Mesh64.

## L-020 [git, workshop] Untracking NOW.md makes checkouts overwrite or delete it
Cause: branches that still track .workshop/NOW.md write it on checkout and delete it when you leave them.
Fix: copy NOW.md outside the tree before every checkout and restore it after.
Guard: CLAUDE.md notes paragraph (backup step); a trap until every branch descends from the untracking commit.

## L-021 [text, rule7] An em dash landed in a test file
Cause: a literal em dash was typed into a test string.
Fix: build the character with chr(0x2014); no em dash in code, docs, notes or commits.
Guard: CLAUDE.md rule 7; scripts/check_workshop_notes.py for the notes.

## L-022 [gh, pr] A PR opened with a stale body after the body-file write failed
Cause: the write of the body file and `gh pr create --body-file` ran in one parallel batch; the write failed, the PR used the old file.
Fix: write the body file, confirm it, then push and create in a later step; `gh pr edit N --body-file` repairs it.
Guard: none (active trap).

## L-023 [review, codex, pr] A Codex finding was planned, then dropped without a record
Cause: round-1 findings were triaged in my head; the delivered-stack count fix was left out of the patch, unlisted, and caused all 31 replay false flags (PR #47).
Fix: before a PR opens, record every Codex finding with a status, fixed (commit) or rejected (reason), in .workshop/reviews/ and the PR body.
Guard: none (active trap).

## L-024 [shell, antivirus] Bitdefender blocks inline code as a "malicious command line"
Cause: heredoc Python, `python -c` and long one-liners in Git Bash look like droppers to Bitdefender; a blocked step can fail silently (Bilal, 3 December 2026).
Fix: never pass code inline; save it as a script in the repo or the scratchpad, run the file, and check each step's output for a block.
Guard: none (active trap).

## L-025 [twin, check, slack] A mean-thickness allowance over a whole tool hides a local obstruction
Cause: the chamfer exterior check allowed material up to a thickness times the slab's area, so a 0.3 mm boss beside a 2000 mm edge passed at the origin (Codex r2 on #61, 7 December 2026).
Fix: keep check tools off the solid's planes by a gap far above rounding and allow no material; probe a small feature on a long part, not only translations.
Guard: test_chamfer_codex_r2 and test_chamfer_codex_r3 in scripts/test_cq_shim.py (r3: the same class in the region tool, a relative allowance passed a 1e-3 mm pocket; every check tool now has none).
