# A Explore, then polish

**Code:** [carhybrid/evolve.py](../../carhybrid/evolve.py) `init --arch A`, then `evolve.py polish`, which starts
[loop.py](../../carhybrid/loop.py) arms. Design: [ARCHITECTURES.md §3A](../../carhybrid/ARCHITECTURES.md).

## How it works

```
GitHub:  evolution, no adjoint (both body types, learned-descriptor archive) --- N generations ---> finalists
AWS:                                                          loop.py on each finalist (trust region + production adjoint)
```

1. **Explore:** plain evolution ([01_evolution](../01_evolution/README.md)) for N generations. No gradient is taken
   (`--arch A` never asks for one).
2. **Polish:** `polish` ranks the surfaces cars by their mean over ≥ 2 frames and makes the best `--top` (default 2)
   into loop arms ([03_adjoint_loop](../03_adjoint_loop/README.md)) of up to `--max-iter` (default 10) iterations each.

Its strengths: it is the simplest, the adjoint only meets a handful of mature shapes, and each half can fail on its
own. Its weakness: selection never sees what a raw shape could become after refinement.

## Run it

```bash
python carhybrid/evolve.py init <campaign> --arch A --kinds surfaces,levelset --seeds 8 --gens 12
```

When the campaign is done:

```bash
python carhybrid/evolve.py polish <campaign> --top 2 --grad-backend aws --max-iter 10
```

## Cost

Explore: about 240 scores, about 1.5 days, free. Polish: 2–4 arms × 10 = 20–40 gradients (about 50–200 $) plus about
80–160 scores, about 2.5 days with the arms in parallel.

## Status (2026-12-04)

| | |
|---|---|
| Built | yes |
| Uses the geometry engine | yes |
| Tested without AWS | the explore half (as 01). **Polish has no test.** |
| Run on real cars | the explore half: all 7 gA campaigns are `--arch A` (see 01); polish never |
| Blocked by | explore: nothing in the code (dispatch paused; see 01). Polish: the production adjoint (Z21, Z22). |
| If the adjoint never works | the explore half alone is method 01 |
| Differs from the design | the code polishes only **surfaces** cars, the top 2 overall; the design said 2 per body type. Level-set cars cannot be loop arms yet. |
