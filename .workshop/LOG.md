# Log (what happened)
<!-- Append-only, dated, one line per event. Not loaded at session start.
     Types: decision, correction, incident, sweep, release, retired. -->

- 2026-11-26 decision: initialised agent-workshop (promise-keeping mode; NOW.md, PROMISES.md with DRAFT promises, checks.json)
- 2026-11-26 decision: end-of-turn hook is a light check (ruff over CI lint scope, pytest not-slow minus test_environment and test_training_prep, 26 to 28 s); full commit checks stay manual
- 2026-11-26 decision: L5 M1 not counted as audited (4 advisory findings open, no review after C1)
- 2026-11-26 decision: machine-specific notes moved to .workshop/local.md (git-ignored); checks.json uses bash from PATH
- 2026-11-26 correction: the open advisory M1 findings are five, not four (probe point, symmetric matching, centred epsilon, edge-ligament refusal, Measurements migration)
- 2026-11-26 decision: promises P-01 to P-06 confirmed by Bilal.
- 2026-11-27 decision: L5 M1 counted as audited after round 4 (audit/l5-m1-v4-audit.md), once fix/l5-m1-audit is merged; M2 may start
- 2026-11-27 finding: two wrong values under ok found and refused in cad_spec/l5 (one hole split across the measurement grouping gave n = 3; faces of one hole 8e-8 mm apart gave an order-dependent mx); centered now by straight-line distance
- 2026-11-27 decision: results/l5/ is a generated folder (CLAUDE.md rule 3); M1 ships in the next package release with verifiers 0.4 support, no bump in this PR
- 2026-11-27 decision: axis-spread limit 0.5e-9 mm so px and py stay within 1e-9 (G1); D order dependence documented, deferred to M3 (G2); OBSERVATION_VERSION 2
- 2026-11-27 correction: the generated-file exception covers results/l5/m1-observation-suite.md only (not the folder); narrow exceptions written in CLAUDE.md rules 5 and 8
- 2026-11-27 finding: 180 ordinary controls rerun against observation version 2: 180 ok, 0 refused, largest difference 7.1e-15 mm
- 2026-11-27 finding: rare worker fault MemoryError in Windows reuse mode on ordinary gate cases (2 of 73 in one run); not reproduced on rerun
- 2026-11-27 correction: G2 is not only a false refusal; one cut order gave ok with D 1.8e-9 mm from a face (final blind review, H1). Owner ruled: D check over every face of the through holes, now in observation version 2
- 2026-11-27 decision: final verdict, M1 audited once fix/l5-m1-audit is merged (audit/l5-m1-v4-audit.md section 13)
- 2026-11-27 decision: pocket deviation (extra pocket or slot is form_violation, not out_of_scope) approved by Bilal; 12 pocket variants probed, none ok
- 2026-11-29 finding: OCCT BRepAlgoAPI Build() raises the stored tolerances of its operands in place (sphere cut, 7.9.3: operand A 1e-7 to 5.0e-5 mm); describe operands before the build and re-run on copies (codex review, defect suite)
- 2026-11-29 finding: OCCT builders start with FuzzyValue() = 1e-7 mm (Precision::Confusion), never 0; "no fuzzy value set" means none above that default
- 2026-11-29 finding: kernel defect suite 15 of 15 on OCCT 7.9.3 and 8.0.1 (Windows); sphere 1e-4 booleans and #270 fillet r 3 named, all look-alikes unlabelled; not yet run on Linux
- 2026-11-30 decision: DR-KERNEL-TOL-JUMP kept at 1e-5 mm, provisional until PR 2's replay; no score depends on it (ruling D3, Bilal)
- 2026-11-30 decision: fillet_3 (#270, r 3 on a 3 mm land) has no valid result; a kernel error is correct, a returned shape is kernel_invalid_shape, never judged by volume (ruling D4, Bilal)
- 2026-12-01 finding: dual-engine probe (manifold3d twin from construction): 7 of 8 wrong shapes caught, 0 of 24 correct shapes flagged; first check to see occt-hunt case 3 (volume and topology); misses case 1 (invalid shape, right volume and topology)
- 2026-12-01 finding: static count of saved dev and train answers (each once, rescored copies skipped): 97.6% of the 5618 answers that build need planar face and workplane emulation in a CadQuery shim, 1.9% only core operations, 0.5% refused
- 2026-12-01 environment: manifold3d 3.5.5 installed in the repo .venv (script-side only, for scripts/dual_engine_probe.py)
- 2026-12-01 correction: B-rep Euler characteristic must count a face's wires that share a vertex as one loop (tangent hole outlines bound one hole); V - E + 2F - L over all wires undercounts by 1 per tangency and gave 27 false flags (blind review)
- 2026-12-01 replay run 1 (--jobs 3) killed by Claude Code for low system memory; no output; not restarted (frozen list 5dde094 unchanged).
- 2026-12-01 decision: handoff system (Bilal): NOW.md is the git-ignored hot shelf (max 60 lines, rewritten), LESSONS.md tracked (4-line entries with Guard), LOG.md the archive; scripts/check_workshop_notes.py enforces it at end of turn
- 2026-12-01 decision: rulings L0 to L3 (Bilal): loops push loop/* and open PRs; held out = every saved answer not used to build or fix the dual-engine check, frozen by hash; false flag needs a third truth plus a blind review, else unresolved; 95% Clopper-Pearson per saved answer
- 2026-12-01 retired: NOW.md and LOOP.md before the handoff rewrite, archived verbatim below

### Archived NOW.md (2026-12-01)

#### What is true now
<!-- Loaded into every Claude Code session by agent-workshop. Keep under 60 lines.
     Current truth only. History goes to LOG.md. Rewrite, do not append.
     CLAUDE.md is loaded too: its rules and state are not repeated here.
     Machine-specific details live in .workshop/local.md (git-ignored, not loaded). -->

##### Product and mode
- Mode: promise-keeping. Released v0.5.0; the promises in PROMISES.md were confirmed by Bilal on 2026-11-26.
- Users: Bilal only, for now. Later: CadQuery and OCCT users, and people building CAD
  benchmarks (Gauge).

##### Decisions not visible in the code
- The end-of-turn hook runs a light check (under 30 s). The full CLAUDE.md commit checks are
  a manual step before every commit, not a hook (2026-11-26).
- Never score on Windows while local training or other heavy jobs run (2026-11-28).

##### Environment quirks
- The working venv is `.venv/` at the repo root (Python 3.12.10, CadQuery 2.8.0, ruff, mypy,
  pytest, and since 2026-12-01 manifold3d 3.5.5 for `scripts/dual_engine_probe.py` only). The system
  `py -3.12` has no CadQuery. `~/cadspec.sh` activates `.venv`.
- `.workshop/checks.json` runs through `bash` found on PATH (Git Bash on Windows) and puts
  `.venv/Scripts` on PATH itself.

##### How to verify
- Per edited file (onEdit hook): `ruff check --force-exclude <file>` under `scripts/` and
  `environments/cad_spec/`.
- End of turn (onStop hook, 26 to 28 s): ruff over the CI lint scope, then pytest `-m "not slow"`
  without `tests/test_environment.py` and `tests/test_training_prep.py`. Those two files and the
  3 slow tests only run in the full checks.
- Before a commit (manual, about 135 to 155 s): the "Checks before every commit" block of CLAUDE.md.
- CI only (Linux): fork sandbox replays, verdict diffs, GL-less scoring, docker sandbox, mutation gate.

##### Open threads
- L5 M1 is counted as audited after the fourth round (`audit/l5-m1-v4-audit.md`, 27 November
  2026), once branch `fix/l5-m1-audit` is merged. M2 may start. Observation version 2. Deferred:
  scope-scan probe point (M3), two scorer-path defects (next scorer version).
- Rare worker MemoryError on Windows: system commit exhaustion during pagefile growth (fixed
  pagefile set 28 Nov 2026); retry-once shipped in v0.6.0.
- Candidate for the future OCCT failure map: under commit pressure, OCCT once returned a null
  shape and the scorer blamed the model. Retry-once does not cover it (not a fault label).
- agent-workshop hook bug (session marked edited before the path filter): fix drafted, not
  applied. Owner: Bilal.
- Lane 1 integrator loop, stopped 2026-12-01 on Bilal's word. Loop state is in `.workshop/LOOP.md`
  and its open rulings in `.workshop/DECISIONS.md` (both untracked).
  - Open PR: #45 `loop/blocking-kernel-suite`. The OCCT 7.9.3 suite step in `pinned-validation`
    blocks. Evidence: 11 of 11 Linux runs pass every case, 12 to 33 s. `occt8` stays
    non-blocking (no CadQuery release supports OCCT 8).
  - Task 1 (saved-answer dual-engine replay, D9 held-out data): `scripts/cq_shim.py`,
    `scripts/answer_replay.py`, their self-tests and CI steps are committed on local branch
    `loop/answer-replay` (fc30abc). Not pushed. Not run on any saved answer: it waits for rulings
    L1 (held-out split), L2 (flag adjudication) and L3 (interval and unit).
  - Task 3 (vendor verified occt-hunt cases into the suite): not started.
  - Problems hit and their fixes:
    - manifold3d `Mesh64` rejects views; it needs owned `np.array` copies with uint64 `face_id`.
    - The shim's `Vector` did not accept numpy arrays; fixed, caught by the synthetic smoke test.
    - A test file carried a literal em dash (rule 7); replaced with `chr(0x2014)`.
    - A green step with `continue-on-error` hides failures; job logs were read for "N of N cases
      pass" instead.

### Archived LOOP.md (2026-12-01)

#### Integrator loop (lane1)

State file of the integrator loop. Untracked; not part of any PR.

##### Current task

- Setup done 2026-12-01: PR #44 merged, main at 892009e, local feat/dual-engine-probe deleted.
- Task 1 (saved-answer replay, D9 held-out data): shim + runner + self-tests + CI steps committed
  locally on `loop/answer-replay` (fc30abc, not pushed). Not run on any saved answer yet: blocked on
  DECISIONS.md L1 (held-out split), L2 (flag adjudication), L3 (interval/unit). Synthetic smoke test:
  7 of 7 supported programs agree, fillet refused, about 0.5 s per program at three levels.
- Task 2 (blocking CI job): PR #45 opened (`loop/blocking-kernel-suite`), one review round (Codex no
  findings; blind checker SHIP, one wording fix applied).
- Loop stopped 2026-12-01 on Bilal's instruction ("finish only the current task ... stop").
  Task 3 not started.

##### Queue

1. PR 2, saved-answer replay with the dual-engine check (log only, no verdict or reward change).
2. One CI job made blocking where it has earned it (green on main for its whole history, fast).
3. Vendor occt-hunt cases confirmed by the manifold3d twin and the SDF truth into the kernel defect suite.

##### Open loop PRs

- #45 https://github.com/azzbilal/cad-spec/pull/45 (CI: OCCT 7.9.3 kernel suite step blocking)

##### Last ping

(none yet)

##### Notes

- No local training running at setup (GPU 0%, 57 MiB).
- 2026-12-01 decision: PR #46 opened (handoff system, LESSONS.md, notes check); loop stopped at 2 open PRs; L4 (test and replication splits in the replay) asked
- 2026-12-01 decision: L4 ruled (a) by Bilal; test and replication splits sealed until the final honest score.
- 2026-12-02 decision: D14 ruled (a) with five changes by Bilal (twin fixes on hand-built tests, 5,000 seeded BenchCAD programs, run only on his word)
- 2026-12-02 decision: PR #46 rebuilt on main as loop/handoff-lessons-v2 by cherry-pick (no rebase, no force); LOG.md and CHANGELOG.md conflicts kept both sides
- 2026-12-02 finding: Codex review of PR #49 (c849d4c): 4 findings (facet-hidden overlap in stack cuts, unordered mark lost on a second solids(), rlimits above inherited hard limit, silent undeleted folders); all fixed in be5d236
- 2026-12-02 finding: blind check of be5d236 FIX: rmtree onexc handler re-called os.open (TypeError on POSIX), fuse results had no facet guard; fixed in 3918592 (tests failed on be5d236)
- 2026-12-02 decision: BenchCAD sample registered on loop/benchcad-sample (PR #50): 0 of 17,900 rows excluded, frozen key order, stop at 3,000 compared (replaces D14.1's fixed 5,000); 3,000 gives "under 0.1%" only one-sided (two-sided needs 3,688)
- 2026-12-03 decision: PR #51 (loop/benchcad-container) opened: program-list replay with the record's stopping rule, offline BenchCAD program list, Dockerfile.benchcad and a launcher holding the lockdown flags; image not built, no container run (Bilal: wait for go)
- 2026-12-03 finding: Codex round 1 of PR #51: 7 findings; 6 fixed in 88eca21 (run-ahead past the prefix, interrupt lost running rows, interval rounded 0.0009997 to 0.0010, stop wording, output overlap with repo or data, Linux output uid); 1 open (rows file writable by workers sharing the uid)
- 2026-12-03 correction: Bitdefender blocks inline shell code as malicious; never pass code inline, use script files (L-024)

- 2026-12-02 PR #50 opened (BenchCAD sample rule; order rebuilt twice byte for byte). (moved from NOW)
- 2026-12-03 #51: Bilal's rulings on Codex r2 items 4 and 7. Amendment 32c57f6 written before code;
  cc1b673 run label cad-spec.run, timeout --signal=KILL inside each container, leftover removal on
  start and resume, version-failure outcome; Codex r3 (5 findings) -> de51e98 run lock, docker call
  deadlines, second sweep, note at zero; macOS case finding rejected. Pushed; comment on #51.
- 2026-12-03 #51 night plan step 1: Codex r5 (3 fixed) -> 10ae4be; r6 (Python minor check) + 3 GB memory
  gate (--min-free-mb) -> 0a2d6f3; r7 killed once by Claude Code for low RAM (lane 2), rerun, 4 fixed ->
  3688d64. CI green, PR body v3 applied. Steps 2-5 held for Bilal.
- 2026-12-03 (moved from NOW Done) #51: rulings 2, 5, 6, 7 applied; amendment to the sample record;
  Codex r2 statuses recorded.
- 2026-12-03 #51 Codex r8 on 3688d64: 1 P2 (settle bypassed when a row finishes inside it) + 2 P3
  (/proc/meminfo access error refused the run; 250 ms wall-clock test deadline), all fixed -> c72dfd9.
  Auto-mode classifier first blocked the self-tests under "run nothing until go"; Bilal ruled tests are
  always allowed. Mutation check: new test fails on 3688d64 per finding, passes on fix. CI green (24),
  logs read, PR body v4 applied and read back. Docker build, smoke, walk held for Bilal's go.
- 2026-12-03 (moved from NOW Done) #51: run label, hard limit, cleanup, run lock; Codex r3, r4; PR body new.
- 2026-12-03 #51 merged (05f16bd). Main fast-forwarded (fetch origin main:main, so the local LOG.md
  edits carried over). Docker Desktop started; image cad-spec-benchcad sha256:4383825bd668 built from
  main (71.5 s export step). Dev10 smoke (eval split, 10 lowest ids): host 10 agree, container 10 agree,
  PASS; container mean -1.14 s per program vs the Windows host (min -1.29, max -0.84); no leftover
  containers. Out: D:/10_PROJECTS/cad-engineering/benchcad-smoke. Walk held for Bilal (data not yet
  downloaded).
- 2026-12-03 (moved from NOW Done) #51: third-part ruling (api error / occt failed / program failed):
  64b5848, e57c98d.
- 2026-12-03 BenchCAD walk: data 18/18 sha256 ok; Bilal started walk 15:22 (main 05f16bd); about 10%
  compared, so Bilal cut the sample to the first 2,000 (amendment part 4, 43b112b, committed 17:25
  before the stop). Stop pinged 18:11 (+ reminder 18:23); hand stop came later, positions 2,001-3,987
  also ran (excluded, unread). Result: 211 compared, 1,789 refused, 18 flags: 0 true, 17 false (14
  face-contact count convention, 3 box tolerance floor), 1 unresolved (0867). 17/210, 95% 0.04786 to
  0.1264. Third truth by a subagent (counts) and by hand (volumes); blind-checker review of all 18.
  PR #52 (9221d84), body read back. Next: twin fixes.
- 2026-12-03 twin fixes on loop/twin-weld (from 05f16bd): 1e28df1 exact profile coordinates (3 key
  flags); d2f2a45 face-contact weld (14 flags); 009392d CHANGELOG clear of #52; bce6687 table test,
  sorted vertex match, bounded cache. Blind check on bce6687: FIX (2A noisy area, 2B strips 1e-9 to
  3e-7 joined, 2C manifold merges narrow strips at g = 0, 5 weak tests, 7 claims). D: dropped mid-fix;
  tree intact. de1b9f4: area relative to one vertex, join only on a strip wider than 1e-6 mm; 2C open
  in 9.13. New strip tests fail on bce6687, pass on de1b9f4. Full check list green. #52 merged
  (a0af6bd); merge-tree clean. Bilal: positions 2,001-3,987 retired, next starts at 3,988 (amendment
  first); 0867 OCCT re-measure yes; image rebuild + 17-flag container fix check after this merges.
- 2026-12-03/04 Codex r1 on #53 (14cd139): 5 findings (3 P2, 2 P3), all fixed in 71ed29f (gap fill
  FILL_SHARE 1e-10, plane-face-only weld, operand check before the fuse closes 2C, bbox prefilter not
  timed, Euler withheld). Laptop froze, forced restart, push failed on DNS; 4 Dec: pushed, full check
  list green on 71ed29f (157 passed, 18 skipped; rubric 37/37), 14faf90 CHANGELOG + trust-check 9.13,
  PR body updated and read back.
- 2026-12-04 #53 merged (3500ee7). Docker go: fix check of the 17 walk flags in containers (image aabebfd5c90a,
  1 at a time, >= 6 GB free): 17/17 agree. 0867 OCCT re-measured in containers: bore walls overhang the -Y
  cap by 2e-7 (wall area +21.05 x 2e-7), (r.n)/3 gives -5.91e-5 vs -5.92e-5 measured; first cause written
  was wrong-signed (advisor caught it, L-011). Out: ../benchcad-fixcheck-17/SUMMARY.md. Verdict: Bilal's.
- 2026-12-04 loop/twin-coverage: f59fc0b cylinder/polygon/polyline/lineTo (+close, wire, line, h/vLine,
  h/vLineTo), ddc0c0a 9.14, c35d4a5 chamfer/fillet design note (waits for go). Blind check FIX (7 test gaps
  by mutation) and Codex r1 (5: self-touch, thin-outline closure bias, wire not core, tiny cylinder, tiny
  polygon sides): all fixed in e0b6f16, 8 mutations killed, full check list green.
- 2026-12-04 Codex r2 on #54 (e0b6f16): 6 findings (2 P2, 4 P3: triangle contact, batching, internal joints,
  near-plane 3D points, slack cap, polygon seam) fixed in 248d909; PR #54 opened, body read back.
- 2026-12-05 decisions D15 (#56 Codex r3 P2: ULP-gap refusal far out, closed as a known limit) and D16 (flag
  tolerance band dropped: OCCT reports 1e-4 on every chamfered part). Image cad-spec-benchcad
  sha256:99036240dcc3 rebuilt from main 26a2a71 (worktree, 1 heavy job). Step A rebuilt on main as
  loop/twin-edges-v2 by cherry-pick (Bilal asked for a rebase; rule 6 forbids it; #46 precedent): a461c21,
  89dbacc, 9ff12be. Codex r1 rows 1, 2, 4-8 fixed in b49c22c, each measured in OCCT first (probe_r1.py); advisor
  probes found two more: a box notch joins the half cylinders (8 vs 9) and a boolean shares untouched edges with
  its input (15 vs 27): both now refused. Mutation check 14 + 4. Full check list green.
- 2026-12-05 Bilal confirmed the cherry-pick route and accepted the r1 refusals. Docker Desktop stopped (11.3 GB
  free); Codex r2 on loop/twin-edges-v2 (b49c22c): 4 P2 + 2 P3, each measured in OCCT first (probe_r2.py), all
  fixed: tangency hidden by facets refused (faces too), builders keep the unordered mark, stack fuse guards every
  operand, Solid.cut/fuse results raw until clean(), findSolid compound keeps identities, classifier reads
  selector= and None (6451087, a41629b, b3f7292, ee77073, bc5f134, 6c38d9a, docs 5d2b714). Mutation check: every
  new test fails on b49c22c. No Codex r3 on these fixes.
- 2026-12-05 D17 (r2 refusals accepted, they narrow faces() on main) and D18 (verifiers 0.5.0 as package 0.6.1).
  Codex r3 on #57: 3 findings (non-parallel bores tangency, faces() unordered mark, union() fast-path clean),
  measured in OCCT first, fixed in b02abe2, docs 5ca2b72. PR #58 (loop/verifiers-05, 2c44e38): CadSpecTaskset
  check moved to __new__, CI lane on verifiers 0.4.1; Codex: no finding. Seen, for Bilal: faces().val() of
  several faces is not refused (plate drilled twice: OCCT top, twin bottom).
- 2026-12-05 #58 merged at 8e6c998 (package 0.6.1, verifiers 0.5). Lane 1 autopilot L1-01: PR #59 (loop/merge-rule,
  45cc40a) changes CLAUDE.md rule 6 to let the merge gate merge; label needs-bilal; Codex r1 1 P2 refused (gate
  does not check a loop/* head branch), for Bilal. Bilal merges #59 by hand.
- 2026-12-07 Lane 1 autopilot L1-02: this LOG commit gives #57 a CI run created after #58's merge.
- 2026-12-07 Lane 1 autopilot L1-05 on #57: D19 edge-pick tests (f5796a5, no code change needed; mutation check
  kills both marks). Codex r4 on bc8195e..f5796a5: row 1 (P2, workplane at a point on unordered faces of one
  normal refused, OCCT (0, 0, 1)) fixed in 582c74c; row 2 (P3, bores that cannot meet within depth refused,
  OCCT 9 / 18) known limit D21. D20: r2 row 3 and r3 row 1 refusals kept (autopilot, Bilal to review).
  Conflict with main unchanged (5 + 1 hunks); merge waits on Bilal.
- 2026-12-07 Base merge on #57 (one-time exception to rule 6, authorized by Bilal): origin/main f77b138 merged
  into loop/twin-edges-v2 as 6a81f21 per the #60 recipe (faces(): #60's side; r4 _parent_face kept; CHANGELOG
  both). Local suite caught the #57 item() row (#60 mirrors item()): 66db82e. Codex on 6a81f21: P1 = same,
  fixed 66db82e; P2 add() of a one-entry selection replaced the stack list (hunk 4 dropped #57's len > 1
  guard): fixed 3491546. D20 and D21 approved by Bilal. Seen, for Bilal: add() of several unordered entries
  still detaches an earlier vals() reference (both parents).
- 2026-12-07 Lane 1 autopilot L1-06 (twin chamfer, step B): PR #61 loop/twin-chamfer. Tests first d28fe88,
  build b2cbcc1, docs f2b9f38. OCCT measured first: bore mouth pi d^2 (r + d/3), 10 faces / 20 edges after the
  >Z loop (measure_b.py). Blind check F1 (P1): OCCT fails on a 1e-6..1e-5 mm strip between two chamfers that
  the twin answered (two of its own triplet rows): CHAMFER_STRIP 1e-4, 3cd2210 (measure_b2.py). Codex r1 not
  run: heavy.lock held by lane 2's Codex build.
- 2026-12-07 Lane 1 autopilot L1-06, Codex r1 on #61: 3 rows, each measured in OCCT first (probe_c1*.py). P1 missing
  and excess material cancelled in one volume (twin 38.99999, OCCT 38.83332); P2 bore check ring inscribed (touching
  cones answered, OCCT StdFail_NotDone); P2 small chamfers refused (the banded tool dropped a slab S^2 band at end
  faces). Tests 3915bd5, fix c306bd2 (region on the solid's planes + exterior slabs, one-sided; ring circumscribes;
  _swept orientation about the centroid; CHAMFER_SKIN), docs b07140c. D22 known limit. Codex r2 not run: lane 2 lock.
- 2026-12-07 Lane 1 autopilot L1-06, Codex r2 on #61 (b421d27): 3 rows, measured first (probe_c2.py). Row 1 (P2, 45
  degree end at 6e6 answered) was wider: the exterior allowance grew with slab area, a 0.3 mm boss beside a 2000 mm
  edge passed at the origin (OCCT fails). Row 2 (P2): edges under 1.5e-5 mm fail in OCCT, twin answered. Row 3 (P3):
  d = 1e154 overflowed to inf. Tests 95ee390, fix a978def (slabs 1e-7 mm off the faces hold nothing; caps 1e6 mm;
  edges under 1e-4 refused; refuse-unless comparisons). D23. Codex r3 owed: lane 2 lock until 18:57Z. #61 now
  CONFLICTING with main (test_cq_shim.py, after #62): Bilal's call.
- 2026-12-07 Lane 1 autopilot L1-06, Codex r3 on #61 (299ac3d), under heavy.lock 13:05Z: 3 rows, measured first
  (probe_c3.py). Row 1 (P2): the region's 1e-11 relative allowance passed a 1e-3 mm pocket at the bevel line (OCCT
  fails). Row 2 (P2): region faces on the solid's planes refused turned boxes OCCT answers. Row 3 (P3): 10 ** 400
  OverflowError. Tests c5a5b6a, fix 5267f7f (region inset 1e-7 mm, no missing material; CHAMFER_SLACK gone; cap
  before float()). D24; D22 superseded (its 5 cases answered). Codex r4 owed: lane 2 lock until 19:32Z.
- 2026-12-07 Lane 1 autopilot L1-06, Codex r4 on #61 (b43f355): 3 rows, measured first (probe_c4*.py). Row 1
  (P2): a 1.1e-6 mm chamfer at x = 989000 was wrong by 4.85e-6 mm3 (Manifold tolerance 9.9e-7). Row 2 (P2): drill
  cap at n = 1024 refuses hole(2) + chamfer(0.2), answered at 256 and 512. Row 3 (P3): bore padding folded through
  the axis. Tests 422ae36, fix db8418a (refused over a 2e-7 mm boolean tolerance; padding at most r / 2), docs
  00efaac, bound and drill rows fc1036b. D25 (row 2 a known limit). No r5 (fix small). Open findings 0; #61
  merge waits on Bilal's base merge (conflict in test_cq_shim.py).
- 2026-12-11 Lane 1 autopilot L1-11: base merge of origin/main 7a815f2 (#62) into loop/twin-chamfer as dc65781
  (Bilal's ruling of 7 Dec). One conflict in scripts/test_cq_shim.py, two adjacent new test functions: both kept.
  Full local suite passed (pytest 157 passed, 18 skipped). Codex read-only review of dc65781: no findings.
  Pushed; #61 body updated (Review status: codex merge r1, Open findings 0).
- 2026-12-11 Lane 1 autopilot L1-07 (step C, fillet), PR #63 on loop/twin-fillet. Measured in OCCT first
  (../twin-chamfer-fillet-measure/measure_c.py): |Z fillet exact, strip and short-edge limits no tighter than the
  chamfer's, OCCT leaves a bore's seam alone. Refactor ad6220f (chamfer checks shared), tests c4507b4 (failing
  first), fillet 531307f, coverage 3750478, docs e21bbab, stale refused examples d63b030. D35 (seams, queries after
  a fillet, strip). Codex r1: 1 P2 (small fillet at 199000 mm off OCCT, Manifold moves arc vertices within its
  tolerance), test ff3408d, fix fa3e695 (cut checked against the constructed removal within 1e-10 of volume), docs
  d388d6f. Open findings 0.
- 2026-12-11 Lane 1 autopilot L1-08: image cad-spec-benchcad rebuilt from main c9624c5 (steps A, B, C merged)
  in a detached worktree, Dockerfile.benchcad unchanged. Attempts 1 (pip read timeout on the vtk wheel, about
  83 kB/s) and 2 (DNS failure inside the pip step at 336 s) failed on the network; attempt 3 passed (pip layer
  2,355 s). Image sha256:9dd1daae6740 (created 20:51:57Z), replaces sha256:99036240dcc3 (main 26a2a71).
  Smoke: in-build --help checks and answer_replay.py --help under --network none, exit 0. Docker stopped.
- 2026-12-11 Lane 1 autopilot L1-09 (part 1), PR #64 on loop/benchcad-3988. Amendment of 11 Dec appended to
  benchcad-replay-sample.md (96cd686): positions 3,988 to 5,987 (D36), 2,001 to 3,987 excluded unread, one
  worker, image 9dd1daae6740, flag rule unchanged. `--positions` cut on the host (tests c11210f, feature
  9133c38). Codex r1: 3 P2 (code read past the sample, truncated list reused, empty range), tests 7773b0c, fix
  e484b62. Codex r2: 3 P2 (Parquet pages, concurrent publish, 3 Dec classifier read all code), test cbacb64,
  fix c9e3c70, appended correction c45e647 defining "unread". Open findings 0. Walk launched detached from
  worktree ../cad-spec-walk3988 at c45e647; list ids checked equal order lines 3,988 to 5,987.
- 2026-12-13 Lane 1 autopilot L1-09 (part 2), loop/benchcad-3988-result. Walk resumed after the host went down
  at list index 1,100 (run2.cmd, --resume), exit 0 at 00:05Z: 617 agree, 3 flag, 1,355 refused, 25 harness
  (lobed_knob / fan_shroud twin timeouts and killed workers). Flags: hollow tubes 4,602, 5,452, 5,848 with
  the 0867 OCCT cause (bore walls 2e-7 mm past the end cap); OCCT re-measured in a locked container, hand
  truth, blind review CONFIRMED each; D37 counts them false. Rate 3 in 620, 95% CP 0.000999 to 0.01408.
  Record: docs/experiments/benchcad-replay-3988/.
