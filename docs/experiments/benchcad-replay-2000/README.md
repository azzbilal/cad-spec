# BenchCAD replay, first 2,000 programs (3 December 2026)

Record: `docs/experiments/benchcad-replay-sample.md`, amendment of 3 December 2026, fourth part (the sample
is positions 1 to 2,000 of the frozen order). Credit: BenchCAD Authors, arXiv:2605.10865; dataset
`BenchCAD/BenchCAD`, config `code_gen`, revision 5919f578ab09ec283603a082fab07c7639ab56eb; CC-BY-4.0. No
dataset file is committed: the rows hold program ids (stems), outcomes and measurements, no code.

Run: main 05f16bd, image sha256:4383825bd668, 2 programs at a time, one locked container per program, the 18
shards checked against their pinned sha256 (18 of 18). Started 15:22; the stop was pinged at 18:11 when
positions 1 to 2,000 all had rows; the walk was stopped by hand later, so positions 2,001 to 3,987 (1,987
programs) also ran. Their rows are excluded and were not read (only their positions); the next measurement
decides whether they stay in its held-out set. Positions from 3,988 on never ran.

## Result

- Compared 211 of 2,000 (10.5%): 193 agree, 18 flag. Refused 1,789 (89.5%). No api error, occt failed,
  program failed or harness outcome.
- Flags (ruling L2, a hand third truth and a blind review each): 0 true, 17 false, 1 unresolved.
- False-flag rate 17 in 210 (the unresolved flag counted neither way): 0.081, two-sided 95% Clopper-Pearson
  0.04786 to 0.1264 (ruling L3).

| Group | Flags | Verdict | Cause |
|---|---|---|---|
| tables, chairs, phone stands | 14 | false | parts that touch on a face: OCCT fuses them into one solid; the twin's count follows the float64 rounding of offset +/- h/2 (a 1e-15 gap keeps parts apart, a 1e-15 overlap merges them) |
| parallel keys (boxes) | 3 | false | E = 0, so the tolerance is 1e-9 x volume, below the twin's volume arithmetic (twin low by about 1.5e-9 mm x surface area) |
| hollow tube 0867 | 1 | unresolved | exact volume 10043.269152 matches the twin; OCCT is 5.9e-5 low with no feature to explain it; needs OCCT re-measured. Its tolerance equals 1e-9 x the bounding-box volume, not the delivered volume (to check) |

Third truth for the counts: `third-truth-counts.md`; blind review of all 18: `blind-review.md`; verdicts by
flag id: `adjudication.json`; the rendered report: `benchcad-replay-2000.md`; rows: `rows-2000.jsonl`.

## Refusals, and the twin fixes that would raise coverage most

Programs whose only listed refusal is the feature (a fix lets them reach the comparison unless a later step
refuses, so these are upper bounds), and programs where it appears at all, of 2,000:

| Feature | Only reason | Appears |
|---|---|---|
| static: chamfer | 337 | 539 |
| shim: Workplane.cylinder | 299 | 299 |
| static: fillet | 130 | 250 |
| shim: Workplane.polyline | 116 | 116 |
| shim: Workplane.lineTo | 87 | 87 |
| static: loft | 79 | 159 |
| static: threePointArc | 71 | 180 |
| shim: Workplane.polygon | 42 | 42 |

Next (Bilal, 3 December 2026): weld faces that touch before counting solids; a tolerance floor for boxes;
then cylinder, polyline, lineTo, polygon, chamfer, fillet; measure again later on the unread programs past
position 2,000.

## Appended 4 December 2026: verdict on 0867 (Bilal)

The text above is kept as written. Bilal's ruling of 4 December 2026: hollow tube 0867 is a **false flag**.
Cause: OCCT's volume error from geometry within OCCT's own tolerance. The twin's volume is exact.

Evidence (fix check of 4 December 2026, `../benchcad-fixcheck-17/SUMMARY.md` outside the repo, OCCT 7.9.3 in a
locked container, own probe scripts, no held-out program opened):

- Exact volume (25.27^2 - 21.05^2) x 51.38 = 10043.269152 mm3; the twin matches it.
- OCCT's solid is valid, 1 solid, 10 plane faces, maximum vertex tolerance 3.0e-7 mm. Its GProp volume is
  10043.26909292 at the default eps and at 1e-6, 1e-9, 1e-12 (converged, not an integration error).
- The four bore walls run 2e-7 mm past the -Y end cap (each wall 4.21e-6 mm2 = 21.05 x 2e-7 larger than
  21.05 x 51.38), inside the 3e-7 tolerance, so the boundary is not closed there. In V = sum (r.n) A / 3 that
  overhang gives 4 x (-10.525) x 4.21e-6 / 3 = -5.91e-5 mm3 by hand; the measured deficit is -5.92e-5 mm3.

Counts with this verdict (ruling L3, unchanged method): flags 0 true, 18 false, 0 unresolved. False-flag rate
18 in 211 = 0.0853, two-sided 95% Clopper-Pearson 0.05134 to 0.13147 (was 17 in 210 = 0.081, 0.04786 to
0.1264, with 0867 counted neither way). `adjudication.json` and `benchcad-replay-2000.md` keep their original
values (0867 unresolved); this section supersedes them for 0867.

The flag rule is not changed here. A tolerance band for OCCT's own error is a proposal for the next dated
amendment of `docs/experiments/benchcad-replay-sample.md`, written before any program it would apply to runs.
