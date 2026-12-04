# The optimisation methods: one folder each

Status as of **2026-12-04** (branch `claude/geo-engine-merged`: this pipeline merged with the repaired geometry engine). Every folder holds a README: how the method works, its code, the exact commands, what it
costs, what has been tested, and what blocks it now. **The code itself stays in `carhybrid/`** (owner, DECISIONS Z26):
the methods share most of it, and the workflows, the AWS launcher and the tests call it by those paths. The folders here
are the map to it.

| Folder | Method | Adjoint used | One line |
|---|---|---|---|
| [00_shared](00_shared/README.md) | the pipeline every method uses | – | design → rules → build → score → (gradient) |
| [01_evolution](01_evolution/README.md) | evolution alone | no | mutate and cross whole cars, keep a diverse archive |
| [02_bo_layout](02_bo_layout/README.md) | Bayesian layout search, placements BO-0 … BO-5 | no | a model of drag, lift and mass picks the layout numbers |
| [03_adjoint_loop](03_adjoint_loop/README.md) | adjoint trust-region loop | every step | one gradient, three step lengths, accept on a paired score |
| [A_explore_then_polish](A_explore_then_polish/README.md) | A: evolution, then the loop on the finalists | at the end | evolution finds the basin; the adjoint climbs it |
| [B_memetic](B_memetic/README.md) | B: memetic, Lamarckian | 2 gradients per generation | gradient children of the best elite compete with the rest |
| [C_bilevel](C_bilevel/README.md) | C: evolution outside, the loop inside | every individual | every car judged after its own refinement |
| [D_adjoint_screened](D_adjoint_screened/README.md) | D: the gradient picks which children get CFD | per parent | one gradient prices 200 children; CFD for the best 6 + 2 random |
| [E_gradient_surrogate](E_gradient_surrogate/README.md) | E: gradient-enhanced surrogate | every evaluation | not built |

## Comparison

| Method | Cost per campaign | $ / days | Built | Uses the geometry engine | Tested without AWS | Run on real cars | On the merged engine (2026-12-04) |
|---|---|---|---|---|---|---|---|
| 01 Evolution | ~240 GitHub scores | free / ~1.5 d | yes | yes, both bodies | unit tests + synthetic runs of the real code | partly: gA0 g0 (4 scored, 12 illegal), gAL (16 illegal), gAf; the rest held | **ran by itself on GitHub** (smoke `gsmk`, arch A: 4 of 4 random seeds legal and scored on 2 frames, advanced to generation 2 with no hand-off) |
| 02 BO | inside 01, or a first stage | free | BO-0 … BO-4 yes, BO-5 no | yes (layout numbers) | unit tests + synthetic runs | bo_1 (24 cars) on an older builder; paused by the owner | **ran by itself** (smoke: search → model → confirm → done; best layout 22.2 ± 0.6 ms ahead of the reference); layout route legal after R2 / R3 |
| 03 Loop | 1 AWS gradient + 2–6 scores per step | ~3–5 $ a step | yes | yes, surfaces bodies only | 15 unit tests | team car: P0 gradient, P1 check passed; never with a production gradient | line stage: 8 step cars built and scored from the stored fz_smoke gradient (plumbing only); its steps saturate the number box (open) |
| A | ~240 scores; then 40 gradients + ~160 scores | ~100–200 $ / ~4 d | yes | yes; polish surfaces only | evolution half tested; polish has no test | evolution half only | explore half as 01; polish = 03's line stage |
| B | ~220 scores + ~24 gradients | ~50–120 $ / 1.5–2 d | yes | yes | unit tests (two-part generation) | never | its gradient maps pass their exact tests on the merged engine (level set, layout link; wing below); a gradient child never built (no gradient without AWS: O11) |
| C | ~400 scores + ~96 gradients | ~250–500 $ / ~3 d | yes (`bilevel.py`) | yes, surfaces only | 1 unit test | never | never; its inner arms are 03's loop |
| D | ~220 scores + ~30–40 gradients | ~75–150 $ / ~2 d | yes (`--arch D`) | yes | unit test (screening) | never | as B: maps tested, never run |
| E | 80 AWS cases | ~200–400 $ / 4–6 d | **no** | – | – | – | – |

