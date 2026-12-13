# Changelog

Scores are only comparable within one scorer version
(`cad_spec.rubric.SCORER_VERSION`).

## Unreleased

### BenchCAD measurement from position 3,988: the result (new record folder; no code change)
- `docs/experiments/benchcad-replay-3988/`: 620 of 2,000 programs compared (31.0%, against 10.5% for the
  first 2,000 with the older twin), 617 agree, 3 flag, 1,355 refused, 25 harness (twin timeouts or killed
  workers on `lobed_knob` and `fan_shroud`). The 3 flags are hollow tubes with OCCT's known 0867 volume error
  (bore walls 2e-7 mm past the end cap, inside OCCT's 3e-7 mm tolerance), each checked by hand, by an OCCT
  re-measure in a locked container and by a blind review: 3 false flags (decision D37 applies Bilal's 0867
  ruling). False-flag rate 3 in 620 = 0.0048, two-sided 95% Clopper-Pearson 0.000999 to 0.01408.

### BenchCAD measurement from position 3,988 (record amendment of 11 December; `scripts/`; no package or scorer change)
- `docs/experiments/benchcad-replay-sample.md` gets a dated amendment, written before any program past
  position 2,000 is read or run: the next measurement is positions 3,988 to 5,987 of the frozen order (2,000
  programs, decision D36), one program at a time on main c9624c5 and image sha256:9dd1daae6740, flag rule
  unchanged; positions 2,001 to 3,987 stay excluded and unread.
- `benchcad_sample.py --programs ... --positions FIRST-LAST` writes only that part of the frozen order, after
  the same order and shard checks; the meta line names the range and the population line maps list position
  k to order position k + FIRST - 1. `benchcad_docker.py run --positions FIRST-LAST` passes it on, walks to
  the end of the list with no stop on compared programs, and refuses a built list of another range.
  `answer_replay.py` is unchanged, so the image built from c9624c5 holds the walk's code.
- Codex rounds 1 and 2: the `code` column is read only for the listed stems; a list is published only when
  complete and never over an existing one (a staging file per writer); a built cut list is reused only when
  its ids are exactly its range's order lines; an empty `--positions` is refused. The record gets a dated
  correction: "unread" means no person reads the code and no outcome outside the sample is computed or read
  (the walk of 3 December classified every program's code in memory).

### Twin fillet of one radius, step C of chamfer and fillet (`scripts/`; no package or scorer change)
- `cq_shim` now has `Workplane.fillet(radius)` on straight 90 degree edges between plane faces: the r x r
  square less the quarter of the SEGMENTS-gon about the arc's centre is removed (so the volume extrapolates
  over levels like a hole), mitre corners of the `>Z` loop as the union of two removals (OCCT agrees to
  9.3e-11 relative). The check is the chamfer's with d = r. Refused: rims (a torus), seams (OCCT leaves a
  bore's seam alone; not modelled, D35), three filleted edges at a corner (OCCT's sphere patch), and every
  face or edge query after a fillet (D35), so chains after a fillet are refused. `shim_coverage` puts a
  fillet of one positional radius in the planar tier. trust-check 9.17.
- After Codex r1: a fillet whose cut differs from its removal by construction by more than 1e-10 of the
  part's volume is refused (Manifold moves near-tangent arc vertices within its tolerance on parts far from
  the origin).

