# Blind review of three BenchCAD replay flags (hollow tubes)

13 December 2026, blind checker.

Inputs used: `flag-programs.txt`, `probe_template.py`, the three `probe_<stem>.py`
(program text checked identical to `flag-programs.txt`), the three
`probe_<stem>-out.json` (empty `-err.txt`), and the flag table in the brief. No
other program list, rows file or replay code was opened. Hand values below were
derived from the source text only; the probe's `exact_hand` fields were not used
as truth (they agree with mine, which is a coincidence check, not a source).

Skills consulted:
- cad-spec-uncertainty-and-error: separates numerical error, kernel geometric
  tolerance and the replay's acceptance band; OCCT's deviation here is kernel
  geometric tolerance, not noise.
- cad-spec-numerical-validation: expected values from hand derivation (P31).
Relevant principles:
- P31: every expected value below is hand derived from the source.
- P32/P33: each accuracy claim is stated with its measure; the OCCT verdict is a
  backward statement ("exact volume of a part within 2e-7 mm of the intended one").
- P24: whether "inside OCCT vertex tolerance" counts as "shape right" under L2 is
  the owner's decision rule; I state the criterion I applied.

## Common derivation (all three programs)

Each program is `box(L, W, W)` (centred), then a workplane on the far face
normal to the length axis, `rect(S, S)` (centred), `cutThruAll()`. The box is
centred on the origin, so the workplane origin projects to the face centre under
either CadQuery centre option, and the bore is centred. S < W in all three, so
the cut goes through and leaves one square tube of wall (W - S)/2.

Exact shape: square tube, outer side W, bore side S, length L, 10 planar faces:
- 4 outer walls, area W L each
- 2 end rings, area W^2 - S^2 each
- 4 bore walls, area S L each
- volume V = (W^2 - S^2) L

GProp volume of a face set (divergence theorem about the origin):
V = (1/3) sum over faces of (n . c) A, with n . c constant on each planar face.
- outer walls: 4 (W/2)(W L) / 3 = 2 W^2 L / 3
- end rings: 2 (L/2)(W^2 - S^2) / 3 = L (W^2 - S^2) / 3
- bore walls (normals toward the axis), length L': 4 (-S/2)(S L') / 3 = -2 S^2 L' / 3
- total with L' = L: (W^2 - S^2) L. With L' = L + d: exact - 2 S^2 d / 3.
The bore-wall term has n_x = 0 (along the length axis) and opposite walls
cancel any transverse origin shift, so the result does not depend on where the
extra length d sits or on the integration origin.

Mesh volume if the four inner vertices of one end ring sit d beyond the end
plane (closed polyhedron sharing those vertices): the ring becomes four planar
trapezoids (parallel edges), a square frustum shell from side W at the end plane
to side S at depth d. Added material = frustum d (W^2 + W S + S^2)/3 minus the
bore prism S^2 d = d (W^2 + W S - 2 S^2) / 3.

Replay tolerance check: the reported tolerances equal 1e-9 x W^2 L (the outer
box volume), not 1e-9 x the delivered volume: 5.047e-5, 2.281e-4, 2.139e-5. I
use the reported values.

## hollow_tube_006433_s20260505 (flag 46c7be267285dc25)

Source: `Workplane("XY").box(77.56, 25.51, 25.51)`, `faces(">X")`,
`rect(20.41, 20.41)`. L = 77.56 (along X), W = 25.51, S = 20.41.

Hand truth:
- W^2 = 650.7601, S^2 = 416.5681, ring = W^2 - S^2 = (5.10)(45.92) = 234.192
- V = 234.192 x 77.56 = 18032.784 + 131.14752 = 18163.93152
- outer wall W L = 25.51 x 77.56 = 1939 + 39.5556 = 1978.5556
- bore wall S L = 20.41 x 77.56 = 1551.2 + 31.7996 = 1582.9996

Comparison:
- twin 18163.931520: equals the hand value to the 6 printed decimals (within 5e-7).
- OCCT (GProp, all eps, and cq Volume) 18163.931464457593: exact - 5.5542e-5
  (relative -3.06e-9). Over the reported tolerance 5.05e-5 by a factor 1.10.
- OCCT faces: valid, 1 solid, 10 PLANE faces. Outer walls 1978.5556 and end rings
  234.192 exact to 1e-12. Each bore wall 1582.999604082 = S L + 4.082e-6.
- Where d comes from, three probe fields agree: vertex coordinate 38.7800002
  (= L/2 + 2e-7), bore-wall centres at x = -1e-7 (= -d/2), bore-area excess
  4.082e-6 = S d = 20.41 x 2e-7. So the four inner vertices of the -X end ring
  (the end opposite the selected >X face) lie d = 2e-7 mm beyond the end plane
  x = -38.78, and the bore walls run to them.
- GProp check: -2 S^2 d / 3 = -2 x 416.5681 x 2e-7 / 3 = -5.55424e-5; measured
  -5.55424e-5.
- Mesh check: d (W^2 + W S - 2 S^2)/3 = 2e-7 x (650.7601 + 520.6591 - 833.1362)/3
  = 2e-7 x 338.283 / 3 = +2.25522e-5; measured mesh (0.1 and 0.001) - exact =
  +2.25522e-5.
- d = 2e-7 mm is inside OCCT's max vertex tolerance 3.0e-7 mm.

