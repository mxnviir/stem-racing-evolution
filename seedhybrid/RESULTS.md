# Seeded hybrid: results

Written by `analyze.py` after every stage. Marks: [PROTOCOL.md](PROTOCOL.md). **Inside-loop numbers are the steady model on each lineage's morphed base mesh: the loop's yardstick, not a claim** (claims: E3-E6, after the confirm stage).

State: stage `stopped`, generation 6, setup run 46113354235.

## E0. Setup

| lineage | arm | status | base drag (steady, mN) | steady_pass | DAFoam at seed |
|---|---|---|---|---|---|
| team | guided (base: team) | done_max_gen | 185.11 | True | converged |
| d7 | guided (base: d7) | done_amp | 182.83 | False | converged |
| window | guided (base: window) | done_max_gen | 185.33 | True | converged |
| team_noadj | no adjoint (base: team) | done_amp | 185.11 | True | - |
| d7_noadj | no adjoint (base: d7) | done_amp | 182.83 | False | - |
| window_noadj | no adjoint (base: window) | skipped_by_rule | 185.33 | True | - |

## Generations (inside-loop yardstick)

| lineage | gen | amp mm | parent re-run mN | children: change vs re-run (mN) | accepted |
|---|---|---|---|---|---|
| team | 1 | 1 | +185.11 | dafh -2.03, rnd1001 +1.45, rnd1002 +1.65, rnd1000 +1.81 | dafh |
| team | 2 | 1 | +183.09 | rnd1005 +0.52, rnd1004 +0.89, es +2.59 | - |
| team | 3 | 0.5 | +183.09 | es +0.54, comb +0.97 | - |
| team | 4 | 0.25 | +183.09 | daf -0.34 | daf |
| team | 5 | 0.25 | +182.75 | no child survived (morph folded) | - |
| team | 6 | 0.125 | +182.75 | no child survived (morph folded) | - |
| d7 | 1 | 1 | +182.83 | dafh -1.28, rnd1001 -1.03, daf -0.45, rnd1002 +0.77, rnd1000 +1.47 | dafh |
| d7 | 2 | 1 | +181.55 | es +0.50, rnd1004 +2.21, comb +2.63, daf +3.00, rnd1005 +4.71, rnd1003 +4.79 | - |
| d7 | 3 | 0.5 | +181.55 | es +0.80, comb +1.04, daf +2.05 | - |
| d7 | 4 | 0.25 | +181.55 | daf +0.94 | - |
| d7 | 5 | 0.125 | +181.55 | daf +0.29 | - |
| window | 1 | 1 | +185.36 | dafh -1.69, daf -0.45, rnd1000 +1.15, rnd1002 +1.20, rnd1001 +1.49 | dafh |
| window | 2 | 1 | +183.67 | rnd1003 +0.62, rnd1005 +0.67, rnd1004 +1.91, es +2.08 | - |
| window | 3 | 0.5 | +183.67 | comb -0.55, es +0.09, daf +1.27 | comb |
| window | 4 | 0.5 | +183.12 | daf +1.07 | - |
| window | 5 | 0.25 | +183.12 | daf -0.69 | daf |
| window | 6 | 0.25 | +182.44 | daf -0.97 | daf |
| team_noadj | 1 | 1 | +185.11 | rnd1004 +1.16, rnd1001 +1.45, rnd1002 +1.65, rnd1000 +1.81, rnd1003 +10.73 | - |
| team_noadj | 2 | 0.5 | +185.11 | rnd1006 +0.33, rnd1007 +0.53, rnd1005 +0.95, comb +1.15, es +1.15, rnd1008 +1.16 | - |
| team_noadj | 3 | 0.25 | +185.11 | es -0.13, comb -0.09 | - |
| team_noadj | 4 | 0.125 | +185.11 | no child survived (morph folded) | - |
| d7_noadj | 1 | 1 | +182.83 | rnd1001 -1.03, rnd1002 +0.77, rnd1000 +1.47, rnd1004 +1.99, rnd1003 +7.21 | rnd1001 |
| d7_noadj | 2 | 1 | +181.80 | comb +1.66, es +1.66, rnd1007 +1.71, rnd1008 +3.46, rnd1005 +4.26, rnd1006 +4.44 | - |
| d7_noadj | 3 | 0.5 | - | parent re-run missing | - |
| d7_noadj | 4 | 0.25 | - | parent re-run missing | - |
| d7_noadj | 5 | 0.125 | - | parent re-run missing | - |

