# 01 Evolution (no adjoint)

**Code:** [carhybrid/evolve.py](../../carhybrid/evolve.py) (`--arch A` without `polish`, or `--gens-adjoint-from 99`),
on [genome.py](../../carhybrid/genome.py). Design notes: [carhybrid/EVOLUTION.md](../../carhybrid/EVOLUTION.md).
Shared pipeline: [00_shared](../00_shared/README.md).

## How it works

Each generation, separately for each body type (millable surfaces and the 3-D level set):

1. **Parents:** tournament of 3 over the archive. With no legal car yet, the tournament is on the number of failed
   rules instead (DECISIONS X13).
2. **Children:** crossover with probability 0.4, otherwise mutation. A mutation is 1–3 body moves (bump, ripple,
   offset) of random width per axis up to the whole body, plus layout changes (p 0.3 per child) and wing changes.
3. **Build and score:** each child goes through the rules, the geometry engine and one CFD frame on GitHub. The built
   car is written back into the genome (Lamarckian; Baldwinian is a flag).
4. **More frames for the promising:** the two best single-frame cars get another frame. An elite needs ≥ 2 frames,
   and its value is the mean race time over its frames, with an SE from the pooled frame scatter.
5. **Archive (quality-diversity):** each scored body's shape field is projected onto the principal components of
   all the scored bodies of its type. The archive keeps the fastest car, then every car farther than d in that space
   from every faster elite, with d set so the archive holds 12. Nobody picks a descriptor by hand (DECISIONS X12).

## Run it

```bash
python carhybrid/evolve.py init <campaign> --arch A --kinds surfaces,levelset --seeds 8 --gens 6 --jobs 16
```

Then commit and start the batch it prints (`NEXT_BATCH=`). The workflow's collect step runs
`evolve.py advance <results> <run id>` and dispatches each later generation by itself.

```bash
python carhybrid/evolve.py status <campaign>
```

Options: `--retune` (re-tune a new elite's layout and wing), `--inheritance baldwin`, `--frames 2`, and the BO
placements in [02_bo_layout](../02_bo_layout/README.md).

## Cost

About 16–20 GitHub jobs a generation, about 2.5 h each, free. 6–12 generations ≈ 100–240 scores, about 1–1.5 days.

## Status (2026-12-04)

| | |
|---|---|
| Built | yes |
| Uses the geometry engine | yes, both body types |
| Tested without AWS | 8 unit tests (`tests/test_evolve.py`); synthetic runs of the real code (`tests/test_interaction.py`): finds the combined optimum in 30 % of seeds from the team layout, 0 % from random layouts; single-scale bumps 0 % |
| Run on real cars | gA0 generation 0: 4 scored, 12 illegal. gAL: 16 illegal. gAf: one batch. |
| Blocked by | nothing in the code: on `claude/geo-engine-merged` the team car and 13 of 18 seeds build legal, and the smoke `gsmk` ran three generations by itself (methods/README.md). Dispatch stays paused there until the owner resumes campaigns |

## Campaigns already set up (all held)

| Campaign | Difference |
|---|---|
| gA0 | baseline (BO-0: the layout evolves inside the genome) |
| gAL | seeds start from 16 random legal layouts |
| gA3 | BO-3: champion-body BO, 2 children a generation |
| gA4 | BO-4: BO operator, 2 children a generation |
| gAr | context re-tuning on |
| gAb | Baldwinian inheritance |
| gAf | 2 frames for every car |

## Open choices it settles

Body type (Q2), diversity mechanism (Q6), descriptors (Q7), archive size (Q8), re-tuning (Q9), step sizes (Q10),
frames per car (Q11), inheritance (Q5). See [ARCHITECTURES.md §8](../../carhybrid/ARCHITECTURES.md).