Verdict: CONFIRMED false flag. OCCT's shape is the exact tube within its own
geometric tolerance: the only defect is four inner vertices of the -X ring 2e-7
mm off the end plane (inside the 3e-7 mm vertex tolerance), which leaves the
face set open by a strip of width d. OCCT's volume number is not the exact
volume (off by 3.1e-9 relative, beyond the replay tolerance); the twin matches
the hand value. OCCT's two own measures bracket the exact value (face integral
-5.6e-5, closed mesh +2.3e-5), the signature of an in-tolerance gap. Backward
statement: OCCT's face data is exact for a tube within 2e-7 mm of the intended
one. Margin over tolerance is thin (factor 1.10).

## hollow_tube_011221_s20260505 (flag ec5502a58159cad3)

Source: `Workplane("YZ").box(91.75, 49.86, 49.86)`, `faces(">Y")`,
`rect(43.88, 43.88)`. On the YZ plane local x is global Y, so L = 91.75 along Y,
W = 49.86 (X and Z), S = 43.88; bore along Y.

Hand truth:
- W^2 = 2486.0196, S^2 = 1925.4544, ring = (5.98)(93.74) = 560.5652
- V = 560.5652 x 91.75 = 50450.868 + 980.9891 = 51431.8571
- outer wall W L = 49.86 x 91.75 = 4587.5 - 12.845 = 4574.655
- bore wall S L = 43.88 x 91.75 = 4037 - 11.01 = 4025.99

Comparison:
- twin 51431.857100: equals the hand value to the 6 printed decimals.
- OCCT 51431.85684327269: exact - 2.56727e-4 (relative -4.99e-9). Over the
  reported tolerance 2.28e-4 by a factor 1.13.
- OCCT faces: valid, 1 solid, 10 PLANE faces; outer walls 4574.655 and rings
  560.5652 exact to 1e-12; each bore wall 4025.990008776 = S L + 8.776e-6.
- d from the probe: vertex coordinate 45.8750002 (= L/2 + 2e-7), bore-wall
  centres at y = -1e-7, area excess 8.776e-6 = 43.88 x 2e-7. The displaced
  vertices are on the -Y end (opposite the selected >Y face); d = 2e-7 mm.
- GProp check: -2 x 1925.4544 x 2e-7 / 3 = -2.56727e-4; measured -2.56727e-4.
- Mesh check: 2e-7 x (2486.0196 + 2187.8568 - 3850.9088)/3 = 2e-7 x 822.9676 / 3
  = +5.48645e-5; measured +5.48644e-5.
- d = 2e-7 mm, inside max vertex tolerance 3.0e-7 mm.

Verdict: CONFIRMED false flag. Same cause as 006433: four inner vertices of the
-Y ring 2e-7 mm off the end plane, inside OCCT's vertex tolerance; OCCT's volume
is off by 5.0e-9 relative, the twin matches the hand value.

## hollow_tube_007878_s20260505 (flag e64a16e5fbb1077c)

Source: `Workplane("XY").box(51.14, 20.45, 20.45)`, `faces(">X")`,
`rect(16.35, 16.35)`. L = 51.14, W = 20.45, S = 16.35.

Hand truth:
- W^2 = 418.2025, S^2 = 267.3225, ring = (4.10)(36.80) = 150.88
- V = 150.88 x 51.14 = 7694.88 + 21.1232 = 7716.0032
- outer wall W L = 20.45 x 51.14 = 1022.8 + 23.013 = 1045.813
- bore wall S L = 16.35 x 51.14 = 818.24 + 17.899 = 836.139

Comparison:
- twin 7716.003200: equals the hand value to the 6 printed decimals.
- OCCT 7716.003164356998: exact - 3.5643e-5 (relative -4.62e-9). Over the
  reported tolerance 2.14e-5 by a factor 1.67.
- OCCT faces: valid, 1 solid, 10 PLANE faces; outer walls 1045.813 and rings
  150.88 exact to 1e-12; each bore wall 836.13900327 = S L + 3.27e-6.
- d from the probe: vertex coordinate 25.5700002, bore-wall centres at x = -1e-7,
  area excess 3.27e-6 = 16.35 x 2e-7; -X end, d = 2e-7 mm.
- GProp check: -2 x 267.3225 x 2e-7 / 3 = -3.5643e-5; measured -3.5643e-5.
- Mesh check: 2e-7 x (418.2025 + 334.3575 - 534.645)/3 = 2e-7 x 217.915 / 3 =
  +1.45277e-5; measured +1.45277e-5.
- d = 2e-7 mm, inside max vertex tolerance 3.0e-7 mm.

Verdict: CONFIRMED false flag. Same cause: in-tolerance (2e-7 of 3e-7 mm) inner
vertex offset on the -X ring; OCCT volume off by 4.6e-9 relative, twin matches
the hand value.

## Limits (all three)

- Criterion applied: "OCCT's shape is right" read as "valid single solid with
  the intended faces, every face area exact except a defect explained by vertex
  offsets inside OCCT's own vertex tolerance". Whether L2 accepts that reading
  for a volume that is itself not exact is the owner's call.
- Why OCCT placed those vertices 2e-7 mm beyond the end plane (boolean
  intersection at the exit face) was not traced; only its effect was checked.
- Only the maximum vertex tolerance is reported, so which vertices carry 3e-7
  is not known; that the displaced vertices are inside their own tolerance is
  inferred from the maximum.
- The twin's shape, solid count and unrounded volume were not available; the
  twin is checked only to its 6 printed decimals. The solid-count part of the
  replay comparison was not checked from twin data.
- The walk's OCCT volumes match the probe's cq_Volume / GProp values to the
  printed digits, but that the probe container image is the same as the walk's
  is taken from the brief, not verified.
- The replay tolerance formula was inferred from the reported values
  (1e-9 x W^2 L), not read from code; it differs from the brief's wording
  (1e-9 x volume).
