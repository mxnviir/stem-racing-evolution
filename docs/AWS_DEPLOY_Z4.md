## Addendum to the deploy brief: the coarser-mesh rule Z4 (commit ca44a83, 2026-11-30)

Pull the branch before you run `fz_f0`; this changed `fz_f0` and added batches. Read `docs/DECISIONS.md` row Z4 and
`docs/AWS_TESTS.md` §3 and §5. This explains what the change is, why it was made, and exactly what to do.

### What fz_f0 does now

`fz_f0` computes the team car's adjoint gradient (frame 0) on three meshes:

| case | bg_div | cells | gradient check |
|---|---|---|---|
| `fz_f0_team_bg8.12_k0` | 8.12 | ≈ 0.74 M | no |
| `fz_f0_team_bg10.23_k0` | 10.23 | ≈ 1.24 M | **new: yes** |
| `fz_f0_team_bg12.889_k0` | 12.889 | ≈ 2.12 M (the production mesh) | yes, as before |

Each case scores the car on its mesh with the state kept, then runs DAFoam's drag and lift adjoints on that same
state, maps the sensitivities to the 720 surface numbers (`grad.json`), and checks gates F1–F3. With "fd": true it then
runs the gradient check: the surface is moved along the gradient by ±a and ±a/2, the four moved cars are re-scored,
and the measured drag change is compared with the predicted one.

### Why: the cost of the 2.12 M mesh

A 2.12 M-cell gradient is the expensive part of the whole programme:
- about 2–3.5 h on 64 cores;
- an estimated 340–420 GB of the 512 GB, which leaves little margin;
- needed 8 times in phase 2, and 20+ times later in the adjoint loop (one gradient per step).

At 1.24 M cells a gradient takes about 1.2–2 h and roughly half the memory. A step needs the gradient's **direction**,
and needs that direction to **predict a real drag change**. If the 1.24 M gradient points the same way as the 2.12 M
one, and its predictions hold, it is as useful for steps at about half the cost, and the memory risk disappears.

The rule was written down before any result, so the choice is made by the rule, not by whoever sees the numbers first.

### What changes, and what does not

- **Only where the adjoint gradient is computed may change.** Every verdict on how fast a car is (the score) stays on
  the 2.12 M production mesh: in the loop's line search, in the campaigns, everywhere else.
- In a `*_m` case, the case's own score and its gradient check are both at 1.24 M, because DAFoam must start from a
  converged state on the mesh it differentiates. The link back to production is the comparison in `fz_f0`: the 1.24 M
  gradient must point the same way as the 2.12 M one, which was itself checked against 2.12 M scores.

### The rule (DECISIONS Z4)

After `fz_f0`, run:

```bash
python carhybrid/mesh_compare.py carhybrid/results/fz_f0/fz_f0_team_bg12.889_k0 carhybrid/results/fz_f0/fz_f0_team_bg10.23_k0 carhybrid/results/fz_f0/mesh_compare.json
```

It compares the two cases' race-time gradients `dT_du_s` from `grad.json`. Both are on the same 720-number
parametrisation (grid 24,9,12,9) of the same car and frame. It computes:
- **cosine:** do the gradients point the same way?
- **norm ratio:** reported only.

**The coarse mesh is used only if all of these hold:**
- both cases passed F1, F2 and F3;
- the gradient check passed on both;
- cosine ≥ 0.9.

| exit | means | do |
|---|---|---|
| 0 | the 1.24 M mesh may be used | Phase 2 runs the `*_m` batches: `fz_p1f_team_k1_m`, `fz_p1f_team_k2_m`, `fz_p1f_team_k3_m`, `fz_org_OS0_m`, `fz_org_OS1_m`, `fz_org_OL0_m`, `fz_org_OL1_m`, `fz_org_OL4_m` (or the grouped `fz_p1f_m` / `fz_org_adj_m`). |
| 1 | keep 2.12 M | Phase 2 runs the original batches (`fz_p1f_team_k1` … `fz_org_OL4`, or `fz_p1f` / `fz_org_adj`). |
| 2 | could not compare (a `grad.json` is missing, different parametrisations) | Find out why from the logs (did a case or its gradient check fail to run?), fix it if it is infrastructure, and report. **Don't guess.** |

- **Never run both sets.** The `*_m` batches are the same cases at `bg_div` 10.23.
- **Don't change the 0.9 threshold or the conditions after seeing the numbers.** If you think the rule is wrong, tell
  me why; don't edit it.

### What to report from fz_f0, per mesh

- cells, wall time per phase, peak memory, and the memory guard's prediction for that case;
- GMRES iterations and final residual for drag and lift (a coarser mesh may converge faster or slower);
- F1, F2, F3;
- gradient-check ratios at both step sizes, and the curvature;
- then `mesh_compare.json`: cosine, norm ratio, verdict;
- the phase-2 plan that follows from it: which batches, how many machines, estimated hours and cost.

**Expected times:**
- `fz_f0` now takes about 5.5–8.5 h on one m6a.32xlarge.
- If the rule allows 1.24 M, phase 2 drops from about 20–33 machine-hours to about 12–19.
