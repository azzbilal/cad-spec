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
