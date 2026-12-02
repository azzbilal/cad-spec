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
