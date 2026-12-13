# BenchCAD replay, positions 3,988 to 5,987 (11 to 13 December 2026)

Record: `docs/experiments/benchcad-replay-sample.md`, amendment of 11 December 2026 and its correction (the
sample is positions 3,988 to 5,987 of the frozen order, 2,000 programs; decision D36). Credit: BenchCAD
Authors, arXiv:2605.10865; dataset `BenchCAD/BenchCAD`, config `code_gen`, revision
5919f578ab09ec283603a082fab07c7639ab56eb; CC-BY-4.0. No dataset file is committed: the rows hold program ids
(stems), outcomes and measurements, no code.

Run: branch of PR #64 at c45e647 (twin code equal to main c9624c5), image
sha256:9dd1daae674032e1d0181947ec2b2a52b83cd1ffc601138c775464c19bacfa6e, one program at a time, one locked
container per program (8 GB cap), list `programs.jsonl` sha256 ba22380226c57c6d holding the sample only (list
position k is frozen position k + 3,987). Started 11 December 21:32Z. The host went down on 12 December
after list index 1,099 (1,100 starts and 1,100 outcome rows, none started without a row); the walk was
resumed with `--resume` on 12 December 22:00Z (ruling 5) and ended 13 December 00:05Z, exit 0. Every
program has exactly one start and one outcome row, so none ran twice. A start row is logged before the
static check: 590 programs were refused by the static classifier on the host (outcome refused, reason
"static: ...") and never reached a container or an engine; 1,410 ran in a container. The generated report's
opening sentence ("each listed program is one unit, run once by OCCT and by the manifold3d shim") is the
renderer's standard text and does not make that distinction (Codex review r2). Positions 2,001 to 3,987 were not run
again and stay unread; positions from 5,988 on stay unread and held out.

## Result

- Compared 620 of 2,000 (31.0%): 617 agree, 3 flag. Refused 1,355 (67.8%). Harness 25 (1.25%). No shim
  failed, occt failed, api error or program failed outcome.
- Flags (ruling L2, a hand third truth, an OCCT re-measure and a blind review each): 0 true, 3 false, 0
  unresolved. The verdict follows Bilal's ruling of 4 December 2026 on hollow tube 0867 (same cause, same
  family); applying it here is decision D37 (autopilot, Bilal to review).
- False-flag rate 3 in 620: 0.0048, two-sided 95% Clopper-Pearson 0.000999 to 0.01408 (ruling L3). If
  Bilal does not extend the 0867 ruling to these three (D37), they are unresolved and counted neither way: 0
  false flags in 617, upper end of the interval 1 - 0.025^(1/617) = 0.00596.
- Per operation (secondary): cut 0 flagged of 887 calls, fuse 0 flagged of 821.

Beside the first measurement (`../benchcad-replay-2000/`, same flag rule, older twin at main 05f16bd):

| Measurement | Positions | Compared | Flags | False | Rate | 95% exact interval |
|---|---|---|---|---|---|---|
| first 2,000 (3 Dec) | 1 to 2,000 | 211 (10.5%) | 18 | 18 | 0.0853 | 0.05134 to 0.13147 |
| this one (11 to 13 Dec) | 3,988 to 5,987 | 620 (31.0%) | 3 | 3 | 0.0048 | 0.000999 to 0.01408 |

The two samples are different programs of the same frozen order and the twin changed between them (welded
faces, cylinder, polygon, polyline, lineTo, edge selectors, single picks, chamfer, fillet), so the rows say
how each twin did on its own sample, not how much any one change moved the rate.

| Flags | Verdict | Cause |
|---|---|---|
| hollow tubes 006433 (position 4,602), 011221 (5,452), 007878 (5,848) | false | OCCT's volume error from geometry inside OCCT's own tolerance, as ruled for 0867: the four bore walls run 2e-7 mm past the end cap at the negative end of the axis (each of the four corners there carries its own tolerance of 3e-7 mm), so OCCT's surface integral is low by 2 S^2 x 2e-7 / 3 (S the bore side); the twin's volume is exact |

Per flag, all numbers by hand from the source (box W x W x L less an S square through-cut, exact volume
(W^2 - S^2) x L):

| Program | W, S, L | Exact | Twin | OCCT | OCCT low by | 2 S^2 x 2e-7 / 3 | Tolerance |
|---|---|---|---|---|---|---|---|
| 006433 | 25.51, 20.41, 77.56 | 18163.931520 | 18163.931520 | 18163.931464 | 5.554e-5 | 5.554e-5 | 5.05e-5 |
| 011221 | 49.86, 43.88, 91.75 | 51431.857100 | 51431.857100 | 51431.856843 | 2.567e-4 | 2.567e-4 | 2.28e-4 |
| 007878 | 20.45, 16.35, 51.14 | 7716.003200 | 7716.003200 | 7716.003164 | 3.564e-5 | 3.564e-5 | 2.14e-5 |

