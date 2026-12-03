# D Adjoint-screened evolution (the gradient as a free surrogate)

**Code:** [carhybrid/evolve.py](../../carhybrid/evolve.py) `init --arch D` (`screened_children`, and the calibration
of predicted against measured in `advance`). Design: [ARCHITECTURES.md §3D](../../carhybrid/ARCHITECTURES.md).

## How it works

```
per parent with a gradient g and metric M (AWS):
    draw 200 children (mutation within the parent's trust radius, crossover with an elite)
    predict each without CFD:  dT ≈ g · (x_child − x_parent)   (first order, in the parent's own numbers)
    CFD (GitHub) for the best 6 by predicted dT, plus 2 at random (they calibrate the prediction and keep exploring)
```

One adjoint solve prices hundreds of nearby children, so CFD is spent only on children predicted to win. Evolution
still supplies the variety, and the adjoint does the choosing. Each campaign records the measured-against-predicted
calibration (Spearman) from its screened children.

## Run it

```bash
python carhybrid/evolve.py init <campaign> --arch D --kinds surfaces,levelset --seeds 8 --gens 12 --grad-backend aws
```

## Cost

About B's: about 18 GitHub jobs and 2–4 gradients a generation. 12 generations ≈ 220 scores + 30–40 gradients, about
75–150 $, about 2 days.

## Status (2026-12-03)

| | |
|---|---|
| Built | yes |
| Uses the geometry engine | yes, both body types |
| Tested without AWS | 1 unit test (`test_architecture_D_screens_children`) |
| Run on real cars | **never** |
| Blocked by | the production adjoint (Z21, Z22); the geometry engine |
| If the adjoint never works | no fallback any more: ARCHITECTURES.md's "screen by mass alone" was removed (it assumed a heavier car's drag and lift were the best car's, a judgement the CFD should make; DECISIONS X12) |
| Open choice | pool size and step strength (Q12: 200 / 0.6 default; 50 / 800, 0.3 / 1.2) |
