# Wing and support shape numbers through evolution: build test (2026-11-29, local, before CFD)

Five genomes built with the vendored builder after the front wing's chord and supports became search numbers (DECISIONS
V8). Each carries all 35 shape numbers: rear wing, rear struts, front chord and pylons, wheel supports. Renders
`render_<case>.png`; genomes `genome_<case>.json`; verdicts `rec_<case>.json`.

| case | how it was made | legal | failed checks | build |
|---|---|---|---|---|
| r_seed_blobs_ls | level-set blobs seed, shape numbers drawn over their ranges | **yes** | – | 724 s |
| r_mutant | team seed, mutated (layout, shape numbers, body ripple), strength 1.5 | no | nose_joint_bond_stress | 896 s |
| r_cross | crossover of the team seed and the streamline seed | no | rear support arm stress, bearing sag, foam over slot; manufactured files | 918 s |
| r_seed_stream | surfaces streamline seed, shape numbers drawn over their ranges | no | rear support arm stress, bearing sag, foam over slot | 917 s |
| r_seed_cppn | surfaces CPPN seed, shape numbers drawn over their ranges | no | rear wing not supported / attached, front & rear support fit and foam bearing, nose joint | 566 s |

Also: `render_shape1.png` (an earlier random-shape seed: rear wing not supported, nose joint) and `render_team.png` (the
team car, legal).

Reading: the numbers reach the build (each car has its own front chord and pylons, rear wing shape and struts, wheel
supports). Drawn over their whole ranges, they often give supports the engines cannot make work: 1 of 5 legal. Next:
a build-only batch of ~24 seeds on GitHub to measure the legal rate before deciding how seeds draw these numbers.
Builds ran three at a time on a 4-core machine (9.5-15 min each); on GitHub Actions a batch takes ~13 min end to end.