OCCT re-measured (`occt-probe/`, the 0867 probe of 4 December generalised, run on 13 December in a locked
container of the walk's image, program text on stdin): each solid is valid, one solid, 10 plane faces; the
outer walls and end rings have their exact areas; each bore wall is S x 2e-7 mm2 larger than S x L with its
centre shifted 1e-7 mm toward the negative end; GProp volume is the same at the default eps and at 1e-6,
1e-9 and 1e-12 (converged); OCCT's own tessellation volume lies above the exact value, as a boundary that is
not closed predicts. A second probe (`occt-probe/probe_vertices_template.py`, Codex review r1, same image and
lockdown, 13 December) records every vertex with its own tolerance: in each solid exactly four vertices lie
past the hand end plane, the four bore corners at the negative end, each 2.000e-7 mm out with its own
tolerance 3.0e-7 mm, so every offset is inside the tolerance of the vertex that carries it; face tolerances
are 1e-7 mm, edge tolerances 1e-7 to 3e-7 mm. The blind checker (`blind-review.md`) derived every value by hand without the author's
conclusion and confirmed all three; its open points: whether L2 counts an offset inside OCCT's tolerance as
"shape right" (Bilal ruled it does for 0867), why OCCT places the corners 2e-7 mm out (not traced), which
vertices carry the 3e-7 mm tolerance (settled by the second probe above), and that
the printed tolerances equal 1e-9 x W^2 x L (the outer box volume) rather than 1e-9 x the delivered volume,
the same observation as for 0867, still to check in `answer_replay.py`. The review quotes each of the three
programs' call chain (`Workplane(...).box(...)`, `faces`, `rect`, `cutThruAll`, a few lines of CC-BY-4.0
code) to show where its hand values come from; no earlier record quotes program code, so whether these
quotes stay is Bilal's call.

No new kernel defect: this is the known 0867 cause in three more programs. All 3 flags of this sample and
the only unexplained flag of the first sample come from the hollow-tube family (a square through-cut by
`cutThruAll`), so the remaining false flags of the current twin are OCCT's, not the twin's. The flag rule is
not changed here (ruling D16: no tolerance band); a band for this known signed OCCT effect, or a refusal of
the pattern, would be a dated amendment written before any program it applies to runs.

## Harness outcomes (new; the first walk had none)

25 programs, all of two families: `lobed_knob` (18) and `fan_shroud` (7). Where OCCT's time is recorded (24
of 25) it finished in at most 0.205 s (longest 0.204 s, `lobed_knob_006809`) and the twin did not finish: 14 timeouts (about 180 s of wall time), 10
worker exit -9 (the worker was killed; the rows do not say whether by the memory cap or the time limit) and 1
container exit 143 (after 68 s, no engine time recorded). They are not compared and say nothing about false flags; they lower
coverage by 1.25 points. Whether the twin should refuse these shapes earlier is a twin task.

## Refusals, and the twin fixes that would raise coverage most

Programs whose only listed refusal is the feature (upper bounds: a later step may still refuse), and programs
where it appears at all, of 2,000. 1,164 of the 1,355 refused programs have one reason: 401 one static
feature, 759 one shim refusal (a shim refusal is one message, even when the message holds a semicolon), 3
"selections change between levels" and 1 convergence refusal of one call (2 more list two fuse calls each).

| Feature | Only reason | Appears |
|---|---|---|
| shim: Workplane.revolve | 255 | 255 |
| static: loft | 105 | 167 |
| shim: chamfer region not all material or meeting another face | 78 | 78 |
| static: threePointArc | 77 | 170 |
| static: slot2D | 68 | 77 |
| shim: faces or edges of a filleted solid (known limit, D35) | 63 | 63 |
| shim: several disjoint profiles in one extrude | 59 | 59 |
| static: sweep | 48 | 118 |
| static: polarArray | 45 | 50 |
| shim: Workplane.sphere | 35 | 35 |

## Files

`benchcad-replay-3988.md`: the report rendered with `answer_replay.py --programs ... --rows ... --adjudication
...` from the walk's worktree (code equal to the rows' provenance); `rows-3988.jsonl`: the walk's rows, start
and outcome lines (sha256 27126153e79dcefc); `adjudication.json`: verdicts by flag id; `blind-review.md`: the
blind review of the three flags; `occt-probe/`: the two probe templates (no program code; the text was
inserted per program outside the repository) and their outputs (`probe_*` volumes and faces, `probe2_*`
vertices with their own tolerances). `rows-3988.jsonl` is checked out with LF endings (`.gitattributes`),
so its sha256 stays the one printed.
