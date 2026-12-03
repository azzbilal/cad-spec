# Third truth: solid counts for 14 flagged programs (hand derivation)

From source only; nothing run. Gap = double-precision (upper face - lower
face) as CadQuery forms fl(origin +/- h/2); negative = overlap; treated as
contact. Counts: F = face contact connects; O = only exact volume overlap
connects; R = overlap after double rounding. OCCT delivered 1 everywhere.

| pos | id | contacts | F/O/R | matches |
|---|---|---|---|---|
| 0232 | table_004157 | 4 legs-top face Y = 5.765 (leg Y [5.765, 166.365], footprint X [121.035, 131.785] x Z [57.745, 68.495], top corner); gap +8.9e-16 | 1/5/5 | F=OCCT; O,R=twin 5 |
| 0283 | chair_019066 | legs-seat face Z = -5.54, gap -8.9e-16; back-seat face Z = 5.54, gap +2.7e-15 | 1/6/2 | F=OCCT; R=twin 2; O=none |
| 0357 | chair_017076 | legs-seat face X = -4.235, gap +2.7e-15; back-seat face X = 4.235, gap -8.9e-16 | 1/6/5 | F=OCCT; R=twin 5; O=none |
| 0423 | table_005949 | legs-top face Y = 11.795, gap +1.8e-15 | 1/5/5 | F=OCCT; O,R=twin 5 |
| 0455 | table_014062 | legs-top face X = -8.04, gap +7.1e-15 | 1/5/5 | F=OCCT; O,R=twin 5 |
| 0587 | table_006038 | legs-top face X = -10.38, gap +1.8e-15 | 1/5/5 | F=OCCT; O,R=twin 5 |
| 0756 | chair_012249 | legs-seat face Z = -6.56, back-seat face Z = 6.56, gaps +2.7e-15 | 1/6/6 | F=OCCT; O,R=twin 6 |
| 1201 | chair_009109 | legs-seat face Y = 3.205, gap -1.8e-15; back-seat face Y = -3.205, gap +1.8e-15 | 1/6/2 | F=OCCT; R=twin 2; O=none |
| 1234 | table_003895 | legs-top face Z = -8.025, gap +1.8e-15 | 1/5/5 | F=OCCT; O,R=twin 5 |
| 1354 | phone_stand_008758 | back-base overlap 4.366 mm2 in section; lip-base face z = 4.42, lip y [-37.065, -32.645], gap +8.9e-16 | 1/2/2 | F=OCCT; O,R=twin 2 |
| 1411 | phone_stand_009177 | back-base overlap 15.731 mm2; lip-base face z = 7.35, gap +8.9e-16 | 1/2/2 | F=OCCT; O,R=twin 2 |
| 1655 | phone_stand_011479 | back-base overlap 16.656 mm2; lip-base face z = 7.54, gap +8.9e-16 | 1/2/2 | F=OCCT; O,R=twin 2 |
| 1918 | phone_stand_014848 | back-base overlap 13.067 mm2; lip-base face z = 6.25, gap +8.9e-16 | 1/2/2 | F=OCCT; O,R=twin 2 |
| 1925 | table_000215 | legs-top face X = -13.545, gap +1.8e-15 | 1/5/5 | F=OCCT; O,R=twin 5 |

Volumes (mm3). For tables and chairs every contact is face only, so the volume
is an exact sum of boxes: 0232 490544.768079, 0283 138131.824904, 0357
236265.347008, 0423 785700.588118, 0455 243192.560352, 0587 512273.552800,
0756 186775.169424, 1201 204934.467180, 1234 212314.496736, 1925 392823.901374.
The stands are not exact; they come from trig and 2D clipping in double
precision: 1354 56143.748239, 1411 121133.916178, 1655 156015.621563, 1918
142197.491729.

Stand backs: each back is rotated right-handed about local x by theta (-29.2,
-21.5, -21.3, -16.7 deg) at the hinge (0, Yh, 0) and leans toward +Y. Its inner
bottom corner (Yh - (t/2)cos theta, -(t/2)sin theta) lies inside the base. For
1354 it is (37.065 - 2.21 x 0.87292, 2.21 x 0.48786) = (35.136, 1.078), within
y <= 37.065, 0 < z < 4.42. For the others it is (43.641, 1.347),
(52.408, 1.369) and (45.087, 0.898). The overlap would also hold under the
mirrored sense. Cuts span only |x| <= 10.4, 7.95 or 9.85, so it survives.

Euler cross-check (1354, 1655, 1918): cut 1 passes through the base; cut 2
through the whole back just above it (outer face y 42.07, 62.91, 53.22 inside
cut limits 43.695, 67.23, 57.455). Three bridges give genus 2, Euler -2, plus
lip 2 = 0, as reported. 1411 (blind pocket only): 2 + 2 = 4, as reported.

## Mechanism

One mechanism explains all 14. Every flag comes from an exact face-contact
union. OCCT equals F in 14/14, presumably via its fuzzy tolerance
(inferred). The twin equals R in 14/14: it merges where rounding leaves an
overlap (-8.9e-16 to -1.8e-15) and separates where it leaves a gap (+8.9e-16
to +7.1e-15). For tables and chairs, twin Euler = 2 x count. No gap is exactly
zero, so the twin's handling of exact coincidence is unknown.
