# 02 Bayesian layout search (BO-0 … BO-5)

**Code:** [carhybrid/bo.py](../../carhybrid/bo.py) (the standalone search), [carhybrid/bo_model.py](../../carhybrid/bo_model.py)
(the model), and the BO hooks in [carhybrid/evolve.py](../../carhybrid/evolve.py). Design notes:
[carhybrid/BO.md](../../carhybrid/BO.md); placements: [ARCHITECTURES.md §4b](../../carhybrid/ARCHITECTURES.md).

## How it works

The search covers the 12 layout numbers: wheelbase, rear axle to tail, halo to tail, front-wing pieces, height, gap,
root and tip, and rear-wing chord, half span, position and height.

1. **Start:** Sobol points for the first 16 cars.
2. **Model:** the model is split by what it predicts:
   - Gaussian processes on whole-car drag and lift, with a noise term;
   - the car's own mass, which is exact;
   - the probability that a car builds usable;
   - the race model's layout residual.

   These are combined through the race model's partials, with the exact lead/mass kink. Hyper-parameters are MAP
   under a length-scale prior (`MapGP`).
3. **Pick:** Monte-Carlo expected improvement against the best posterior mean of a timed car. Candidates are every
   legal layout plus neighbourhoods of the best five, followed by a local hill-climb. The batch is filled with the
   kriging believer.
4. **Confirm:** when the budget is spent, the three fastest layouts are scored on frames 0–3.

## Where it sits relative to evolution (the six placements)

| | Placement | How to run it | Built |
|---|---|---|---|
| BO-0 | none: the layout evolves inside every genome | `evolve.py init <c>` (default) | yes |
| BO-1 | BO first, then freeze its best layout | `bo.py init` → … → `bo.py layouts L.json` → `evolve.py init <c> --layouts L.json --freeze-layout` | yes |
| BO-2 | BO first, as a warm start | as BO-1 without `--freeze-layout` | yes |
| BO-3 | BO over layouts for the current best body only | `evolve.py init <c> --bo-children 2 --bo-mode champion` | yes |
| BO-4 | BO as an operator inside evolution, over layout numbers + body descriptors | `evolve.py init <c> --bo-children 2` | yes |
| BO-5 | bilevel: each layout valued after a short shape refinement | as C with an EI outer loop | **no** (~1 day) |

## Run the standalone search

```bash
python carhybrid/bo.py init --budget 48 --batch 8 --initial 16
```

```bash
python carhybrid/bo.py status
```

```bash
python carhybrid/bo.py layouts L.json --top 4
```

Each `advance` writes the next batch into `carhybrid/request.json`, and the workflow dispatches it.

## Cost

The standalone search costs its budget in GitHub scores (48 + 12 to confirm), free, about 1 day. BO-3 and BO-4 cost
nothing extra: they choose the layout of 2 of a generation's children.

## Status (2026-12-04)

| | |
|---|---|
| Built | BO-0 … BO-4 yes; BO-5 no |
| Uses the geometry engine | yes |
| Tested without AWS | `tests/test_bo_model.py` (2), `tests/test_evolve.py` placement tests (2). Synthetic runs of the real code, combined optimum found from the team layout: BO-0 30 %, BO-1 0 %, BO-2 0 %, BO-3 5 %, BO-4 0 %, BO-5 5 %. Only BO-1's 0 % is structural; the rest is a hint at 20 seeds (DECISIONS B8). |
| Run on real cars | bo_1: 24 cars on an older builder; paused by the owner until the newer car |
| Blocked by | the real-car test L (which placement) is held; dispatch paused. The engine no longer blocks it: the BO smoke ran search → confirm by itself on the merged engine (DECISIONS §6g R3, R7) |
