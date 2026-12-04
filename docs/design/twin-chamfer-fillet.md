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
