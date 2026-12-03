# B Memetic, Lamarckian

**Code:** [carhybrid/evolve.py](../../carhybrid/evolve.py) `init --arch B` (the default), with
[grad.py](../../carhybrid/grad.py) (surfaces) and [genome_grad.py](../../carhybrid/genome_grad.py) (level set).
Design: [ARCHITECTURES.md §3B](../../carhybrid/ARCHITECTURES.md).

## How it works

The adjoint is one more variation operator, competing in the same population under the same noisy measurement. Each
generation, for each body type:

1. **Evolution children** and extra frames for the promising, as in [01_evolution](../01_evolution/README.md).
2. **Two adjoint children** of the best elite, stepped along its last gradient (a = 0.5 and 1 × its own trust radius,
   in the metric direction of LOOP.md).
3. **One gradient** (AWS) for the elite that steps next. A gradient taken in generation g feeds generation g + 1, so
   the GitHub and AWS halves run side by side.
4. The refined body is what is inherited (Lamarckian).

A generation is written as two batches, `evo_<c>_g<n>` (GitHub) and `evo_<c>_g<n>_aws` (AWS). `advance` waits for both
(exit 5) before writing the next generation.

## Run it

```bash
python carhybrid/evolve.py init <campaign> --arch B --kinds surfaces,levelset --seeds 8 --gens 12 --grad-backend aws --gens-adjoint-from 1
```

The default `--grad-backend github` is not usable: coarse gradients do not fit a 16 GB runner (DECISIONS O11).

## Cost

About 18 GitHub jobs plus 2 AWS gradients a generation. 12 generations ≈ 220 scores + 24 gradients, about 50–120 $,
1.5–2 days.

## Status (2026-12-03)

| | |
|---|---|
| Built | yes |
| Uses the geometry engine | yes, both body types |
| Tested without AWS | unit tests: a campaign, waiting for both halves (`tests/test_evolve.py`), Baldwinian inheritance and two frames |
| Run on real cars | **never** |
| Blocked by | the production adjoint (Z21, Z22); the geometry engine |
| Never exercised for real | `genome_grad.py` on DAFoam output; GitHub launching the AWS half by itself |
| If the adjoint never works | B is off |
