# C Bilevel: evolution outside, the adjoint loop inside

**Code:** [carhybrid/bilevel.py](../../carhybrid/bilevel.py) (imports `evolve.py`, `loop.py`, `genome.py`). Design:
[ARCHITECTURES.md §3C](../../carhybrid/ARCHITECTURES.md). (ARCHITECTURES.md still says "needs ~1 day of code": the
outer driver has since been built.)

## How it works

```
outer (evolution): layout numbers, wing, body topology and coarse form, seed family
   └─ each individual -> inner: its own loop.py arm, K trust-region iterations with the production adjoint
      fitness = the race time AFTER refinement; the refined car is the individual (Lamarckian)
```

Evolution only decides what a gradient cannot: the discrete choices (wing supports, number of elements, topology,
layout switches) and the gross form. Every candidate is judged at its local optimum, not in its raw state.

## Run it

```bash
python carhybrid/bilevel.py init <campaign> --pop 4 --inner 3 --gens 4 --grad-backend aws
```

```bash
python carhybrid/bilevel.py status <campaign>
```

`init` and each generation print `NEXT_BATCH=` / `NEXT_AWS_BATCH=` for every arm's first stage. When `loop.py advance`
stops a `bl_*` arm, the collect step runs `bilevel.py arm_done <arm>`.

## Cost

Per outer generation: P = 4 individuals × K = 3 inner iterations = 12 gradients and about 50 scores, about 16 h with
the arms in parallel. The design's 8 × 3 is 24 gradients. Over 4 generations: about 48–96 gradients (about 125–500 $)
and 200–400 scores, about 3 days. This is the most expensive method that is built.

## Status (2026-12-03)

| | |
|---|---|
| Built | yes |
| Uses the geometry engine | yes, **surfaces bodies only** (an arm's numbers are the body's control grid) |
| Tested without AWS | 1 unit test (`tests/test_bilevel.py`, one generation) |
| Run on real cars | **never** |
| Blocked by | the production adjoint (Z21, Z22); the geometry engine |
| If the adjoint never works | not viable |
