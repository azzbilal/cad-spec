# Dual-engine replay of BenchCAD programs: the first 2,000 of the frozen order

Generated with `answer_replay.render` from the walk's rows, cut to list positions 1 to 2,000 (design note
`docs/design/trust-check.md`, section 9; ruling D9: log only). Each listed program is one unit, run once by
OCCT and by the manifold3d shim at (256, 512, 1024) segments; tolerance 3 E + 1e-9 x volume, refusal below
convergence ratio 2.

Population: BenchCAD code_gen reference programs (generator-written, not model answers) in the frozen order of docs/experiments/benchcad-replay-sample.md; a different population from the saved-answer replay.
Credit: BenchCAD Authors, "BenchCAD: A Comprehensive, Industry-Standard Benchmark for Programmatic CAD", arXiv:2605.10865; dataset BenchCAD/BenchCAD, config code_gen, revision 5919f578ab09ec283603a082fab07c7639ab56eb; CC-BY-4.0.
List and engines: programs.jsonl sha256 ba2d586c52a4b089 (positions 1 to 2000 read); cut rows sha256 135177f84354f94b; cadquery 2.8.0, cadquery-ocp 7.9.3.1.1, manifold3d 3.5.5; one container per program, image sha256:4383825bd668; 2 programs at a time.
Sample: the first 2,000 programs of the frozen order, whatever number of them is compared (record
`docs/experiments/benchcad-replay-sample.md`, amendment of 3 December 2026, fourth part, which replaces the
stopping rule of 3,688 compared programs: about 10% of BenchCAD programs are compared, so 3,688 could not
be reached). Programs past position 2,000 are unread and reserved as the held-out set for the next
measurement. Positions past 2,000 that ran in flight before the stop, excluded unread: positions 2,001 to 3,987 (1,987 programs, all finished; the walk was stopped by hand after the 2,000th row, later than planned).
The interval is the two-sided 95% Clopper-Pearson interval (ruling L3). It is wider than the record
planned for 3,688 compared programs; with 0 false flags in n compared its upper end is 1 - 0.025^(1/n).

| Outcome | Programs | Answers |
|---|---|---|
| agree | 193 | 193 |
| flag | 18 | 18 |
| refused | 1789 | 1789 |
| shim failed | 0 | 0 |
| occt failed | 0 | 0 |
| api error (version or program) | 0 | 0 |
| program failed | 0 | 0 |
| harness | 0 | 0 |

Failures: api error (version or program): an AttributeError, TypeError (DispatchError included), ImportError, or NameError for a cadquery name, raised while the program ran; it may come from the CadQuery version (2.8.0 kept, ruling 3) or from the program, and this does not tell them apart. occt failed: an exception from OCCT itself (its own class from OCP). program failed: any other failure of the program on the CadQuery engine, code that does not parse included.

Coverage: 211 of the 2000 programs in this report compared (10.5%); the rest were refused or failed, and none of those says anything about false flags.

Every flag is adjudicated (ruling L2).

| Unit | False flags | Compared, less unresolved | Rate | 95% exact interval |
|---|---|---|---|---|
| program | 17 | 210 | 0.0810 | 0.04786 to 0.1264 |

