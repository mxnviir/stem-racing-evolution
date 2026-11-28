# P3: the stage-1 layout search on OpenFOAM (carhybrid/bo.py)

What it is (rewritten 2026-11-28 after the owner's audit; the earlier text described the evolution builder's own
`simscale_layout.Campaign.ask`, which `bo.py` no longer calls): `bo.py` drives the batches, `bo_model.py` is the model.

## How it works, structurally (checked against the code, 2026-11-28)

1. **What it chooses.** The 12 layout numbers, each in [0, 1]:

   | Group | Numbers |
   |---|---|
   | Car | W (wheelbase), rear (tail), halo_rear |
   | Front wing | fw_z, fw_pieces (a switch), fw_te_gap, fw_tip_y, fw_root_y |
   | Rear wing | rw_chord, rw_half_span, rw_x_le, rw_lift |

   Nothing else. Each car it asks for is built with:
   - the team car's seed body, stretched to that layout, with u = 0;
   - the 22 shape numbers (rear-wing shape, struts, supports) at their defaults;
   - the 134 fixed numbers fixed.
2. **What one data point is.** One build plus ONE CFD run of that exact car, on frame k = car number mod 4. It gives
   whole-car drag and lift, and the build gives its exact mass. It is **not** the best car with that layout: the body
   is not optimised for the layout. Every car asked for is a data point, including bad and failed ones (failures train
   the usable-car model).
3. **How it learns.** Regression on all the data:
   - Gaussian processes for drag, lift and mass without lead (genes → each);
   - the probability that a layout builds and scores;
   - the race model's leftover layout effect.

   Each GP gives a prediction and its uncertainty anywhere in the 12-number space. Race time is not modelled
   directly: it is computed from the predictions through the race model, with the lead/mass kink applied exactly.
4. **How it picks the next cars.**
   - The first 16 are a Sobol set: space-filling, no model.
   - Then, per batch of 8:
     - every legal (W, rear, halo_rear) on the 1 mm grid (66,934 of them) × 3 random draws of the other 9 numbers,
       plus neighbourhoods of the 5 best cars, is scored by **expected improvement**: how much each candidate is
       expected to beat the best car so far, counting its uncertainty;
     - the best 8 are refined by a local search;
     - they are kept at least 0.15 apart.

   Expected improvement trades exploiting (low predicted time) against exploring (high uncertainty) automatically.
   After 48 cars the best 3 and two references are re-scored on 4 frames.
5. **What that means.**
   - It finds the best LAYOUT FOR A FIXED (stretched team) BODY. A layout that only wins with a body made for it is
     invisible to it.
   - With the body now free (evolution) and the builder changed since bo_1 and bo_2 (NACA lock, free loft), its
     place in the method is an open decision: DECISIONS B8.

## The audit and what changed

| # | Finding (owner, 2026-11-28) | Verdict | Fix |
|---|---|---|---|
| 1 | EI used the predictive sd WITH the WhiteKernel noise, and `best = min(y)` (the luckiest frame) | real | EI on latent (noise-free) predictions; best = the lowest posterior mean among timed cars |
| 2 | free 14-parameter ARD MLE on 16-24 noisy points | real | MAP under a log-normal length-scale prior (mean sqrt 2 + log(d)/2, sd sqrt 3: Hvarfner et al. 2024), restarts |
| 3 | 204 k random candidates, a 0.08 ball of 4,000 round the best where switches cannot flip, no acquisition optimisation | real | every legal layout x 3 draws + neighbourhoods (r 0.05 and 0.2) of the best five by posterior mean, switches flipped with p 0.25, coordinate hill-climb of the acquisition from the best 8 |
| 4 | hard 0.12 exclusion ball round unbuildable cars; CFD failures (legal, no T) ignored | real | a model of P(usable car) on every car asked (illegal, crashed, or not scored = 0) multiplies EI |
| 5 | Sobol counted by TIMED cars: bo_1's crashed B008 made bo_2 a second Sobol batch (sobol_used 24 of 48) | real, seen live | Sobol for the first `initial` cars ASKED; more Sobol only if fewer than 8 are timed (and it says so) |
| 6 | the lead/mass kink (6 of bo_1's 15 timed cars overweight, up to +44 ms) poisons a GP on T | real, seen live | T is not modelled: GPs on D20, L20, the car's own mass without lead (exact, from rec.json), and the race model's layout residual; the race mass max(car, 48.2 g) + cartridge applied exactly; the race model's partials at the best timed car |
| 7 | this branch's `search/layout` has 10 evolve genes, the pinned builder 12 | real, a symptom | this branch's `car/` and `search/` are a stale copy; the builder is being vendored (one copy) |
| 8 | the confirm stage ranked cars by `min` | real | finalists by the model's posterior mean (de-noised), else by each car's mean over frames |
| - | (found in testing) the batch collapsed onto one point: with ~10 mN fitted noise the believer hardly lowers the variance at a pick | real | no two picks of a batch closer than 0.15 in the unit cube |

Tests: `tests/test_bo_model.py` (synthetic search with the kink: model/truth correlation > 0.98, picks within 1 ms of the
true optimum, spread out). On bo_1's 15 timed cars: all 15 masses exact from rec.json, the model's best 0.7693 s (the
best single frame 0.7680 s), picks spread (pairwise distance >= 0.7).

Each car: `make_car.py` (the patched builder: evo_patches incl. legality_fixes, the stage-1 car's organic free-form
body, u = 0) -> the audit protocol on ONE frame (k = car number mod 4: the GP's noise term absorbs the frame scatter,
1.75 mN half car) -> race time = the evolution race model at the car's own mass and layout with that frame's drag and
lift (`loop.frame_score`, the same race time the loop uses). An illegal car is kept as "could not be built".

Budget (DESIGN.md P3): 48 cars = the 16-car Sobol start + 4 model batches of 8. Then `bo_confirm`: the three fastest
layouts and two references (L0039, P2's start; the team car) on frames 0-3. **P3's mark:** the best layout beats
L0039 by >= 3 SE in race time, paired by frame; then P2 (the loop) is re-run from it.

Running: `python carhybrid/bo.py init` writes batch `bo_1` into request.json and sets `launch`; a push of that
launches it. The workflow's collect hook runs `bo.py advance` on each finished `bo_*` batch and dispatches the next,
until `bo_confirm` is ingested (exit 3). State: `carhybrid/bo/state.json`, one row per car in `designs.jsonl`.

Tested offline (simulated scores, a known optimum): Sobol start, model batches that close in on the optimum
(distance of gene 0 from it 0.29 -> 0.01 after one model batch), budget stop, confirm with the paired mark.

## Paused (2026-11-28)

The owner: the Bayesian search will run on the newer car later. `state.json` carries `"paused"`, so when bo_2
finishes, `advance` ingests it and stops (exit 3) instead of dispatching bo_3. bo_1 and bo_2 were built before
`rear_wing_shape` and the sidepod cap drop. Their race times describe the older car and should not be mixed with the
newer car's in one GP. Restart: `bo.py init` on a fresh state, after the fixes before compute tests.
