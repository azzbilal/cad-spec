# Blind review: 18 flagged programs (benchcad-walk-2000)

Reading: parts that share only a face count as connected. Volumes are exact (rational arithmetic). For count flags the rows give only d = OCCT minus twin, so I cannot say which engine is nearer the exact volume. "Count cause": the parts touch exactly (gap 0), OCCT fuse merges them, and the twin splits them (see shared cause 1).

- 0174 parallel_key_001467: OCCT shape right, flag false. Cause: the twin's volume number, and a tolerance with no allowance at E=0. Exact 39.56*3.96^2 = 620.364096. OCCT prints it; twin .364095, at least 5e-7 low. d 9.9e-7 > tol 6.2e-7.
- 0599 parallel_key_006678: OCCT shape right, flag false. Cause: the same tolerance (twin likely low, cause 2). Exact 107.743246, both print it. d 3.1e-7 > tol 1.08e-7; the rows cannot split d between the engines.
- 1193 parallel_key_018661: OCCT shape right, flag false. Cause: the twin's volume number, and the same tolerance. Exact 794.665883 = OCCT; twin .665882, at least 4.7e-7 low. d 9.7e-7 > tol 7.95e-7.
- 0867 hollow_tube_015500: OCCT shape right (inferred), flag false. Square tube along Y: (25.27^2-21.05^2)*51.38 = 10043.269152. Twin matches to 6 dp; OCCT is 5.9e-5 low (5.9e-9 relative). No source feature fits that deficit; euler 0 fits a tube. Only OCCT's volume was observed, not its shape; settling it needs an OCCT re-measure (a tighter GProp eps, or a mesh of the OCCT solid).
- 0232 table_004157: OCCT shape right, flag false, count cause. Leg top -86.065+80.3 = -5.765 = plate bottom; legs flush with the corners. 1 solid. V 490544.768079. OCCT 1, twin 5. d 2.8e-5.
- 0423 table_005949: same, count cause. Contact at -11.795. V 785700.588118. 1 vs 5. d 2.3e-5.
- 0455 table_014062: same, count cause. Contact at -8.04. V 243192.560352. 1 vs 5. d 3.0e-5.
- 0587 table_006038: same, count cause. Contact at -10.38. V 512273.5528. 1 vs 5. d 1.7e-5.
- 1234 table_003895: same, count cause. Contact at -8.025. V 212314.496736. 1 vs 5. d 3.8e-5.
- 1925 table_000215: same, count cause. Contact at -13.545. V 392823.901374. 1 vs 5. d 5.6e-6.
- 0283 chair_019066: same, count cause. Legs touch the seat at z=-5.54, the back at +5.54. V 138131.824904. 1 vs 2. d 1.1e-5.
- 0357 chair_017076: same, count cause. Contacts at -/+4.235. V 236265.347008. 1 vs 5. d 4.0e-5.
- 0756 chair_012249: same, count cause. Contacts at -/+6.56. V 186775.169424. 1 vs 6. d 4.5e-5.
- 1201 chair_009109: same, count cause. Contacts at -/+3.205. V 204934.46718. 1 vs 2. d 8.3e-5.
- 1354 phone_stand_008758: same, count cause. Lip bottom 11.12-6.7 = 4.42 = base top. The back plate overlaps the base at the hinge; the cuts (|x|<10.4) leave its sides attached. 1 vs 2.
- 1411 phone_stand_009177: same, count cause. Lip on the base at z=7.35; the underside pocket is blind. 1 vs 2. Euler 4.
- 1655 phone_stand_011479: same, count cause. Lip on the base at z=7.54. 1 vs 2. Euler 0.
- 1918 phone_stand_014848: same, count cause. Lip on the base at z=6.25. 1 vs 2. Euler 0.

Phone-stand volumes not hand-computed (rotated plate); d 8e-6 to 7e-5.

Shared causes:
1. Twin count convention: the twin's count follows float64 rounding of offset +/- h/2. A face landing 1e-15 past its mate merges; 1e-15 short splits. This predicts all 14 counts: tables 5 (legs short); 0357 5 (legs short, back past); 0756 6 (both short); 0283 and 1201 2 (legs past, back short); phone-stand lips 2 (all 8.9e-16 short). The first flagged call matches the predicted first split in every row: call 5 (back) in 0283 and 1201, call 1 (first leg) in the tables, 0357 and 0756, call 2 (lip) in the phone stands.
2. Box volume flags (3): with E=0 the tolerance is 1e-9 V. The twin is low by d/surface area = 1.50e-9, 1.50e-9 and 1.33e-9 mm (0174, 0599, 1193): it looks like a systematic surface offset in the twin, not noise; the mechanism is not visible here.
3. 0867: the rule has no term for OCCT's own volume error. Observation: tol 3.28e-5 = 1e-9 x 32810 (the bounding-box volume), not 1e-9 x 10043.
4. None of the 18 is a real OCCT shape failure.
