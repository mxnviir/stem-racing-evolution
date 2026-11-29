# How evolution and the discrete adjoint work together: candidate architectures and the plan to test them

Written 2026-11-28, before any of them has run. They share the building blocks below. They differ in **where the
adjoint is spent**:

| | Where the adjoint is spent |
|---|---|
| A | only at the end |
| B | on the elites, every generation |
| C | on every individual, before it is judged |
| D | to choose which children get CFD at all |
| E | on every evaluation, to fit a model |

Section 5 is the protocol that picks one with data once AWS is up.

## 0. What all of them share (built, or marked otherwise)

| Block | What | Where it runs | Code |
|---|---|---|---|
| Genome | the whole car: layout numbers, body, rear wing (NACA 0015, 0° AoA); body as millable **surfaces** or a 3-D **levelset** | – | `genome.py` |
| Seeds | organic bodies (streamline, blobs, pods, cppn, team) | anywhere (seconds) | `genome.seed` |
| Variation | bumps, ripples, grow/shrink, crossover, layout and wing changes | anywhere | `genome.mutate/crossover` |
| Rules | rule CSG: the regulations' required solid and required air applied to the body field before the build (default; projection optional); then the builder's masks and referee; the built car written back (fitback) | the job (seconds) | `genome.rule_csg`, `genome.fitback` |
| Build | legal or refused; exact mass, frontal area | GitHub job (~10 min) | `make_car.py --genome` |
| Mass screen | no CFD for a car its own mass already makes too slow | GitHub job | `evolve.py screen` |
| Score | audit protocol (2.1 M cells, 1000 its, mean 200–1000), frame k | GitHub job (~2.2 h, free, 20 at once) | workflow `score` |
| Production gradient | score with state kept + DAFoam D and L (gates F1–F3) + map to the numbers + metric | **AWS** (~315 GB) | `fine_adjoint.sh`, `grad.py`, `genome_grad.py`, `wing_grad.py` |
| Coarse gradient | **not viable** on a 16 GB runner: out of memory at 120 k cells; GMRES stalls at 65 k (DECISIONS O11). Plumbing tests only | – | – |
| Step rule | δ = −(M + λI)⁻¹g at 1 mm RMS; radius in mm; paired, pooled-noise acceptance | – | `loop.py` (LOOP.md) |
| Noise | pooled frame scatter: 0.46 ms between near shapes (P1); 0.69 ms on 20 dof between unfamiliar shapes (seed evolution pooled with G4, DECISIONS E15) | – | `loop.py`, `evolve.py` |

### Unit costs (estimates; marked where they are still to be measured)

| Unit | Wall | Cost | Throughput |
|---|---|---|---|
| Score (GitHub) | ~2.5 h with the build | free | ~150 a day (20 slots, shared with other work) |
| Production gradient (AWS m7a.32xlarge spot) | 1–3 h; to be measured by `aws_scaling` / `f0` | ~1.4 $/h (aws/README.md §6), so ~2–5 $ each | ~8–12 a day per instance |
| AWS instance start and setup | ~25 min | ~0.6 $ | per launch, see I1 |
| Coarse gradient (GitHub) | – | – | not viable (DECISIONS O11) |

### What every architecture inherits for interactions (DECISIONS 6b, the "catamaran" concern)

Every architecture runs on one genome (layout, body and wing together), never on a frozen body. It inherits:
- the motif vocabulary: tunnel, catamaran, side channel, duct; as seeds and as a mutation operator;
- structural niches on the underbody channel depth;
- context re-tuning of a niche's new elite (layout and wing re-tried around the new body);
- surrogates that do not decide outside their data.

On a synthetic problem with the concern's structure, only the joint search with these mechanisms found the combined
optimum: staged 0 %, joint 0 %, joint with them 100 % (`tests/test_interaction.py`). Without motifs or without niches
it fails.

### Where the cloud part runs

AWS, Google Cloud or Oracle Cloud, chosen by the repository variable `CARHYBRID_CLOUD` (carhybrid/cloud/README.md).
The gates and batches below are the same on all three. "AWS" in this page means whichever is chosen.

## 1. The questions only AWS can answer (gates, run first, in this order)