Flags: 0 true (the third truth says OCCT's shape is wrong), 17 false, 1 unresolved (1 answers, counted neither way), 0 pending.

Per operation (secondary, ruling L3; decided boolean calls in every program, refused ones included): cut 9 flagged of 160, fuse 14 flagged of 186 (flagged calls of any verdict).
Programs with calls paired: 211 of 211.

## flag (18)

| Program | Flag id | Answers | First answer | What disagrees | Adjudication |
|---|---|---|---|---|---|
| `parallel_key_001467_s20260505` | `4b952d29ec544ac4` | 1 | position 175 | delivered volume: OCCT 620.364096, twin 620.364095 (E 0.00e+00, tol 6.20e-07) | false flag: exact volume by hand from the source: box 39.56 x 3.96 x 3.96, exact volume 620.364096; OCCT prints it, the twin 620.364095 blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; cause, comparison tolerance: E = 0 on a box, so the tolerance is 1e-9 x volume, below the twin's volume arithmetic (twin low by about 1.5e-9 mm times the surface area); both engines hold the exact box |
| `table_004157_s20260505` | `c2228de307a4975a` | 1 | position 233 | delivered solids 1 vs 5; call 1 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): 4 legs touch the top at face Y=5.765, flush in its corners, no overlap; 1 connected solid, exact volume 490544.768079 (sum of boxes); OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `chair_019066_s20260505` | `8bf3e02d6a91ed91` | 1 | position 284 | delivered solids 1 vs 2; call 5 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs touch the seat at Z=-5.54, back at Z=5.54, face contact only; 1 solid, exact volume 138131.824904; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `chair_017076_s20260505` | `05ea8501ea60ce36` | 1 | position 358 | delivered solids 1 vs 5; call 1 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs touch at X=-4.235, back at X=4.235, face contact only; 1 solid, exact volume 236265.347008; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `table_005949_s20260505` | `220b85a78dd2ac44` | 1 | position 424 | delivered solids 1 vs 5; call 1 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs touch the top at Y=11.795, face contact only; 1 solid, exact volume 785700.588118; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `table_014062_s20260505` | `1aeccc12777c34e6` | 1 | position 456 | delivered solids 1 vs 5; call 1 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs touch the top at X=-8.04, face contact only; 1 solid, exact volume 243192.560352; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `table_006038_s20260505` | `45fb7157595732d4` | 1 | position 588 | delivered solids 1 vs 5; call 1 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs touch the top at X=-10.38, face contact only; 1 solid, exact volume 512273.5528; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `parallel_key_006678_s20260505` | `77add76203b0a0dd` | 1 | position 600 | delivered volume: OCCT 107.743246, twin 107.743246 (E 0.00e+00, tol 1.08e-07) | false flag: exact volume by hand from the source: box 22.06 x 2.21 x 2.21, exact volume 107.743246; both engines print it, d 3.1e-7 above tol 1.08e-7 blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; cause, comparison tolerance: E = 0 on a box, so the tolerance is 1e-9 x volume, below the twin's volume arithmetic (twin low by about 1.5e-9 mm times the surface area); both engines hold the exact box |
| `chair_012249_s20260505` | `4b37e3414ca8d00e` | 1 | position 757 | delivered solids 1 vs 6; call 1 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs at Z=-6.56, back at Z=6.56, face contact only; 1 solid, exact volume 186775.169424; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `hollow_tube_015500_s20260505` | `2924cf222da37e66` | 1 | position 868 | delivered volume: OCCT 10043.269093, twin 10043.269152 (E 0.00e+00, tol 3.28e-05) | unresolved: exact volume by hand from the source: box 51.38 x 25.27 x 25.27 less a 21.05 square through-cut along Y, (25.27^2 - 21.05^2) x 51.38 = 10043.269152; the twin matches it to 6 decimals, OCCT is 5.9e-5 low (5.9e-9 relative); no feature in the source explains the deficit blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md): OCCT shape right only by inference, since only OCCT's volume was observed; settling it needs OCCT re-measured (a tighter GProp eps or a mesh of the OCCT solid). Also seen: tol 3.28e-5 equals 1e-9 x the bounding-box volume 32810, not the delivered volume. Counted neither way (ruling L2) |
| `parallel_key_018661_s20260505` | `2d1695b76eb76fa6` | 1 | position 1194 | delivered volume: OCCT 794.665883, twin 794.665882 (E 0.00e+00, tol 7.95e-07) | false flag: exact volume by hand from the source: box 37.07 x 4.63 x 4.63, exact volume 794.665883; OCCT prints it, the twin 794.665882 blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; cause, comparison tolerance: E = 0 on a box, so the tolerance is 1e-9 x volume, below the twin's volume arithmetic (twin low by about 1.5e-9 mm times the surface area); both engines hold the exact box |
| `chair_009109_s20260505` | `ef7b2325008b8836` | 1 | position 1202 | delivered solids 1 vs 2; call 5 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs at Y=3.205, back at Y=-3.205, face contact only; 1 solid, exact volume 204934.46718; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `table_003895_s20260505` | `a9005ac641195bf5` | 1 | position 1235 | delivered solids 1 vs 5; call 1 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs touch the top at Z=-8.025, face contact only; 1 solid, exact volume 212314.496736; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `phone_stand_008758_s20260505` | `cdf29ea3851a5d09` | 1 | position 1355 | delivered solids 1 vs 2; call 2 fuse solids 1 vs 2; call 3 cut solids 1 vs 2; call 4 cut solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): back overlaps the base in volume at the hinge (4.366 mm2 in section), lip sits on the base at z=4.42 (face contact); 1 solid; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `phone_stand_009177_s20260505` | `c26a37492d67171b` | 1 | position 1412 | delivered solids 1 vs 2; call 2 fuse solids 1 vs 2; call 3 cut solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): back overlaps the base (15.731 mm2 in section), lip on the base at z=7.35 (face contact); 1 solid; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `phone_stand_011479_s20260505` | `e0f67f6c1dd55039` | 1 | position 1656 | delivered solids 1 vs 2; call 2 fuse solids 1 vs 2; call 3 cut solids 1 vs 2; call 4 cut solids 1 vs 2; call 5 cut solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): back overlaps the base (16.656 mm2 in section), lip on the base at z=7.54 (face contact); 1 solid; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `phone_stand_014848_s20260505` | `838ccd788880935a` | 1 | position 1919 | delivered solids 1 vs 2; call 2 fuse solids 1 vs 2; call 3 cut solids 1 vs 2; call 4 cut solids 1 vs 2; call 5 cut solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): back overlaps the base (13.067 mm2 in section), lip on the base at z=6.25 (face contact); 1 solid; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |
| `table_000215_s20260505` | `232099afdcf12fc1` | 1 | position 1926 | delivered solids 1 vs 5; call 1 fuse solids 1 vs 2 | false flag: third truth (hand, from the source; benchcad-walk-2000/third-truth-counts.md): legs touch the top at X=-13.545, face contact only; 1 solid, exact volume 392823.901374; OCCT counts 1, its shape is right blind checker 2026-12-03 (benchcad-walk-2000/blind-review.md), CONFIRMED: OCCT shape right, flag false; twin cause, count convention: the twin's solid count follows the float64 rounding of offset +/- h/2 at faces that touch exactly; a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them; OCCT fuses face contact into one solid |

## refused (1789)

| Reason | Programs |
|---|---|
| static: chamfer | 337 |
| shim: Workplane.cylinder | 299 |
| static: fillet | 130 |
| shim: Workplane.polyline | 116 |
| shim: Workplane.lineTo | 87 |
| static: loft | 79 |
| static: threePointArc | 71 |
| static: radiusArc; sweep | 51 |
| static: chamfer; fillet | 47 |
| shim: Workplane.polygon | 42 |
| static: chamfer; edges with a non-axis selector | 39 |
| static: faces with a non-axis selector; threePointArc | 33 |
| static: slot2D | 29 |
| static: sweep | 28 |
| shim: extrude(until/taper/clean) | 25 |
| shim: Workplane.revolve | 25 |
| shim: Workplane.sphere | 22 |
| static: loft; makeTorus; newObject | 21 |
| static: chamfer; slot2D | 21 |
| static: polarArray | 21 |
| static: spline; sweep | 20 |
| shim: several disjoint profiles in one extrude | 20 |
| static: Sketch; clean; face; loft; placeSketch; threePointArc; twistExtrude | 18 |
| static: chamfer; polarArray | 14 |
| shim: Workplane.cskHole | 13 |

