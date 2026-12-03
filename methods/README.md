# The optimisation methods: one folder each

Status as of **2026-12-03**. Every folder holds a README: how the method works, its code, the exact commands, what it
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

| Method | Cost per campaign | $ / days | Built | Uses the geometry engine | Tested without AWS | Run on real cars |
|---|---|---|---|---|---|---|
| 01 Evolution | ~240 GitHub scores | free / ~1.5 d | yes | yes, both bodies | unit tests + synthetic runs of the real code | partly: gA0 g0 (4 scored, 12 illegal), gAL (16 illegal), gAf; the rest held |
| 02 BO | inside 01, or a first stage | free | BO-0 … BO-4 yes, BO-5 no | yes (layout numbers) | unit tests + synthetic runs | bo_1 (24 cars) on an older builder; paused by the owner |
| 03 Loop | 1 AWS gradient + 2–6 scores per step | ~3–5 $ a step | yes | yes, surfaces bodies only | 15 unit tests | team car: P0 gradient, P1 check passed; never with a production gradient |
| A | ~240 scores; then 40 gradients + ~160 scores | ~100–200 $ / ~4 d | yes | yes; polish surfaces only | evolution half tested; polish has no test | evolution half only |
| B | ~220 scores + ~24 gradients | ~50–120 $ / 1.5–2 d | yes | yes | unit tests (two-part generation) | never |
| C | ~400 scores + ~96 gradients | ~250–500 $ / ~3 d | yes (`bilevel.py`) | yes, surfaces only | 1 unit test | never |
| D | ~220 scores + ~30–40 gradients | ~75–150 $ / ~2 d | yes (`--arch D`) | yes | unit test (screening) | never |
| E | 80 AWS cases | ~200–400 $ / 4–6 d | **no** | – | – | – |

Test suite on 2026-12-03 (`python -m pytest carhybrid/tests`): **45 of 45 pass** (the two synthetic files take ~30 min).

## What blocks them now

1. **The geometry engine builds no legal car** (`geo_fix1`, after commit `b81d921`: 0 of 19, the team car included).
   Campaign dispatch is paused (`carhybrid/DISPATCH_PAUSED`). This blocks every method on real cars. The engine
   (`car/`, `search/`, `cfd/`) belongs to another person and is not changed from here.
2. **The production adjoint does not converge on the 2.12 M team car** (DECISIONS Z21, Z22: GMRES breaks down at
   ILU fill 2 and 1, stagnates at fill 0, on the time-averaged flow). The flow is unsteady at every iteration count
   tried (Z25). This blocks 03, A's polish, B, C, D and E. The diagnostic `fz_diag_snap` (Z23) tests the un-averaged
   flow; if that fails too, the steady adjoint does not work for this car and only 01, 02 and A's first half remain.
3. **Never exercised for real:** the gradient → level-set body map (`genome_grad.py`), GitHub launching AWS by itself,
   a production gradient turned into a scored step.

## Free checks not yet done (no AWS, no money, no geometry-engine change)

1. A multi-generation rehearsal of A's polish, B, C and D with a fake CFD and a fake gradient (polish has no test).
2. The smoke run's real gradient (`carhybrid/results/fz_smoke/.../grad.json`) through `loop.py`'s step.
3. The level-set gradient's exact test redone (`carhybrid/tests/levelset_grad_exact.py`).
4. The GitHub → AWS hand-off (`carhybrid.yml`, `carhybrid/dispatch.sh`, `carhybrid_cloud.yml`) checked as files.

## Where the rest is

- Design of the architectures and the bake-off that picks one: [carhybrid/ARCHITECTURES.md](../carhybrid/ARCHITECTURES.md)
- Every decision with its reason: [docs/DECISIONS.md](../docs/DECISIONS.md)
- AWS tests, gates and results: [docs/AWS_TESTS.md](../docs/AWS_TESTS.md), [docs/AWS_RESULTS.md](../docs/AWS_RESULTS.md)
- Whole-car pipeline status: [carhybrid/STATUS.md](../carhybrid/STATUS.md)