## E1. Direction credit (guided lineages; paired within each generation)

| direction | generations it won | mean change per mm RMS (95 % interval over generations) | children |
|---|---|---|---|
| daf | 9 | -4.03 (-9.37 to +3.28) mN/mm | 6 |
| comb | 1 | +5.22 (+5.22 to +5.22) mN/mm | 1 |
| es | 3 | +3.47 (+0.97 to +5.19) mN/mm | 3 |
| rnd | 2 | +3.17 (+1.57 to +5.33) mN/mm | 17 |

- daf minus random, mean change per mm RMS: -7.73 mN/mm (95 % interval -12.10 to -3.54, 4 generations)

- **E1a**: `daf` below the median random child in 3/3 generations (100 %; mark >= 70 %); interval of the difference below 0: True. Verdict: **pass**.
- **E1b**: DAFoam's predicted sign matches the measured sign on 13/25 clear children (52 %; mark >= 80 %); Pearson r per generation: +0.97, +0.23, +0.41, +0.11, +0.74, -0.61.

**Accepted steps by direction type** (inside-loop change, mN):

- team: daf -2.03, daf -0.34; total -2.36
- d7: daf -1.28; total -1.28
- window: daf -1.69, comb -0.55, daf -0.69, daf -0.97; total -3.89
- d7_noadj: rnd -1.03; total -1.03

## E2. Ablation pairs (inside-loop trajectory; the verdict needs the confirm stage)

- **team** (guided) vs **team_noadj** (no adjoint), cumulative accepted change after each generation: g1: -2.03 vs +0.00; g2: -2.03 vs +0.00; g3: -2.03 vs +0.00; g4: -2.36 vs +0.00; g5: -2.36 vs -; g6: -2.36 vs -
- **d7** (guided) vs **d7_noadj** (no adjoint), cumulative accepted change after each generation: g1: -1.28 vs -1.03; g2: -1.28 vs -1.03; g3: -1.28 vs -1.03; g4: -1.28 vs -1.03; g5: -1.28 vs -1.03

## E7. Cost so far (CFD jobs)

| lineage | children solved | DAFoam gradients |
|---|---|---|
| team | 41 | 1 |
| d7 | 34 | 2 |
| window | 41 | 2 |
| team_noadj | 27 | 0 |
| d7_noadj | 34 | 0 |
| window_noadj | 0 | 0 |

Setup: one base state (fresh mesh, ~4.5 h) per seed, shared by an ablation arm and its guided twin.

## Claims (fresh meshes, production scheme; the audit protocol)

| lineage | final vs seed, unlegalised (frames 0-3) | final vs seed, legal (F1) | legalisation's own change | gain kept (E4, mark >= 70 %) | F1 |
|---|---|---|---|---|---|
| team | -3.85 | - +- - | - | - | not met |
| d7 | -3.39 | - +- - | - | - | not met |
| window | -4.63 | - +- - | - | - | not met |
| team_noadj | +0.00 | +0.00 +- +0.00 | +0.48 | - | not met |
| d7_noadj | - | - +- - | - | - | not met |

- **E3a** Spearman (inside-loop cumulative change vs fresh-mesh change, 7 parents): -0.07 (mark >= 0.8): **fail**.
- **E3b** accepted steps <= -1.0 mN inside the loop that keep their sign on fresh meshes: 3/3 (mark >= 80 %): **pass**.
- **E2** team (guided) minus team_noadj (no adjoint), legal finals, frames 0-3: - +- - mN: **not met**.
- **E2** d7 (guided) minus d7_noadj (no adjoint), legal finals, frames 0-3: - +- - mN: **not met**.
- **F2** best legal design: team_noadj (174.81 mN mean). Against d7's legal seed re-scored here: +3.26 +- +0.59 mN; against 171.44 (before): +3.37. **not met**.
- **Flow-state flags** (body drag > 1.0 mN from the design's median): d7/morphed/seed frame 2, d7/morphed/_lineages/d7/dafoam_g0.npz@0.5 frame 2, window/morphed/ages/window/dafoam_g4.npz@0.25 frame 3.