### Twin chamfer of one length, step B of chamfer and fillet (`scripts/`; no package or scorer change)
- `cq_shim` now has `Workplane.chamfer(length)`: straight 90 degree edges between plane faces (a triangular
  prism removed, exact at every level) and rims where a plane crosses a cylinder (a ring on the rim's n-gon);
  mitre corners as the union of two removals (measured equal to OCCT). Per edge, a square region of side
  2 d + 1e-4 + band beside the edge must be all material (OCCT fails on a narrower strip between two chamfers), which refuses concave edges, narrow faces, nearby features
  and chains. Also refused: three chamfered edges at a corner, seams, angles other than 90 degrees, two
  lengths, and faces or edges after a rim chamfer (a cone face). `shim_coverage` puts a chamfer of one
  positional length in the planar tier. Bore mouth and post-chamfer counts measured in OCCT first (design
  note appendix). Trust-check section 9.16.
- Codex r1: the chamfer region check is now two one-sided checks (the region must be all material; slabs past
  both faces and both ends must hold none), so missing and excess material cannot cancel; a bore's check
  ring circumscribes its circle; small chamfers and offset parts are no longer refused by an artefact.
- Codex r2: the exterior slabs start 1e-7 mm off the faces and must hold no material at all (an allowance that
  grew with the slab's area passed a small boss beside a 2000 mm edge); refused also: straight edges shorter
  than 1e-4 mm (OCCT fails at 1e-5), chamfer lengths and part coordinates over 1e6 mm (d = 1e154 overflowed
  the check), and a NaN in either check.
- Codex r3: the region check also starts 1e-7 mm inside the faces and ends and allows no missing material (a
  relative allowance passed a 1e-3 mm pocket at the bevel line and refused turned boxes OCCT answers; the
  sub-1e-4 mm chamfers of D22 are now answered on their hand values); `chamfer(10 ** 400)` is refused instead
  of raising OverflowError.
- Codex r4: a chamfer is refused on a solid whose Manifold tolerance is over 2e-7 mm (a coordinate of it or of
  a tool that built it beyond about 2e5 mm; a 1.1e-6 mm chamfer at x = 989000 gave a wrong volume); a bore's
  cutter and check ring reach at most r / 2 toward the axis (a large circle earlier in the run folded them
  through it).

### Twin edges and edge selectors, step A of chamfer and fillet (`scripts/`; no package or scorer change)
- `cq_shim` now has `edges(selector)` and `Solid.Edges()`: segments between plane faces, full circles where
  a plane crosses a cylinder, and OCCT's seam on full cylinder faces (where its construction puts it);
  refused once a boolean met two coaxial cylinders of one radius, where OCCT's seam is not predictable.
  Selectors `>A`, `<A`, `|A`, `#A` and `"S1 or S2"`; `shim_coverage` accepts "or" for `edges`. Chamfer
  and fillet stay refused (steps B and C). The two halves of a circle `extrude(both=True)` stay two faces,
  as in OCCT, until a later boolean touches them (then their faces are refused). Design note: measurements
  and Bilal's answers appended. Trust-check section 9.15.
- Codex review r1 of step A: per-circle seam direction, per-face seam conflicts, coaxial rule skips operands
  standing apart, edge identity by source shape and geometry (no doubled edges), unordered mark kept through
  `add()`, `workplaneFromTagged()` and `copyWorkplane()`, selector arms split on any whitespace, `Solid.Edges`
  classified as planar. New refusals: half-cylinder faces after a later touching boolean, coincident edges of
  two shapes on one stack.
- Codex review r2 of step A. New refusals, also for `faces()` (on main already): a cylinder face within two
  facet depths of tangency with another cylinder or a plane parallel to its axis (OCCT splits faces and edges
  there), and faces or edges of a `Solid.cut`/`Solid.fuse` result before `clean()` (OCCT keeps imprinted
  edges). Fixed: shapes built one per selected edge keep the unordered mark; `add(a).add(b).union()` gets the
  coaxial and half-cylinder guards of `a.union(b)`; `findSolid()`'s compound keeps its solids' identities (no
  longer refused with one of them); `shim_coverage` reads `selector=` and None.
- Codex review r3 of step A: the tangency refusal also covers cylinders on non-parallel axes (perpendicular
  bores 4e-6 into each other: OCCT keeps a spline edge); `faces()` of unordered shapes keeps the mark;
  `union()` cleans a raw solid on its fast paths, as CadQuery does.
- Edge picks follow D19 ("never a wrong number: refuse, even at a coverage cost", ruled by Bilal on
  5 December 2026): new tests show that `val()`, `first()`, `last()`, an index, a slice or `pop()` on a
  selection of several edges (also through `faces().edges()`, a second selector and `Solid.Edges()`) is
  refused, while a selection of one edge is answered. No code change: the unordered mark already refused
  them. Since main (PR #60) was merged into this branch, `item()` is mirrored: refused on several edges,
  answered on one.
- Codex review of the main merge: `add()` of a one-entry selection extends the stack in place again, as
  CadQuery does (a `vals()` reference taken before kept 1 entry where CadQuery has 2), and leaves an
  ordered stack ordered.
- `add()` of several unordered entries also keeps earlier `vals()` references live. Indexing, slicing
  and `pop()` through those references are refused under D19.
- Codex review r4 of step A: `workplane()` at a point on a stack whose parent holds several unordered faces
  is answered when they are all planar with one normal (OCCT gives the same plane whichever comes first) and
  stays refused otherwise. Known limit (D21): perpendicular bores that cannot meet within their drilled depth
  are still refused by the tangency band.

### Twin positional picks (`scripts/`; no package or scorer change; nothing run on BenchCAD)
- `cq_shim` refuses positional picks from unordered multi-face selections, including `val()`,
  `first()`, `last()` and indexing. Single-face picks remain available. This records D19,
  "never a wrong number: refuse, even at a coverage cost" (ruled by Bilal, 5 December 2026).
  Example: a plate drilled twice, `faces("|Z").val()` returned the bottom face (z = -3 mm) where
  CadQuery returns the top face (z = +3 mm); it is now refused.
- `Workplane.item(i)` and `Workplane[i]` (index, slice or sequence) are now mirrored, with the same
  refusal on an unordered selection of several. Still open (trust-check.md 9.12): a pick made through
  iteration (`list(...)[0]`, unpacking, `next(iter(...))`) is not refused.

### Twin coverage: cylinder, polygon, polyline, lineTo (`scripts/`; no package or scorer change; nothing run on BenchCAD)
- `cq_shim` now mirrors `Workplane.cylinder`, `polygon`, `polyline` and `lineTo`, the commonest shim
  refusals of the BenchCAD walk after chamfer and fillet (299, 42, 116 and 87 of the first 2,000
  programs, as the only reason). Line outlines bring pending edges and `close()` / `wire()`, with `line`,
  `hLine`, `vLine`, `hLineTo` and `vLineTo` as one-line companions on `lineTo`.
- A cylinder along a `direct` other than +Z takes OCCT's gp_Ax3 x direction, so a non-centred offset lands
  where CadQuery puts it. `angle` other than 360 is refused.
- A `close()` gap from 1e-12 to 1e-6 mm is refused: CadQuery adds no closing segment there, and OCCT
  closes the wire within its tolerance with a one-sided volume bias of about 5 x gap (measured on own
  parts) and an invalid solid from 5e-7 mm. Open, broken, off-plane or self-touching chains, segments at
  most 1e-6 mm, and a small closure gap on a thin outline (its bias could reach the volume tolerance) are
  refused, as are cylinders with a height or radius at most 1e-6 mm and polygons with sides that short
  (OCCT is wrong there). `shim_coverage` counts an explicit `wire()` as core. Trust-check section 9.14.
- Codex review r3: the gap budget's outline area is taken relative to the first vertex, so it no longer
  depends on where the outline is drawn (uncentred, a 0.0132 mm square 1e6 mm out came 3.5e-9
  relative low); a test now tells a sum of gaps from the largest gap.

### BenchCAD walk: 0867 ruled a false flag (appended record section; no code change)
- `docs/experiments/benchcad-replay-2000/README.md`: Bilal's verdict of 4 December 2026, appended. The
  hollow tube's OCCT volume is 5.9e-5 mm3 low from bore walls 2e-7 mm past an end cap, inside OCCT's
  tolerance; the twin is exact. Flags: 0 true, 18 false, 0 unresolved; false-flag rate 18 in 211,
  95% 0.05134 to 0.13147 (the entry below keeps the counts of 3 December). The flag rule is unchanged.

### BenchCAD walk cut to the first 2,000 programs (record amendment, fourth part; no code change)
- `docs/experiments/benchcad-replay-sample.md`: Bilal's dated amendment of
  3 December 2026, committed while the walk ran and before it was stopped.
  About 10% of BenchCAD programs are compared, so 3,688 compared cannot be
  reached; the sample is now positions 1 to 2,000 of the frozen order,
  rows in flight past 2,000 are excluded unread, and the programs past
  2,000 are reserved as the held-out set for the next measurement.
- `docs/experiments/benchcad-replay-2000/`: the result. 211 of 2,000
  compared (10.5%), 18 flags adjudicated under L2 (0 true, 17 false, 1
  unresolved); false-flag rate 17 in 210, 95% 0.04786 to 0.1264. Causes:
  face contact counted apart by the twin (14), the box tolerance floor (3).
  Positions 2,001 to 3,987 also ran before the hand stop and are excluded.

### BenchCAD replay container (`scripts/`, new Docker file; no package or scorer change; nothing built or run)
- `scripts/answer_replay.py --programs LIST.jsonl` replays a program list
  ({"id", "code"} per line, optional meta line with population and credit)
  instead of the saved answers: each program one unit under its own id, in
  list order, no git and no held-out list needed. `--stop-compared N` is
  the BenchCAD record's stopping rule (the shortest prefix holding N
  compared programs, the same for any `--jobs`); rows are appended as
  programs finish and `--resume` continues them without re-running a
  finished program; a program starts only within `--jobs` places of the
  first unfinished one, and an interrupt records the running programs
  first. The report has its own header (population, credit, stopping
  rule, the bound the interval quotes) and prints the interval to four
  significant digits (0 in 3,688 compared: 0 to 0.0009997). `--export-programs`
  writes the lowest-id dev or train programs of the frozen held-out list
  in that format, for the container's smoke test. The comparison rule and
  the workers are unchanged.
- `scripts/benchcad_sample.py --download DIR` fetches the pinned shards
  (host, network; each kept only at its pinned sha256); `--programs LIST
  --data DIR` builds the program list offline, after checking every shard
  and rebuilding the frozen order byte for byte.
- Bilal's rulings on PR #51 (3 December 2026; dated amendment to the
  sample record): `--container IMAGE` keeps the controller on the host and
  runs every program in its own fresh container with no mounts, the code
  on stdin (`--contained`), the image pinned by id and its decision code
  checked against the checkout; each start is logged and a program with no
  saved row runs at most once more after a crash; both engines get a no-op
  `show_object`; CI builds the image (never runs it). The launcher's
  `smoke` runs the dev list on the host and in containers, and
  `smoke-summary` checks equal outcomes and the extra time per program.
  Codex round 2: the image carries the shim's helper modules and fails
  its build if one is missing; each container's cap is 8192 MB / jobs
  (an explicit cap above that is refused); smoke takes only a dev export;
  the rows record the host CadQuery used for the static tiers.
- Bilal's rulings on the two open Codex round 2 items (3 December 2026;
  second part of the dated amendment, committed before the code): every
  container of a run, the setup one included, carries the label
  `cad-spec.run` with the run's id and a hard kill limit inside it
  (`timeout`, checked at build time), and a start or a resume first
  removes every container with that label and refuses to go on if one
  stays. A new outcome, `version failure` (an AttributeError, ImportError
  or TypeError raised inside the cadquery package while the program runs),
  is not compared, is checked before any other failure and has its own
  report line, which names the cases the rule cannot see.
  Codex round 3: one controller per rows file (an OS lock on
  `<rows>.lock`, taken before any cleanup), docker calls in the cleanup
  time out into a refusal, a second sweep after the setup container, and
  the version-failure note printed under the outcome table even at zero.
  Codex round 4: the outputs are checked again under the lock, and the
  lock and the label come from the same resolved rows path.
  Bilal's ruling on the version rule (third part of the amendment, before
  the walk) replaces `version failure`: `api error (version or program)`
  (an AttributeError, TypeError, ImportError, or NameError for a cadquery
  name, raised while the program runs, wherever raised), `occt failed`
  (only an exception whose class comes from OCP) and `program failed`
  (anything else, a syntax error included). None is compared.
  Codex round 5: in a list run, code that does not parse is `program
  failed` (it was reported `refused`); `occt failed` checks the raised
  class's own module, so a program's subclass of an OCP exception is not
  one; the cadquery names include `__version__` and the other underscored
  top-level names. Codex round 6: a container run refuses an image whose
  Python minor version differs from the controller's (the static parse
  would use another grammar). `--min-free-mb N` (the walk passes 3072,
  Bilal's rule of 3 December): no new program starts, not even its start
  line, while the machine's free memory is under N MB or cannot be read;
  running programs go on and are recorded. It changes when a program
  starts, never an outcome or the cut. Codex round 7: one reading admits
  one program, and the next is asked at the earliest 5 s later, once the
  first has taken its memory; a failed reading at the start holds the gate
  like one later (only a platform with no probe is refused). Codex round 8:
  the 5 s holds even when a row finishes inside it (the row is recorded at
  once but starts nothing earlier), and an error while inspecting
  `/proc/meminfo` holds the gate instead of refusing the run.
- `Dockerfile.benchcad` (with its own `.dockerignore`: only named files
  enter the build context, never `results/`) and `scripts/benchcad_docker.py`,
  which holds the lockdown flags (no network, data read-only, 8 GB memory
  and swap cap, read-only root, capabilities dropped; on POSIX the
  caller's uid), refuses an output folder that overlaps the repository or
  the data, and prints the command unless `--execute` is given. Self-tests
  `scripts/test_benchcad_docker.py` and new cases in
  `scripts/test_answer_replay.py` and `scripts/test_benchcad_sample.py`.

### Twin fixes after the BenchCAD walk (`scripts/`; no package or scorer change; nothing re-run on BenchCAD)
- `cq_shim._prism` puts every vertex back on the profile's double
  coordinates. manifold3d's CrossSection rounds each vertex to a grid at
  most 2^-28 mm (3.7e-9 mm) per axis away, at every size; a 39.56 x 3.96 x 3.96 box
  came out 9.9e-7 mm3 small, above the 6.2e-7 tolerance (the three key
  flags of the walk). A known bias is corrected, not widened into the
  tolerance, which stays 3 E + 1e-9 x volume. A vertex that is no input
  point (crossing outlines) is refused.
- Solids that touch on a face are one solid, as in OCCT (the 14 table,
  chair and phone-stand flags: the twin's count followed the sign of a
  1e-15 rounding of the contact plane). Within one boolean result,
  components at most 1e-9 mm apart that share a face strip wider than
  1e-6 mm are joined in the call log, `Solids()`, the delivered count and
  the facet-depth refusal. Pairs 1e-9 to 1e-6 mm apart (OCCT 7.9 joins up
  to about 2e-7 mm and fills the gap), edge, point or narrower strip
  contacts (OCCT keeps a 3e-7 mm strip as two solids), and face queries on
  a joined solid are refused. Trust-check section 9.13.
- Codex review of PR #53 (round 1, five findings, all fixed): the weld
  joins only plane faces (a facet of a curved face in contact is refused);
  a join whose gap fill (OCCT adds it, overlap area x gap) exceeds 1e-10 of
  the components' volume is refused; two fuse operands at exact contact
  are checked before the fuse, so a strip at most 1e-6 mm wide that
  manifold3d would merge is refused; the delivered Euler characteristic
  is withheld when a stack object holds a joined solid; far pairs are
  skipped on their bounding boxes before the gap search.

### BenchCAD sample rule (record and `scripts/`; no package or scorer change)
- `docs/experiments/benchcad-replay-sample.md` registers the BenchCAD
  sample for the twin-fixed replay (ruling D14 as changed 2 December 2026):
  pinned dataset revision and shard hashes, licence and credit, the
  exclusion rule (Fusion 360 Gallery, DeepCAD, untraced rows; 0 of 17,900
  excluded), a seeded order of every kept program, and a stopping rule at
  3,000 compared programs, amended the same day to 3,688 so the two-sided
  95% interval can fall under 0.1% with 0 flags.
- `scripts/benchcad_sample.py` builds the order from three metadata
  columns only (never the code); self-test `scripts/test_benchcad_sample.py`.

### Twin fixes after replay run 1 (`scripts/`; no package or scorer change)
- Every twin defect listed in trust-check.md 9.11 is fixed or refused,
  each with a hand-built test that failed on run 1's code (ruling D14;
  status of every Codex finding in trust-check.md 9.12):
  - the shim's delivered solid count is a sum over stack objects, as OCCT
    counts its compound (the cause of run 1's 31 false flags);
  - a cut, `cutThruAll`, `hole` or face query on an unfused stack whose
    solids overlap or touch is refused; stacks that stand clear are kept;
  - positional picks among the unordered solids of a boolean result
    (`first`, `last`, `val`, indexing, `pop`) are refused; picks made
    through iteration are not (open, 9.12);
  - vertex deduplication uses an absolute 1e-9 mm;
  - per-operation totals include decided calls of refused programs;
  - an adjudication settles a flag only when it names that flag's id
    (program id and discrepancy text); the report prints the id.
- Codex review of PR #49 and its blind check, every finding fixed (status
  in 9.12): a boolean result, or a cut or face query on an unfused stack,
  is refused when its solids stand within twice the facet depth of the
  run's largest circle (the meshes can stand clear while the true solids
  overlap); the unordered mark survives a second `.solids()` and
  `findSolid`; worker rlimits never exceed either inherited limit; worker
  folders with read-only files are deleted, other rmtree failures no longer
  end the run, and a folder that cannot be deleted is named on stderr and
  in the report.
- Every program now runs in fresh worker processes, each with its own
  temporary folder (deleted afterwards) and a scrubbed environment (POSIX:
  own session and rlimits). The worker timeout now includes the engine
  import. This is not a sandbox; where third-party programs run is
  open for Bilal (9.12).
- Run 1 stays as recorded. The decision code changed, so run 1 is refused
  on this code and re-renders from commit 2e06c4c.


### Saved-answer replay of the dual-engine check (`scripts/`; no package or scorer change)
- New `scripts/cq_shim.py`: a manifold3d-backed stand-in for the part of
  CadQuery that plate answers use (design note 9.5). Each method mirrors
  the CadQuery 2.8 source of the same name: workplanes on faces with the
  projected origin, `rect(forConstruction=True).vertices()`, `hole`,
  `pushPoints`, `rarray`, `center`, `translate`, `box`, `circle`,
  `extrude`, `cutBlind`, `cutThruAll`, `union`, `cut`, tags, and axis
  selectors on B-rep faces rebuilt from tagged triangles. Anything else
  raises `NotSupported` (a refusal, never a pass), which model code cannot
  catch with `except Exception`.
