# The adjoint trust-region loop (`carhybrid/loop.py`), 2026-11-28 rewrite

The loop refines one car's continuous numbers x = [u; s] (u: the free-form body numbers; s: the rear-wing and strut
numbers, with `--wing`). The adjoint proposes a direction and the audit-protocol CFD decides. This page states every
rule and why, and lists what the rewrite fixed.

## One iteration

| Stage | What runs | Where |
|---|---|---|
| **grad** | one `fine_adjoint` case at x, on frame k: score with kept state, DAFoam D and L, `grad.py` (dT/du, the body metric), `wing_grad.py` (dT/ds, the wing metric) | AWS (or GCP / OCI) at the production 12.889 (`--grad-backend aws`). The GitHub-hosted option (bg_div 4.2) is a plumbing test only: no hosted mesh gives a usable adjoint (DECISIONS O11) |
| **line** | candidates x + a·r·δ for a = 0.5, 1, 2, and the base x where it has no score yet, each scored on one frame pair | GitHub hosted runners, production mesh |
| **judge** | paired race-time differences, pooled noise, accept or not, the next radius | the collect step (`loop.py advance`) |

## The rules

1. **Direction: steepest descent per mm of surface motion.**
   - δ = −(M + λI)⁻¹ g. Here g is the mean race-time gradient at x. M is the surface-displacement metric,
     M_jk = Σ V_j V_k dA over the surface the numbers move. `grad.py` integrates it over the body field's own
     surface; `wing_grad.py` integrates it over the wing's and struts' own surface. λ is 10⁻³ of the mean diagonal.
   - δ is scaled so one unit of a·r moves the surface 1 mm RMS: √(δᵀMδ / area) = 1.
   - *Why:* the old d = −g/|g| in unit-box coordinates depended on how the numbers were scaled. Body numbers
     (mm per unit) and wing numbers (fractions of a range) shared one Euclidean ball. A unit step on the 720-number
     grid moves the surface only 0.13 mm RMS (measured on P0's car), so the old cap r ≤ 1 could never move it further.
   - The metric is checked against the field's own finite difference: 0.5320 against 0.5319 mm on the 45-number grid,
     0.1285 against 0.1285 mm on the 720-number grid.
2. **Box.** The numbers stay in [−1, 1].
   - A number at a face that the descent pushes outward is held: an active set, solved again until no held face is
     pushed.
   - Candidates are clipped to the box.
3. **Trust radius r, in mm RMS.**
   - Starts at 0.5 mm (P1's drag step was about 0.43 mm RMS). The limits are 0.1 mm and 4 mm.
4. **Frames.** Each new direction alternates between the frame pairs (0, 1) and (2, 3), so no frame's meshing quirk is
   optimised against. A reline keeps its pair.
5. **Every score is cached** by the numbers it was taken at (`meas` in the arm's state).
   - The base is scored only on frames it has no score on. The accepted candidate becomes the next base, and its
     scores come with it.
   - A reline scores only the one new step.
   - *Why:* the old loop re-ran the base on frames 0 and 1 every line, even when x had not moved.
6. **Judging.**
   - Δ_k = T(candidate, k) − T(base, k), and Δ is the mean over the pair.
   - SE = max(block SE, s/√K), where s is the **pooled** per-frame scatter of paired differences. The prior is
     0.46 ms with 6 degrees of freedom, measured on P1's six paired comparisons (`results/p1/p1_analysis.json`).
     Every pair the loop measures is added to it.
   - Accept the best candidate if Δ ≤ −3 SE and Δ ≤ −0.1 ms.
   - *Why:* the old SE came from the two frames of the candidate itself: one degree of freedom, a t₁ (Cauchy)
     statistic. Its 3 SE is only p ≈ 0.10, and it collapses whenever two frames happen to agree.
7. **After a line.**

   | Verdict | Radius | Next |
   |---|---|---|
   | accepted at step a | r ← a·r (the winning step sets the scale) | a new gradient at the new x |
   | "too small": better with step length, the longest step best, not significant | r ← 2r | the same direction again, at most 2 times; no new adjoint |
   | "too big": even the shortest step worse, illegal or unscorable | r ← r/2 | a new gradient on the next frame, averaged with the earlier ones at x |
   | otherwise | unchanged | a new gradient on the next frame, averaged |

   *Why:* a rejected line used to buy a new adjoint every time and always halved r, even when the measurements said
   the step was too small to see.
8. **Gates.**
   - F1, F2, F3, or a missing gradient or metric: the grad stage runs again on the next frame, up to 2 times.
   - After that, the arm goes on with the gradients it already has at x, and stops only if it has none.
   - A gradient of the wrong length or with non-finite values stops the arm: that is a bug, not noise.
   - *Why:* one hiccup used to end the arm for good.
9. **Wing numbers at a topology boundary.**
   - `wing_grad.py` takes a one-sided derivative when only one of its ± builds changes the support topology.
   - With both sides off the branch, the number is held by the line (δ_j = 0).
   - A number whose surface motion is not linear over the step is held (the support engine redesigns the strut on
     each build, and some numbers move its foot in jumps; DECISIONS W1).
   - A number the builder clips on one side takes the other side's derivative. The clipped side is an active face,
     like x = ±1 (`direction(..., faces)`; DECISIONS W2).
   - Discrete changes belong to evolution (`carhybrid/EVOLUTION.md`).
   - *Why:* the documentation said these numbers "still move through measured steps". In fact their direction
     component was always 0.
10. **Stop:** r < 0.1 mm, 20 line stages, gates failing with no gradient at x, or no feasible direction.

## Files and automation

- **State:** one file per arm, `carhybrid/loop/<arm>.json`, written atomically.
- **Batches:** `carhybrid/loop/batches/<batch>.json`. Two arms never write the same file. Before, both edited
  `state.json` and `request.json`, and the collect step's rebase could conflict.
- **`loop.py advance`** prints `NEXT_BATCH=<name>`. Its exit code tells the collect step what to do:

  | Exit | Meaning |
  |---|---|
  | 0 | dispatch the batch on GitHub |
  | 4 | the batch is a production-mesh grad stage: `carhybrid_cloud.yml` launches it on EC2 when the AWS role is configured (`aws/README.md`), otherwise `aws/launch.sh <batch>` by hand |
  | 3 | the arm stopped |
  | 2 | refused; nothing saved |

- **Commands:** `init <layout> <grid>`, `advance`, `reissue <arm>`, `status`. The flags are in `loop.py`'s docstring.
- **The random kind** (`--kind random`): the same rules with random directions in the same metric. It is a control,
  not run by default.

## Not yet

- The rule masks still act after the field, so the gradient holds the masked surface (`grad.py` HeldMasks) instead of
  the masks being part of the numbers. On the team car that is a third of the body's surface. The genome work
  (`carhybrid/EVOLUTION.md`) replaces this.
