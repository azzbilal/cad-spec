# Twin coverage for chamfer and fillet: design step (4 December 2026)

Status: proposed, waiting for Bilal's go. No code is written for it. Asked by Bilal on 4 December 2026
("for chamfer and fillet, write the design step first and wait for my go"). It extends the twin of
trust-check section 9 (`scripts/cq_shim.py`); it changes no package, scorer or record.

## Why

In the first 2,000 programs of the BenchCAD walk, `chamfer` is the only refusal of 337 programs (it appears
in 539) and `fillet` of 130 (appears in 250) (`docs/experiments/benchcad-replay-2000/README.md`). Both are
refused statically today (`scripts/shim_coverage.py`: not in CORE or PLANAR), and the twin has no edges at
all (`edges()` is refused).

## What the programs do (static survey, 4 December 2026)

`ast` only, nothing run, lines 1 to 2,001 of the frozen list: 636 chamfer calls in 539 programs, 267 fillet
calls in 250. Every call has one argument (no asymmetric chamfer, no variable fillet). The selector before
the call:

| Call | Selector before it (calls) |
|---|---|
| chamfer | `edges(">Z")` 145, `(">X")` 100, `(">Y")` 72, `edges()` 55, `(">Z or <Z")` 39, `faces(">Z")` 31, `("<Z")` 30, `faces(">Y")` 28, `("\|X")` 28, `faces(">X")` 24, `("\|Z")` 21 |
| fillet | `edges("\|Y")` 47, `("\|Z")` 37, `edges()` 35, `("<Z")` 33, `(">Z")` 25, `("\|X")` 20, `("<Y")` 18, `("<X")` 18, `(">X")` 13 |

Nearest solid-making call: chamfer after `extrude` 173, `box` 136, `hole` 75, `union` 64, `revolve` 61,
`cylinder` 49, `cutThruAll` 43; fillet after `box` 75, `cutThruAll` 56, `hole` 38, `extrude` 28.

So two shapes of the problem dominate: chamfer of one face's boundary loop (`>A`, edges that meet in pairs
at the loop's corners, often on a circle rim), and fillet of parallel edges (`|A`, edges that never meet).

## Proposal, in three steps, each its own branch and review

### Step A: edges and edge selection (no geometry change)

- An edge of a twin solid is the shared boundary of two of its faces (`_faces_of`): a straight segment
  between two plane faces, or a circle where a plane meets a cylinder face (a rim, a bore mouth). Any other
  pair (cylinder with cylinder, the seam of a revolve) makes `edges()` refuse.
- Selectors as for faces, on the edge's centre (a segment's midpoint, a circle's centre, as OCCT's centre of
  mass): `>A`, `<A` (cluster rule and boundary guard of `_cluster_pick`), `|A` (straight edges parallel to
  A), `#A`, no selector, and `"S1 or S2"`. `faces(sel).chamfer` / `.fillet` take every edge of the selected
  faces, as CadQuery does.
- Test truth by construction: a box has 12 edges, `>Z` gives 4, `|Z` gives 4; a cylinder has 2 circles; a
  plate with a through hole has 12 + 2.

### Step B: chamfer, one length d

- Straight convex edge between two plane faces at 90 degrees: remove the right triangular prism with legs d
  along the edge, built from exact coordinates (planar, the same at every level).
- Circle rim between a plane and a perpendicular cylinder face, convex (a cylinder's top rim, a hole's mouth):
  remove the ring of triangular section d x d revolved about the axis; meshed with the circle's n-gon, so it
  extrapolates over levels like a hole.
- Where two chamfered edges meet at a corner whose third edge is not chamfered (the `>Z` loop of a box), the
  removals are unioned. That this equals OCCT's mitre is a claim to measure first (below), not assume.
- Refused: two lengths, a dihedral angle other than 90 degrees, a concave edge, a corner where three chamfered
  edges meet, d not below half of each adjacent face's width, edges on a revolved or other curved face.

### Step C: fillet, radius r

- Straight convex edge between two perpendicular plane faces: remove (the r x r square prism minus the quarter
  cylinder) along the edge. The quarter cylinder is meshed with SEGMENTS a multiple of 4 (256, 512, 1024), so
  its arc ends sit exactly on the two tangent lines. Its face is tagged a cylinder with the edge as axis, so
  the facet-depth and curved-contact refusals apply.
- Parallel edges that never meet (the `|A` case, most fillets) need nothing more.
- Two filleted edges meeting at a corner whose third edge is not filleted: union of removals, a claim to
  measure as for chamfer. A corner where three filleted edges meet (OCCT puts a sphere patch there; the union
  of removals leaves the larger tricylinder corner, about 0.062 r^3 more per corner) is refused in this step.
- Circle rims (a torus ring) are refused in this step.

## Measurements needed before any code (OCCT 7.9.3, own parts, on the host)

1. Box 20 x 12 x 6, `edges(">Z").chamfer(d)` and `.fillet(r)` for d, r in (0.5, 1, 2): OCCT volume against
   the hand volume of the unioned removals (mitre corners). If they differ beyond 1e-9 x volume, step B or C
   changes before it is built.