- New `scripts/answer_replay.py`: runs each distinct saved dev and train
  program through OCCT (with every `_bool_op` call recorded) and through
  the shim at 256, 512 and 1024 segments, and compares them with the
  probe's tolerance and refusal rule (3 E + slack, refusal below ratio 2;
  a flag outranks a refusal). Per D10 the
  volume change of each paired call, the delivered volume and the solid
  counts decide; the Euler characteristic is recorded only. Per D9 it is
  log only: no verdict, reward or recorded result changes.
- Rulings L1 to L4 (trust-check.md 9.10): the held-out set is every saved
  dev and train answer, frozen before the first run in
  `docs/experiments/answer-replay-heldout.json` by git blob id with the
  blob ids of the decision code (a run refuses if any differs); test and
  replication stay sealed. A false flag needs a third truth and a blind
  review, unresolved flags are counted neither way, and the headline is a
  Clopper-Pearson interval per saved answer with per-operation counts as
  a secondary line.
- Self-tests `scripts/test_cq_shim.py` and `scripts/test_answer_replay.py`
  (hand-derived volumes, faces, selectors, the comparison rule, the
  interval, the freeze and the counting) and two CI steps.
- Result (trust-check.md 9.11): 5397 of 7010 held-out answers compared;
  31 flags, all false (a twin defect: unfused `.add` stacks counted as one
  solid); false-flag rate 0.0057, 95% interval 0.0039 to 0.0081; no real
  OCCT failure found.
- CLAUDE.md rule 2: test and replication answers are sealed for any new
  evaluation, replay, count or scan until the final honest score (ruling
  L4).

### CI: the kernel defect suite on OCCT 7.9.3 now blocks (`.github/workflows/ci.yml`)
- The `pinned-validation` step that runs `scripts/kernel_defect_suite.py`
  on the pinned OCCT 7.9.3 loses `continue-on-error`. Its stated condition
  was one recorded Linux run. Every main run since the step was added
  passed every case: 53a559c (15 of 15), 9284575 and 892009e (34 of 34),
  in 12 to 33 s. The `occt8` job stays non-blocking: its condition, a
  released CadQuery that supports OCCT 8, is not met.

### Agent notes: handoff, lessons and a notes check (`.workshop/`, `scripts/`, CLAUDE.md; no package or scorer change)
- `.workshop/NOW.md` is now the git-ignored handoff (at most 60 lines,
  rewritten every task). `.workshop/LESSONS.md` (tracked) holds one entry
  of at most 4 lines per problem: Cause, Fix and Guard.
- New `scripts/check_workshop_notes.py` with self-test
  `scripts/test_check_workshop_notes.py` and a CI step in job `test`. It
  fails on a NOW.md over 60 lines, more than 10 active traps, a trap that
  names an unknown or already guarded lesson, a lesson over 4 lines or
  without Guard, and an em dash or home-folder path in the notes.
- CLAUDE.md rule 6 (ruling L0, 1 December 2026): a loop may push its
  `loop/*` branches and open the pull request; Bilal merges; never push to
  `main`. A session budget section is added.

### Dual-engine probe: manifold3d against OCCT (`scripts/`, docs; no package or scorer change)
- New `scripts/dual_engine_probe.py` (prototype). For every boolean of
  the kernel defect suite, the operands are rebuilt in manifold3d from the
  construction parameters, never from an OCCT mesh. The same boolean runs,
  and the result is compared with OCCT's: the volume change, the solid
  and cavity counts, and the Euler characteristic. The comparison
  repeats on the delivered shape. Meshing error comes from Richardson
  extrapolation over 256, 512 and 1024 segments: agreement within
  3 E + 1e-9 x volume, refusal when the observed order is below 1 or the
  topology is not established. The rule was fixed before the first run.
  The self-test checks all 32 twins against the suite's construction
  truths.
- Result (OCCT 7.9.3 three runs, 8.0.1 once, identical): 7 of 8 wrong
  shapes caught, 6 of 8 defective calls, false flags on 0 of 24 correct
  shapes and 0 of 79 calls. It is the first check that sees occt-hunt
  case 3, by volume (-699.79 against -636.17 mm3 per hole) and by
  topology. The miss is case 1, whose volume and topology are right and
  whose shape is invalid (F4 names it). Cost per boolean: median 112 to
  119 ms at three levels, against OCCT's 7.5 to 9 ms.
- New `scripts/shim_coverage.py`: a static count (ast, no execution) of
  the CadQuery calls in the saved dev and train answers, each counted once.
  Of 5618 answers that build, 1.9% need only core operations, 97.6% need
  planar face and workplane emulation, and 0.5% need a refused one
  (fillet, chamfer, ...).
- The suite's child records two more fields per shape, `shells` and
  `euler`. They are record only; no verdict reads them, and the suite
  still gives 34 of 34. The Euler characteristic counts a face's wires
  that share a vertex as one boundary loop: two hole outlines tangent at a
  point bound one hole. The first draft counted them as two, and the blind
  review found it.
- Design note `docs/design/trust-check.md` section 9: results, cost, and
  a proposal for a scorer that has only the model's code (re-execution
  against a manifold3d-backed CadQuery shim, refusal for unsupported
  operations, never a pass). It also gives a recommendation and points
  open for a ruling. Self-tests `scripts/test_dual_engine_probe.py` and
  `scripts/test_shim_coverage.py` are added; CI installs
  `manifold3d==3.5.5` under the pinned constraints for that job.

### Kernel defect suite: hunt cases and cross-bore controls (`scripts/`, docs; no package or scorer change)
- 19 new cases in `scripts/kernel_defect_suite.py`, built by the new
  `scripts/kernel_suite_parts.py` (construction vendored read-only from
  occt-hunt commit `cfad533`). The three occt-hunt silent failures appear
  as the defective call and as the delivered part, each with a nominal
  twin: touching port chamfers, a cross drilling not opened, and bolt holes
  grazing a fillet. The correct controls are six cross-bore parts and the
  occt-hunt nominal manifold, pump housing and bracket. These cases are
  chains: every kernel call of the build is observed and classified, as the
  per-operation hooks would see it, and the delivered shape is judged.
  Truths are closed forms in plain Python (Pappus by edges, bicylinder
  quadrature checked against elliptic integrals in the self-test). The
  copied manifold3d values agree within their stated error. The three parts
  without a closed form carry occt-hunt's SDF volume, run here at a finer
  leaf (0.05 mm) with its own code, with provenance and an accuracy
  estimate. `Truth` gains `accuracy` and `source`; the public-path
  comparison keeps the numerical slack.
- `DR-KERNEL-TOL-JUMP` is relative (ruling D5, 30 November 2026). A
  boundary flip is attributed to the kernel when the call raises the
  largest stored tolerance by more than 1e-5 mm over the largest operand
  tolerance. The absolute form had flagged two correct parts, the nominal
  manifold and case 1's nominal twin, through an inherited 3.34e-5 mm
  vertex tolerance. Both now clear, and every wrong case caught before is
  still caught by the same class. The self-test pins the increase with an
  exact triplet.
- On OCCT 7.9.3 (Windows), 34 of 34 cases pass and the suite exits 0: 7
  named failures, 2 known misses, 25 correct.
  - Case 1 is named `kernel_invalid_shape`, the first trigger for that
    class.
  - Case 2 is named `kernel_tolerance_inconsistent`.
  - Case 3 is valid and boundary consistent; no class and no final-shape
    check names it.
  - Case 3 is ruled a documented known miss (ruling D6). A new verdict,
    "known miss", passes only for an unlabelled wrong result that matches
    the ruled observation (one solid, the pinned volume within the numerical
    slack); a crash or any other wrong result still fails. Every report lists
    known misses in their own section.
- Volume-bound prototype (ruling D6). For every boolean, from the volumes
  already measured, with no extra kernel work:
  - a cut removes at most the tool;
  - a common is no larger than either operand;
  - a fuse lies between the larger operand and the sum.

  The tolerance is 1e-9 x max(VA, VB), from BRepGProp's 1e-10. Results:
  0 false flags on 24 correct parts and 79 calls; 1 of 8 wrong parts caught
  (case 1, downstream of its invalid shape); case 3 not caught (margin
  +63.6 mm3). So no `kernel_volume_bound` class was added. It is the same
  check the design round found caught nothing on the sphere probes. Every
  wrong answer there is a geometrically possible volume, which necessary
  bounds cannot reject (`docs/design/trust-check.md` 8.10).
- The additivity identity is removed as a detector (ruling D7); its
  negative result is kept in design note 8.6. It caught 2 of 8, cost about
  9 ms per call, and the likely reason is a shared General Fuse split.
- New report sections: the scoring-time view (per-operation label, final
  layer, volume bounds, max tolerance and max edge tolerance), the walk of
  every call of each chain, the boundary flips with each call's tolerance
  increase, the volume bounds, and the known misses.
- `docs/design/trust-check.md` section 8 pins the evidence: the rebuilt
  cross-bore parts, which differ from the deleted probe parts, and rulings
  D5 to D8.
- The smallest coaxial counterbore step R9 resolves lies between 4e-7 and
  5e-7 mm deep.
  Steps of 1.5e-7 and 2e-7 mm can score full reward under 0.5.0; the
  scorer is unchanged.
- Ruling D8 makes that resolution cad-spec's floor and adds CLAUDE.md
  rule 9: generators never produce a feature smaller than 1e-6 mm. Today
  they use 0.5 mm steps.
- Self-test: hand and elliptic-integral checks of every new closed form,
  closed form against copied truth, the chain classifier and verdicts, the
  relative tolerance rule and the volume bounds (exact triplets), the
  known-miss verdict (pinned to the ruled observation), crash and null handling of chains, and every builder
  run end to end in child processes on its correct configuration (about
  20 s).
- Review rounds (Codex and blind-checker, design note 8.9):
  - the shell is observed at the call that builds it;
  - a null result ends a chain as `kernel_null_result`;
  - completed calls survive a later crash;
  - an earlier path mismatch is not hidden by a later not-done call;
  - the SDF truths were re-paired.
  - on Windows a child silences hard-error dialogs (`SetErrorMode`), so a
    crashing case can no longer block on a popup under the Codex sandbox
    account; exit codes are unchanged.
  - OCP 8 binds `TopoDS.Edge`/`TopoDS.Face` (no `_s` statics): the vendored
    edge and face helpers use whichever exists, so the pump and bracket
    build on OCCT 8.0.1. Both kernels give 34 of 34 with identical
    verdicts, volumes and tolerances (design note 8.11).

### Kernel defect suite (`scripts/`, CI only; no package or scorer change)
- `scripts/kernel_defect_suite.py`: PR 1 of `docs/design/trust-check.md`
  section 7. Each case asks whether OCCT gives the correct result or a named
  kernel failure (`kernel_crash`, `kernel_empty_result`,
  `kernel_tolerance_inconsistent`, ...). The third outcome, a wrong result
  with no label, fails the suite, and so does a kernel label on a correct
  result. Every kernel case is paired with a correct look-alike that shows
  the same symptom: the 1e-4 sphere cut with the correct empty cylinder cut,
  the sphere common and fuse with the correct but boundary-inconsistent
  CQ-editor #270 part, and the #270 fillet r 3 crash with a process that dies
  outside any kernel call. The near-equal cylinders, the 0.01 degree tilted
  boxes (including the correct 4-solid cut) and a disjoint fuse are correct
  controls. Each case runs in its own process, so a crash ends only that
  case. Truth comes from closed forms and polygon clipping in plain Python,
  never from OCCT. The classifier is a reference implementation inside the
  script; nothing in the scorer uses it yet.
