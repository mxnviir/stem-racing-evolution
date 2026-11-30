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
| Build | legal or refused; exact mass | GitHub job (~10 min) | `make_car.py --genome` |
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

Every architecture runs on one genome (layout, body and wing together), never on a frozen body. It inherits only
generic mechanisms; nothing names a feature (DECISIONS X12, owner 2026-11-29):
- multi-scale body bumps (random widths per axis, up to the whole body);
- a quality-diversity archive on learned descriptors (principal components of the scored bodies' own shapes);
- context re-tuning of a new elite's layout and wing (opt-in: `--retune`);
- surrogates that do not decide outside their data.

On a synthetic problem with the concern's structure (`tests/test_interaction.py`, 20 seeds): staged 0 %, plain joint
0 %, bumps + learned archive 70 %, with re-tuning 50 %. Each of the two is necessary: either alone finds 0 %.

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
GitHub:  evolution, no adjoint (learned-descriptor QD, both representations) --- N generations --->  top K per representation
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

## 4b. Where the layout search (Bayesian optimisation) sits: six placements, kept until tested

`bo.py` searches the 12 layout numbers by Gaussian processes and expected improvement (BO.md). The cars it measures
carry the team body stretched to each layout. So its answer is the best layout **for the team body**, and the
question is where, if anywhere, that answer should enter (owner, 2026-11-29; DECISIONS B8).

| | Placement | How it runs on real cars | Built |
|---|---|---|---|
| BO-0 | **None.** The layout evolves inside every genome, with the body and wing | `evolve.py init <c>` (default) | yes |
| BO-1 | **BO first, then freeze** (the owner's question). The BO's best layout is fixed, and evolution and the adjoint work on body and wing only | `bo.py init` → BO runs to its confirm stage → `bo.py layouts L.json` → `evolve.py init <c> --layouts L.json --freeze-layout` | yes |
| BO-2 | **BO first as a warm start.** The seeds start from the BO's best layouts, and evolution keeps changing them | as BO-1, without `--freeze-layout` | yes |
| BO-3 | **Champion-body BO.** BO over layouts for the current best body alone: its data are that body's own cars | `evolve.py init <c> --bo-children 2 --bo-mode champion` | yes |
| BO-4 | **BO as an operator inside evolution.** A GP over (layout numbers + the body's learned descriptors), trained on every car evolution scored, chooses the layout of 2 children of the best elite per generation | `evolve.py init <c> --bo-children 2` | yes |
| BO-5 | **Bilevel BO.** Each layout BO proposes is valued after a short shape refinement of the body | as architecture C with an EI outer loop instead of evolution | **no**: built only if the test below favours it (about a day; the outer driver of `bilevel.py`) |

A variant inside BO-3 and BO-4: they model the race time directly (`bo_model.MapGP`), not decomposed into drag, lift
and mass as `bo.py` does (B1). The decomposed model needs the race model's derivatives at each evolved car; it is the
thing to try if the direct model proves rough.

> **WITHDRAWN (2026-11-29, audit; DECISIONS X12 result):** the toy did not run what `evolve.py` runs. Its archive
> saw the layout as well as the body, its seeds had their own layouts while `evolve.py` starts all at the team
> layout, and its EI used noisy predictions, with BO-4 picking two neighbouring layouts. With the archive on the body
> alone, BO-0 found the combined car in 15 %, not 70 %. The numbers below are kept only as a record; the test is to
> be redone to match the code.
>
> **Redone (2026-11-30; DECISIONS "X12 redone"):** the tests now drive `evolve.py`, `genome.py`, `bo_model.py` and
> `bo.py`'s logic themselves on the toy (12 real layout numbers, w = fw_tip_y). Found the combined car, 20 seeds each,
> Wilson 95 %: from the team layout BO-0 30 % [15, 52], BO-1 0 % [0, 16], BO-2 0 % [0, 16], BO-3 5 % [1, 24],
> BO-4 0 % [0, 16], BO-5 5 % [1, 24]; from random legal layouts (gAL) BO-0, BO-3 and BO-4 all 0 % [0, 16]. BO-0's lead
> over BO-1/2/4 is p 0.02 each (Fisher; nominal, many comparisons): a hint. Only BO-1's 0 % is structural. B8 stays
> OPEN for test L.

**Synthetic test** (`tests/test_bo_placement.py`). The catamaran-structured problem (the best layout without
the tunnel is the wrong one with it), 20 seeds, 400 evaluations each, and nothing in any search knows the answer:

| Placement | Found the combined optimum | Mean true time of the best car |
|---|---|---|
| BO-0 none | **70 %** | −0.138 |
| BO-1 freeze | 0 % | +0.008 |
| BO-2 warm start | 0 % | +0.007 |
| BO-3 champion, alternating | 0 % | +0.006 |
| BO-4 operator | 35 % | −0.068 |
| BO-5 bilevel | 15 % | −0.024 |

- Freezing a layout chosen on the plain body can never reach the combined optimum, which answers the owner's question
  on this problem.
- Even a warm start strands the population at the plain-body optimum.
- What the toy cannot show: its layout is one number, so BO's real strength, its sample efficiency over 12 numbers,
  is not exercised. It measures the risk of each placement, not BO's value. That is the real-car test's job.

**Real-car test L (needs only GitHub: no gradients).** It runs after gate G3 and test R, on the winning
representation, at equal budgets:
1. The BO stage for BO-1 and BO-2: `bo.py`, 48 cars plus its confirm stage (12 runs), about 60 scores, shared by both.
2. BO-0, BO-1, BO-2, BO-3 and BO-4, each an evolution campaign of 6 generations × 20 jobs from the same seeds. Each
   gets 120 scores, and BO-1 and BO-2 are charged the BO stage's 60 as well.
3. Measured for each: the best car by posterior mean, re-scored on frames 0–3 and paired with the others' best cars;
   the improvement against the scores used; and, for BO-3 and BO-4, the win rate of their children against ordinary
   children.
4. **Decision rule, fixed now:** the fastest best car wins if it beats the next by ≥ 3 SE paired on 4 frames. Within
   that margin, the cheaper placement wins (BO-0 costs no BO stage).
5. BO-5 is built and tested only if BO-4 beats BO-0 here, the evidence that a model of layouts adds something.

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

## 8. Every open choice, its options, and the test that settles it

Choices that cannot be made before data stay open, with all their options built where cheap. "Ready" means the test
can be launched today; "after G3" means it needs a working production adjoint.

| # | Choice | Options | Test | Ready |
|---|---|---|---|---|
| Q1 | Optimisation architecture (E1) | A explore-then-polish, B memetic, C bilevel, D adjoint-screened, E gradient-enhanced surrogate | the bake-off, §5 | after G3 (E not built) |
| Q2 | Body representation | millable surfaces, 3-D level set | R: both inside B at equal shares, §5 | after G3 (or within A without gradients: ready) |
| Q3 | Where the layout search sits (B8) | BO-0 … BO-5 | L, §4b | ready (BO-5 not built) |
| Q4 | How the rules meet the genome (G6 / G6b) | rule CSG (default), LP projection (`project: lp`), as given (`project: none`) | build-only batch on GitHub, the same 24 seeds and 24 children three ways: legal share, how far the build moved the genome (fitback distance), then the scores of the legal ones | ready |
| Q5 | Inheritance | Lamarckian (the built car is written back: default), Baldwinian (the genome is kept, scored as built) | inside B, two campaigns from the same seeds, 6 generations each | ready (Baldwinian: a flag, ~1 h of code) |
| Q6 | Diversity mechanism (X12) | learned-descriptor archive (default), plain (μ + λ), novelty search on the learned descriptors | synthetic (done: archive needed, plain 0 %), then inside B on real cars | ready (novelty: ~2 h of code) |
| Q7 | What the learned descriptors are learned from | the body's shape field (default), the surface pressure of its own CFD | archive coverage and best car inside B | shape: ready; pressure: needs the score to keep the surface field (~half a day) |
| Q8 | Archive size and latent dimension | 12 elites, 2 dimensions (default); 6 / 24; 3 dimensions | inside B, as Q6 | ready (parameters) |
| Q9 | Context re-tuning (X5) | off (default), on (`--retune`) | synthetic (done: no benefit, 70 % against 50 %), then inside B | ready |
| Q10 | Mutation step sizes (G11) | fixed scales (default), self-adaptive (each genome carries its own step size, as an evolution strategy) | inside B | fixed: ready; self-adaptive: ~2 h of code |
| Q11 | Frames per car (E3, E9) | 1 then more for the promising (default), 2 always | inside B: improvement per score | ready |
| Q12 | D's screen size and step (E11) | pool 200, strength 0.6 (default); 50 / 800, 0.3 / 1.2 | the screen's measured calibration in the bake-off | after G3 |
| Q13 | C's population and inner iterations (E13) | 4 × 3 (default), 8 × 1, 2 × 6 | inside the bake-off if C leads | after G3 |
| Q14 | Loop re-lines (L7) | 2 (default), 1, 3 | logged per arm in the first loop arms | after G3 |
| Q15 | Held wing numbers (W1) | moved by the line search only (default), by evolution only | first loop arms with `--wing` | after G3 |
| Q16 | Representation share (E6) | 50/50 for 4 generations, then by improvement (default); fixed 50/50 | inside R | after G3 |
| Q17 | Level-set lattice spacing (G2) | 4 mm (default), 3 mm, 6 mm | inside R, if the level set wins | after G3 |
| Q18 | Seed families (G5) | streamline, blobs, pods, CPPN, team (equal shares). `pods` is a human design idea (twin side pods): the owner decides whether it stays | which families' descendants become elites, in R | ready |
| Q20 | Which methods move the wing and support shape numbers (35: rear wing, rear struts, front chord and pylons, wheel supports) | evolution only (built, 2026-11-29); evolution + the adjoint loop (rear wing built: 14 of 21 numbers usable; front wing and wheel supports need a `wing_grad` extension); + the BO (34 more dimensions: its GP would need a structured kernel) | inside B: improvement per score of `shape` mutations vs body moves; then the loop arms with `--wing` | evolution: ready; adjoint (rear): after G3 |
| Q19 | The layout model inside evolution | direct race time (BO-3, BO-4 as built), decomposed drag / lift / mass (as `bo.py`, B1) | inside L, if BO-4 wins | after L |

## 9. What remains that is not a test

| | What | Who | Size |
|---|---|---|---|
| R1 | Pick a cloud, run its one-time setup script, set the repository variable `CARHYBRID_CLOUD` (cloud/README.md) | owner | an hour. It unlocks G1–G3 and every gradient |
| R2 | Decide on the `pods` seed family (Q18) | owner | – |
| R3 | The builder's part engines are still parametric designs, not shaped by the CFD: the wheel supports (sized for their loads), the rear-wing struts' landing, the nose split and its joint, the tether guides | build, if the owner wants them free | days: each engine becomes a shape the rules and the loads constrain, like the body |
| R4 | Front-wing freedoms the owner allows (V4: sweep, dihedral, taper, endplates, up to 3 elements, all NACA 0015 at 0°) | build | about a day for a front-wing engine extension |
| R5 | Level-set cars as loop arms (E14), needed for A's polish and C on the level set | build | about a day |
| R6 | Architecture E, and BO-5 | build, only if their tests are reached | 2–3 days and about a day |
| R7 | Known build failures to fix if they recur at scale: the halo face's outer edge (OS0: 96.8 % backed), the nose joint on narrow bodies (the pods-based catamarans), rear wings with no landing on LP-projected bodies | fix from the evidence of R and L | – |
| R8 | `genome_grad.py` and `grad.py` on real production DAFoam output (their exact tests passed; never run on a real adjoint) | the first cloud gradient, G1 | – |
