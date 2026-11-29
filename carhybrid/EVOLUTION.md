# Evolution + adjoint: inventing and refining whole cars (design, 2026-11-28)

**Goal (owner):** the fastest car possible, in race time on the audit protocol. Evolution comes up with fresh
geometry, and the adjoint refines it at the same time. Nothing about the car's shape is a fixed parametric family.

## 1. The idea in one paragraph

A population of whole cars is evolved: body, layout and rear wing. Each car is built by the builder and is legal or
refused, then scored by OpenFOAM on the audit protocol. Variation explores:
- organic seeds;
- local bumps and ripples;
- grow and shrink;
- crossover between cars;
- layout and wing changes.

The adjoint exploits: the most promising cars get a DAFoam gradient, and their children include steps along it.
This is Lamarckian, so the refined body is what is inherited. Every child, from any operator, is judged by the same
measured race time with the same noise model. The adjoint proposes and the CFD decides, as in the loop (LOOP.md),
but over a population, so the search can leave a basin that a gradient alone would never leave.

## 2. Two body representations, compared head to head (owner: "try both")

| | **surfaces** (millable) | **levelset** (3-D) |
|---|---|---|
| What the genome is | the Freeform top(x, \|y\|), bottom(x, \|y\|) and side(x, z) control grids, 24 × 9 × 12 absolute numbers in mm, on the layout's own frame | a cubic B-spline field on one fixed 4 mm lattice over the car's box, 76 × 12 × 19 coefficients, the same lattice for every car |
| What it can draw | exactly the bodies a ball mill working from the top, bottom and sides can cut: waists, undercuts from the side, channels from above or below | any topology the field draws (ducts, bridges, holes); the mill then closes what the ball cannot reach, as for any body |
| Rules by construction | `project()`: HiGHS QP onto every rule row the grids can meet (`constraints.build_for`); the 7 % of rows sharper than the grid stay with the masks | `project()`: the coefficients are pushed until required solid is inside, rule air outside and enclosed voids filled (Kaczmarz sweeps); then the masks |
| Adjoint map | exact and linear: `grad.py` with the genome as its own seed and u on its own grid | exact and linear: dφ/dc_j = B_j (`levelset_body.basis`), V_j = −B_j/\|∇φ\| |
| Crossover | grids blended across a plane in the car's normalised frame | coefficients blended node by node across a plane |
| Builder | unchanged (`freeform.Freeform`) | `freeform.field` and `Freeform.from_dict` dispatch on `kind: levelset` (`car/body/levelset_body.py`); run_car, param_body, the nose and nose_split run unchanged |

**Comparison protocol (fixed before any result):**
- Each generation gives each representation half the jobs, on the same frames and runners.
- At the end, each representation's best three cars by posterior mean are re-scored on frames 0–3, paired, together
  with the team car.
- One representation wins if its best beats the other's best by at least 3 SE in race time.
- Otherwise both stay in the search, and evolution's own selection decides where future jobs go: §5,
  representation share.

## 3. What the owner fixed, and how it is built in

- **Wings:** every section is NACA 0015 at 0° angle of attack; everything else is free within the regulations.
  - Done for the rear wing: thickness = 0.15 × the local chord, no camber, at every section. T9.5.2 and T9.5.3 hold
    at any legal chord. `rw_t`, `rw_camber`, `rw_camber_pos` and `rw_tip_t_ratio` are fixed in
    `layout_params.json`, and the loop's wing numbers no longer include them.
  - The front wing was already NACA 0015 and level.
  - **Not yet:** the front wing's other regulation freedoms (sweep, dihedral, taper, endplates, up to three
    elements). They need the front-wing engine extended, which is a builder change: §7.
- **Track and chamber height:** fixed, as they are.
- **Halo–canister loft:** free.
  - The forced solid is now only the rule's part: a 3 mm joint behind the halo's whole rear face
    (`halo_seat.LOFT_JOIN_MM`; the referee's `team_halo_face_joined` still checks the face).
  - The deck from there to the canister is the body's to shape.
  - No internal voids: the surfaces genome cannot make one; the level set fills any enclosed void in `project()`.
  - It "works well with the rest of the car" because it is the same field as the rest of the body, so the same
    operators and the same gradient reshape it.
- **Removed:** the 27.175 mm team sidepod cap (earlier), the stretched team seed as the only body, and the ±6 mm box
  around it.

## 4. Seeds: where fresh geometry comes from

`genome.seed(kind, generator, rng)`. Every generator draws an implicit body in the layout's own frame, which is
then converted to either representation.

| Generator | What it draws |
|---|---|
| `streamline` | superelliptic sections; centre height, width, height and squareness each a random smooth function along the car; tapered at the nose |
| `blobs` | 7–14 ellipsoids chained along the car over a thin spine (a smooth union) |
| `pods` | a fuselage with two side pods, between or across the wheels |
| `cppn` | a streamlined envelope reshaped by a random CPPN of sin, gauss and tanh: lumps, waists, grooves |
| `team` | the team's own body, the incumbent: one seed among the others, not the start of everything |

The organic seeds of the adjoint repository's seed evolution (the voxel fields of the trial car's sidepod region)
live in another car frame and cover the sidepod only. They cannot be used here (see its review). Its lessons are
used: §5.

## 5. One generation (one GitHub batch: 20 jobs, about 2.5–4 h)

| Jobs per representation (10) | What |
|---|---|
| 5 | new children: mutation (1–3 body moves; layout ±0.05 in the unit cube with probability 0.3; wing) or crossover (probability 0.4) of parents picked by tournament from the archive |
| 2 | adjoint children: the best elite's gradient step at a = 0.5 and 1 × its trust radius (LOOP.md's direction and metric) |
| 2 | more frames for promising cars: a car is an elite only once it has ≥ 2 frames |
| 1 | a gradient: a coarse `fine_adjoint` on GitHub (bg_div 4.5) for the elite that will step next; production mesh on AWS once configured |