2. The same with `edges()` (three-edge corners): record what OCCT builds, to fix the refusal.
3. Cylinder r 5, h 8, `edges(">Z").chamfer(d)`: OCCT against the cone-frustum hand volume.
4. A chamfer then a fillet on the same solid (23 + 15 programs chain them): order effects.

## Tests (hand-built, never BenchCAD programs)

Volumes from construction: chamfer of one 90 degree edge of length L removes L d^2 / 2; fillet removes
(1 - pi / 4) r^2 L in the limit and, at level n, (r^2 - the polygonal quarter sector) L with the sector
(n / 8) r^2 sin(2 pi / n); mitre corners from the hand volume of the unioned removals; a cylinder rim chamfer
from the frustum formula. Boundary triplets at each refusal limit (d against half the face width; 90 degrees
against 90 +/- 1e-9). Each test fails on main before its step.

## Expected gain and limits

At most 337 + 130 programs reach the comparison (only-reason counts are upper bounds), less those whose
chamfer or fillet falls outside the scope above (three-edge corners, revolves, two lengths: the 55 + 35
`edges()` calls are the likeliest to be refused). Steps A to C change the twin's decision code, so the image
is rebuilt after each merge, before any run.

## Decisions for Bilal

1. Go or no-go for step A, then B and C in that order, each as its own PR.
2. Whether the mitre-corner union (steps B and C) may be built if measurement 1 agrees, or should wait for
   your review of the measured numbers.
3. Whether three-edge fillet corners (sphere patch) are worth a later step D, or stay refused.

## Decisions and measurements, 4 December 2026 (appended; the text above is kept as proposed)

Bilal's answers of 4 December 2026:

1. Q1: go, in the order A, B, C, each on its own branch and pull request, with a blind check and a Codex review.
2. Q2: if measurement 1 agrees within 1e-9 x volume, build the mitre-corner union without waiting for him; if
   it disagrees, stop and report the numbers.
3. Q3: three-edge fillet corners stay refused. No step D for now.

The four measurements, OCCT 7.9.3 (CadQuery 2.8.0, OCP 7.9.3.1) on the host, own parts only, one job at a
time. Scripts and outputs: `../twin-chamfer-fillet-measure/` beside the repository (`measure_cf.py`,
`m1.json` to `m4.json`, `hand_m4.py`, `edges_occt.py`). Hand volumes, box 20 x 12 x 6 (1440):

- Chamfer of the `>Z` loop, mitre corners as the union of the two edge removals: removed 32 d^2 - (4/3) d^3
  (corner overlap: the integral of (d - w)^2 from 0 to d, d^3 / 3).
- Fillet of the `>Z` loop, same union: removed 64 (1 - pi/4) r^2 - 4 (5/3 - pi/2) r^3 (corner overlap: the
  integral of (r - sqrt(r^2 - c^2))^2 from 0 to r).
- Cylinder r 5, h 8, `>Z` rim chamfer: removed pi d^2 (r - d/3) (Pappus).

| # | Case | OCCT minus hand (relative) | Reading |
|---|---|---|---|
| 1 | `>Z` chamfer, d = 0.5, 1, 2 | 0, 0, +2.3e-13 mm3 (1.7e-16) | agrees: the mitre union is OCCT's chamfer |
| 1 | `>Z` fillet, r = 0.5, 1, 2 | -3.6e-9, -1.5e-8, -1.3e-7 mm3 (at most 9.3e-11) | agrees within 1e-9 x volume; GProp eps 1e-12 moves it by at most 2.3e-13 |
| 2 | `edges()` chamfer | 26 plane faces: OCCT adds a triangle at each three-edge corner and removes d^3 / 12 more per corner than the union (76 d^2 - 6 d^3): 1369.3333 against 1370 at d = 1 | three-edge chamfer corners stay refused |
| 2 | `edges()` fillet | 6 planes, 12 cylinders, 8 sphere patches | three-edge fillet corners stay refused (Q3) |
| 3 | cylinder rim chamfer, d = 0.5, 1, 2 | at most 1.1e-13 mm3 (2.0e-16) | agrees with the frustum formula |
| 4 | `|Y and >X` chamfer 1, then `|Z and <X` fillet 1 (no shared vertex) | 0 | agrees |
| 4 | `|Z` fillet 1, then `>Z` chamfer 0.5 (rim of lines and quarter arcs, tangent) | 0 | agrees (4 PLANE + 4 CONE chamfer faces) |
| 4 | `>Z` chamfer 0.5, then `|Z` fillet 1 (fillet ends at a mitre corner) | -8.8e-7 mm3 (6.2e-10) | agrees within 1e-9 x volume, barely |
| 4 | `|X` chamfer 1, then `|Z` fillet 1 (fillet ends on an inclined chamfer face) | -6.2e-5 mm3 (4.4e-8) | does not agree with the union-of-removals hand volume; cause not known (the hand model may be the wrong one) |
| 4 | `|Z` fillet 1, then `|X` chamfer 1 | OCCT fails (StdFail_NotDone) | the program fails in OCCT; nothing to mirror |