- Operands are described before the build, because `Build()` raises their
  stored tolerances in place (seen on the sphere cut: 1e-7 to 5e-5 mm). The
  warning re-run and a second run through the public CadQuery API (the
  scorer's path) use copies taken before the build, and a disagreement
  between that path and the direct kernel call fails the case ("path
  mismatch"). Only `StdFail_NotDone` counts as the kernel's honest "not
  done"; any other exception is a harness error. A child killed from
  outside (SIGKILL, TerminateProcess) is a harness error, not a kernel
  crash. The #270 fillet r 3 is infeasible by construction (ruling D4,
  30 November 2026: a 3 mm fillet cannot fit the 3 mm land between slots).
  The kernel's own not-done (`StdFail_NotDone`) is its correct outcome, a
  crash inside the fillet is `kernel_crash`, any returned shape is
  `kernel_invalid_shape` (never judged by volume), and any other exception
  is a harness error until it has been seen and ruled on.
- The report is a markdown table (case, truth, OCCT result, whether OCCT
  said done, verdict) plus the raw observations. It is written to a new
  temporary folder by default, or to `--out FILE`. On Windows, all 15 cases
  pass on OCCT 7.9.3 and on OCCT 8.0.1 (throwaway venv, CadQuery master
  d10fbbb; the 8.0.1 run predates the second fix round, whose child changes
  were rerun on 7.9.3 only): three named failures for the spheres,
  `kernel_crash` for the fillet, and correct, unlabelled results for every
  look-alike and control. The observations match the design note appendix
  (88 fields on 7.9.3, 22 on 8.0.1). Two last-digit differences are
  explained. The `fuse_disjoint` volume is 2000.0000000000005 here and
  1999.9999999999995 in the appendix: same boxes, but the appendix probe
  used `Shape.Volume()`, not `BRepGProp` at 1e-10. Three truth values differ
  by at most 2.6e-13 mm3: `sph_cut`, because the suite uses a form without
  cancellation, and `tilt_cut` and `cyl_fuse` by rounding order. The suite
  itself is not yet run on Linux; the self-test passed on Linux (WSL Ubuntu
  24.04, Python 3.12.3).
- `DR-KERNEL-TOL-JUMP`: kept at 1e-5 mm, provisional until PR 2's replay
  of saved answers (ruling D3, 30 November 2026); no score depends on it.
  The self-test pins the comparison (strictly above: just under and at are
  not flagged, just over is). Only two data points exist (9.0e-7 mm on a
  correct part, 9.17e-5 mm on the wrong sphere results). Rulings D3 and D4
  are recorded in `docs/design/trust-check.md` section 2.3.
- Self-test `scripts/test_kernel_defect_suite.py` (synthetic data: every
  closed form against a second derivation, every classifier rule, every
  verdict, a real crash in a child process, the output paths). CI: the
  self-test runs in the `test` matrix (Ubuntu and Windows) and in
  `pinned-validation`; the suite on OCCT 7.9.3 runs in `pinned-validation`
  with `continue-on-error` until one Linux run is recorded.
- Reviewed by codex and a blind checker
  (`.workshop/reviews/codex-defect-suite.md`,
  `.workshop/reviews/blind-defect-suite.md`), and the fix round and rulings
  by a second blind check (`.workshop/reviews/blind-delta-defect-suite.md`);
  findings and their triage are in those files.

### OCCT 8 CI lane (`.github/workflows/ci.yml`, non-blocking)
- New job `occt8` (PR 5 of the design note): Ubuntu, Python 3.12,
  `cadquery-ocp==8.0.1.1.0` and CadQuery master pinned to commit
  d10fbbb6cb63020845a86107dd2b88279c06534b. It asserts that OCP 8.0.1 is
  really installed, then runs the kernel defect suite only. It uses
  `continue-on-error` until a released CadQuery supports OCCT 8. Package pins
  do not change.

## 0.6.1 (2026-12-05)

Release `v0.6.1`. Package 0.6.1; the scorer is unchanged at 0.5.0, and 0.4.0
stays selectable. No recorded verdict, reward or diagnostic changes. It makes
the verifiers v1 taskset load under verifiers 0.5.0 as well as 0.4.1.

### Release
- Approved by the owner on 5 December 2026 as a package release on its own
  (CLAUDE.md rule 5; `.workshop/DECISIONS.md` D18). verifiers 0.5.0, the
  version a fresh install now gets, refuses a `Taskset` subclass that
  overrides `__init__`: `import cad_spec.v1` failed with "CadSpecTaskset must
  not override Taskset.__init__; implement load() instead".
- Only `cad_spec/v1.py` changes: the fail-fast scorer check (`require_cadquery`)
  moves from `CadSpecTaskset.__init__` to `__new__`. It still runs once per
  construction and still raises `ScorerUnavailableError` before any rollout;
  copies made by the taskset's views skip it, as before. Scoring, prompts and
  task order are untouched.
- Tests: `test_taskset_keeps_the_verifiers_05_contract` (no `__init__` of its
  own, one check per construction, none for a view) and the keyword form in the
  fail-fast test. CI gains a Linux lane on verifiers 0.4.1 next to the newest.

## 0.6.0 (2026-11-28)

Release `v0.6.0`. Package 0.6.0; the scorer is unchanged at 0.5.0, and 0.4.0
stays selectable. No recorded verdict changes. It ships the L5 M1
observation map (merged and audited since 0.5.0), retry-once on a fresh
scorer worker, and verifiers 0.4 support.

### Release
- L5 M1 ships together with verifiers 0.4 support, as ruled by the owner on
  27 November 2026. Since 0.5.0, `cad_spec/l5/`, the strict measurement in
  `measure.py` and `rubric.py` (the form check extracted as `form_verdict`,
  no verdict change) have changed. No scorer version and no recorded
  verdict changes. The observation map is at version 2
  (`OBSERVATION_VERSION`): `centered`, two refusals and the check that D is
  one number changed after version 1, so the same part can observe
  differently, and M2 items will record the version they were compiled
  against. Version 1 was never released.
- Reviewed before tagging by codex and a blind checker
  (`.workshop/reviews/codex-v060.md`, `.workshop/reviews/blind-v060.md`),
  and the fix round by a second blind check
  (`.workshop/reviews/blind-delta-v060.md`, verdict OK).
  Fixed from their findings: the v1 build cache was shared between
  concurrent rollouts of one task; `from cad_spec import *` failed on
  Windows; the v1 adapter read the stripped reply instead of the v0
  completion text; the v1 taskset had no fail-fast check; the retry tests
  could not see a missing worker restart.

### Retry once on a fresh scorer worker (`measure.py`, no scorer change)
- An answer whose run ends with a scorer-side fault (`worker fault:`,
  `scorer worker died`, `isolated scorer failed`) is run once more on a
  fresh worker, in reuse and fork mode. If the second run fails too, its
  error text is kept unchanged and the reward stays 0. Model failures
  (`execution failed ...`, budget overruns, the memory budget, no solid)
  are never rerun. Cause: the rare Windows `worker fault: MemoryError` came
  from system commit exhaustion during pagefile growth, not from the answer
  (diagnosis of 27 November 2026). No scorer version change and no recorded
  verdict change: none of the 183 files under `results/` contains one of
  these labels.
- Model code can provoke these labels on purpose (a property that raises, a
  killed process). That buys one rerun, judged on its own result like any
  run, so the cost is at most two runs per answer.
- Defect suite first (`tests/test_measure.py`, section 0.6.0): model code
  that counts its own runs in a file faults on the first run and builds on
  the second. It failed before the fix in reuse mode (Windows, Linux) and
  fork mode (Linux), and passes after it. Model failures and budget
  overruns are pinned to exactly one run; the fork memory-bomb tests still
  pass.
- Not covered, because these are not fault labels: under commit pressure,
  OCCT once returned a null shape that the scorer reported as a model
  failure (candidate for a future OCCT failure map); a MemoryError raised
  inside the model's exec is reported as `execution failed [raised in ...]`;
  in fork mode, a MemoryError on the trusted measuring side is reported as
  `result geometry could not be measured`. All three still blame the model.

### verifiers 0.4 support (new `cad_spec/v1.py`, no scorer change)
- verifiers 0.4 did not move `Rubric`: it removed the whole v0 API
  (`verifiers.legacy`: `Rubric`, `SingleTurnEnv`, `Environment`) that
  `environment.py` uses. Only the v1 stack remains. `cad_spec.v1` is a v1
  taskset (`CadSpecTaskset`, `CadSpecTask`, and `CadSpecHarness`, plain chat
  that runs no code), found by verifiers under the taskset id `cad-spec`
  through lazy exports in `cad_spec.__all__`; `import cad_spec` still needs
  only CadQuery. Every reward and diagnostic is the v0 function
  (`environment.reward_functions`, shared by both paths), called on the same
  completion text (the model messages flattened as v0 does, unstripped), one
  build per rollout also when rollouts of one task are scored concurrently,
  and the rows are the v0 prompts in the same order. Like `load_environment`,
  the taskset refuses to load when the scorer cannot run.
  Knobs: `tier`, `split`, `hints` on the taskset; `reward`, `diagnostics`
  (v0 `metrics`, a name verifiers already uses) and `scorer_version` on the
  task.
- Under verifiers 0.4 and later, `load_environment` raises an ImportError
  that names the v1 taskset, instead of an AttributeError on `vf.Rubric`.
  The 0.3.x path is unchanged. `pyproject.toml` keeps verifiers unpinned.
- verifiers.v1 imports `fcntl`, so the v1 taskset cannot run on Windows. It
  was tested on Linux; macOS is untested.
- Tests: `tests/test_v1.py` scores hand-built traces offline (no model call)
  and requires every signal to equal the v0 function's on the raw completion,
  an unfenced indented answer included. v0-only tests carry
  a `v0_api` marker and skip under 0.4. CI: the pinned lane (0.3.1, which
  ships v1 too) also runs the v1 tests on Linux; a new lane installs the
  newest verifiers, must run the v1 tests on Linux (3.11, 3.12) and checks
  on Windows that the package and the scorer stay importable.
- Not verified: whether `prime env push` classifies a package that exports
  a v1 taskset differently. That needs a push.

### Agent working notes (no code or scoring change)
- **`.workshop/`** (agent-workshop plugin, no code or scoring change): `NOW.md`, six confirmed promises in `PROMISES.md`, and `checks.json` (ruff on each edited file; ruff plus a fast pytest subset, 26 to 28 s, at the end of each turn). `CLAUDE.md` state updated to 26 November 2026.

### Metrology research and expert skills (no code or scoring change)
- **`research/`**: reasoning extracted from eleven metrology sources (Forbes,
  NPL; Phillips, NIST; Krystek, PTB; TraCIM): corpus index with provenance,
  principle registry P01 to P44 and knowledge graph, gap analysis against
  cad-spec, glossary, failure patterns FP01 to FP27, Expert Decision Records
  EDR-001 to EDR-009 (all proposed), priorities and an architecture review.
- **`.claude/skills/cad-spec-*`**: eight project skills (router,
  specification constraints, geometric observation, geometric fitting,
  datum and GD&T reasoning, uncertainty and error, conformity decision,
  numerical validation with an artefact ladder).
- **`CLAUDE.md`**: agents read the router skill and state the skills
  consulted before work that measures, compares or decides.

### L5 v1, milestone M1: observation map (no scoring change)
- **Governing design** for the next tier, region-graded change orders:
  `docs/design/L5-region-graded-change-orders-v1.0.md`, with the kickoff
  amendments and the milestone record in `docs/design/L5-amendments.md`.
- **`cad_spec.l5.observation`**: maps a strictly measured solid to the
  contract variables L, W, T, n, D, mx, my, px, py and the booleans
  rectangular, centered, symmetric, with one of four verdicts: `ok`,
  `form_violation`, `out_of_scope`, `not_single_solid`. Measurable does not
  mean acceptable: a filleted plate is measured and fails the form. A
  variable that would be a guess (stepped hole, any tilted hole, two
  diameters, a feature under 0.01 mm) is refused, not approximated. Only
  `ok` lets a contract be evaluated.
- **One form check.** R9 of scorer 0.5.0 is now the function
  `rubric.form_verdict`, used by the scorer and by the map. No verdict
  changes: frozen suite 0 of 1,646 and 0 of 720, 81 and 37 hand-labelled
  cases, 961 saved answers replayed.
- **Strict measurement** gains scope information the scorer does not read:
  every concave Z cylinder unrounded, the smallest cylindrical face, and the
  count of concave cylinders not exactly along Z. The legacy measurement is
  untouched.
- **External review before merge** (`audit/l5-m1-audit.md`): five required
  changes, all made. A hole tilted by 1e-8 rad was `ok` with a margin wrong
  by 2e-8 mm; a 1e-6 mm radius step and a 1e-8 mm diameter difference were
  not refused; a 0.2 micron cross bore was missed; a failed scope scan
  raised instead of refusing. A final local verification
  (`audit/l5-m1-v3-audit.md`) found one more: the tilt limit was applied to
  the X and Y components separately. It is now on the angle.
- **Fourth review** (`audit/l5-m1-v4-audit.md`, 27 November 2026), after
  which M1 counts as audited. One hole cut as two stacked halves was `ok`
  with n = 3 when the halves sat on either side of the measurement's
  rounding key, and `ok` with an mx wrong by 8e-8 mm when they sat 8e-8 mm
  apart on one side; a hole whose faces disagree on its axis by more than
  0.5e-9 mm, or fall into two hole groups, is now `out_of_scope`, so px and
  py stay within 1e-9 mm whichever faces are read. The check that D is one
  number compares every face of the through holes: comparing one face per
  hole gave `ok` with a D 1.8e-9 mm from another hole's face. `centered`
  uses the straight-line distance from the mean hole centre to the plate
  centre. The diagonal tilt limit stays 1e-12 rad and is now bracketed by
  a case refused at 1.05e-12 rad. Deferred: the scope-scan probe point
  (M3) and two scorer-path defects that fail closed (next scorer
  version).
- **Gate:** `scripts/test_l5_observation.py`, 77 hand-built cases, in CI.
  It writes `results/l5/m1-observation-suite.md`, which is generated and
  rewritten in place (the one file named in the exceptions to CLAUDE.md
  rules 3 and 8). Every `ok` case states every variable, and the exact boundary
  of each rule is pinned (tilt, nested cylinders, supported size, equal
  diameters, centred pattern, one axis per hole).
- One deviation from the design note, approved by the owner on 27 November 2026: an extra pocket
  or slot is a `form_violation`, not `out_of_scope`.

## 0.5.0 (2026-10-05)

Release `v0.5.0`. It contains scorer 0.5.0 and everything recorded since
0.4.5: training run 1, its replication, the bridge check, the L4 parser
baseline and the external audits. The story in one document:
[`docs/REPORT.md`](docs/REPORT.md).

### Release
- `docs/REPORT.md`: what was built, what was measured, what it showed and
  what it does not show, with every number linked to its evidence.
- README: a one-minute results table at the top; the claims table moved
  under its own heading, unchanged.
- No code change in the release commit. The Prime Hub copy is still 0.4.5.

### Scorer 0.5.0: a strict part contract (package 0.5.0)
- **Contract:** a correct part is one rectangular plate with exactly four
  through holes and nothing else. Tolerances are 0.1 mm on every dimension,
  position, margin, datum and diameter (0.5 mm and 0.2 mm before): specs sit
  on a 0.5 mm grid and hole centres on a 0.25 mm grid, so 0.5 mm accepted an
  error of one grid step.
- **New check R9, no other features.** Every face of the part must be one
  of the six planes of its own envelope or one of its recognised bores. Only
  surfaces stored as a plane or a cylinder count, each judged where it lies
  across the part; a bore has one distance budget for axis and radius; the
  edges must lie on the faces with every tolerance forced to the form
  tolerance. That tolerance is the kernel's resolution, 1e-7 mm, stated as
  a numerical equivalence. A volume comparison with the ideal part (0.001
  mm3 outside a 0.005 mm band) runs as a second look and can only add a
  failure. Dimensional values are compared unrounded, with 1e-9 mm of slack
  (the form check adds none). The hole
  pattern is matched one hole per position. Ten requirements.
- **Three external audit rounds broke three drafts before merge** (5 October
  2026; `audit/scorer-0.5-audit.md`, `scorer-0.5-v2-audit.md`,
  `scorer-0.5-v3-audit.md`). Draft 1 judged R9 by a volume inside a 0.005 mm
  band: a 5 micron pocket over 50 x 50 mm, a boss absorbed by the envelope,
  a 13 micron through slot and a 10 micron chamfer scored 1.0; rounding let
  0.100049 mm pass a 0.1 mm tolerance; two environments in one process
  shared a scorer version; the legacy scorer paid for the new work. Draft 2
  checked the form but trusted the kernel's approximate recovery of spline
  surfaces (a spline with a 1 mm bump passed as a plane) and compared a
  plane's stored origin (a pocket floor stored 9.8 km away passed). Draft 3
  looked at faces only: an ordinary CadQuery cut 1.2e-6 mm deep at a bore
  mouth came back as nominal faces joined by an edge lying off both, and
  passed; bores tilted on the diagonal passed two separate X and Y
  allowances. All are fixed and pinned as the `AUDIT_`, `AUDIT3_` and
  `AUDIT4_` cases of `scripts/test_rubric_050.py`. Scorer 0.5.0 had not
  recorded any result.
- **A fourth round verified the result** (`audit/scorer-0.5-v4-audit.md`):
  473 earlier parts rerun on Windows, no wrong part at full credit, no
  correct non-spline part rejected, 180 further correct plates passed, 3,161
  legacy answers identical to `main`. The edge check adds about 10% to the
  time per answer. Recommendation: merge.
- **Worker recovery.** After an answer crashed the kernel, the following
  answers could fail with "scorer pipe broke" and score 0. A lost worker is
  now replaced and the answer retried once; if that fails it is reported as
  a scorer fault, not as a model failure. This is shared by both scorer
  versions; it changes no geometry and no tolerance.
- **Why:** the external audit of 3 October 2026 found a saved development
  answer with four notches through its edges that 0.4.0 scored 1.0. It is
  now a pinned case (`scripts/test_rubric_050.py`).
- **Order of work:** the defect suite was committed first
  (`scripts/validate_scorer.py`, suite 0.5.0, stating the contract itself),
  and run against the unchanged scorer: 0.4.0 gives full credit to 1,320 of
  the 1,646 parts that are wrong under the strict contract. Scorer 0.5.0
  then, in its final form: 0 false full credit, 0 false rejection on 720
  correct parts. These are counts on the suite's cases, not a proof that no
  wrong part can pass.
- **Nothing recorded changes.** Scorer 0.4.0 stays selectable
  (`score(..., version="0.4.0")`, `load_environment(scorer_version="0.4.0")`)
  and replay scores each file under the version it records: the 961 saved
  evaluation answers replay with 0 mismatches and the verdict files are
  byte-identical. The legacy scorer uses the legacy measurement, with none
  of the new work.
- **Sensitivity, descriptive only:** both evaluations re-scored under 0.5.0,
  on each of the four states of the scorer (three drafts, then the final
  one), with the same outcome each time. Six verdicts change (five base, one adapter,
  hole centres off by 0.25 or 0.5 mm); L2 + L4 gain +41.7 and +40.8 points.
- The leaderboard, the hint experiment and both training evaluations remain
  scorer 0.4.0 results. The Prime Hub copy is still 0.4.5.
- Corner fillets and a shallow pocket, which 0.4.0 accepted on purpose, now
  fail R9: nobody asked for them. A correct plate converted to NURBS
  surfaces still scores 0, as under 0.4.0: a deliberate false rejection.
- Analysis scripts (`replay_eval`, `failure_modes`, `label_check`,
  `verify_hub`) require the scorer version recorded in each file.

### L4 change-order parser baseline (4 October 2026)
- New deterministic provider `parser-edit` (`scripts/run_baseline.py`):
  reads rev A's box, hole rectangle and diameter from the prompt's code,
  recovers the edge margin on both axes, applies the listed changes in
  order and recomputes both pitches. It reads the prompt only, never the
  spec. A prompt it cannot read exactly gets a prose answer with no code;
  non-L4 prompts get the parser-derive fallback.
- Developed on train and dev, frozen at b339d45, then run once on each
  split. L4 all-pass: train 200/200, dev 30/30, test 60/60, replication
  60/60. Appended to `results/baselines-deterministic.md` (the existing
  table is unchanged); run files in `results/runs/`.
- `scripts/test_parser_edit.py` (synthetic one- and two-change orders,
  refusals, fallback) runs in CI.
- README L4 caveat states these numbers; ROADMAP item 2 marked done.

### Replication 1: corrections after an external audit (3 October 2026)
- `audit/state-and-roadmap-audit.md` reproduced R1 to R4 with its own code
  and found no numerical error. Corrections appended to the Result section
  (original text kept): hash labels (the quoted digests were CRLF, not LF),
  the geometry check is a second implementation and not a stricter scorer,
  "the estimates agree" means the registered rule only, deployment fee
  "none observed", billing explained by rounding to the nearest $0.0001 per
  response, the visible progress line was a breach of the no-peeking rule.
- The three answer files are stored with LF like every other result file
  (they had been committed as written on Windows).
- `audit/replication1_geometry_check.py` now compares each answer with the
  ideal part: 800 of 806 passing answers are nominal within 0.001 mm3; the
  six others are the offset passes; no failing answer is nominal.
- **Known scorer limit recorded:** scorer 0.4.0 gives full credit to a saved
  development answer with four extra edge cuts (1.6% of material missing,
  under the 3% tolerance of R6). No passing evaluation answer is affected.
- README: stale "no training run is published" row fixed, exact-geometry
  and consistency statements scoped, execution modes named, L4 parser
  result of the audit cited. ROADMAP: status and the order of work accepted
  from the audit.
- Audit addendum (`audit/a7-addendum.md`): full reading of 28 adapter
  answers. No exploitation in the sample; the adapter recovers the margin
  and recomputes both pitches where the base keeps the old hole rectangle;
  the two truncated L3 answers start from a "four holes in a line"
  misreading.

- **R1 REPLICATED:** L2 + L4 60.0% to 99.2%, +39.2 points [+31.7, +46.7] on
  the 60-spec replication split. **R3 CONSISTENT** with the original +40.0
  (difference -0.8 [-11.7, +10.0]). R4: 119 of 120 specs pooled, lower bound
  95.4%. No regression on L1 or L3.
- Three adapter failures: two L3 answers cut at 2,048 tokens on tasks the
  base passes (the first worsened pairs), and one L4 two-change order
  (width and edge margin) solved wrongly.
- Billed $0.1271 of the $1.00 ceiling. Deployment fee measured: none. One
  failed deployment attempt, retried, at no cost.
- Checks after the result: verdict reproduces on Linux; replay 0 mismatches
  over 481 answers (now in CI); second-implementation geometry check
  (`audit/replication1_geometry_check.py`) over 960 answers; six passes
  with a hole centre off by 0.25 or 0.5 mm, verdicts unchanged without
  them (+40.8 and +41.7).
- Greedy decoding on the base route is not reproducible across days (one
  task answered twice, different text, both pass).

### Replication 1: Amendment 1 (3 October 2026)
- The base run was interrupted by the operator after 1 of 240 answers
  ($0.00032) for scheduling, before the adapter was deployed and before any
  analysis. The partial file is kept and not used; the base run is made
  again to `base-rep-run2.jsonl` with the registered command. Nothing else
  changes.

### Replication 1: pre-registration (no model answer yet)
- `docs/experiments/replication-1.md`: registered plan to evaluate the frozen
  run 1 adapter and the base model on 60 fresh specs, same protocol. R1
  (primary): replicated if the L2 + L4 gain has a 95% lower bound above 0 and
  a point estimate of at least +10 points. R3 compares its size with the
  original; R4 pools both splits for the ceiling. Ceiling $1.00, with the
  deployment fee measured this time.
- `scripts/replication_split.py`: the replication split (seed 20261003, 60
  specs, disjoint from train, dev and the used test split, fingerprint
  `01ac4bde...7bc14bdd`). Kept out of the package so the 0.4.5 wheel is
  unchanged. Reference answers pass 240 of 240; the unedited rev A passes 0
  of 60 on L4.
- `scripts/run_baseline.py`: `--split replication` with
  `--unlock-replication`; replication prompts use the held-out L3 wording.
- `scripts/compare_replication.py` (reuses the frozen run 1 test and
  conformity rules) and `scripts/test_compare_replication.py`; CI runs the
  self-test and the solvability check.
- `scripts/replay_eval.py` accepts replication answers.

### Training run 1: serving-route bridge check
- Free post hoc check, rule registered in the pre-registration before the
  step-1 rewards were read: all-pass rate of the untrained model inside the
  training stack (step 1 of the archived metrics) against the base route at
  matched sampling settings (screening, temperature 0.7, 8 samples).
- **Verdict BRIDGED:** L4 28.4% (25 of 88) against 42.9%, inside the 95%
  predictive interval [18.2%, 69.3%]; smoke run 32.3%; pooled 30.4%. A
  stack that serves the same weights better is not supported as the
  explanation of the L4 gain.
- Recorded as unexplained: L2 is 59.1% against 68.8% in both runs, one answer
  below its interval, in the non-inflating direction. The two runs very
  likely share their first prompts. The adapter route is still not attested;
  the claim is unchanged.
- `scripts/bridge_check.py` (frozen, refuses mismatched settings),
  `scripts/test_bridge_check.py`; CI runs the self-test and checks that the
  committed result reproduces.

### Training run 1: Linux replay and portable hashes
- `scripts/replay_eval.py`: re-scores saved evaluation files and compares
  every reward and check. Run 1 on Linux, `fork` sandbox: 0 mismatches over
  480 answers (`results/training/run1/linux-replay.json`). CI replays both
  files on every push.
- `scripts/verify_manifest.py`: verifies snapshot manifests on any OS. The
  existing manifests hashed CRLF working copies on Windows while Git stores
  LF; all 54 entries verify in their CRLF form. CI runs it.
- `capture_run.py` and `archive_run_payload.py` now write LF on every OS, so
  new hashes match the repository bytes.
- Pre-registration: dated addendum with both hash forms of the evaluation
  files.

### Training run 1: result (step 6)
- Registered evaluation, run once: base Qwen3.5-9B vs the 38-step adapter on
  the locked 60-spec test split, greedy, cheat-sheet in both. **H1
  confirmed:** L2 + L4 all-pass 60% to 100%, +40 points [+32.5, +47.5]; L4
  36.7% to 100%; no regression on L1 or L3. Evaluation cost about $0.12.
- Independent integrity audit (`audit/run1-result-integrity.md`): verdict
  and all 480 scores reproduce; no reward hacking or leakage found; passing
  parts verified by an independent geometry check; caveats on serving
  routes, a single run and the ceiling.
- Result, limits and claim in `docs/experiments/training-run-1.md`; README
  section "Can training fix the reasoning?".

### Training run 1: cost audit
- `audit/run1-cost-report.md`: independent audit of the run's cost. Main
  cause: refilling batches after flat (mostly all-solved) groups were
  dropped, the trained share of generated answers falling from 63% (smoke)
  to 9% (steps 33 to 38), compounded by longer answers. About $7.01 of the
  $13.87 went to discarded generation. Billed inference was 15 to 27% below
  list price, unexplained. Guardrails in `audit/guardrails-proposed.patch`
  are proposed, not applied.
- `results/training/run1/smoke-acceptance.md`: dated correction (the
  "realized mix of trained groups" figures were the generated mix; the
  archived requests also differ by run name). Original text kept.
- `scripts/capture_run.py --retry-steps`: re-fetches failed distributions
  into a new dated folder with its own manifest; original captures,
  failures included, are never modified.

### Training run 1: stopped at step 38 on cost (Amendment 5)
- Run `mk9qcuq2dsckzrf68gycyqls` completed 38 of 104 steps before being
  stopped: cost per step rose from $0.13 to about $0.68 as most generated
  answers were dropped by the zero-advantage filter (inference 73% of the
  $13.87 bill). Total spend $14.56, within the $15 ceiling.
- Its end-of-run adapter `xfisiyo5vlhn0ys65sf4uad7` (state at the stop,
  step 38) is the one evaluated, as registered.
- `scripts/capture_run.py` fetches distributions only for steps the run
  reached (from its metrics), instead of every step up to `max_steps`.

### Training run 1: smoke test passed (step 5)
- Smoke run `k3rwpbbk5sio4936onuai7ok` on cad-spec 0.4.5: 5 steps, no
  scoring errors, rewards 0 and 1 at every step, $0.13208 per step (recorded
  charges). Evidence in `results/training/run1/smoke-acceptance.md`, with
  hashed snapshots in `results/training/run1/snapshots/`.
- `scripts/capture_run.py` (dated, hashed snapshots of a run's records) and
  `scripts/archive_run_payload.py` (the exact create request the Prime CLI
  builds, recorded with every network write blocked; self-test
  `scripts/test_archive_payload.py`). Archived requests for the smoke and
  training configs.
- Run length by the registered rule: `max_steps = 104` in
  `configs/rl/cad-spec-9b.toml` (pre-registration, Amendment 4).
- 0.4.5 published as legacy v0: wheel SHA-256
  `9ceb772c19a985718cea3a6247ebae85dc3d4792601fda7b005229c5aced3569`, served
  wheel identical, verify_hub 200/200 IDENTICAL.

### Training run 1 registered (step 4)
- `docs/experiments/training-run-1.md`: the claim (greedy all-pass on L2 +
  L4, adapter vs base, both with the cheat-sheet, locked test split), the
  +10-point worthwhile gain and its simulated power (84%), regression checks
  on L1 and L3, the $15 ceiling and the rule that sets the run length from
  the smoke test.
- `configs/rl/cad-spec-9b.toml` and `cad-spec-9b-smoke.toml`: Qwen3.5-9B,
  `bazzouzi/cad-spec@0.4.2`, binary reward, cheat-sheet, temperature 0.7,
  2,048 tokens, thinking off, L4/L2-weighted mix, zero-advantage filter.
  Validated against the Prime CLI 0.8.0 config schema; every `args` block
  loads in cad-spec.
- `scripts/compare_training.py`: the registered analysis, refusing any run
  that departs from its registration. Self-test
  `scripts/test_compare_training.py` in CI.

## 0.4.5: CadQuery on the Hosted Training image

Checks, gates, rewards, prompts and splits identical to 0.4.4; scorer 0.4.0.

- The third smoke test scored every rollout 0: the training image has no
  `libGL.so.1`, which OpenCascade's OCP links at load time (with
  `libX11.so.6`; also true of the headless novtk build), so CadQuery could
  not import. cad-spec raised `ScorerUnavailableError`, and the hosted
  verifiers turned it into a 0.0 reward.
- Vendored fallback: `cad_spec/_vendor/linux_x86_64/` ships the Ubuntu 20.04
  builds of libGL, libGLX, libGLdispatch (glvnd 1.3.2), libX11 (1.6.9),
  libxcb, libXau, libXdmcp and libbsd (2.9 MB, glibc 2.26 at most), with
  `SOURCES.md` (package versions, archive URLs, SHA-256 of each .deb and
  file) and each package's copyright file. `measure._ensure_gl_libraries`
  loads them before CadQuery only when the system has none, as a complete
  set by path, never mixed with system copies; the result
  (`system`, `vendored`, `missing`, `not-linux`) appears in the scorer's
  error message.
- Fail fast: `load_environment` calls `require_cadquery()`, so an
  environment whose scorer cannot run fails at load instead of scoring 0.
- `tests/test_gl_fallback.py`: manifest hashes, loading the vendored set in a
  fresh process, the glibc bound, fallback-only behaviour, fail-fast at load.
  The GL-less condition itself (system libraries hidden, root required) was
  run by hand: the exact hosted error without the fallback, reward 1.0 with
  the installed wheel.
- `scripts/gl_fallback_check.py`: the gate before a smoke test (GL source,
  fail-fast cost, reference / known L4 failure / full rollout through
  verifiers, 1 to 64 concurrent screening answers matching their recorded
  rewards). Results in `results/training/gl-fallback/`; CI runs it with the
  system libraries and with them hidden.
- Provenance of the vendored files verified from Ubuntu's signed `Release`
  files (`SOURCES.md`).
- Training configs pin `bazzouzi/cad-spec@0.4.5` (Amendment 3).

## 0.4.4: rollout input for Hosted Training

Prompts, answers, splits, scorer (0.4.0) and rewards identical to 0.4.3.

- Dataset rows no longer carry a top-level `"task": "cad-spec-<tier>"`
  string. The second smoke test of training run 1 rejected every rollout:
  verifiers' legacy path decodes a string `task` as a JSON task payload
  ("Plain string task routes are no longer supported"). The tier stays in
  `info`.
- `tests/test_rollout_path.py`: rollouts through verifiers itself
  (`env.init_state`, then the rubric) with a stand-in client. The reference
  scores 1.0 in both reward modes; the L4 failure (new plate, old pitch)
  scores 0 binary and 7/9 continuous. All seven tests fail on 0.4.3.
- Training configs pin `bazzouzi/cad-spec@0.4.4` (Amendment 2).
- Published as legacy v0: wheel SHA-256
  `49737212123f9e341ae69bba81a1f8aeec7d4cdffe0bc07f49fc7aa92520144f`, served
  wheel identical, verify_hub 200/200 IDENTICAL.

## 0.4.3: packaging for Hosted Training

Code, scorer (0.4.0), prompts, splits and rewards identical to 0.4.2.

- `verifiers` is declared without a version (was `>=0.3.0,<0.4`), like
  Prime's own legacy example environments; `datasets>=2` (was `<6` too).
  The first smoke test of training run 1 crashed at environment startup:
  the range made pip replace Hosted Training's own verifiers, which pulled
  `prime-sandboxes` 0.4.0, and that release refuses to run next to the
  image's `connect-python`. The same floor made `prime env push` label this
  v0 package as v1 (Prime CLI `classify_runtime_from_metadata`: v1 for a
  floor >= 0.2.0); it is now classified legacy v0, which it is.
- Reproducible local installs keep `pip install -c constraints.txt`
  (`verifiers==0.3.1`); CI is unchanged.
- `tests/test_packaging.py` pins these rules.
- Training configs pin `bazzouzi/cad-spec@0.4.3` (pre-registration,
  Amendment 1).
- Published as legacy v0: wheel SHA-256
  `b65ae73ec948ffb0e92ba590f44977d86f115b61c67607fdbe4356b1e205107c`, served
  wheel identical, verify_hub 200/200 IDENTICAL.

## 0.4.2: binary training reward

Scorer unchanged (`SCORER_VERSION` 0.4.0): every published score keeps its
meaning, and the default environment is identical to 0.4.1.

### Environment
- `load_environment(reward="binary")`: trains on `all_pass_reward`, 1.0 only
  when all nine requirements are met (gates passed), else 0.0. Same build,
  same checks. With metrics on, the continuous `spec_reward` is logged at
  zero weight. `reward="continuous"` (default) is the 0.4.1 rubric exactly;
  any other value is refused.
- Why: prime-rl's GRPO advantage is reward minus the group mean, with no
  division by the standard deviation. The typical L4 failure (change order
  not propagated to the hole pitch: R5 and R7 fail) scores 7/9 = 0.78, only
  0.22 below a correct answer. Screening Qwen3.5-9B at temperature 0.7: L4
  mean |advantage| 0.044 continuous, 0.093 binary (2.1x); L1 to L3 1.3x to
  1.6x. The training reward then equals the metric the claim is judged on.
- Tests: default rubric unchanged, binary weighting, refusal of unknown
  values, and the real L4 failure (new plate, old pitch) scoring 7/9
  continuous and 0 binary.

### Screening (training plan, step 3)
- `scripts/screening.py`: per tier, all-pass, pass@k, mean reward (also over
  finished answers only), the learning signal of each group of samples
  (share of groups whose samples differ; flat groups split into all solved,
  all zero, same partial; mean group standard deviation and mean
  |advantage|), and truncation split into cut off (budget too small) and
  degenerate (loop), with output-token percentiles of finished answers.
  Self-test `scripts/test_screening.py` in CI.
- The report also shows each tier's learning signal under the binary
  training reward (share of useful groups, mean |advantage|, and its
  strength per useful group).

### Runner
- Every row now records `cost_source` (`computed` or `provider`). 0.4.1
  computed it but never wrote it into the row.
- `--price-in` / `--price-out` now take precedence over the provider's
  reported cost. Prime Inference reports cost rounded up to $0.0001 per call
  (a 27-in / 4-out probe: reported $0.0001, true $0.000007), so the recorded
  spend and the `--budget` stop now use the exact token-priced figure. The
  reported figure stays in each row's `usage`. Without prices, nothing
  changes (OpenRouter's exact figure is used, as in every published run).
- Requests carry `User-Agent: cad-spec-baseline/<version>`. Prime Inference
  sits behind Cloudflare, which refused Python's default `Python-urllib/3.x`
  with 403 "error code: 1010" (the first screening run aborted after 5 calls;
  the same request with a named client returned 200). OpenRouter never
  blocked it, so no published run is affected.
- A refused call now keeps the start of the response body in its error
  message (`HTTP Error 403: Forbidden (error code: 1010)`), so the next
  failure explains itself.
- README screening example: `--extra-body` switches Qwen3.5 thinking off
  (on by default; 287 output tokens instead of 4 in the probe).

## 0.4.1 (unreleased): training preparation

Scorer unchanged (0.4.0): every published score stands.

### Hub
- 0.4.0 published to the Prime Environments Hub as `bazzouzi/cad-spec`
  (wheel SHA-256 `c49371e9a9fad83f33fe553dbfd9f740bfce29a7e69c74b8e858bffb1f062691`),
  verified by downloading the served wheel and comparing fingerprints.
- 0.4.1 published to the Hub (wheel SHA-256
  `567d593f8ba92d8b230b78ab03b807d45376b2c803f1823a19dae3025f9a25fb`); the
  served wheel matches and `verify_hub.py` re-scored 200 saved answers
  IDENTICAL with it.
- `scripts/verify_hub.py`: re-scores saved answers with an installed copy of
  the package and requires identical rewards and check verdicts; refuses to
  run against the repository's own source.
- Package README (the Hub page): headline results, ranking chart, the
  `hints` option, links to the evidence.

### One prompt, one cheat-sheet
- `cad_spec/prompts.py` holds the system prompt; `cad_spec/hints.md` ships the
  cheat-sheet inside the package. The environment and `run_baseline.py`
  both import them (before, each kept its own copy of the system prompt).
  Tests pin both texts to the fingerprints recorded in the published runs.
- `load_environment(hints=True)`: cheat-sheet in the system prompt of
  training and eval rows alike, byte-identical to the experiment's hint arm.
- `run_baseline.py --hints`: the same text from the package; runs record
  `hints_source` and `system_prompt_sha256`.

### Locked test split
- `make_test_split()`: 60 specs from `TEST_SEED`, disjoint from all 230
  train and eval specs, pinned by `TEST_SPLIT_SHA256`; every spec solvable
  at every tier (tested). L3 uses the held-out wording.
- `run_baseline.py --split test` refuses to run without `--unlock-test`;
  `select_runs` (leaderboard, failure modes, label check) never selects a
  run that is not on the eval split. Regenerated reports are byte-identical.
- `docs/EVALUATION_PROTOCOL.md`: the eval split becomes the development set;
  the training claim is judged once, on the test split, base + cheat-sheet
  versus adapter + cheat-sheet.

### Cost tracking on any provider
- `--price-in` / `--price-out` (USD per 1M tokens): a call's cost is computed
  from its token counts when the provider reports none, so `--budget` binds
  on Prime Inference too. Rows record `cost_source` (provider or computed).
- A missing API key now fails fast for every remote endpoint, not only
  OpenRouter.

### Roadmap
- The six-step training plan replaces the single "one training run" item.

## Unreleased (0.4.0 follow-ups, merged)

### Knowledge or reasoning? Outcome of the pre-registered experiment
- All ten arm runs complete (five models x hint and feedback, 120 answers
  each, $0.18). P1 confirmed 4/4, P2 not confirmed (stacking half 4/4,
  API-error half 1/4), P3 confirmed 10/10. Reproduced on a second machine
  from the committed runs with identical tables and verdicts.
- README section "Knowledge or reasoning?"; Outcome section in the
  pre-registration; exploratory findings labelled as such (retries mostly
  repeat the same error; the cheat-sheet lowered the control model).
- `compare_arms.py`: exploratory feedback-retry counts (retried, built,
  passed, same error again); the exclusion list covers experiment models
  only.
- Failure report: tables and API-error counts cover first-shot answers
  only, with experiment arms in their own section (mixing them had raised
  "solid on the stack" from 108 to 166). The label file keeps every label.

### Hint and feedback arms, amendment 1 (before any run)
- External audit of the analysis, fixed before data: arms restricted to the
  three registered conditions; an arm is judged only if it matches its
  registration (settings, exact condition, clean complete run, exactly the
  30 held-out specs per tier); labels joined by run id, a missing label
  stops the analysis; intervals resample specs as clusters; retry costs
  summed call by call; model table on the analysed 120-answer denominator.
  Recorded as amendment 1 in the pre-registration. `scripts/test_arms.py`
  now runs run files through the real classifier and analysis (14 checks).

### Hint and feedback arms (pre-registered, not yet run)
- `docs/experiments/hint-feedback.md`: question, arms, five models,
  predictions P1 to P3 with thresholds, analysis and budget, committed before
  any run.
- Runner: `--arm`, `--system-prompt-file` (appended to the standard system
  prompt) and `--feedback-retries` (the plain build error, then a retry; only
  for code that does not build; every attempt recorded and its cost added).
  A task-changing run without `--arm` is refused.
- Runs are named by arm ("model [hint]"); the leaderboard ranks first-shot
  runs only. `scripts/compare_arms.py` computes paired changes with bootstrap
  intervals and the pre-registered verdicts. `scripts/test_arms.py` in CI.
- Run files are read as UTF-8 on every platform.

### Label check, seed 20260928 (AI-assisted, 27/30)
- Measurements report `off_axis_bores`: closed concave bores along X, Y or
  any non-Z axis (same concavity and completeness tests as Z bores).
  Diagnostics only, never scored; mutation suite unchanged.
- New label "holes drilled along the wrong axis"; an answer with no Z bore
  whose side-face drilling repeats without moving is "holes stacked at one
  point" (maintainer's ruling).
- Mistake patterns (corner, margin twice, swapped, pitch as coordinates) must
  place every measured hole on the grid they predict; matching extremes is
  no longer enough.
- Method stated: labels are checked by AI-assisted review of three fresh
  samples (28/30, 28/30, 27/30); no human-validated figure is claimed. Holes
  that land off the plate are a documented limitation.

### Label check, seed 20260927 (AI-assisted, 28/30)
- Error origin tag moved to the start of the error text: the 300-character
  cap on sandbox error text cut an end tag from long messages, so 11 answers
  of CadQuery misuse were labelled "build failed". The tag also names the
  innermost CadQuery function (`[raised in cadquery: Workplane.rect]`), and
  generic errors are reported as "TypeError in Workplane.rect()". Only the
  scorer writes the prefix, so model code cannot forge it. Tested through
  the real sandbox, cap included. Rescore saved runs with `--force`.
- New label "geometry kernel failure": kernel refusals of valid calls (a
  fillet too large for its edge) are no longer counted as API misuse.
- "Cannot union type" is a named API error kind.

### External audit of the publish patch (fixed before release)
- Headline inflation: a model is ranked only if every headline tier covers
  exactly the 30 held-out specs (derived from the sampler, not the run file);
  run summaries check spec-by-spec coverage against the run plan and no
  longer crash on a plan without spec ids. `scripts/test_leaderboard.py`.
- Classifier: every hole must sit at a nominal corner before a pattern is
  accepted; code rules read parsed code, so comments cannot change a label;
  L4 stale-pitch evidence comes from the syntax tree; one unreadable answer
  gets "classifier error" instead of aborting the analysis.
- New label "Python error in model code": the scorer now tags each execution
  error with where it was raised (`[raised in model code|cadquery|other
  library]`); CadQuery misuse needs a CadQuery message or origin. Scores are
  unchanged; rescore saved runs with `--force` to refresh error texts.
- `scripts/check_release.py` in CI: every relative link in the docs must
  resolve, so a claim cannot ship without its evidence file.
- Attribution corrected: the 28/30 label check was AI-assisted, not a human
  validation; a human check on a new seed is on the roadmap.

### Leaderboard published
- README: ranking chart, 16-model table, what the board shows (stack
  semantics, change-order propagation, invented methods, scale), how the
  labels were checked, and the lower-bound caveats. The results (rescored
  runs, leaderboard, failure analysis) are committed in the same pull
  request; the release check fails CI if any linked file is missing.
- `docs/label-check.md`: method and both label checks. Fresh AI-assisted
  sample (seed 20260926): 28/30 labels in the correct category.
- Fixes from that check: `DispatchError` is a CadQuery API error; an L4
  answer whose code keeps rev A's pitch on a rev B plate is "change not
  propagated" even when no hole lands on the plate. Three more named API
  error kinds. Self-test: 19 modes.

### Human label check (30 random failed answers, September 2026)
- Result on the first sample: every label was a true statement about the
  geometry (30/30); 25/30 named the right category. All 5 misses were
  answers drilling repeatedly at one spot (.hole() calls separated by
  .translate(), .faces().workplane() or mirror calls) filed as "other".
- Stacked rule rewritten: two or more .hole() calls (or one in a loop that
  never uses its variable) with nothing that sets a new position
  (transformed, moveTo, pushPoints, vertices, rarray, polarArray, a non-zero
  center). Answers whose holes were really placed apart but mostly landed
  off the plate (cumulative .transformed() offsets) stay "other".
- One shared run selection (`select_runs`) for the leaderboard, the failure
  analysis and the label check: superseded reruns are no longer
  double-counted in the failure table.
- `scripts/label_check.py`: writes the review file keyed by run id (the
  hand-made first version mixed two phi-4 runs and showed one run's code
  beside the other's measurements), with the correct hole centres worked out,
  the plate's global position, and the full prompt and code; refuses to show
  code it cannot match to one answer. Use a new --seed for every check.
- Failure details record the plate's bounding box; self-test now 17 modes
  plus a superseded-run check.

### A scorer that cannot run never scores
- New `ScorerUnavailableError` (not a `BuildError`): raised when CadQuery is
  not importable or the scorer worker cannot start, and never caught by
  `score()`. Every scoring script checks CadQuery first and exits with the
  fix ("activate the environment") instead of recording zeros. Found when a
  session without the virtualenv scored a whole llama run as unbuildable.

### Leaderboard fixes
- A (model, tier) rerun several times uses the latest run with no problems;
  notes describe only the run used, plus a count of superseded runs.
- Failure table: reference programs (parsers, rev A) listed separately from
  models; every labelled answer keeps its evidence (error text, measured hole
  positions, plate size); CadQuery API errors broken down by kind (no such
  method, wrong arguments, empty stack, kernel refusal...); two new pattern
  labels, "some holes right, some wrong" and "one axis misplaced", shrink
  the unexplained bucket. Self-test: 14 modes plus the API-kind breakdown.

### Leaderboard and failure analysis (no scoring change)
- `scripts/failure_modes.py`: labels every failed answer from its
  re-measured geometry and code. Modes found on the first 14-model board:
  holes stacked at one point (positions planned but never bound to
  `.hole()`: missing `.vertices()`, unused loop variable, repeated `.hole()`),
  pattern anchored at a corner, edge margin applied twice, X/Y swapped, and on
  L4 "change order ignored" / "change not propagated to the pitch".
  `scripts/test_failure_modes.py` pins one known answer per mode (CI).
- `scripts/leaderboard.py`: ranked table plus SVG charts (ranking with 95%
  paired bootstrap intervals and parser reference lines, model x tier
  heatmap, failure fingerprints). No plotting dependency.
- Runner retries rate limits (429) and 5xx with exponential backoff,
  honouring Retry-After.
- Truncated answers are split: cut off by the budget (a configuration
  problem, counts toward "not publishable") vs degenerate loops (the model
  repeating itself; a model failure). `scripts/degenerate.py` decides from
  the text, so old run files are judged too.

## 0.4.0 (2026-09)

Response to the reference-grounded audit (`docs/audit-2026-09-reference.md`,
finding by finding). Scores from 0.3.0 are not comparable; replay saved runs
with `scripts/rescore.py` (no model calls needed).

### Scoring changes (scores move)
- **Trust boundary.** Model code hands over BREP geometry; a trusted process
  parses and measures it. A fabricated object reporting nominal numbers
  scored 1.0 before (its real geometry was a 1 mm cube). Fork mode no longer
  unpickles anything a rollout produced.
- **New requirement R8, Z datum** (plate mid-plane at Z = 0 +/- 0.5 mm).
  Reward is now k/9. A correct part moved 100 mm in Z scored 1.0 before.
- **New gate `clean_solid`**: valid B-rep, one shell per solid, no loose
  faces/edges/vertices. Sealed cavities and loose faces scored 1.0 before.
- **Open-passage check** in `simple_through_holes`: a rod along each bore
  must meet no material. A 0.005 mm membrane scored 1.0 before.
- **Inclusive tolerances** with 1e-6 mm slack: 6.7 mm is inside 6.5 +/- 0.2
  (0.3.x failed it on floating-point rounding).
- A bare 2D sketch builds no solid and earns 0, not the 0.05 floor.
- Documented limitation: NURBS copies of correct parts score 0.

### Sandbox
- Child closes every inherited descriptor except its result pipe, runs in its
  own process group (killed whole afterwards), and completion is detected on
  child exit, so a lingering descendant cannot stall a finished rollout.
- `CAD_SPEC_MEM_MB` is honoured (it was erased before being read).
- `SECURITY.md` rewritten per mode and platform, requested vs verified.

### Tasks and environment
- Every L4 change order moves a value beyond its tolerance; 5 train prompts
  changed, eval prompts unchanged (verified).
- Reward functions share one build per rollout through verifiers' `state`;
  nothing is shared across rollouts.

### Evaluation tooling
- Mutation suite: sign bug in shrink mutations fixed; build failures now fail
  every check; new families for Z shift, exact limits, membranes, cavities.
  0.4.0: 0/600 false full credit, 0/600 false rejection over 1,230 mutants.
  The same suite finds 15.0% false full credit in 0.3.0.
- `parser-template` baseline: reads L3 by template position, 100% on L3.
- Run files: unique run ids, never overwritten, planned-sample manifest, end
  record, full commit + dirty flag + diff hash, runtime versions, served model,
  prompt per row. Budget is a projected-cost stopping threshold.
- Summary: flags incomplete, interrupted and duplicate runs, judges legacy
  truncation against the run's real token cap, shows the median, warns on
  mixed scorer versions, marks unknown costs.
- `scripts/rescore.py` replays saved answers through the current scorer.
- `openrouter_models.py` hides free routers, `:batch`, `~` aliases and
  non-text models by default.

### Baseline tooling (first shipped after 0.3.0)
- `run_baseline.py` records `finish_reason` and a `truncated` flag per rollout,
  the exact USD cost per call on OpenRouter, and the serving provider.
  Found by the first qwen3:4b run: 131 of 150 answers were empty because the
  model spent the whole 4,096-token budget thinking; nothing in the output
  showed it.
- `--budget USD` hard stop; abort after 5 consecutive API errors (exit 3);
  `--extra-body` for provider parameters (e.g. reasoning effort); live
  progress line with spend and ETA.
- `summarize_results.py` adds Truncated, API errors and Cost columns, and
  lists any (model, tier) with over 5% truncated or failed calls as not
  publishable. Legacy rows are checked too (empty answer at the token cap).
- `openrouter_models.py`: live OpenRouter catalogue with the cost of a full
  cad-spec run estimated from the real prompt sizes.

## 0.3.0 (2026-09)

Response to the September 2026 audit (`docs/audit-2026-09.md`).

### Scoring changes (scores move)
- **New requirement R7 edge margin**, measured from the part's actual
  envelope. Reward scale is now k/8 (was k/7). A plate shifted under nominal
  holes scored 1.0 before; it now loses R7 only.
- **Bore depth is the union of coaxial face spans**, not the tallest face. A
  bore cut by a symmetric cutter (two stacked faces) scored 0.0 before; it now
  scores like the reference.
- `simple_through_holes` now requires one uninterrupted bore from the stock's
  bottom face to its top face (datum check), per position.
- **Every object on the Workplane stack is measured.** Before, only `.val()`
  was, so loose pieces built with `combine=False` were scored as one piece
  and the `single_solid` gate never fired. `HACK_corner_tabs` had been
  passing for the wrong reason.

### Measurement
- `Measurements` gains envelope coordinates (`x_min` ... `z_max`, `centre`)
  and `partial_bores`: concave groups that do not close (side-wall
  breakouts), reported instead of silently dropped. Still not scored.
- `Hole` gains `z_min`, `z_max`, `segments`.

### Execution
- POSIX: a fresh forked child per rollout with scrubbed environment, rlimits
  on CPU, memory, file size and open files, best-effort network namespace,
  and a deleted temp dir. Python state can no longer leak between rollouts.
- Windows: persistent worker, fresh temp dir per rollout; documented as
  trusted-only.
- `Dockerfile` for untrusted output at scale. `SECURITY.md` threat model.
- Timeout budget is sent with each request (changing
  `CAD_SPEC_EXEC_TIMEOUT` after the worker started was ignored).

### Tasks and environment
- Five prompt tiers (L0 to L4); `load_environment(tier=..., eval_tier=...)`.
- Zero-weight per-check metrics, one cached build per rollout.

### Evidence and tooling
- `scripts/validate_scorer.py`: labelled mutation suite with an independent
  geometry oracle. 0.3.0: 0/1,020 disagreements outside the documented
  limitation. 0.2.0 on the same suite: 5.9% false full credit, 12.5% false
  rejection.
- `scripts/run_baseline.py`, `scripts/summarize_results.py`: provenance per
  rollout, per-tier tables with bootstrap intervals.
- Harness now pins each case's failed-check set; 28 cases (was 21).
- `cad-spec` CLI.

### Packaging
- `import cad_spec` no longer imports verifiers; the harness runs from a
  plain checkout with only cadquery (verified in CI).
- `constraints.txt` pins the verified dependency set; dependency ranges
  bounded in `pyproject.toml`.
- CI: clean-room job, pinned job with the validation gate, Docker job.
- MIT license, real CI badge.

Correction (0.4.0): the validation agreement above covers 990 of the 1,020
mutants (30 documented-limitation cases excluded); false full credit was
measured on 510 wrong parts and false rejection on 480 correct ones.

## 0.2.0 (2026-08)
Two-discriminator hole detection, worker isolation with timeout, k/7 reward
with material requirement R6, seeded 200/30 sampler, pytest and CI.