**Before any CFD:**
- Every child is projected onto the rules and built in its job. An illegal car ends the job in about 10 minutes.
- A car whose mass alone makes it slower than the archive's best by more than 3 pooled SE is not scored (mass is
  exact and costs no CFD). Its race time is predicted with its parent's drag and lift.

**Selection under noise** (the seed evolution's lessons: a single lucky frame chose all three of its finalists, and
the frame noise on unfamiliar shapes was 2.1 mN, not 0.57):
- A car's value is its posterior mean race time over its frames: the CFD and the race model are the only judges. The
  frame scatter is pooled, with a prior of 0.69 ms on 20 dof (DECISIONS E15).
- An elite needs at least 2 frames.
- Tournaments compare posterior means.

**Archive:** quality-diversity on **learned** descriptors (DECISIONS X12; no descriptor is chosen by a person):
- each scored body's own shape, its signed field on a fixed 7 mm grid in the car frame;
- projected onto the 2 leading principal components of the representation's scored bodies, refitted every generation;
- the fastest car is an elite, then every car farther than d in that space from every faster elite, d the smallest
  that keeps 12 elites.

The archive is per representation. Variation names no feature either: body bumps have random widths per axis, from
one control spacing to the whole body, so grooves, ridges or pods can arise without being proposed.

**Representation share:**
- 50/50 for the first 4 generations.
- After that, the share follows each representation's improvement per job over the last 3 generations, with a floor
  of 30 % each.

**Stop and confirm:**
- After the budget (default 12 generations), the best 3 per representation are re-scored on frames 0–3 with the team
  car, as in §2.
- The winner continues in the single-car loop (`loop.py`) on the production-mesh adjoint once AWS is up.

## 6. The adjoint inside evolution

- **Gradients cost a job each** (coarse mesh on GitHub, 1–3 h), so only the elite that steps next gets one.
- **Steps use LOOP.md's metric:**
  - the direction is the steepest descent per mm of surface motion;
  - the radius is in mm RMS and per elite: it grows when its step wins, halves when it loses.
- **Ranking against the population:** a step child is scored like any child and must beat its parent by at least
  3 SE, paired on its frames, to replace it.
- **Gates:** a failed gradient (gates F1–F3) costs that elite its adjoint step this generation, nothing more.
- **Discrete changes stay with evolution:** wing topology, layout switches, the body's topology in the level set.

## 7. State of the code (2026-11-28)

| Piece | State |
|---|---|
| `car/body/levelset_body.py`, freeform dispatch | built; B-spline basis exact against scipy (1e-16) |
| `Freeform.bspline` (local B-spline basis for evolved bodies) | built: without it each rule row reached the whole grid (30 % of the matrix non-zero, coefficients zig-zagging ±60 mm) |
| `carhybrid/genome.py`: 5 generators, both conversions, mutation, crossover, projection, CLI | built |
| build, then write the built car back (`genome.fitback`; DECISIONS G6) | **the default** since projection was measured to erase legal features (a catamaran channel 9–25 mm → 0.2–5 mm); ~1 s surfaces, ~17 s level set |
| projection, surfaces (optional, `"project": "lp"`) | one HiGHS LP (`constraints.project_l1`): violation first, then the L1 movement, plus a curvature penalty on the correction; 2 mm masks; 7–11 s per seed |
| projection, level set (optional) | damped least squares on the violated points, enclosed voids filled; 4–85 s |
| seeds → projection → build legal? | level set, streamline seed: **legal**, one closed piece, adapted to CFD. Surfaces, streamline seed (built before the halo-joint fix): illegal (rear wing found no landing; halo face). Measured at scale by `org_noise` (24 jobs, GitHub) |
| Layout search placements (ARCHITECTURES §4b): `--layouts` (BO-2), `--freeze-layout` (BO-1), `--bo-children N` (BO-4), `--bo-mode champion` (BO-3); `bo.py layouts` exports the BO's best | built, dry-run tested (`tests/test_evolve.py`); synthetic comparison `tests/test_bo_placement.py` |
| Interaction mechanisms (DECISIONS X12): multi-scale bumps, the learned-descriptor archive, re-tuning (opt-in) | built; synthetic test: staged 0 %, joint 0 %, bumps + learned archive 70 %, all three 50 % (20 seeds). The hand-made motif vocabulary, channel niches, axle fade and mass screen were removed |
| `make_car.py --genome`, workflow case type `evo` (rule CSG, build, fitback, descriptors recorded for analysis, score or gradient) | built |
| `carhybrid/genome_grad.py` (level-set adjoint map + metric) | built; exact test passed (`tests/levelset_grad_exact.py`: predicted against finite-difference volume change, ratios 0.978–1.011 on six coefficients); not yet run on a DAFoam result |
| `carhybrid/evolve.py` (driver: archive, pooled noise, adjoint children, shares) | built; dry run on synthetic results (`tests/test_evolve.py`) |
| Rear wing NACA 0015 lock | built; sections checked: t/c = 0.150, symmetric |
| Loft joint (8 mm behind the halo face) | built; a 3 mm joint left the team car's face 88 % backed: under local build test |
| front wing: sweep, dihedral, taper, endplates, elements | **not yet** (builder work) |

## 8. Open questions for the owner

1. **The 28 mm half-width cap** ahead of Ref A and behind the rear wheel, the fixed cargo position and the marking-room
   boxes are not regulation numbers. Should they become free within the regulations? Your answer covered the wings,
   track, chamber and loft.
2. **Budget:** GitHub's 20 concurrent jobs make one generation every 2.5–4 h. 12 generations is about 2 days. More?