Measurement 1 agrees, so by Q2 steps B and C may build the mitre-corner union. Every chamfer OCCT built reports
a maximum tolerance of 1.0e-4 mm while its volume is exact to 2e-13 mm3.

Findings that change the steps:

- **Seams (step A).** Every full cylinder face in OCCT has one seam, a LINE edge that `edges()` returns and
  `|A`, `#A`, `>A`, `<A` can select. So a cylinder has 3 edges (2 circles and the seam), and a plate with
  one through hole has 15, not 14 as written above. `cylinder(8, 5).edges("|Z")` gives the seam, and on
  `cylinder(8, 5, direct=(1, 0, 0))` `edges(">Z")` gives only the seam (its centre at z = 5, the circles' at
  z = 0). Where the seam lies depends on how the cylinder was made. It lies on the gp_Ax2 x direction of the
  local construction axis, mapped by the workplane: `circle()` (extrude, cutThruAll) at local +X, `hole()`
  (bore along local -Z) at local -X, `cylinder(direct=D)` at the gp_Ax2 x direction of D. Step A carries
  the seam on the cylinder surface tag and refuses an edge query where it is unknown.
- **CadQuery's direction selectors on edges.** `|A`, `#A` and `+A` test only LINE edges (by tangent);
  circles never match them. `+A` and `-A` depend on the edge's orientation, which the twin does not
  reproduce: refused.
- **Chains (steps B and C).** A chamfer or fillet whose edge ends on a face made by an earlier chamfer or
  fillet is refused until the measurement-4 disagreement is explained. Chained features with no shared
  vertex, and a chamfer along a tangent loop of lines and full or quarter arcs, agree.
- **Seams in a chamfer or fillet selection (steps B and C).** Unmeasured. `edges("|Z").fillet(r)` on a
  holed plate selects the hole's seam too, so this limits the `|A` fillet gain on parts with holes until it
  is measured.

## Step B measurements, 7 December 2026 (appended)

Before step B answered them, two cases the 4 December measurements did not cover were measured in OCCT 7.9.3
(CadQuery 2.8.0) on the host, own parts only (`../twin-chamfer-fillet-measure/measure_b.py`, output
`measure_b-out.txt`):

| Case | OCCT minus hand | Topology |
|---|---|---|
| box 20 x 12 x 6, `edges(">Z").chamfer(d)`, d = 0.5, 1, 2 | 0, 0, 2.3e-13 mm3 | 10 faces (PLANE), 20 edges (LINE) |
| the box with a d4 through hole, `edges(">Z").chamfer(d)` (four lines and the bore mouth), d = 0.5, 1; hand 1440 - 24 pi - (32 d^2 - 4/3 d^3) - pi d^2 (2 + d/3) | 2.3e-13, 0 mm3 | 12 faces (10 PLANE, 1 CYLINDER, 1 CONE), 25 edges (22 LINE incl. 2 seams, 3 CIRCLE) |
| the box, `faces(">Z").chamfer(1)` | 0 | 10 faces, 20 edges |

So the bore mouth follows the Pappus ring pi d^2 (r + d/3), as the boss rim follows pi d^2 (r - d/3). The twin
answers face and edge queries after straight chamfers (the same 10 and 20) and refuses them after a rim chamfer
(the cone). Step B is built as trust-check section 9.16 describes.

## Step C measurements, 11 December 2026 (appended)

Measured in OCCT 7.9.3 (CadQuery 2.8.0) on the host before step C was built, own parts only
(`../twin-chamfer-fillet-measure/measure_c.py`, output `measure_c-out.txt`):

| Case | OCCT minus hand | Topology |
|---|---|---|
| box 20 x 12 x 6, `edges("|Z").fillet(r)`, r = 0.5, 1, 2 | 0, 2.3e-13, -2.3e-13 mm3 | 6 PLANE, 4 CYLINDER faces; 16 LINE, 8 CIRCLE edges |
| the same turned 30 and 45 degrees, at 0, 1000 and 1e5 mm | at most 1.7e-9 mm3 (at 1e5) | as above |
| `box(20, 12, h).edges("|X").fillet(r)`, h = 2 r + w, r = 0.1, 1, 3 | fails at w = 0, at most 4.6e-13 from w = 1e-6 | as above |
| `|Z` fillet on a box of height 1e-5, 1.5e-5, 2e-5, 1e-4 | fails at 1e-5, exact from 1.5e-5 | as above |
| plate with a d4 through hole, `edges("|Z").fillet(r)` (four corners and the seam), r = 0.5, 1 | -2.3e-13 mm3 against the four-corner value: the seam is left alone | 5 CYLINDER, 6 PLANE |
| `edges().fillet(1)` | (three-edge corners) | 12 CYLINDER, 6 PLANE, 8 SPHERE |

Step C is built as trust-check section 9.17 describes; the seam, the queries after a fillet and the narrow
strips stay refused (DECISIONS D35).
