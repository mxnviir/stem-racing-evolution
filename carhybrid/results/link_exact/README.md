# grad.py's exact test on the team car (tests/link_exact.py; builder e9c896b + evo_patches incl. sidepod_rules S1)

The test predicts d/du of the body's volume and its first moments in x and z through grad.py's chain (area vectors in
place of DAFoam's sensitivities), and compares that with the body rebuilt at u_k ± 0.25. The marks are the other
agent's test_link marks: within 10 % and the same sign. Genes 7, 19, 33 (coarse grid 5,2,3,4).

| Map | Gene 7 (V, x, z) | Gene 19 | Gene 33 |
|---|---|---|---|
| held surface excluded (grad.py default) | 1.04, 1.06, 1.08 | 0.97, 0.96, 0.93 | 0.94, **0.899**, 0.92 |
| old map (`--no-hold`) | **1.31, 1.36, 1.43** | 1.02, 1.01, 0.98 | 0.95, 0.90, 0.93 |

- **The held-surface fix works where it matters.** Gene 7's 31–43 % over-prediction becomes 4–8 %. That is the defect
  the other agent found (a third of the predicted change on surface the masks hold).
- **Gene 33 is low by 6–10 % in both maps.** Its x-moment misses the 10 % mark by 0.1 %. The hold does not cause this:
  both maps give the same values. The cause is still open. Candidates: the milling's concavity closing, the block
  clamp, or the halo region's soft compression acting on this number's surface.
- 23,956 of 40,038 body faces move with u once the held surface is excluded (31,419 without).