| Gate | Batch | Question | Passes when | If it fails |
|---|---|---|---|---|
| G1 | `aws_smoke` | does the AWS chain work end to end? | grad.json comes back from S3 | fix the infrastructure |
| G2 | `aws_scaling`, `f0` | memory and time at 2.1 M cells | peak < 450 GB; time per gradient measured | smaller mesh or larger instance |
| **G3** | `org_adj` (§6) | **does the adjoint converge and predict on organic, evolved shapes?** The seed evolution's DAFoam converged on 1 of 6 unfamiliar sidepods | ≥ 5 of 6 seeds converge (3 per representation); along-gradient steps beat against-gradient steps by ≥ 3 SE on ≥ 4 of 6 | architectures that need the production adjoint on new shapes (B, C, E) are off; A and D remain, with the coarse or team-shape adjoint |
| G4 | `org_noise` (§6) | frame noise on organic shapes | pooled σ measured on 4 frames of 6 seeds | **done 2026-11-29:** 0.65 ms on 14 dof; the prior is pooled with it (DECISIONS E15) |

G3 is the single most important unknown. Every architecture below says what it does if G3 fails.

## 2. Infrastructure every architecture needs (not yet built)

| | What | Why | Effort |
|---|---|---|---|
| I1 | **AWS worker mode**: one instance stays up and takes runs from an S3 queue until idle for 30 min | a launch per generation costs ~25 min of setup each time | **built** (tested with a fake S3) |
| I2 | **Two-part generations**: `evo_<c>_g<n>` (GitHub) and `evo_<c>_g<n>_aws` (AWS); `evolve.py advance` waits for both | the gradient half must go to EC2 | **built** (dry-run tested) |
| I3 | **`loop.py` on a genome**: layout `genome:<path>`, numbers on its own grid | A and C refine evolved cars with the loop | **built** for surfaces; level set OPEN (DECISIONS E14) |
| I4 | **The level-set path verified**: seeds build legal and score | the lattice-box bug fixed 2026-11-28 | **done**: level-set seeds built legal and scored on GitHub (org_noise, plumb4) |
| – | Architecture switches: `evolve.py --arch A / B / D`, `evolve.py polish` (A's second phase), `bilevel.py` (C) | the bake-off | **built** (dry-run tested); E not built |

## 3. The candidate architectures

### A. Explore, then polish (sequential)

```
GitHub:  evolution, no adjoint (MAP-Elites, both representations) --- N generations --->  top K per representation
AWS:                                                                                   loop.py per finalist (TR + production adjoint)
```

- **Idea:** evolution finds the basin; the adjoint climbs it at the end, where it is trusted most.
- **Per generation:** 20 GitHub jobs, no AWS.
- **Polish:** K = 2 finalists per representation, 10 loop iterations each.
  - Each iteration: 1 AWS gradient plus 2–6 scores (the base is cached).
- **Budget:**
  - 12 generations: ~240 scores, ~1.5 days.
  - Polish: 4 arms × 10 = 40 gradients (~100–200 $) and ~160 scores, ~2.5 days with the arms in parallel.
- **Strengths:**
  - the simplest;
  - the adjoint only runs on a handful of mature shapes;
  - each half can fail alone.
- **Weakness:** selection never sees what a shape could become. A mediocre raw shape with a steep, clean gradient is
  dropped before it is refined.
- **If G3 fails:** polish by evolution alone (no hosted coarse adjoint: DECISIONS O11).
- **Code:** evolution exists (`evolve.py --gens-adjoint-from 99`, i.e. never); needs I3.

### B. Memetic, Lamarckian (built: `evolve.py`)

```
every generation, per representation:  children (mutation / crossover)  +  more frames for the promising
                                       + adjoint children of the best elite (its last gradient, a = 0.5, 1)
                                       + a gradient for the elite that steps next  (AWS)
the refined body is what is inherited
```

- **Idea:** the adjoint is one more variation operator, the strongest one, competing in the same population under the
  same noisy measurement.
- **Per generation:** ~18 GitHub jobs and 2 AWS gradients (one per representation).
  - The gradient taken in generation g feeds generation g + 1 (pipelined).
- **Budget:** 12 generations: ~220 scores and ~24 gradients (~50–120 $), ~1.5–2 days.
- **Strengths:**
  - exploration and refinement at the same time;
  - the refined shape is the parent;
  - the radius adapts per elite.
- **Weakness:** one gradient per representation per generation refines only the best car. Everything else moves by
  chance.
- **If G3 fails:** B is off. A hosted coarse adjoint is not available (DECISIONS O11).
- **Code:** built and dry-run tested; needs I1, I2, I4.

### C. Bilevel: evolution of topology and layout, adjoint optimisation of shape

```
outer (evolution): layout numbers, wing topology, body topology / coarse form, seed family
   └─ each individual -> inner (loop.py): K trust-region iterations with the production adjoint
      fitness = the race time AFTER refinement (Lamarckian: the refined car is the individual)
```

- **Idea:** evolution only decides what a gradient cannot:
  - the discrete choices: wing supports, number of elements, topology, layout switches;
  - the gross form.
  Every candidate is judged at its local optimum, not its raw state. This is the cleanest division of labour, and the
  answer to "seeds and evolution make new geometry, the adjoint modifies it".
- **Per outer generation:** P = 8 individuals (4 per representation), K = 3 inner iterations each.
  - That is 24 gradients and ~100 scores. The inner loops run in parallel: the outer generation takes ~16 h.
- **Budget:** 4 outer generations: ~96 gradients (~250–500 $) and ~400 scores, ~3 days. The most expensive.
- **Strengths:**
  - fitness is potential, not luck;
  - topology and continuous shape each go to the method that can move them;
  - no shape is dropped for being raw.
- **Weaknesses:**
  - few individuals (small populations);
  - an inner loop that stalls (a gate fails) wastes its outer slot.
- **If G3 fails:** not viable (no hosted coarse adjoint either: DECISIONS O11).
- **Code:** needs I3 and an outer driver over loop arms (~1 day).

### D. Adjoint-screened evolution (the gradient as a free surrogate)

```
per parent with a gradient g and metric M (AWS):
    draw 200 children (mutation within the parent's trust radius, crossover with an elite)
    predict each one, no CFD:  dT_aero ~ g . (x_child - x_parent)   (first order, the same numbers)
                               dT_mass  exact (the field's volume; no build)
    CFD (GitHub) for the best 6 by predicted dT, plus 2 at random (they calibrate the prediction and keep exploring)
the measured-vs-predicted ratio per parent scales the next prediction; a parent's gradient is reused
until it is replaced
```

- **Idea:** one adjoint solve prices thousands of nearby children, so CFD is spent only on children predicted to
  win. Evolution still supplies the variety: crossover, multi-bump moves, wing and layout changes. The adjoint does the
  choosing.
- **Per generation:** ~18 GitHub jobs and 2–4 gradients (for the parents of the next generation).
- **Budget:** about B's, ~220 scores and ~30–40 gradients for 12 generations. Because the screen picks the most
  promising of 200 children, each score should be worth more than in B.
- **Strengths:**
  - every score is spent on a predicted improvement;
  - the gradient's value is used many times over;
  - the random 2 measure whether the screening still holds.
- **Weaknesses:**
  - the first-order prediction is only good inside the trust radius, so children must stay near their parent;
  - large exploratory moves need the unscreened share (25 %).
- **If G3 fails:** screen with mass alone (mass is exact; a gross-error screen).
- **Code:** a screening function (child − parent in the parent's numbers; for surfaces the grid difference, for the
  level set the coefficient difference) and a selection hook in `evolve.next_batch`, ~1 day.

### E. Gradient-enhanced surrogate optimisation (exploratory)

```
every evaluation = one AWS fine_adjoint case: it already returns the score on its frame AND the gradient
a gradient-enhanced GP on a learned low-dimensional shape space (PCA of the evaluated bodies, 20-40 numbers;
the gradient projected onto it) -> expected improvement -> the next batch of bodies (decoded back to genomes)
```

- **Idea:** with a gradient attached, each evaluation is worth ~20–40 plain ones to the model in its learned space.
  This is Bayesian optimisation that the adjoint makes high-dimensional.
- **Per round:** 8 AWS cases (score + gradient together).
- **Budget:** 10 rounds: 80 gradients (~200–400 $), 4–6 days on one instance. No GitHub needed.
- **Strengths:** the most information per CFD solve; global model.
- **Weaknesses:**
  - the learned space only spans what has been evaluated (a weak explorer, unless seeded widely);
  - the most code;
  - the newest method here.
- **If G3 fails:** not viable.
- **Code:** ~2–3 days. Run it only if A–D leave a clear gap.

## 4. The representation question cuts across all of them

surfaces against levelset (EVOLUTION.md §2) is a separate question from the architecture. It is answered first and
cheaply: inside B, both representations run side by side at equal shares (`evolve.py` as built). The architecture
bake-off then runs on the winner, or on both if they tie.

## 5. The bake-off: how one gets picked

**Order:**
1. G1–G4 (§1).
2. R: the representation question, within B. 6 generations, ~110 scores and ~12 gradients (~30 $), ~1 day.
3. The architecture bake-off: A, B, C and D at **equal budgets**, from the **same projected seeds** of the winning
   representation, scored the same way. E only if 3 leaves a gap.

**Budget:** each architecture gets 200 GitHub scores and 30 AWS gradients:

| Architecture | Spends its 30 gradients on |
|---|---|
| A | all on polish |
| B | 2–3 per generation |
| C | 3 per individual |
| D | refreshing the parents |

The four run at once, interleaved on the same runners. About 3 days and about 300–450 $ of AWS for all four.

**Measured for each:**

| Metric | How |
|---|---|
| Best car | the best car by posterior mean, re-scored on frames 0–3, paired with the team car and with the other architectures' best cars |
| Progress against cost | best posterior mean against scores and gradients used |
| Adjoint calibration | measured over predicted for every adjoint or screened move |
| Legality | share of children legal; share screened out by mass |
| Diversity | archive cells held |

**The decision rule (fixed now):**
- The architecture whose best car is fastest wins, if it beats the next by ≥ 3 SE paired on 4 frames.
- If not, the cheaper of the tied ones wins, in AWS dollars, then wall time. Both continue if neither is cheaper.
- The winner then runs to the full budget. Its final car goes to the production loop until the loop stops (r < 0.1 mm).

## 6. The test batches, ready to launch

Each runs with `carhybrid/aws/launch.sh <batch>`, or automatically through `carhybrid_cloud.yml` once the repository
variables are set (aws/README.md §5).

| Batch | Cases | Built |
|---|---|---|
| `aws_smoke` | team car, fine_adjoint at 129 k cells, 16 ranks | yes (request.json) |
| `aws_scaling` | the team car's 1.24 M-cell state on 128 / 64 / 32 ranks | yes |
| `f0` | the team car at bg_div 8.12 / 10.23 / 12.889 | yes |
| `org_adj` (G3) | 3 organic seeds per representation (streamline, blobs, cppn): production fine_adjoint at 12.889 (AWS), each projected and built in its job | **ready**: `carhybrid/evolve/batches/org_adj.json` (`org_gates.py prepare`) |
| `org_noise` (G4) | the same 6 seeds on frames 0–3 (GitHub, 24 jobs) | **ready**: `org_noise.json` |
| `org_p1` (G3 marks) | per seed with a usable gradient: base, ±h along δ (h = 0.5 mm RMS), 2 random directions, frames 0–1, built exactly as given (no projection) | `org_gates.py steps <org_adj results>`; judged by `org_gates.py judge` (gates.json) |
| `R` | `evolve.py init R --kinds surfaces,levelset --seeds 8 --gens 6` | ready after I2 |
| bake-off | A, B, C, D campaigns from one seed file | after R and I1–I3 |

## 7. My recommendation, before the data

- **D on top of B** is the most likely winner per dollar: each score goes to a child the adjoint expects to win, and
  evolution still explores.
- **C** is the most principled (each car judged at its local optimum) but costs about three times as much per
  generation. It is worth running because it is the most direct form of "evolution makes the geometry, the adjoint
  modifies it".
- **A** is the control that says whether running the adjoint during evolution is worth anything at all.
- Build order: I4 → I2 → I1 → `org_adj` / `org_noise` (G3, G4) → R → I3 → D's screen → C's outer driver → bake-off.