Test suite on 2026-12-03 (`python -m pytest carhybrid/tests`): **45 of 45 pass** (the two synthetic files take ~30 min).

## What blocks them now

1. ~~The geometry engine builds no legal car~~ **(fixed on `claude/geo-engine-merged`).** On the merged engine: the
   team car and 13 of 18 G3 seeds legal (integ4, the same 13 as geo_final); fitted (Lamarckian) surfaces seeds 9 of 9
   rebuilt as given; the layout route (BO) legal for the team layout and for BO's own layouts after DECISIONS §6g
   R2 / R3. Still failing: OL0, OS4 (T8.7 to the nose, within the 20-build placement budget: OS4 by 0.012 mm), OS3
   (supports' flush underside), OS10 / OS11 (floors too high for the supports: Phase 5). Dispatch stays paused on
   the merged branch (`carhybrid/DISPATCH_PAUSED`) until the owner resumes it; the smoke runs below ran on throwaway
   branches without the file.
2. **The production adjoint does not converge on the 2.12 M team car** (DECISIONS Z21, Z22: GMRES breaks down at
   ILU fill 2 and 1, stagnates at fill 0, on the time-averaged flow). The flow is unsteady at every iteration count
   tried (Z25). This blocks 03, A's polish, B, C, D and E. The diagnostic `fz_diag_snap` (Z23) tests the un-averaged
   flow; if that fails too, the steady adjoint does not work for this car and only 01, 02 and A's first half remain.
   Nothing in the geometry engine can fix this.
3. **Never exercised for real:** GitHub launching AWS by itself, a production gradient turned into a scored step, a
   B / C / D generation.

## Checked on the merged engine (2026-12-04, all on GitHub, no AWS)

| Path | Result |
|---|---|
| Build: rule CSG / LP / none (Q4 redone, `q4m_rules`) | 13 / 12 / 10 of 18 legal (CSG stays the default; DECISIONS §6g R5) |
| Score (frame 0, 2.1 M cells) | OL1 242.1 mN, OS5 253.2 mN; wheels as built, the CFD copies sunk by adapt as before |
| 01 Evolution, arch A (`gsmk` on `claude/geo-evo-smoke`) | ran its 3 generations by itself (advance, dispatch, commit): 4 of 4 random seeds legal and scored on 2 frames; 2 of 4 mutated children legal (one failed T8.6.1 before its fix, one `cut_boxes`) |
| 02 BO standalone (`claude/geo-bo-smoke`) | bo_1 → bo_2 → confirm → done by itself. Found and fixed on the way: unsupported rear wings over the rear wheel (R3, the same on the owner's branch) and a stale result read from an earlier run of the same batch name (R7) |
| 03 Loop line stage (`claude/geo-loop-smoke`) | the stored fz_smoke gradient (F3 missed: plumbing only) → direction → 3 step cars + base, all 8 legal and scored → judged "too big" → stopped as set. **Found:** most numbers hit the ±1 box at the shortest step (DECISIONS §7), so the built steps are not the computed direction |
| Gradient maps' exact tests | level set ratios 0.98–1.01; layout link 18 of 18 (0.92–1.09); wing 15 pass + 6 correctly held of 21 |
| Unit tests | `carhybrid/tests` all pass; the engine suite (`tests.yml`, 13 shards) all green at e29d82b, the first green run in the repository's recent history |

## Where the rest is

- Design of the architectures and the bake-off that picks one: [carhybrid/ARCHITECTURES.md](../carhybrid/ARCHITECTURES.md)
- Every decision with its reason: [docs/DECISIONS.md](../docs/DECISIONS.md)
- AWS tests, gates and results: [docs/AWS_TESTS.md](../docs/AWS_TESTS.md), [docs/AWS_RESULTS.md](../docs/AWS_RESULTS.md)
- Whole-car pipeline status: [carhybrid/STATUS.md](../carhybrid/STATUS.md)
