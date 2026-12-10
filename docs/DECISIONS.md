# Decision log (2026-11-28 session onward)

Every choice made in the adjoint loop, the layout search, the builder, the genomes and the evolution driver, with
the reason for it. Where the reason is not strong enough to choose before testing, the alternatives are listed under
**OPEN** with the test that will decide. The plans themselves:
- [carhybrid/ARCHITECTURES.md](../carhybrid/ARCHITECTURES.md): the five evolution + adjoint architectures, the AWS
  gates and the bake-off;
- [carhybrid/EVOLUTION.md](../carhybrid/EVOLUTION.md): genomes, seeds and the driver;
- [carhybrid/LOOP.md](../carhybrid/LOOP.md): the trust-region loop;
- [carhybrid/BO.md](../carhybrid/BO.md): the layout search.

Legend:
- **OWNER**: the owner decided.
- **CHOSEN**: decided, with the reason given.
- **OPEN**: several designs kept until a test decides.

---

## 1. Owner decisions (recorded as given)

| # | Decision | Where it acts |
|---|---|---|
| O1 | Goal: the best car in race time on the audit protocol; not beating another method | everything |
| O2 | Work on `claude/focused-turing-sk9uhe`; the owner merges | branch |
| O3 | Vendor the car builder and own it | `car/`, `search/`, `cfd/` (docs/VENDORED_BUILDER.md) |
| O4 | No SimScale compute: remove it | removed; history kept in result records |
| O5 | Try both body representations, millable surfaces and a 3-D level set, and see which is better | `genome.py`, ARCHITECTURES §4 |
| O6 | Wings: NACA 0015 and 0° AoA are the only limits beyond the regulations | `rear_wing_engine.T_C` |
| O7 | Track and chamber height stay fixed (track revised 2026-11-30, O12: the front track may move inboard) | unchanged so far |
| O8 | The halo–canister loft may be optimised; no internal voids; it must fit the rest of the car | `halo_seat.LOFT_JOIN_MM`, `genome._project_levelset` |
| O9 | Compute on GitHub Actions now; everything ready for AWS | `carhybrid_cloud.yml`, aws/README §5 |
| O10 | The owner's audit of bo.py and loop.py: implement what is legitimate | BO.md table, LOOP.md |

- **O11 (2026-11-29): gradients need a production-size machine. GitHub-hosted runners can test the plumbing only.**
  - *Evidence* (plumb3 and plumb4, 16 GB runners, 4 cores, the Krylov adjoint DAFoam needs for k-ω SST):

    | Mesh | What happened |
    |---|---|
    | bg_div 4.2 (~120 k cells) | The adjoint's Jacobian colouring outgrew the 12 GB cap and was killed |
    | bg_div 3.4 (~65 k cells, y+ up to 188) | The colouring fit (24 min), but GMRES stalled: 3.2e-2 → 2.43e-2 in 6000 iterations, PETSc reason −3. The post-solve product dR/dXv was then killed for memory |

  - *Why it stalls:* the vendored research diagnosed this on 2026-11-20. A steady discrete adjoint of a flow that
    is not truly steady (the production scheme's wake) stalls just like this, and converged once the flow was
    steady. The production-mesh P0 adjoint of this branch converged (reason 2, 1753 iterations). A coarse,
    wall-unresolved mesh is a poor linearisation point. The fixed-point adjoint, the low-memory alternative,
    does not support k-ω SST in DAFoam v5.1.1.
  - *What GitHub has validated:* build, adapt, score with kept state, steadiness (F2), the decomposePar fallback,
    the DAFoam case from the kept state, and DAFoam's primal against the pipeline (drag and lift within 0.04 %:
    gate F1 would pass), up to the adjoint's start.
  - *What waits for AWS / GCP / OCI:* a converged adjoint (F3), `grad.py` and `genome_grad.py` on real DAFoam
    output, and every gradient stage of the loop and of evolution. Scores, line steps, evolution's scoring and
    the BO still run on GitHub at the production mesh.

- **M1 (owner-approved, 2026-11-29): frames are four different meshes.**
  - *Found* (audit, verified on committed data): frame k shifted the mesh by k × 0.37 mm. That is about half a body
    surface cell (0.70 mm) and one wheel cell (0.35 mm), so frames 0 and 2, and 1 and 3, were nearly the same mesh.
    On the 10 committed cars with four frames, the even/odd contrast was 3.5 × the within-pair difference
    (F(10, 20) = 12.5, p ≈ 1.5e-6) and carried 86 % of the frame-to-frame scatter.
  - *Consequence:* every noise estimate from four frames counted about twice the independent information it had.
    P1's paired steps (frames 0 and 1) were on different meshes and stand.
  - *Fix* (`audit/run_case.frame_shift_mm`): frame k is shifted by frac(0.618 k) of a body cell (domain length /
    mesh divisor / 32). On the production whole-car mesh: 0, 0.435, 0.166, 0.601 mm. Body phases 0 / 0.62 / 0.24 /
    0.85, wheel phases 0 / 0.24 / 0.47 / 0.71: four different meshes for both. Frame 0 is unchanged.
  - *Old scores:* frame 0 is comparable; frames 1–3 of earlier results are not the same meshes as the new frames 1–3.
    Evolution's noise prior keeps 0.69 ms with 10 dof instead of 20. The next noise batch re-measures it.

- **O12 (owner, 2026-11-30), four readings and choices for the geometry engine (§6f):**
  - *T8.7 over the whole wing surface:* every point of the front wing keeps 5 mm from every other part, except
    within 5.5 mm of where a support or the nose joins it (not only the segments counted toward the minimum span).
  - *T6.1 along the whole car:* the tether line may meet nothing but the two guides from the nose to the tail, not
    only between the guides (`legality`: `T6.1_tether_line_clear`).
  - *Virtual cargo height:* 14-24 mm under the halo stays the default for now; `--pin-cargo-below-halo` /
    `pin_below_halo` pins it there explicitly, `--cargo-z-mm` / `z_base_mm` sets another height. How the searches
    would choose a height is left for later.
  - *O7 revised: the front wheel track may move inboard,* down to T7.2's 38.0 mm between the front wheels' inner
    faces (46.5 mm today). The chamber height stays fixed. To be built (Phase 5).
- **R13 (owner, 2026-11-29): the wing span rules as the owner reads them** ("the wing's own supports do not break
  the span for the rear wing; for the front wing, supports can only break the span in the middle, nowhere else").
  - *Rear, T9.5.1* ("a single, unbroken minimum span of 50.0 mm"): the wing's own supports (T1.6.2: the structure
    "that joins the wing to the car body") do NOT break it; any other part touching it or passing through it does.
    Replaces the strict reading (evo_patches W4 / L7, docs/rules/README.md), under which a support anywhere but the
    outermost ~0.5 mm of each tip failed. Referee: `legality._rear_span`; the rear wing engine no longer refuses
    pylons inboard (W4 removed) and its own gate measures the whole wing.
  - *Front, T8.6.1* ("where the front wing span is intersected by another part of the car, the total span is the
    sum of a maximum of two wing segments, which must be no less than 25.0 mm each"; App. iii's passing example:
    "split by a single mounted central wing support"): ONE break, across the centre line, by the nose or the wing's
    own supports, leaving two segments >= 25.0 mm; unbroken: one piece >= 50.0 mm. A break anywhere off the centre
    FAILS even if the outer segments are long enough (the owner's reading; the text alone would count the two
    longest segments). Referee: `legality._front_span`. A break starting within 1 mm of the centre break is part of
    it (`CENTRE_JOIN_MM`: a support leaving through the wing's inner end flares onto it; the team car's joint runs
    from its halves' inner ends at 8.0 to 9.64 mm, with 0.3 mm untouched between at the sampling's spacing, and a
    stretch under 1 mm can hold no wing section). Pieces of the front wing file that reach its tip are end plates
    (T1.6.3); every other piece is a support.
  - *How breaks are found* (`legality._span_breaks`): the y where another part touches the wing (0.05 mm), is
    inside it or passes between its surfaces (inside an element's convex hull), and where the wing's own surface
    is inside another part (a solid through the wing crosses it only at its sides). Span is measured on the
    shortest of LE, TE, top and bottom (unchanged).
  - *Unchanged:* T9.6 / T8.7 clear air still applies to the wing's own supports, except within 5 mm of where they
    join it (the ball-on-rod's fillet). Each LEG's joint is exempted on its own (`legality.support_joint_ys`): a field
    support is one mesh with several legs, and one interval from its innermost to its outermost joint left nothing
    of the wing to measure (sfield3: 9 of 18 cars failed T9.6 on that alone).
  - *Checked:* car/build/tests/test_wing_span.py (7 cases); the team car is judged as before (rear 51.18 mm, front
    2 x 26.83 mm); the grown-leg team car's rear span now passes (51.18 mm).

- **R12 (owner, 2026-11-29): the COM-to-thrust-line distance enters the race time, from the owner's measured study.**
  - *The study:* "Vertical COM Placement Results": 14 vertical distances between the COM and the thrust vector, each
    the average of 10 track times, mass held constant. The closer they are, the faster: 4.24 s at 2.5 mm, 4.91 s at
    10 mm.
  - *Wired into the gradients and the layout model (owner, 2026-11-29: "keep it in and wire it"): §6d,
    carhybrid/com_grad.py.*
  - *Why a correction:* the race model's pitch balance moves load between the front and rear wheels, but one rolling
    coefficient for all four wheels keeps the total friction unchanged. Across 2.5–10 mm it moved the team car's
    time by 0.014 %, against the study's 16 %.
  - *What is implemented* (`car/race/com_thrust_offset.py`, applied in `objective.RaceModel`, so the layout search,
    evolution, the loop and the gradients all see it):
    - a relative factor from a straight line through the curve (rms residual 21 ms);
    - clipped to the studied 2.5–10 mm, with no extrapolation;
    - 1 at 7.7 mm, the team car's offset (chamber axis 31.0 mm, COM 23.3 mm);
    - its slope with respect to the COM's height is exact (tested against a finite difference).
  - *Effect:* +16.2 % from 2.5 to 10 mm; at the team car, closing the gap to 2.5 mm is worth about 10 % (≈ 80 ms).
    That is far more than any aerodynamic gain measured so far, so the searches will favour raising the COM toward
    the thrust line.
  - *To confirm with the owner:*
    - the study's own 14 values (these are digitised from the graph, ±0.02 s);
    - whether its effect transfers as a ratio to this car and track (its times are 4.2–4.9 s, ours about 0.79 s);
    - which car `TIME_COEFFICIENT` (0.802) was calibrated on, since its offset is where the factor must be 1.

## 2. The adjoint loop (`carhybrid/loop.py`, LOOP.md)

| # | Choice | Reason |
|---|---|---|
| L1 | CHOSEN: step direction −(M + λI)⁻¹g, M the surface-displacement metric | Independent of how the numbers are scaled. The old Euclidean unit-box direction mixed mm-per-unit body numbers with range-fraction wing numbers, and its size depended on how many numbers there were. M was checked against the field's own finite difference to 4 digits (0.5320 against 0.5319 mm) |
| L2 | CHOSEN: λ = 10⁻³ × the mean diagonal of M | Only regularises the null directions (numbers that move no surface, e.g. held by a mask), whose gradient is 0 anyway; small enough not to bias the rest. OPEN only if a direction turns out dominated by λ (`direction_info` logs it) |
| L3 | CHOSEN: trust radius in mm RMS of surface motion, start 0.5 mm, limits 0.1–4 mm | 0.5 mm ≈ P1's drag step (0.43 mm RMS), which moved the drag by about 15 mN, well above noise. 0.1 mm is below anything a score can resolve. 4 mm is about the seed box (6 mm per unit) |
| L4 | CHOSEN: step sizes a = 0.5, 1, 2 × r | Kept from the original design: it brackets the radius by factors of 2, three candidates per line |
| L5 | CHOSEN: the radius follows the winning step (r ← a·r) | The step that won is the best measured scale. A fixed ×1.5 / ×0.5 ignores which step won |
| L6 | CHOSEN: verdicts "too small" (double r, same direction, ≤ 2 times), "too big" (halve r, new gradient), "inconclusive" (new gradient) | The measurements say why a line failed. Only "too big" means the linear model failed. "Too small" needs a larger step, not a new adjoint |
| L7 | OPEN: RELINES = 2 | No data. Alternatives 1–3; logged per arm, revisit after the first arm |
| L8 | CHOSEN: acceptance Δ ≤ −3 SE and Δ ≤ −0.1 ms, SE = max(block SE, pooled s/√K) | The two-frame SE had 1 degree of freedom (a t₁ statistic: 3 SE ≈ p 0.10). Pooling gives the SE its true precision. 3 SE was the owner's original mark, kept |
| L9 | CHOSEN: noise prior 0.46 ms, 6 dof | The per-frame scatter of the paired race-time differences in P1's six comparisons (`results/p1/p1_analysis.json`), the only measured paired data on this pipeline |
| L10 | CHOSEN: frame pairs (0, 1) and (2, 3) alternate per direction; a reline keeps its pair | Rotation stops a step that only exploits one frame's meshing from being accepted again and again. Keeping the pair on a reline reuses its scores |
| L11 | CHOSEN: every score cached by the design's numbers | A re-run of the same design on the same frame is the same mesh and nearly the same number; re-running the base each line wasted two jobs |
| L12 | CHOSEN: gate failures retried on the next frame, up to 2 times, then continue with earlier gradients or stop | One failed frame (meshing, GMRES) is not evidence that the adjoint fails at this shape |
| L13 | CHOSEN: a wrong-length or non-finite gradient stops the arm | That is a bug, not noise |
| L14 | CHOSEN: wing numbers at a topology boundary are held by the line; one-sided derivative when only one side changes topology | No derivative exists at a boundary; a one-sided one is exact on its branch. Evolution owns the discrete changes |
| L15 | CHOSEN: GitHub grad backend at bg_div 4.5; AWS at 12.889 | 16 GB runners only fit a ~130 k-cell adjoint. P1 found coarse gradients predictive on the team car |
| L16 | OPEN: whether the coarse gradient predicts on organic shapes | Gate G3 (ARCHITECTURES §1) |
| L17 | CHOSEN: one state file per arm, batches in `loop/batches/`, atomic saves | Two arms editing one file collided in the collect step's rebase |
| L18 | CHOSEN: the random control arm is kept as an option, not run by default | Goal O1 is the best car, not a method claim; it costs as much as the real arm |

## 3. The layout search (`bo.py`, `bo_model.py`, BO.md)

| # | Choice | Reason |
|---|---|---|
| B1 | CHOSEN: model drag, lift and the car's own mass separately; push them through the race model's partials with the exact lead kink | Mass above 48.2 g is a deterministic kink worth up to +44 ms (seen in bo_1); a stationary GP on T can only blur it |
| B2 | CHOSEN: length-scale prior log ℓ ~ N(√2 + ½ log d, √3) | Hvarfner et al. 2024's prior for vanilla BO in many dimensions; prevents the 16–24-point ARD overfit |
| B3 | CHOSEN: EI on latent predictions; best = lowest posterior mean of a timed car | Noisy EI otherwise chases the luckiest frame |
| B4 | CHOSEN: MIN_SEP = 0.15 between picks of one batch | Found in testing: with ~10 mN fitted noise the believer barely lowers the variance at a pick, so the batch collapsed onto one point. 0.15 is about half the smallest fitted length scale |
| B5 | CHOSEN: Sobol counted by cars asked; MIN_FIT = 8 timed cars before the model | A crashed build had turned a whole batch into Sobol. 8 is the fewest timed cars for which the MAP fit was stable in tests |
| B6 | CHOSEN: the race model's partials at the best timed car | Its race model is closest to where the search looks; the residual GP absorbs the rest |
| B8 | OPEN, six placements kept and testable (ARCHITECTURES §4b, owner 2026-11-29): BO-0 none (default), BO-1 BO first then freeze, BO-2 warm start, BO-3 champion-body BO, BO-4 BO operator inside evolution, BO-5 bilevel. Synthetic test (`tests/test_bo_placement.py`, 20 seeds): found the combined optimum 70 / 0 / 0 / 0 / 35 / 15 % (WITHDRAWN 2026-11-29; redone on the real code 2026-11-30, "X12 redone": from the team layout 30 / 0 / 0 / 5 / 0 / 5 %, from random legal layouts 0 % for BO-0, BO-3, BO-4; only BO-1's 0 % is structural, the rest is a hint at 20 seeds). Real-car test L decides. Earlier text: | It values a layout with the stretched team body (BO.md "How it works"), which ignores the layout–body interaction evolution exploits. Options: (a) **retire it as a separate stage**: layout numbers already evolve inside every genome (`genome.mutate`, p 0.3), and crossover mixes them; (b) **BO over layouts with the current champion body** transplanted onto each layout (`genome._reframe`), re-run whenever the champion changes; (c) **BO as one variation operator inside evolution**: its EI picks the layout numbers of a few children per generation, using every evolved car's data; (d) **bilevel BO**: each layout valued after a short shape refinement (the cost of architecture C). Leaning (c): it reuses all CFD data and keeps the model's sample efficiency, without the fixed-body bias. Decided after bake-off R: if layout mutations in R improve the best car, (a) or (c) |
| B7 | OPEN: re-rank the final picks with the exact race model per layout (about 3 s compile each) | Not needed in the synthetic test (picks within 1 ms of the optimum); add if the residual GP proves rough |

## 4. The builder (vendored)

| # | Choice | Reason |
|---|---|---|
| V1 | CHOSEN: vendor e9c896b with every evo_patches fix applied, replacing the stale copy | O3. The stale copy was a strict subset (checked file by file), the cause of the 10-against-12 gene mismatch |
| V2 | CHOSEN: race model, shape grid and layout names kept under neutral names; SimScale removed | O4. The code is unchanged |
| V3 | CHOSEN: rear wing t = 0.15 × local chord everywhere, no camber; T_C a module constant | O6. Every legal chord (15.3–25 mm) gives 2.3–3.75 mm, inside T9.5.3's 2–6 mm, so the profile is never clipped |
| V4 | OPEN: front-wing freedoms (sweep, dihedral, taper, endplates, up to 3 elements, all NACA 0015, 0°) | The owner allows them. A front-wing engine extension is needed. Not started |
| V8 | CHOSEN (owner, 2026-11-29): **the front wing's supports and chord are designed by the searches**, like the rear wing's struts: "so that they can come up with their own geometry, ... interact with the nose cone too, just do everything on their own". `fw_chord` and the 12 `fwsup_*` numbers became "shape" parameters (they were fixed in the vendored builder, the pylons against their own recorded reason). The genome now carries all 35 shape numbers (`genome.shape_params`): seeds draw them over their ranges (the team seed keeps the team's), mutation steps them additively within their ranges, crossover takes each from either parent, and `make_car` builds with them (`layout_genes.decode(x, shape)`). This also fixes the audit's finding that no wing or support number ever evolved (the `wing` slot was always empty) | The owner's instruction; and evolution can now move every number a gradient cannot (the 7 held wing placements, the pylons' landing on the nose) |
| V9 | CHOSEN (owner, 2026-11-29: "Start building the free form geometry builder for the wing support structures"): **both wings' supports are a FIELD the searches design** (`car/parts/support_field.py` on `car/parts/appendage.py`; design: evo_patches/wing_field/WING_FIELD.md). Support = where `min(sdf(engine supports), 3 mm) - 4 mm * sum_j u_j exp(-|p-c_j|^2 / 2*2.5^2) < 0`; control points on lattices fixed to Ref B (rear: 10 x 10 x 16 = 1600, 4 mm) and Ref A (front: 12 x 4 x 6 = 288); u in [-1, 1]. Kept only inside the rule zone (rear: Ref B to Ref B + 40 mm and ahead of the body's back, y >= 2.5 mm off the centre line, under 65 mm, 1 mm clear of the rear wheel; front: T8.5.1's box ahead of Ref A), walls >= the 1.2 mm print wall, only pieces joining wing to body/nose, the cartridge chamber's 3 mm foam always kept (T5.5), a 3.325 mm fillet where plastic meets foam. Hard gates, never objectives: joined, chamber keep, von Mises <= 20 MPa (voxel FE at 0.5 mm, both vertical load signs, scaled by the measured 1.15 grid factor). **u = 0 returns the engine's supports exactly** (today's car). Genomes carry `support_field` {rear, front} (zeros at seeding); evolution's `support` move (p 0.3) grows a leg (a smooth path from the wing to a point on the body or nose), cuts one, or reshapes locally; crossover takes each wing's field from either parent. The 13 `rwsup_*` / 12 `fwsup_*` shape numbers still shape the engine's seed supports. The 3 mm clip (`SEED_FAR_MM`) is the representation's reach, not a design choice: without it a leg could only grow within 4 mm of the engine's struts (found by the unit test). NOT YET: the milled pocket joint (WING_FIELD.md section 4), and gradients on u (the adjoint map extends wing_grad later) | The owner's instruction: the supports' topology (legs, feet, fairings, bridges, holes), where they land and how they meet the nose are the searches' and the CFD's to find, within the rules |
| V10 | FIXED (owner, 2026-11-29: "There is supposed to be a legal ballast area according to the regulations diagrams"): **the T1.22 ballast container is cut exactly as App. ix (p. 56) dimensions it**: R6.35-ended slot 12.7 wide, **22.70 long** (side view), arc centres **30.0 and 40.0 mm** aft of the pocket's front (plan chain 30.0 / 10.0 / 10.0; centre 35.0), 6.35 deep below the 24.0 floor, floor edges **R3.175** (the 6.35 mm ball-nose). It had been "measured at scale" as 20.0 long, centred 34.0, with a square flat bottom. Capacity 1491 mm3 = 16.9 g of lead (was 1393 mm3, 15.8 g). Changed in both independent copies: Part 1 (halo_pocket.py: the grid mask, the exact cut mesh, ballast.py's volume; exact_zones.py's field) and the referee (rules_constants.py, legality.ballast_capsule_mm). The square box in the "halo pocket middle" section is this container's front R6.35 end cut by the section plane | The regulations' drawing, read at 400 dpi |
| V11 | CHOSEN (owner, 2026-11-29: "make sure that the wing support geometry can only attach to the ends of the tips"): **rear-wing supports join the wing only at the ends of its tips.** The rear wing engine builds tip struts only (`TIP_ONLY`: the `rwsup_root` number stays in the genomes, unread; the inboard fallbacks are off). The support field's zone keeps plastic off the wing except within 1.5 mm of the tip's end, and 5 mm off it elsewhere (T9.6). Its grow moves start at the tip's end. The referee's `team_rear_supports_at_tips` fails any support joining the wing more than 2 mm in from the tip. The front wing keeps R13 (one central break: its supports leave through the halves' inner ends) | The owner's instruction |
| V12 | CHOSEN (owner, 2026-11-29: "make sure that there is full geometry around the halo that is manufacturable"): **the halo's seat is milled into foam all round.** `halo_seat.seat_ring`: the halo's outline at the rim grown by 3 mm (the thinnest machined wall), from 3 mm under the pocket floor up to the rim, minus the seat. It is required solid on the field's grid, and the exact solid is united with the body mesh (`exact_zones.cut_boxes`, with the halo's loft) so the walls reach the rim exactly: on the 1 mm grid they stopped half a cell short. Before, a narrow body left the halo's base over air beside its front. The referee's `team_halo_walled` samples 0.5-2.5 mm outside the halo's rim outline at three heights; at most 2 % may be air. Team car: 58 % air before, 0.0 % after; legal, 0 checks failed | The owner's instruction |
| V5 | CHOSEN: the loft is free except a joint one cutter ball wide (6.35 mm) behind the halo face (2026-11-29; it was 8 mm, then 24 mm to suit the surfaces grid: reverted, X12) | O8. The referee checks the face is backed, not that the deck reaches the canister. The face check failed (88 %) because the exact joint solid was silently dropped: its last traced section lay past the capped solid. With that fixed, the team car builds legal, every check passed, the face 100 % backed. 8 mm (longer than the 6.35 mm ball) is kept as the margin |
| V6 | CHOSEN: `Freeform.bspline` for evolved bodies (values are B-spline coefficients) | Interpolating splines gave every rule row a reach over the whole grid: 30 % of the matrix non-zero, and the coefficients zig-zagged ±60 mm in projection. With the local basis 3.5 % is non-zero. The team seed keeps interpolation (unchanged) |
| V7 | CHOSEN: the level-set body enters through `Freeform.from_dict` / `freeform.field` dispatch on `kind` | run_car, param_body, the nose and nose_split then need no change |

## 5. Genomes (`genome.py`)

| # | Choice | Reason |
|---|---|---|
| G1 | CHOSEN: surfaces genome = absolute 24 × 9 × 12 control grids (720 numbers) | It is the set a 3-axis ball mill from top, bottom and sides can cut. The resolution matches the seed's own grid |
| G2 | OPEN: the level-set lattice spacing, 4 mm (76 × 12 × 19) | 4 mm is the smallest whose coefficient count (17 k; ~3–5 k active) keeps the dense metric small and JSON ~100 kB. Alternatives 3 mm (finer, 2.4× the coefficients) and 6 mm; decide by whether 4 mm can draw what the 3.175 mm ball can mill (bake-off R) |
| G3 | CHOSEN: one fixed lattice for every level-set car | Crossover is then node by node; no resampling |
| G4 | CHOSEN: five generators (streamline, blobs, pods, cppn, team) | Different topological and structural families, each a start only. The seed evolution found CPPNs poor as genomes (27 of 40 mutations did nothing) but useful as seed generators: used that way |
| G5 | OPEN: generator mix (equal shares today) | The archive's later cell owners show which families give winners; reweight after bake-off R |
| G6 | CHOSEN (revised 2026-11-28): **build, then write the built car back into the genome** (`genome.fitback`). Projection onto the rule rows before the build is kept as an option per case (`"project": "lp"`) | Measured: projection erased legal features. A catamaran seed's channel (9–25 mm deep, the rules allow ~11 mm under the cargo) came out 0.2–5 mm, because coefficients near the axles, where solid is required, also shape the channel, and the smoothness term spreads corrections. The builder's masks are exact add / cut operations that touch only what a rule requires. Writing the built car back makes the genome what was built (Lamarckian), so the gradient and the children see a legal body without anything legal being lost. Write-back cost: ~1 s surfaces, ~17 s level set |
| G6b | CHOSEN (under test, 2026-11-28): **before the build, the rules as field operations** (`genome.rule_csg`): rule air cut out, required solid blended in with a 2 mm smooth union; then build; then write back (G6). Per case: `"project": "lp"` (the coefficient projection) or `"none"` (exactly as given, for measured steps) | Building as given was not enough: all 4 unprojected motif cars were illegal (halo face not joined, T5.5 wall, team-number room, halo pocket: required solids the field did not reach, which the builder's masks then left as islands). The field CSG attaches them to the body and touches nothing else, so legal features survive. Result of the 4-car test: §7 |
| G7 | CHOSEN (now the optional projection): surfaces = one LP: 200 × violation + L1 movement + 4 × L1 curvature of the correction | 200: violation dominates, but a ~0.2 mm saving does not justify a 1 mm move. 4: enough to stop zig-zags (max move 60 → 33–56 mm, these are real moves such as emptying the wheel columns). The two-step LP + QP took > 10 min on a random seed |
| G8 | OPEN: the weights 200 and 4 | Set on 5 seeds of one layout; revisit if projected seeds build illegal for rows the LP marks as met |
| G9 | CHOSEN: 2 mm masks for projection | 7.5 k rows instead of 24 k, 5–10 s. The 1 mm masks remain the builder's |
| G10 | CHOSEN: level-set projection = damped least squares on the violated points, enclosed voids made required solid | Minimum change per round. A block-Kaczmarz version diverged on the team seed (coefficients 10¹⁷). The void fill implements O8's "no internal voids" |
| G11 | CHOSEN: mutation = 1–3 of bump (σ ≈ 2.5 mm), ripple, grow/shrink (σ 0.8 mm); layout ±0.05 with p 0.3; switches p 0.1 | Small enough that a parent's good features mostly survive, large enough to be measurable (a few mN). OPEN: strengths, tuned by the improvement rate per operator, which `evolve.py` logs through `op` |
| G12 | CHOSEN: crossover = blend across a plane (mostly x) with a 10–40 mm transition | Front of one car and back of another is the physically meaningful recombination; a smooth blend avoids a step |

## 6. Evolution driver (`evolve.py`) and the architectures

| # | Choice | Reason |
|---|---|---|
| E1 | OPEN: the architecture (A explore-then-polish, B memetic, C bilevel, D adjoint-screened, E gradient-enhanced surrogate) | Cannot be chosen before testing: bake-off, ARCHITECTURES §5, decision rule fixed there. Built: A, B and D (`evolve.py --arch`), C (`bilevel.py`); E not built |
| E10 | CHOSEN: D screens 200 local mutations (strength 0.6, body only) of the best elite with a gradient and scores the best predicted on one of the parent's frames; 25 % of new children unscreened | Body-only, local moves are where a first-order prediction holds. The parent's frame makes predicted against measured a paired comparison, so the screen's calibration (Spearman, measured / predicted) is measured, not assumed |
| E11 | OPEN: D's pool size (200) and strength (0.6) | Cheap to change; set from the calibration once it exists |
| E12 | CHOSEN: C, the best half survive (already refined), children by mutation (strength 1.5) or crossover (p 0.4) | The inner loop does the fine work, so the outer moves are larger than in B |
| E13 | OPEN: C's population (4) and inner iterations (3) | Cost-limited: 4 × 3 = 12 gradients per generation. A larger population with fewer inner iterations is the alternative, tested if C wins the bake-off |
| E14 | OPEN: level-set cars as loop arms (needed for A's polish and C on the level set) | The loop's numbers would be ~17 k coefficients; an active-set arm is the likely design. Not built; level-set cars are refined through `evolve.py`'s adjoint children meanwhile |
| E2 | **SUPERSEDED by E15:** ~~CHOSEN: noise prior 0.78 ms (2.1 mN half car × 2 × 0.185 ms/mN), 6 dof~~ | The seed evolution's pooled frame scatter on unfamiliar shapes (27 dof). Its 0.57 mN figure, from near-team shapes, cost it its finalists |
| E3 | CHOSEN: an elite needs ≥ 2 frames; a newcomer must beat a cell holder by ≥ 2 SE | The seed evolution's winner's curse came from one-frame elites |
| E4 | **SUPERSEDED by X12 (2026-11-29):** ~~OPEN: archive descriptors = car mass without lead × frontal area~~ | Both known at build time, without CFD. Mass decides the lead kink, area the drag scale. Alternatives: volume, wing topology, body topology (genus) for the level set. Decide by archive coverage in bake-off R |
| E5 | **SUPERSEDED by X12 (2026-11-29):** ~~OPEN: bins (mass 44/46/48.2/50/52.5 g; area 1400–2300 mm²)~~ | Set around the team car; re-centre after the first two generations' data |
| E6 | CHOSEN: representation shares 50/50 for 4 generations, then by improvement over the last 3, floor 30 % | Equal opportunity first (O5), then allocation by evidence without starving either |
| E7 | **SUPERSEDED by X12 (2026-11-29):** ~~CHOSEN: mass screen margin = 3 pooled SE~~ | The car is dropped only if its exact mass alone (with the best car's drag and lift) is clearly slower: a car that could still win is never screened out |
| E8 | CHOSEN: adjoint children at a = 0.5 and 1 × the elite's radius; radius ×1.5 when a child wins, ×0.75 when it loses | Softer than the loop's ×2 / ×0.5: one paired comparison per generation, not a bracketing line |
| E9 | OPEN: per generation, per representation: 5 children, 2 adjoint children, 2 extra frames, 1 gradient | A first guess at the exploration / exploitation / confirmation split; architecture D changes it. Tuned in the bake-off |

- **E15: the evolution's noise prior is pooled with gate G4 (2026-11-29).**
  - *What G4 measured:* org_noise, GitHub run 46190219907, production mesh (2.1 M cells), frames 0–3.
    - 5 of 6 organic seeds built legal and scored. OS0 failed on all frames: its rear wing found no landing on
      the LP-projected body. With rule CSG, now the default, it no longer fails that way (§7).
    - 19 of 20 scored cases converged (OL2 frame 0 did not).
    - Pooled frame scatter: 0.65 ms on 14 dof.
  - *Decision:* `evolve.NOISE_PRIOR_S` becomes 0.69 ms on 20 dof, pooling G4 with seedevo's 0.78 ms on 6 dof.
    - *Why pool:* they measure the same quantity (one design's unpaired frame scatter), on two kinds of shapes.
    - The loop's prior (0.46 ms) is left alone: it is a different quantity, the scatter of paired differences
      between nearby designs.
  - *Open: the scatter may depend on the shape.* Drag standard deviation per seed, in mN: OL0 3.01, OL1 1.33,
    OL2 0.19 (3 frames), OS1 1.17, OS2 1.48. Each seed has only 2–3 dof, so this is not established (OL0 against OL1
    is about p 0.1). If it holds, a single pooled σ makes noisy shapes look surer than they are. The remedy would
    be a per-design σ, shrunk toward the pool. The evidence will come from the designs evolution scores on
    several frames.

## 6b. Interactions: a choice judged in the wrong context (owner, 2026-11-28: the "catamaran" concern)

**The problem.** A search that values one part of the car while another part is frozen learns a value that is only
true for that frozen part. The owner's example:
- every car the layout search saw had a plain underbody, so it learns that the front wing is best near the centre
  line;
- with a catamaran tunnel under the body, the wing may be better outboard, out of the tunnel's way.

The general form: two features each look bad alone and good together. A tunnel is a coordinated change of many
numbers, so a few random bumps never make one. And the first car with a tunnel has a layout and wing tuned for no
tunnel, so it loses its first comparison and is discarded.

Solving it by hand (adding tunnels, moving the wing) would only fix the one case a human saw. The solution has to
make the search itself able to find, keep and re-judge such combinations:

| # | Choice | Reason |
|---|---|---|
| X1 | CHOSEN: **one genome, no stages**. Layout numbers, body and wing evolve together; every value is measured on a whole car whose other parts evolve alongside. The layout search is no longer a separate stage on a frozen body (B8 → (a), with (c) only as a body-aware operator: X6) | Staging is the cause: a stage-1 answer is only valid for the stage-1 body |
| X2 | CHOSEN: the representations must be able to draw the features | surfaces: underbody channels and tunnels open below, twin pods with a channel between them (a catamaran), side channels. levelset: also closed ducts and through-holes. Checked by building motif cars (§X7) |
| X3 | **SUPERSEDED by X12 (2026-11-29):** ~~CHOSEN: **a vocabulary of structural motifs**, both as seeds and as one mutation operator (`genome.motif`): an underbody tunnel, twin hulls (catamaran), a side channel, and (level set) a through-duct. Each has random position, length, width, depth and blend; the operator inserts one into a car~~ | A coherent channel needs many coordinated moves, each neutral or harmful alone: random bumps practically never assemble one. The motif makes it one move. It is a vocabulary, not a design: where, how big and whether it survives is decided by measurement. More motifs can be added; none is required |
| X4 | **SUPERSEDED by X12 (2026-11-29):** ~~CHOSEN: **structural niches**. The archive's descriptors include the underbody channel depth (mm, from the genome's own field: the centre-line bottom above the lowest bottom beside it, averaged between the axles) next to mass and frontal area~~ | A new tunnel first competes only with other tunnelled cars, so it survives its first, untuned comparison. This is the role speciation plays in NEAT |
| X5 | OPEN, off by default since 2026-11-29 (X12: it did not help on the synthetic problem; `--retune` for the bake-off): **context re-tuning**. When a niche gets a new elite, its next generation includes 2 children that change only the layout and wing numbers (body fixed, strength 1.5); the elite's adjoint children change only the body (B, D) | Each part is re-judged in the context of the new other parts. In the example: the first tunnelled elite immediately gets front-wing positions tried around it |
| X6 | CHOSEN: **models never decide outside their data**. Any surrogate of performance from layout numbers (D's screen, a BO operator) takes body descriptors as inputs and is used only among the neighbours of measured cars. Structural moves (motifs, crossover, layout re-tunes) are never screened by a model; they go to CFD | A model trained on plain underbodies has no information about tunnels; its prediction there is extrapolation, exactly the "lie" in the example |
| X12 | CHOSEN (owner, 2026-11-29): **nothing in the search encodes a person's idea of a good car.** The owner: "It is supposed to make its own judgments based on the CFD results and the seeds that we give it." Removed: (1) the archive's hand-chosen descriptors and bins: mass × frontal area × channel depth (E4, E5, X4, X10); (2) the motif vocabulary of tunnels, catamarans, side channels and ducts, as mutations and as seeds (X3, X8, X9); (3) the axle fade that existed for the motifs (X11); (4) the mass screen, which skipped the CFD of a heavier car by assuming the best car's drag and lift (E7); (5) the 24 mm halo joint, lengthened to suit the surfaces grid, now one cutter ball (V5). Replaced by generic mechanisms: (a) **multi-scale bumps**: each bump's width is log-uniform per axis from 0.8 control spacings to the whole body, its amplitude grows as the square root of its size, so grooves, ridges, pods or waists can arise without any being named; (b) **a quality-diversity archive on learned descriptors** (unsupervised, as AURORA, Cully 2019; Grillotti & Cully 2022): each body's own signed field on a fixed 7 mm grid, projected onto the principal components of the representation's scored bodies, refitted every generation; the fastest car, then any car farther than d from every faster elite, d the smallest keeping 12 elites. What remains given: the regulations (rule CSG, the referee), the owner's constraints (NACA 0015, 0°, track, chamber height), the seeds, and the objective (CFD + race model). Frontal area and channel depth are still recorded, for analysis only | The search must find its own structure for the result to mean anything: a descriptor or motif chosen by us decides in advance which cars are kept and proposed. Learned descriptors keep a diversity pressure (which the synthetic test shows is necessary) without saying what the diversity is about |
| X12 result: **WITHDRAWN (2026-11-29, audit)** | The synthetic tests did not run what `evolve.py` runs. (1) Their archive took principal components of the whole genome, layout included; `evolve.py` learns them from the body's shape only. With body-only components the joint search found the combined car in 15 %, not 70 %. (2) Their seeds each had their own layout; `evolve.py` starts every seed at the team layout: 10–30 %. (3) The BO placements' EI used noisy predictions, and BO-4 picked two neighbouring layouts 0.005 apart. The 70 / 0 / 0 / 0 / 35 / 15 % comparison (B8) is withdrawn with it. To be redone with the tests made to match the code. Earlier text: `tests/test_interaction.py` rewritten with only the generic mechanisms (nothing in it knows where the tunnel is), 20 seeds, 400 evaluations: staged 0 %, plain joint 0 %, joint with multi-scale bumps + learned archive + re-tuning 50 %. Ablation: bumps alone 0 %, archive alone 0 %, re-tuning alone 0 %, **bumps + archive 70 %**, bumps + re-tuning 0 %, archive + re-tuning 0 % | The two generic mechanisms are each necessary and together sufficient for most seeds. Re-tuning does not help here (70 against 50 %, not significant at 20 seeds): off by default, measured in the bake-off. The earlier 100 % came from a motif that matched the toy's tunnel exactly, so it proved nothing |
| X12 redone (2026-11-30) | **The synthetic tests now run `evolve.py` itself**, on the toy objective (`tests/test_interaction.py`, `tests/test_bo_placement.py`). Real and unchanged: `evolve.init`, `next_batch`, `archive`, `latent`, `tournament`, `bo_children`, `add_design`, `genome.mutate`, `crossover`, `_body_move`, `_scale`, `bo_model.MapGP` and `propose`, `bo.base_candidates`. Replaced (monkeypatched): the CFD and ingest (a frame = T + N(0, 0.01)); `shape_vector` (the toy body's own numbers); `genome.seed` (the plain body, or it after 3 body moves); file I/O; `matern52` and MapGP's L-BFGS-B kept but computed faster (cdist; the exact gradient of MapGP's own objective instead of finite differences: a 400-car fit took 158 s). Besides the audit's three (whole-genome archive; own layout per seed; noisy EI and BO-4's neighbouring picks), the old tests also differed in: elites needing 1 evaluation (`evolve.py`: >= 2 frames, value = their mean); no re-scoring of the 2 best single-frame cars per generation; 6 elites (12); uniform parents (tournament of 3); no crossover (p 0.4); the layout step (+-0.1 on w with p 0.3; real: p 0.3 per child, then each of the 12 numbers with p 0.35, +-0.05, switches flipped p 0.1); one flat-run bump with amplitude ~ sqrt(width) (real: 1-3 moves of bump / bump / ripple / offset, Gaussian bumps, amplitude ~ (w_u w_v)^(1/4)); the body clipped to [0, 1]; re-tuning on, as w +-0.3 twice (real: off by default; `mutate(p_layout 1, strength 1.5, no body move)`); 8 identical seed bodies; 6 children per generation (gA campaigns: 8 per representation); the answer = the luckiest single evaluation (real: the best mean over >= 2 frames); a layout of one number (real: 12, BO over legal candidates). BO-1/2's BO was a sequential sklearn EI on a 201-point grid, 40 cars, no confirm (now bo.py's: Sobol 16, `propose` batches of 8 to 48, confirm 3 x 4 frames, `bo.py layouts`); BO-3 alternated frozen evolution with BO (`evolve.py`'s BO-3 is an operator every generation). **Toy** (fixed before running, not changed after): T as before; w = the real layout number fw_tip_y (team value 0.656), the other 11 numbers neutral; b = the top of an 8 x 1 x 1 surfaces body / (BUMP_MM / 0.12), bottom and side neutral. 400 evaluations, 20 seeds, found = true T of the answer < -0.1. Two starts: every seed on the team layout (gA0, gA3, gA4) and each seed on a random legal layout (gAL). **Results** (rate, Wilson 95 %): team start: BO-0 / evolve.py as built 6/20 = 30 % [15, 52]; + re-tuning 15 % [5, 36]; archive off 65 % [43, 82]; single-scale bumps 0 % [0, 16]; both off 40 % [22, 61]; staged (40 random layouts on the plain body, frozen) 0 % [0, 16]; BO-1 freeze 0 % [0, 16]; BO-2 warm 0 % [0, 16]; BO-3 champion 5 % [1, 24]; BO-4 operator 0 % [0, 16]; BO-5 bilevel (test-only) 5 % [1, 24]. Random legal layouts (gAL): every arm 0/20 [0, 16] (BO-0, re-tuning, both ablations, BO-3, BO-4). **Significance** (Fisher exact, two-sided, 20 against 20, one factor changed at a time; about 15 comparisons were made, so a lone p near 0.02 is weak evidence): archive, single-scale bumps: off 8/20 against on 0/20, p 0.003 (the only clear one-factor effect); archive, multi-scale bumps: off 13/20 against on 6/20, p 0.056 (not significant); multi- against single-scale bumps: with the archive 6/20 against 0/20, p 0.020 (nominal), without it 13/20 against 8/20, p 0.20 (not); re-tuning: 3/20 against 6/20, p 0.45 (not); team start against random layouts: archive off p < 0.001, both off p 0.003, BO-0 p 0.020 (nominal); against BO-0 (team): staged, BO-1, BO-2 and BO-4 0/20 each, p 0.020 (nominal); BO-3 and BO-5 1/20, p 0.09 (not). From random layouts no difference can be seen (all 0/20). | What this decides and what not. (1) The withdrawn 70 / 0 / 0 / 0 / 35 / 15 % and "bumps + archive 70 %, each necessary" are NOT reproduced by the code: on this toy the learned archive does not help (with single-scale bumps it clearly hurts, with multi-scale bumps the difference is not significant), and the multi-scale bumps help only with the archive on (nominal). The archive (X12 (b)) stays as built: the toy's body is 24 numbers on one line with 16 neutral, so its shape space says little about a real car's; it is a question for bake-off R, not settled here. (2) From random legal layouts nothing found the combined car (0/20 everywhere; a likely reason, not checked: the seeds with an inboard wing are fastest at first and win the tournaments). From the team layout the trap is not there at the start: the tunnel pays for any w > 0.5 and the team's w is 0.656, so moving the wing inboard and building the tunnel both pay, and which comes first decides. That the team start does better is a property of where fw_tip_y's team value falls on this toy, not evidence about the real team layout. (3) B8 stays **OPEN until real-car data** (test L): freezing a plain-body BO layout (BO-1) never found the combined car, as built in (structural); BO-2 / BO-4 at 0/20 against BO-0's 6/20 is a nominal p 0.02 and points the same way (a guess, not checked: the GP, trained mostly on plain bodies, steers the layout to the plain-body optimum), but at 20 seeds and many comparisons it is a hint, not a decision. The toy's limits: one relevant layout number of 12 (BO's sample efficiency over many relevant numbers is not exercised), an 8-number body with a hand-made interaction, no adjoint (the gA campaigns run arch A, as here), one representation not two, no illegal cars, a shape vector of the body's numbers instead of a signed field, bo.py's decomposed model replaced by one GP on T, 400 evaluations (a gA campaign gets about 56 per representation). |
| X7 | TEST: (a) `tests/test_interaction.py`: a synthetic two-feature problem built to have the example's structure. A staged search finds the plain-body optimum; the joint search with motifs, niches and re-tuning finds the combined optimum, measured over many seeds. (b) motif cars built by the real builder: legal or not, and why | (a) shows the mechanism does what it claims, cheaply. (b) shows the features exist in real, legal cars. The real proof is the bake-off, where these operators run on CFD |
| X7 result (a) | **SUPERSEDED by X12 (2026-11-29):** ~~`tests/test_interaction.py`, 20 seeds, 400 evaluations each: the tunnelled car with the outboard wing found by the staged search 0 %, by the joint search without the mechanisms 0 %, by the joint search with them 100 %. Ablation: without motifs 0 %, without niches 0 %, motifs alone 0 %, without re-tuning 100 %~~ | Motifs and niches are each necessary; re-tuning was not needed here (mutating a niche's elite already moves the wing). Kept (X5) because on real cars a layout change is rarer than here; the bake-off logs its improvement rate per operator (`op`). Caveat: the toy's motif matches its tunnel exactly, which flatters it; the real motifs only approximate the structures that matter |
| X9 | **SUPERSEDED by X12 (2026-11-29):** ~~CHOSEN: motifs are cut relative to the body's own underside, in the genome's own numbers~~ | A motif carved at a fixed height missed every body that does not reach the ground (the first tunnel seed: a 0.03 mm channel). Measured after the fix: tunnel and catamaran seeds 1.4–8.9 mm deep, plain seeds 0–0.5 |
| X10 | **SUPERSEDED by X12 (2026-11-29):** ~~CHOSEN: the channel descriptor reads beside the block's 6 mm slot (\|y\| 4–7 mm against \|y\| ≥ 8)~~ | The rule's own slot (Appendix ii) otherwise counted as a 4 mm channel on every built car |
| X11 | **SUPERSEDED by X12 (2026-11-29):** ~~CHOSEN (an engineering constraint of today's builder, not a design rule): channel motifs fade out within ±15 mm of each axle station~~ | Both level-set motif cars failed in the support engine ("no variant of the front / rear support could be built"): the wheel supports land on the body floor at the axles. OPEN: a support engine that searches for a landing on the body as it is would let this go; the recurring front-support stress failures point the same way |
| X8 | **SUPERSEDED by X12 (2026-11-29):** ~~OPEN: motif probability (0.15 per child) and the channel bins (0, 1.5, 4 mm)~~ | First guesses; the archive's coverage and the operator's improvement rate in bake-off R decide |

## 6c. Compute clouds

| # | Choice | Reason |
|---|---|---|
| C1 | CHOSEN: one machine-side runner and one storage interface for AWS, Google Cloud and Oracle; only the start of a machine and the sign-in differ per cloud (carhybrid/cloud/README.md) | One runner means a fix or a new case type reaches all three; results land in the same layout whichever cloud ran them |
| C2 | CHOSEN: the cloud for the automation is a repository variable (`CARHYBRID_CLOUD`), one at a time | A run is waited for and resumed on the cloud that started it; mixing clouds per stage adds failure modes for no gain |
| C3 | CHOSEN: per cloud, the machine may only use its bucket and end itself; no inbound network | The same least-privilege shape as the AWS setup that was reviewed |
| C4 | OPEN: which cloud | Price, spot availability of ≥ 450 GB machines and the owner's accounts decide; the gates G1–G2 (`aws_smoke`, `aws_scaling`, `f0`) run unchanged on any of them |

## 6d. Second external audit (2026-11-29): verified claim by claim

Each claim was checked against the code (BO, loop and evolution claims by a separate read-only pass, with probes).
- **Fixed:**
  - level-set phi walled the centre plane: air at y = 0 on every level-set car;
  - surfaces seeds and fitback stored samples as B-spline coefficients: smoothing compounded through fitback;
  - rule_csg ran its level-set CSG on the coefficients;
  - make_car's `genome:` layouts dropped the shape numbers and support fields;
  - nose tenon and 1-cell glued-face crashes;
  - support_field's diagnostics kept on a function attribute;
  - BO: unbounded GP fit; the feasibility model counted job failures and ignored the believer; the shared polish step;
    the noise print;
  - evolve's BO children: noisy incumbent, no believer, unfiltered candidates, duplicate PCA row;
  - designs registered past the batch cap left pending forever;
  - the adjoint parent's radius moved twice per generation;
  - stale shape cache after fitback;
  - evolve accepted gradients that missed F1-F3;
  - the loop counted a line stage's correlated scatter three times;
  - F3 failed on a lift-only GMRES miss (the lift is now dropped instead, ~1 % of the gradient);
  - stored race times predated R12 (bo.py re-times from each record).
- **Not changed, with the reason:**
  - E5, add sqrt(2) to the child-parent SE: the paired scatter (0.46 ms) is below the unpaired prior used (0.69 ms),
    so the SE is already conservative.
  - BO multi-start towards short length scales: it reaches a lower NLP that interpolates the noise (test_bo_model:
    noise 1.3 against the true 4 mN; correlation 0.23 against 0.47). The prior-centred starts stay; bounds added.
  - E4, body drift across generations: each child is relative to its parent; drift is evolution.
  - L3, a new adjoint after a too-big line: documented design (a new frame's gradient), costly; open for the bake-off.
  - E3, crossover alignment: surfaces blend in the normalised nose-to-tail frame, the level set in the fixed world
    lattice; the layout genes mix independently. Open.
  - E8, slow archive fill (2 re-frames per generation): open.
  - Seed shape draws uniform over their ranges: the owner's choice (V8). Illegal seeds cost a build, never a CFD run.
- **Owner decision (2026-11-29): "keep it in and wire it"** (R12's COM factor, ~15 ms per mm of COM height):
  - `carhybrid/com_grad.py`: the race model's dT/dm and dT/dz_COM. A shape change's mass dm and z-moment dMz move
    the COM by (dMz - z_COM dm)/M without lead. With lead, the mass is held and the lead leaves from the top of its
    fill in the App. ix container: (dMz - z_lead_top dm)/M.
  - Wired into grad.py and genome_grad.py (the z-moment by the same surface integral as the mass) and wing_grad.py
    (the parts' z-moment, differenced like their volume). Each grad.json records `dT_dzcom_s_per_mm` and the COM's
    change per number. The COM's x does not enter the race model (its gradient is 0).
  - bo_model: a near-noise-free GP on com_z and the term az (com_z - z_ref) in T, from bo.race_partials. On bo_1's
    cars the residual GP's noise fell from 0.278 to 0.009 ms: the COM no longer hides in the "small" residual.
  - Tests: carhybrid/tests/test_com_grad.py (against the COM recomputed, with and without lead) and
    test_bo_model.py::test_com_height_enters_the_model.
  - The lead's own place, now that the COM's height counts: the record put it 34 mm behind the pocket front at the
    container's mid-depth (20.825 mm). It is now at 35 mm (V10) and at the centroid of its fill from the floor
    (`ballast.lead_fill_mm`: 0.85 g at 17.92 mm, 10 g at 19.79 mm), in layout_car's mass and in Part 1's
    `ballast.add_to_state`. bo.py corrects older records as it reads them (`bo.lead_corrected`).

## 6e. 2026-11-30: frozen geometry for the AWS tests; evolution with no legal car

| # | decision | reasoning |
|---|---|---|
| Q4 result (2026-11-30, partial) | **LP projection builds the most legal cars: 9 of 18, against rule-CSG 5 of 18 and unprojected 2 of 18** (batch q4_rules, the 18 G3 candidate seeds, builder of 878ecaa: the old builder, before d803a53). By representation: surfaces LP 6/12, CSG 2/12, none 1/12; level set LP 3/6, CSG 3/6, none 1/6. How far the projection moves the body (median control-value RMS): surfaces LP 11.7 mm, CSG 10.5 mm; level set LP 2.6, CSG 6.6. The final distance built-vs-asked is about the same in every mode (surfaces 13.1–14.1 mm RMS, level set 9.8–10.0). So LP's extra legal cars cost no extra distance. **Not yet decided:** (1) the scores of the legal ones, the third part of Q4, need a working builder or fixtures; (2) control-value distances are **not** shape distances: level-set fitback stores a clipped signed distance, the seeds use other field scalings; surfaces fitback refits through ray values. **Measured on the built surface instead** (frozen fixtures, |field| of each genome at 30 k points on the built body_half.stl): level-set seeds (OL0, OL1, OL4): the seed as asked is median 0.85–1.6 mm (90th percentile 6–15 mm) from what was built, the CSG-projected genome 0.17–0.21 mm (2.1–2.8 mm), **fitback 0.09 mm (0.36–0.39 mm): exact for practical purposes**. Surfaces seeds (OS0, OS1): asked 1.8–4.3 mm (11–16 mm), projected 0.40–0.63 mm (6–8 mm), **fitback 0.47–0.68 mm (4.1–4.5 mm): lossy**. The rules (projection) are what move a seed; the builder adds little after. The surfaces fitback's tail is likely where a top/bottom/side ray fit cannot represent the built shape. That is open (section 7). | | Measured, not tuned: same seeds, same builder, three modes. LP becomes the default only after (2) is understood and the scores are in |
| Z1 | CHOSEN (owner 2026-11-30: "the tests must not use the geometry engine and other unproved parts"): the AWS tests run on **fixtures**. The team car and the 5 legal organic seeds (OS0, OS1, OL0, OL1, OL4) are built once at commit 011b7d9 (`carhybrid_fixtures.yml`), checked legal and hashed. The instances ship that commit's code with the test harness from HEAD on top (`launch.sh` FROZEN). | The geometry engine is now someone else's and changing: d803a53 built 0 of 18 seeds (5 before). A gradient test must not move with it. Freezing the code too keeps the gradient maps on the parametrisation the fixtures were built with. 011b7d9 is the last commit before the hand-over; these cars were legal on it (org_build2, org_cand). |
| Z2 | CHOSEN: G3's "along beats against" (which needed the builder to make the stepped cars) is replaced on AWS by **fd_check**. The fixture's CFD surface moves along the kernel-smoothed drag gradient (σ 4 mm, no y move, wheels and 1.5 mm around them fixed), by ±a and ±a/2 with a predicted change of 1.5 % of the drag, the longest move kept between 0.25 and 1 mm. The four cars are scored on the same frame and mesh settings. Pre-registered pass: right sign and 0.5 ≤ measured / predicted ≤ 2 at both amplitudes. | It tests the adjoint's dD/dXs itself, independent of any parametrisation or builder. With a positive-definite kernel the move is a descent direction by construction. Both faces of a thin part move together, so nothing is thinned through. The two amplitudes separate a wrong gradient (both ratios off) from non-linearity (they differ) and from remeshing noise (the curvature term). The parametrised check (G3 part 2) comes back when the builder does. |
| Z3 | OPEN until fz_f0: the GMRES fallback (`fz_gmres`: ILU fill 1, level 2, restart 400) | The coarse meshes never converged (plumb4: 3.2e-2 → 2.4e-2 in 6000 iterations on an unsteady flow). Whether production does is what T2 measures. The fallback is defined beforehand so the next step after a miss is not chosen after seeing the result. |
| Z4 | CHOSEN, pre-registered before any AWS result (2026-11-30): **a coarser mesh for the remaining gradients if it gives the same one.** `fz_f0` runs fd_check at 1.24 M cells as well as 2.12 M. `carhybrid/mesh_compare.py` compares the two race-time gradients dT/du (same car, frame and parametrisation). If both passed F1–F3 and fd_check and their cosine is ≥ 0.9, phase 2 (`*_m` batches, bg 10.23) and the adjoint loop use 1.24 M; otherwise 2.12 M stays. | A gradient at 1.24 M costs about half the time and memory of one at 2.12 M. Over phase 2 (8 gradients) and the loop (20+) that is days of machine time, and it removes the 512 GB memory risk. What matters for a step is the gradient's direction (cosine) and that it predicts the measured change (fd_check), not the mesh it came from. Fixed now so the choice is not made after seeing the numbers. Costs one extra fd_check (~1 h). |
| X13 | CHOSEN: with **no legal car** in a representation, parents are drawn by tournament on the number of failed rules (feasibility first; Deb 2000). A generation with nothing to breed from is never dispatched: the campaign is marked "stalled". | gAL generation 0 (16 random legal layouts, old builder) was 16 of 16 illegal. The tournament had an empty pool, and an empty generation 1 was dispatched; its collect job failed. The rule count is the referee's own measure (its checks are pass/fail), not a hand-made judgement. |
| Z6 | CHOSEN (AWS deploy, 2026-11-30; harness fix): **the score's `decomposePar` SIGFPE is a stale points file, not a bad cut.** `snappyHexMesh -overwrite` writes the layer stage's points to `0/polyMesh/points` and its faces/owner/neighbour/pointLevel to `constant/polyMesh`, so `constant/polyMesh/points` keeps the snap stage's fewer points. Team fixture with OpenFOAM 2412.260127, the build `install_openfoam.sh` pins: bg 4.5 has 120,321 points on disk vs nPoints 153,705; bg 8.12 has 547,252 vs 690,274. `carhybrid/patch_daf.py` M1 moves the layer points into `constant` right after snappy. `instance_run.sh` now applies `patch_daf.py` before the first score; `fine_adjoint.sh` applies it again, idempotently. | `checkMesh` and a serial solve read time 0, see the right mesh and pass. `decomposePar` reads `constant` and indexes past the end of the stale points: processor points of uninitialised memory (`-nan`, `8e-309`), then SIGFPE in `boundBox`. Measured locally on the same binaries: every cut failed, scotch and hierarchical, 4 to 64 ranks, on the smoke (bg 4.5) and fz_f0 (bg 8.12) meshes. Both `fz_smoke` and `fz_f0` would have failed on AWS on every retry. With M1 both meshes decompose at 32 and 64 ranks. The smoke score then converged at the first attempt (129,999 cells, drag 219.80 mN half car, F2 span 0.031 mN). Only where the file sits changes: no cell, face or point moves, and no setting changes. This is the "intermittent" SIGFPE of plumb2/plumb3 (DECISIONS §7). |
| Z7 | CHOSEN (owner 2026-11-30: one 64-vCPU spot instance at a time, us-east-1; first asked for r6a.16xlarge spot in Mumbai): **spot interruptions save and terminate.** `instance_run.sh` polls IMDSv2 `spot/instance-action` every 5 s. On the 2-minute notice it saves the running case's partial outputs and logs (job, phases, memory, make_case, the last 50 MB of DAFoam's output) to `interrupted/<time>/<case>/` in the bucket, marks the run `INTERRUPTED`, and shuts down (= terminates). `RESUME` re-runs that case only. | The partial data go to `interrupted/`, not `out/`: `RESUME` must not take an interrupted case for a finished one. Tested locally against a fake IMDSv2 server: notice handled in < 1 s, `out/` untouched. |
| Z8 | OWNER (2026-11-30): **phase 2 cut to what decides something** (one 64-vCPU spot machine at a time). T3 runs the team car on frame 1 only. T4 runs OS0, OS1, OL0 and OL1 first, and OL4 only when `carhybrid/aws/t4_verdict.py` says the verdict is still open: neither count ≤ 2 of 4, and at least one exactly 3. Batches `fz_p2` (2.12 M) and `fz_p2_m` (1.24 M); Z4 picks one. Kept: fz_f0's 0.74 M case (earliest warning, a third memory point) and both of Z4's gradient checks. | The loop averages gradients over frames and judges every step on other frames, so T3 only predicts its efficiency; the frame 0 vs 1 cosine answers that, and frames 2–3 come with the loop. T4's rule (F3 on ≥ 4 of 5 and fd_check on ≥ 4 of 5) is decided after 4 seeds unless a count sits at exactly 3: the same verdict as all 5, checked for every outcome (`test_t4_verdict.py`). It saves 2 gradients in T3 (≈ 5–8 h at 1.24 M, 8–14 h at 2.12 M) and one case in T4 in most outcomes (≈ 3.4–9 h). Follow-up, not written: `loop.py` could start from the frozen team car and reuse phase 2's team gradients for its first iteration. |
| Z9 | OWNER (2026-11-30): **spend cap 120 USD, then everything stops** (about 140 USD of credits). `carhybrid/aws/costguard`: a Lambda in us-east-1, every 10 min, keeps its own ledger over us-east-1 and ap-south-1 (carhybrid-run instances × live spot price, plus their disks) and adds 10 % + 2 USD. At 120 it sets the disks to survive, terminates the instances and writes `costguard/STOP`; `launch.sh` refuses to launch or queue while STOP exists. An AWS Budget `carhybrid-cap-120` (cost before credits) is the slower backstop. | Cost Explorer and Budgets lag by up to a day: with up to 5 machines that is ~80 USD of overshoot, more than the 20 USD between the cap and the credits. A one-time spot instance cannot be stopped, only terminated; its disk is kept (~1.3 USD per day per 500 GB). Tested: a dry run at a 1 USD cap chose the running instance and touched nothing; with a STOP flag present `launch.sh` launched nothing. Resume: raise CAP_USD (setup.sh) and delete STOP. |
| G4n | MEASURED (2026-12-01, fz_noise, GitHub run 46467214916; `docs/AWS_RESULTS.md` §4): **frame scatter on the frozen fixtures, production mesh: pooled race-time SD 1.32 ms on 18 dof** (6 cars × frames 0–3; drag 3.52 mN, lift 7.9 mN half car); the 5 organic seeds alone 1.44 ms on 15 dof. Per car: team 0.28 ms (drag 0.74 mN), OL0 0.42, OL1 1.32, OS0 1.57, OL4 1.64, OS1 1.80 ms. Team at 1.24 M: 0.45 ms. | Twice G4's 0.65 ms on 14 dof (F = 4.1, p ≈ 0.004); `evolve.NOISE_PRIOR_S` (0.69 ms, E15) is NOT changed: the owner's call, evolution is paused. As fd_check's yardstick: if each fd score scattered like a new frame, noise alone would miss fd_check's band 5 % (team 2.12 M) to 58–68 % (OS0, OS1, OL1, OL4) of the time at a/2: an upper bound, since fd scores share frame k0. F2 (≤ 0.10 mN) fails on all 28 scores (0.46–13.7 mN, median 3.3). |
| F0 | OPEN (interim 2026-12-01): fz_f0 has no finished case. Measured so far: 34.2 GB at 130 k cells (fz_smoke) and ≥ 87.7 GB at 617 k cells (fz_f0 0.74 M, during DAFoam colouring, before the spot interruption). Line through them: 19.9 GB + 109.8 GB per M cells → ~156 GB at 1.24 M, ~253 GB at 2.12 M (limit 471). | A lower bound at 617 k (lift adjoint not reached); the verdict waits for the resumed fz_f0. |
| F3p | OPEN (interim 2026-12-01): F3 at production not yet measured. 0.74 M's drag adjoint fell 1.142e-2 → 1.105e-2 in its first 200 GMRES iterations (0.88 s/it, 32 ranks) before the interruption; fz_smoke ran both functions to the 6,000 cap. | Not judged on a partial run. The ETA assumes the cap at every size. |
| fdc | OPEN: no fd_check has run (1.24 M and 2.12 M cases not started). | Read with G4n's noise bound. |
| Z4r | OPEN: `mesh_compare.py` not yet run (no grad.json). Expected exit 1 (keep 2.12 M) unless the resumed 1.24 M and 2.12 M scores pass F2, which none of the 28 fz_noise production scores did. Threshold and conditions unchanged. | Recorded before the fz_f0 result so the expectation is on file. |
| Z10 | FACT (2026-12-01, CloudTrail, S3, ledger): **fz_f0 was spot-interrupted at 2026-11-30 19:07 UTC, 53 min in** (case 0.74 M, in DAFoam's drag GMRES); saved to `interrupted/20261130T190711Z/` and terminated as Z7 intends; no automatic restart. The deploy agent set the instance's root volume to survive termination by hand at 17:54 (`vol-0f82d350397f5713c`, 500 GB, ~1.3 USD/day), unrecorded until now. Spend: ledger 3.26 USD (guard estimate 5.59). | Resume: `RESUME=fz_f0_20261130T175750Z STOP_ON_FAIL=0 MAX_HOURS=40 bash carhybrid/aws/launch.sh fz_f0`, ≈ 21–24 h, 20–34 USD; waits for the owner. The volume waits for the owner's yes to delete. |
| Z11 | OWNER (2026-12-01): **fz_f0's 0.74 M case is dropped; the 2.12 M case runs first, alone.** Machine: r7a.16xlarge spot asked first, but no zone in us-east-1 had capacity (2026-12-01 06:33) and on-demand is capped at 16 vCPU; the owner then chose r6a.16xlarge spot, with r7a, r8a and the 256 GB m7a/m6a as fallbacks (`autoresume.sh` TYPES). Batches `fz_f0_2m` and `fz_f0_1m` in `request.json` are fz_f0's own two remaining case definitions, unchanged and with the same names; their results are filed under `carhybrid/results/fz_f0/` so Z4's `mesh_compare.py` command is unchanged. | The 0.74 M case was kept by Z8 as a memory early warning; Z10 measured ≥ 87.7 GB at 617 k cells, so 2.12 M (~253 GB extrapolated) fits 512 GB. Without it the memory guard has no prediction for 2.12 M (one 0.62 M point, not in this run), so it runs unguarded; the 512 GB margin is the safeguard. No gate changed. |
| Z12 | HARNESS (2026-12-01, owner: "if the spot instance gets stopped, the 2-minute notice saves what happened, and resume it the moment that happens"): (1) **bug fixed:** a case's gradient was stored in S3 only after its fd_check, so an interruption during fd_check made `RESUME` recompute the whole gradient (~10 h at 2.12 M); it is now stored before fd_check, and RESUME reruns fd_check alone. (2) **checkpoints:** `instance_run.sh` stores `ckpt/<case>/ckpt_l1.tar` (the score's outputs + the DAFoam case) after make_case and `ckpt_l2.tar` (the renumbered case + its Jacobian colouring, which `run_docker.sh` reuses on the same mesh) when DAFoam logs the colouring complete; a resumed case restores the newest and skips the score, F2, make_case and the colouring (~2.75 h at 2.12 M on r6a). GMRES cannot be checkpointed. A case that fails after a restore marks it `BAD`; it is not restored again. (3) **`carhybrid/aws/autoresume.sh`:** every 60 s, relaunches a run with no live instance and no DONE (`RESUME`, types in order, cheapest zone first), at most 6 launches, never past the cost guard's STOP. | Tested locally with the real `instance_run.sh` / `fine_adjoint.sh` (file store, score/DAFoam/grad/fd stubbed): fresh run wrote both checkpoints; killed mid-GMRES, the resume restored ckpt_l2, ran no score and no make_case, reused the colouring, stored the gradient before fd_check, finished DONE; killed during fd_check, the resume ran fd_check only. Preflight: 89 unit tests and every dry-run package pass. Not yet seen on AWS: checkpoint sizes and upload times at 2.12 M, and DAFoam reading a restored colouring. |
| Z13 | HARNESS (2026-12-01, owner: "if a spot instance terminates at any point, it should recover from the data it saved and not redo everything; under 2 minutes"): **each adjoint function is checkpointed the moment its solve ends.** `patch_daf.py` D3 now writes `dafoam_done_<f>.npz/.json` (the function's surface sensitivities and its solver record) right after each solve, and on a restart takes a function with those files from them instead of solving it again. `instance_run.sh` uploads them within 10 s (checkpoint 3), restores them with ckpt_l2, and the 2-minute handler flushes any not yet uploaded. `fine_adjoint.sh` labels the log's solves by the functions actually solved. `autoresume.sh` polls every 30 s and launches the replacement on the INTERRUPTED notice itself, while the old instance is still saving. **No solver setting, tolerance or gate changed**: a restored function's numbers are the ones its own solve produced. | Worst-case loss per reclaim (r8a, 2.12 M): score ≤ 26 min, colouring ≤ ~1 h, ONE adjoint solve ≤ ~2–2.5 h (was both), fd_check ≤ ~1 h; a GMRES solve in progress cannot be resumed mid-way (DAFoam keeps no Krylov state). The save at the notice holds only logs and the small per-function files (~14 s measured on 2026-11-30); everything large is uploaded as it is made. Tested locally (real harness, CFD stubbed): killed during the lift solve, the resume restored ckpt_l2 + D, ran no score, no make_case, no colouring, no drag solve, solved L only, finished DONE; the runScript loop itself tested with a fake DAFoam; the monitor launched once within 2 s of a notice while the old instance was live. Patches apply and are idempotent. Not yet seen on AWS. |
| Z14 | OWNER (2026-12-01): **"1000 iterations is not enough to converge a steady flow; it needs 2500–3000 minimum. Do the steady flow first; the adjoint depends on it."** The 2.12 M fz_f0_2m run (1000-iteration score, F2 span 1.507 mN, lift 5.94 mN; drag 228.94 mN) was stopped during DAFoam's setup. New batch `fz_f0_2m_i3k`: the same team case with a **3000-iteration cold score** (`audit/run_case.py` SCORE_ITERS; it also applies to fd_check's scores). Unchanged: score = mean of the last 800 iterations, F2 = last 500 iterations within 0.10 mN, F1, F3, fd_check. **Pre-registered now, before the result: the adjoint runs only if F2 passes** (`f2_required`); otherwise the case stops after the score. `audit/run_case.py` is shipped from HEAD (added to `launch.sh` HARNESS; byte-identical to 011b7d9 before this change); it also records F2's span at 1000, 1500, …, 3000 iterations. | Today's 2.12 M score: solver 1000 iterations in 279 s on 64 ranks; meshing 1269 s on ONE core (snappyHexMesh serial by design in the frozen `openfoam_case.py`, which documents a parallel-meshing bug); not changed here. Tested locally: window spans on a synthetic settling drag; F2_REQUIRED stops after the score through the real harness; preflight 89 tests pass. |
| Z15 | OWNER (2026-12-01): **"use 3000 iterations for all remaining tests, or until the last 500 iterations are drag converged, whichever comes first."** Every remaining fz_ batch (fz_f0_1m, fz_gmres, fz_p2, fz_p2_m, fz_org_*, fz_p1f_*) gets `score_iters: 3000` and `stop_when_steady: true`; fd_check's scores inherit both. "Drag converged" = gate F2's own test on the drag (last 500 iterations in 100-iteration blocks span ≤ 0.10 mN), checked every 10 s from iteration 1000 on (the protocol's length, so the score's last 800 iterations stay past the start-up); then the solver is told to write and stop (`stopAt writeNow`). `patch_daf.py` S1 makes the frozen driver accept that stop as a finished solve. The running `fz_f0_2m_i3k` is left as launched (plain 3000; owner). | Not the residualControl removed on 2026-11-09 (it ended solves at ~170 iterations while the drag still moved): this judges the drag itself and never before 1000 iterations. F2 is still judged on the final 500 iterations. Tested: the watcher on a fake solver (a settling drag stopped at 2300, first steady point 1970 at that poll rate; a never-settling one ran to 3000), patch S1 applies and is idempotent, the setting reaches the case on the stubbed harness, preflight passes. Not yet seen on AWS: OpenFOAM honouring writeNow mid-run in this pipeline. |
| Z16 | OWNER (2026-12-01): **the mean-flow adjoint from now on.** Result that led to it: `fz_f0_2m_i3k` (3000 iterations, 2.12 M team) failed F2 at every length (1000: 4.56, 1500: 1.99, 2000: 2.94, 2500: 4.12, 3000: 1.36 mN); the drag oscillates with a ~61-iteration period (SD 3.0 mN, 222–239 mN) and drifts slowly; 1000-iteration means agree to 0.06 mN. The steady adjoint on one iteration's snapshot is not used any more. **Protocol, every remaining fz_ case (the first: `fz_f0_2m_mf`):** 3000 iterations, or fewer if the drag passes F2's test (Z15); U, p, k, omega, nut and phi averaged over iterations 1500–3000 (OpenFOAM fieldAverage, `patch_daf.py` MF1–MF3; fields written as ASCII); the score = the drag mean over that window; DAFoam's state = the window means placed in each field's own boundary conditions (`fine_adjoint.sh`), 1 DAFoam primal iteration. **F2m** (the window halves' drag within 0.10 mN) is **reported, not a gate** (owner): the adjoint always runs, and F3 and fd_check judge it. F1 (2 %), F3 (1e-6), fd_check (sign, 0.5–2) unchanged. | Window: the data show no trend after iteration 1000 (−0.32 mN per 1000), and a 500–610-iteration window's mean moves by SD ~0.4 mN with where it ends, so the long window 1500–3000. On today's run its halves differ by 1.69 mN (230.67 / 228.98): F2m would fail; the owner considered a 5000-iteration run with a 0.10 mN gate and chose this instead. A time-accurate (unsteady) adjoint was ruled out: ~1–3 days of the machine and ~100–250 USD per gradient, unstable over long horizons. Tested locally: the patched controlDict renders the fieldAverage block and ASCII only in mean-flow mode (byte-identical otherwise); the splice keeps every boundary condition and aborts on a size mismatch or binary file; the stubbed harness with today's halves reports F2m FAIL and still runs the adjoint and fd_check; DAFoam gets 1 primal iteration; preflight passes. Not yet seen on AWS: fieldAverage and reconstructPar on the real case, DAFoam's adjoint from a mean state. |
| Z17 | OWNER (2026-12-01), meshes: (1) **`fz_gmres` reuses the mesh, mean flow and colouring of `fz_f0_2m_mf`** (same car, mesh size, frame and protocol; only the solver settings differ): its cases carry `seed_ckpt`, and `instance_run.sh` restores that case's ckpt_l1/ckpt_l2 when the case has no checkpoint of its own; the seed's finished adjoint solves are never reused, and a seed that failed once (BAD) is not used again. Saves ~1.5–2 h per case. (2) **fd_check keeps a brand-new mesh for every moved car** (no morphing). (3) **Meshing stays serial (one core)** for now. | Today's 2.12 M team meshes came out identical (2,114,219 cells both times). Tested on the stubbed harness: a seeded case skipped the score and the colouring and solved drag and lift itself although the seed held a finished drag solve; with no seed present it scored normally. |
| Z18 | OWNER (2026-12-01, before any adjoint result): **ILU fill level 2 for the adjoint's preconditioner** (was 0), because memory allows it (the 2.12 M fill-0 case is extrapolated to ~250 GB of 494). For the running `fz_f0_2m_mf_20261201T092228Z` it was set live at 14:00 GST, before DAFoam started: line 71 of the instance's `adj/research/sidepod_opt/dafoam/runScript.py` pinned to `FILL = 2` (the shipped one reads `DAF_PC_FILL`, which this run's environment gives as 0; original kept as runScript.py.orig), and the run's S3 manifest got `pc_fill: 2` so a resumed instance uses 2 as well. Every remaining mean-flow batch gets `pc_fill: 2`. | DAFoam's documentation: fill 1 is enough for most cases, 2 when the flow converges poorly (memory rises steeply); a maintainer recommends 2 always; one reported case converged only with restart 3000 + fill 2. Risk: fill 2's memory at 2.12 M is unmeasured and may not fit; the colouring checkpoint (ckpt_l2) is stored before the preconditioner is built, so a retry at fill 1 would lose only the preconditioner build. The run's fine_adjoint.json records gmres settings from the environment (fill 0): read the fill level from DAFoam's own log line "ILU PC Fill Level". |
| Z19 | FACT + TEST (2026-12-01; numbered Z14, then Z18, in earlier commits; renumbered after the deploy agent's Z14–Z18): **F2's failure was in the data before AWS launched, and nobody read it; fz_long tests whether more iterations settle the flow.** Every hosted production score has recorded F2 since 2026-11-28 (`audit/run_case.py`, 1000 iterations from cold, F2 on the last 500). By 2026-11-29 there were 34, all failing (bo_1 0.55–3.2 mN, org_noise 0.94–8.1 mN), and evo_gA0/gAf 8 more (1.6–6.2 mN); fz_noise added 28 (0.46–13.7). The AWS plan still treated F2 as open. F2's 0.10 mN mark comes from mark A1 of the earlier research, set on the first-order "steady model" continuation (`vendor/adjoint/.../fine_campaign/steady_base.py`, 0.04 mN on 2.13 M), not on the production scheme it is now applied to. Since answered for the team car at 2.12 M by AWS (Z16: F2 fails at every length up to 3000; the drag oscillates with a ~61-iteration period). **Test `fz_long`** (GitHub, free, run 46604806106) adds three organic seeds and the 1.24 M mesh: team 2.12 M and OL4 / OL1 / OS0 2.12 M for 2000 iterations, team 1.24 M for 4000, full force history; `carhybrid/long_run.py` gives F2's spans and the drag trend in 500-iteration windows ending every 250. | Planning miss, recorded so it is not repeated: anything checkable on free runners is checked there before paid machines. F2 itself feeds nothing (a reading); the flow it reads is DAFoam's start (score 1000 + DAFoam primal 300, `daf_primal_iters`), so if fz_long shows the flow settles, the remaining AWS cases get a longer `daf_primal_iters` (a setting, not a gate) and a 2.12 M case that misses F3 is rerun that way before `fz_gmres`. |
| Z20 | TEST, criteria fixed before any result (numbered Z15, then Z19, in earlier commits) (owner 2026-12-01: "start running the meshing tests for parallel and single core meshes"): **is a snappyHexMesh on 4 cores as good a mesh as one on one core?** Today every mesh is made on one core and only the solve is split (`openfoam_case.py`, deliberate). `carhybrid/patch_mesh.py` (run-time patch of the adj copy, off unless `P2_MESH_NP` > 1): decomposePar -no-fields on the blockMesh with its own dict, `mpirun -np N snappyHexMesh -parallel -overwrite`, time-0 meshes moved into constant, `reconstructParMesh -constant`; then everything as for a one-core mesh. Batch `fz_mesh`: team and OL4 (frozen, frame 0, 2.12 M), each one-core ×2, 4-core hierarchical (fixed geometric split along x) ×2 = **the tested parallel mode**, and 4-core scotch ×2 (reported only), same 4-rank 1000-iteration solve. Hierarchical became the tested mode before any GitHub result, from the local coarse trial (team, 130 k cells, this container): two scotch meshes differed (129,997 / 129,962 cells, different hashes), two hierarchical meshes were identical (129,983, same hash; snappy 38–43 s) and two one-core meshes were identical (129,999, same hash; snappy 93–98 s, drag 222.95 / 222.90 mN: solve noise only). `audit/run_case.py` records a hash of the final polyMesh, snappy's time, layer coverage, cells, checkMesh. **Criteria** (`carhybrid/mesh_parallel_test.py`): R the two hierarchical 4-core runs give the identical mesh; E per car |Δ mean drag| ≤ its frame drag SD and |Δ lift| ≤ its frame lift SD (fz_noise: team 0.742 / 6.663 mN, OL4 4.403 / 8.580); Q the same checkMesh verdict in all runs, cells within 1 %, layer coverage within 2 points (coverage = face-weighted mean layers reached / target, from snappy's final layer table). Local plumbing trial (team, bg 4.5, 130 k cells, 4 cores of this container): both modes ran; 129,999 vs 129,997 cells, coverage 24.21 vs 24.18 %, snappy 98 vs 79 s, drag 222.95 vs 224.22 mN (one run each on an unsteady coarse mesh: plumbing only, not evidence). PASS = R, E, Q on both cars. | Parallel meshing could save a large share of a hosted score's ~2.5 h, but a mesh cut into pieces snaps and layers each piece separately, so it is a different mesh. PASS allows adoption (the owner's decision), never mixed with one-core meshes in one comparison and with the archive bridged by rescoring; R failing alone = usable but noisier; E or Q failing = stay on one core. Team is the strict car (drag SD 0.74 mN), OL4 the noisy one. |
| Z21 | RESULT + OWNER (2026-12-01): **fill level 2 broke down; try fill 1, then fill 0.** `fz_f0_2m_mf` (mean-flow adjoint, fill 2): both GMRES solves made no progress in 100 iterations and broke down at iteration 200 (PETSc −5, identical residual 6.578e-313 in both: a numerical failure of the preconditioner); peak 416.5 GB of 494. F1 failed too: DAFoam 236.46 vs pipeline 230.72 mN (+2.49 %; likely DAFoam's 1 primal iteration moving the averaged state, and drag(mean flow) ≠ mean drag). F2m 0.28 mN (reported). The owner stopped the run before fd_check (it would have checked a broken-down gradient). **New batch `fz_mf_fill`**: the same case at ILU fill 1, then fill 0 (GMRES restart 200, tolerance 1e-6, 6000 iterations: unchanged), both seeded from fz_f0_2m_mf's mesh, mean flow and colouring (Z17), and **fd_check only if F3 passes** (`fd_only_if_f3`; a skip is written as fd_check.json so a resume does not run it). The remaining batches' fill level (2 since Z18) is to be set from this result. | Tested on the stubbed harness: a seeded fill-1 case skipped the score and colouring, used DAF_PC_FILL=1, and skipped fd_check when F3 failed. |
| Z22 | RESULT (2026-12-01): **the steady discrete adjoint does not converge on the team car's 2.12 M averaged flow at any ILU fill level tried.** `fz_mf_fill` (seeded from fz_f0_2m_mf, GMRES restart 200, 1e-6, 6000): fill 1 broke down at restarts (D at 200, L at 400; PETSc −5; −1.5 % / −13.6 %); fill 0 ran to the cap without breaking down but stagnated (D −2.1 %, L −3.7 % in 6000 iterations; ~0.1 % after iteration 200). With fill 2 (Z21: both broke down at 200) that is every preconditioner level DAFoam offers. F1 +2.49 % in all three (same mean state). fd_check skipped (F3 failed). Peak 388–416 GB. Spend at the end: 31.00 USD (ledger). | Interpretation: ILU fill ≥ 1 is numerically unstable on this system; fill 0 is stable but cannot make GMRES progress: the linear system around the averaged oscillating flow is close to singular, as the literature warns (Krakos & Darmofal; mean-flow linearisations are marginally stable). Further GMRES settings (longer restart, other orderings) are unlikely to change a 2 % residual drop into a million-fold one. **Open (owner):** a cheap diagnostic on the un-averaged last-iteration flow; the time-averaged unsteady route (AWS_PLAN §10); or evolution without gradients, the adjoint at most for polishing. No further AWS spend without the owner. |
| Z23 | OWNER (2026-12-01): **diagnostic `fz_diag_snap`: does the steady adjoint converge on the plain (un-averaged) flow?** Seeded from fz_f0_2m's checkpoints (the 2.12 M team car's 1000-iteration snapshot, its DAFoam case and colouring), ILU fill 0, drag only, at most 2000 GMRES iterations, DAFoam's usual 300 primal iterations; no fd_check. Not a gate run. | If it also stagnates like fill 0 on the averaged flow (−2.1 % in 6000), the steady adjoint does not work for this car's flow whatever state it is given; if it converges, the averaging is what breaks it. ~40–50 min, ~3 USD on r8a. |
| Z24 | RESULT (2026-12-03; test and criteria Z20, fixed before any result): **parallel meshing PASSES on both cars.** `fz_mesh` (GitHub run 46624325824; `python carhybrid/mesh_parallel_test.py carhybrid/results/fz_mesh`). par4h (4 cores, hierarchical): R the two meshes identical on both cars; E team Δdrag −0.12 mN (frame SD 0.742), Δlift −0.81 (6.663); OL4 Δdrag −2.68 (4.403), Δlift −1.99 (8.580); Q same checkMesh verdict, cells within 0.003 % of the one-core mesh (team 2,114,140 against 2,114,219; OL4 2,187,547 against 2,187,607), layer coverage equal (48.32 %, 44.45 %). snappyHexMesh 1332–1993 s → 797–800 s (team), 2142–2429 s → 842–904 s (OL4): 2–2.7× faster. par4s (scotch, reported only): not repeatable on either car (cells differ run to run) and team E fails (Δdrag 0.751 > 0.742). Also measured: the one-core mesh solved twice differs by 0.54 mN (team) and 2.23 mN (OL4), and the two identical par4h OL4 meshes scored 247.85 and 240.89 mN: the 4-rank solve itself is not repeatable on these unsteady flows (consistent with Z19 / Z25). | Hierarchical 4-core meshing is as good a mesh as one-core meshing by the pre-registered criteria. Adopting it is the owner's decision (Z20): if adopted, never mix one-core and parallel meshes in one comparison, and bridge the archive by rescoring. Scotch is not to be used. |
| Z25 | RESULT (2026-12-03; test Z19): **more iterations do not make F2 pass; the flow is unsteady, but the protocol score barely moves.** `fz_long` (GitHub run 46604806106; `python carhybrid/long_run.py carhybrid/results/fz_long`), frame 0, F2's drag span (100-iteration block means over the last 500) in windows ending every 250 iterations: team 2.12 M 1.57 mN at 1000 → 1.8–2.9 to 2000; team 1.24 M 0.93 at 1000 → 0.90–1.98 to 4000; OL1 4.9 → 3.7–4.5; OL4 12.3 → 7.9–12.0; OS0 4.9 → 1.6–5.9. No window of any case reaches 0.10 mN, and the spans do not shrink: an oscillation, not slow convergence (as the AWS 3000-iteration run found, Z14–Z15). The drag trend per window flips sign (±0.4 to ±21 mN per 1000 iterations) with no drift. Score shift, mean of the last 800 iterations against the protocol's mean 200–1000: team 1.24 M −0.08, team 2.12 M +0.78, OL1 −0.08, OL4 +0.16, OS0 −0.94 mN, each within about one frame-to-frame SD (team 0.742, OL4 4.403). | The 1000-iteration protocol score is unbiased within frame noise: scores and comparisons stand. F2 as a steady-state gate cannot pass on these cars at any iteration count; it is a reading, not a fixable setting (no gate changed). This is the same unsteadiness behind the adjoint's failure to converge (Z21–Z22). |
| Z26 | OWNER (2026-12-03): **one folder per optimisation method, documentation only; the branch pushed to main.** Asked for "different folders of the different methods and all of the necessary documentation", the owner chose documentation folders over moving the code: `methods/` holds a README per method (00_shared, 01_evolution, 02_bo_layout, 03_adjoint_loop, A_explore_then_polish, B_memetic, C_bilevel, D_adjoint_screened, E_gradient_surrogate) and an index with the comparison table: how it works, code, commands, cost, what is tested, what has run on real cars, what blocks it. The code stays in `carhybrid/`. Test suite at this point: 45 of 45 pass. Main was fast-forwarded to this branch on the owner's request (main had no commits of its own since the branch point). | The methods share most of their code (bilevel imports evolve and loop; all use genome and make_car), and the workflows, the AWS launcher and the running AWS agent call it by its carhybrid/ paths: moving it would have broken them mid-campaign. |

## 6f. 2026-11-30: the geometry engine's Phase 1 (d803a53) repaired and checked (branch `claude/geo-engine-fix`)

d803a53 (an outside audit's "Phase 1", 851 lines in 27 files, pushed untested) built **0 of 18 seeds and not the
team car** (5 of 18 and the team car before), and broke 11 unit tests. Every claim in it was checked against the
regulations' text and measured on GitHub (batches geo_fix1, geo_fix2; diagnostic runs on `claude/geo-bisect`).

| # | finding | what was done |
|---|---|---|
| P1 | Two crashes in every build: the chamber keep-out ray-cast at the FRONT axle (no hit: a 1-D array indexed as 2-D), and `np` not imported in assembly | fixed, with regression tests (test_support_engine) |
| P2 | `cut_boxes` rewritten to mirror the body to full width with 0.1 um overlaps and clip at y = 0: valid in manifold3d, but below float32 at the centre plane; the STL came back in pieces on the test body, team, OS0, OL1, OS3 (0 of 5; the old cut 5 of 5, with or without the new zones). The mass test's 1.49 cm3 was the uncut ballast slot | the half-body cut restored, with d803a53's exact T5.1 bore, T7.9.2 / T7.9.3 wedges and T8.5.1 boxes added; if no offset cuts with them, the cut is retried without them and `build_report.cut_exact_new_zones` says so. Edge collapse kept <= 0.5 um (d803a53: 10 um) |
| P3 | The exact bore was a 96-gon INSIDE the circle: 0.005 mm of body in the bore | circumscribed (faces outside the round, as the halo seat's ball) |
| P4 | Support field T9.6 / T8.7 zone: kept the plastic 5.8 mm from every wing voxel unless the plastic lay near the tip. The referee exempts the WING near a joint and measures the rest of the wing to the plastic: a leg straight down from the tip end was cut in two (0 cells) though the referee passes it | the zone is the referee's dual: 5 mm + margin from the wing outside 5.5 - margin of the joint (rear and front) |
| P5 | Referee T8.7 (d803a53): exempt only near a part's own joint with the wing, against that part. Right by the text ("5.0 mm ... to any other part", the fillet only "where a wing joins a support structure"); the old y-band passed wings 0.9-4 mm under their nose. 15 of 18 seeds fail it; **the team car passes it**. The owner's reading (O12): over the whole wing surface | kept. Added: the front wing's own supports are measured too (neither version did). The front wing engine now measures T8.7 the same way and searches a few heights / gaps for a placement that passes (`_place_for_clear_air`); the nose is the body's and is not reshaped |
| P6 | Rear wing engine's own final T9.6 gate: a 5 mm y band, stricter than the referee's 5.5 mm (3-D); the team car failed it by 0.06 mm while the referee passed | 3-D, 5.4 mm from the tip face (0.1 mm inside the referee) |
| P7 | z-plane crossover (surfaces): d803a53 blended top / bottom 0.75 / 0.25 everywhere whatever the plane | each control point from the parent on its side of the plane, by its own height |
| P8 | "Unpinned" virtual cargo: unpinned only when a height is passed, and nothing in the searches passes one, so every car still has the cargo at 14-24 mm under the halo | owner (2026-11-30): unpin, with an option to pin it back below the halo (`--pin-cargo-below-halo`, `pin_below_halo`); HOW the height is chosen is open (see §7) |
| P9 | Checked and kept: T4.6 decal horizontal 30 x vertical 15 (T1.12's text); T4.2 cargo not in the halo pocket ("can coincide with the legal ballast container but not the halo pocket"); T9.6 / T8.7 not excusing the body or wheels near a joint; the bore 52 mm from the rear face (T5.3 45-58; App. ii) and the cartridge's centre 19.5 mm ahead of the rear face (65 mm cartridge seated at the bore's end, 13 mm out: T5.6 >= 5); rule_csg cutting air after the solid blend; fitback reading the nose without its pylons; tests.yml shards with no test file now pass (they collected vendor/ and failed) | – |
| P10 | Stale tests (failing before d803a53 too): the loft "arrives at the canister" (V5 made the forced part a joint one ball wide) and "no attachment strips" (V12's seat walls are specified solid) | brought to V5 / V12 |

| P11 | T6.1 along the whole car (O12) failed 8 of 18 seeds (geo_fix4), every one on the printed nose ahead of the front guide: it is drawn from the genome's field and clipped to T8.5.1 / T8.2 / T3.7 only, while the body behind Ref A has the block's slot. The team car passes | a T6.1 corridor in `geometry_contract` (|y| <= 1.5, z <= 7.5 mm round the line at 6.0) kept out of the printed nose (`nose_split.drawn_phi`, `freeform.build_nose`), the front support field's zone, and the front wing and its pylons (`T6.1_fw_tether_corridor`); test_tether_corridor checks it against the guides' line and the block slot |
| P12 | The rear wing engine's T9.6 (P6) still read 4.94 mm on the team car's own strut against the referee's 5.10: the referee's joint is the strut's surface within 0.5 mm of the wing, longer than the tip face | the engine computes the referee's measure itself: body and other parts against the whole wing, the struts outside 5.45 mm of their own contact points |
| P13 | The CFD export counted an enclosed cavity (negative volume) as a floating piece: OS6 refused for a 4.22 mm3 void | only loose pieces count |

| P14 | Referee chamber_measures took the largest hole 3 mm in from the body's back; OS9's has no bore-sized hole there and it read depth -0.001 mm, axis z 38.8, angle -175 deg: the official block 7.8 mm high, 15.8 cm3 "outside" it | the first section 3-20 mm in with a bore-sized hole (15-21 mm equivalent diameter); the old rule if none |
| P15 | Engine and referee disagreed on T8.7 by up to 0.8 mm both ways (OS7: engine 5.20 mm, referee 4.75). The engine measured the nose and its pylons as two overlapping meshes, whose buried faces counted as joint contacts; the file is their union. And both measured wing surface buried inside the nose (a root run into it) as if air met it | the engine measures the union, as the file; both drop wing points buried in the nose or the body (T8.7 is "normal from any part of the wing's surface": buried wing is the joint). The track check keeps every point |

**Phase 2 (2026-12-01), on the same branch:**
| # | finding | what was done |
|---|---|---|
| Q1 | Wheel supports, beam supports, finalist axles and the wheels' mass at R - 0.3 mm (the CFD's sink): the real car rode 0.3 mm high (T5.2, T4.4.4, R12's COM) and the supports sat off Part 1's axle zones (at R). First fix reverted: the referee judged them against the sunk CFD wheel files (T7.12.1 failed, geo_fix7) | wheelF/R.stl as the car stands (axle at R) for the referee, the engines and the mass; wheelF/R_cfd.stl sunk for the CFD (layout_car, Part 2's list); adapt.py re-sinks either way, so the CFD case is unchanged |
| Q2 | joints.sliver_wedges hung (Minkowski difference) and was wrong | voxel opening (§7) |
| Q3 | Finalist joints made support_engine's contoured saddle a flat-topped prism up to its highest point, filled with plastic | `engine_support_joint`: the saddle is the pocket (+ glue gap), the part keeps its shape; test |
| Q4 | A sliver wedge that could not join stopped the whole finalist build | it stays foam, named in the joints report; machined_min_wall judges it. join_wedge's bridge kept within part and wedge (it left 0.2 mm lips) |
| Q5 | Front wing T8.7 placement: single-axis moves stalled 0.4-1.6 mm short | a pattern search over height, gap and chord; both wing engines sample 8000 points (the referee 3000) |
| Q6 | The foam over a support's slot came out up to ~0.2 mm under its designed ceiling | built with 0.3 mm margin (was 0.05); where the drift comes from is open |

Campaign dispatch is paused (`carhybrid/DISPATCH_PAUSED`, owner 2026-11-30) until the engine builds legal again.

Legal (strict referee, O12): geo_fix3 OS0, OS8; geo_fix4 OS0, OL1 (OS8 then failed T6.1 at full length; the team car failed only the engine's own T9.6, P12); geo_fix5 team, OS0, OS6, OS8; **geo_fix8 team, OS0, OS6, OS8, OL1, OL5** (5 of 18 seeds, as before d803a53, now under the strict T8.7 and the whole-length T6.1); geo_fix9 team, OS0, OS6, OS8, OL1 (OL5 0.06 mm short over its slot with the axle at R: Q6); geo_fix10 team + 5 (OL5 back); **geo_fix11 team + 11 of 17 read: OL1-OL5, OS0, OS1, OS5, OS6, OS7, OS8** (P15 cleared every T8.7 failure). Then: the rear tip-strut search refuses by the referee's T9.6 (OS2, OS9) and the referee takes the piece reaching the centre as the rear wing (OS4), in geo_fix12: **team + 13 of 18 (OL1-OL5, OS0, OS1, OS2, OS5, OS6, OS7, OS8, OS9)**. Checked: the jump at geo_fix11 is mostly the placement search (OL2, OL3, OL4, OS1 moved); OS5 flipped on the buried-point filter alone, and its unfiltered worst points lie 4.1-4.7 mm inside the nose (the root, embedded), its exposed wing 5.32 mm clear (GitHub diagnostic): not a false pass. Every bore 18.17-18.18 mm with 0 cut fallbacks on 38 cars, so the searches stop waiving T5.1_diameter. OS4 then passed every rule but its CFD solid had the rear wing floating (the export joined the wing and its struts one by one): fixed. Earlier list, still failing at geo_fix8: T8.7 to the nose on 9 seeds (0.04-1.4 mm short), wheel supports on OS3 / OS10 / OS11, OS9's block, OS4's rear wing.

## 6g. 2026-12-04: the repaired engine merged with the pipeline (`claude/geo-engine-merged`) and run through the methods

The owner's pipeline branch and `claude/geo-engine-fix` merged into `claude/geo-engine-merged` (neither pushed back).
Every method's path was run on GitHub, free; nothing on AWS. Throwaway branches carried the runs that need dispatch
(`carhybrid/DISPATCH_PAUSED` stays on the merged branch).

| # | finding | what was done |
|---|---|---|
| R1 | Fitted surfaces seeds (a body fitted back from a built one, as every Lamarckian child is) failed `exact_zones.cut_boxes` (no offset 0.1-0.3 um cut them): the fitted body lies ON the zones' planes | wider offsets tried after (0.5-5 um). integ3: 9 of 9 fitted surfaces seeds rebuilt as given legal, 6 of 7 through rule CSG (OS7: T8.7; OS6's runner died) |
| R2 | The layout route (BO, `type: score, layout: ...`): the team layout's wing placed for T8.7 (+6 mm) had its pylon's flare cut the span at y 12.4: two segments of 24.1 mm (T8.6.1) | `front_wing_engine.build`: T8.6.1 again after the placement (the tip moved out by the shortfall, kept only if no gate is worse). integ4: layout team and grid legal |
| R3 | BO smoke: 5 of 8 layouts had no rear-wing support: half spans 35-36 mm put the tips over the rear wheel, and every tip strut (TIP_ONLY) was refused by T3.4's 42.5 mm. **The same on the owner's branch** (B001 / B004 rebuilt there: identical refusals), so not a regression | `rear_wing_engine.build`: after the move forward, the half span narrowed 1.5 mm at a time (4 steps, never under T9.5.1), recorded as `narrowed_for_supports_mm`. integ5: B000, B001, B004 all legal (B001 and B004 narrowed 3 mm) |
| R4 | Three red `car/parts` tests, all from this branch's changes (the owner's branch passed them): the sliver wedge left 2.76 mm of foam (referee 3.0); the wedge joined its part with a float32 crack (0.001-0.03 mm walls); the rear tip strut came back open from an STL written in metres | the wedge grown 0.5-3 mm until the foam passes the referee's own ray rule; the foam cut by the grown solid (no film on the pocket face); `join_wedge(foam=...)` joins wedge and gap as one solid; `wing_loft.to_trimesh` takes a mesh only if it is closed as written, in mm and in metres. No real car has made a sliver wedge yet (geo_final, integ4: none) |
| R5 | Q4 rerun on the merged engine (q4m_rules, 18 seeds x 3 modes, before R2-R4): **rule CSG 13 of 18 legal, LP 12 of 18, unprojected 10 of 17** (one job lost). On the old engine LP led 9 / 5 / 2. CSG and LP differ on 3 seeds (legal under CSG only: OS1, OS8; under LP only: OS4); OL0 and OS10 are legal only unprojected | CSG stays the default; LP has no edge left in legality. The scores of the legal ones (Q4's third part) are still to come |
| R7 | The collect step copied a run's results over the batch's committed folder: a batch name used before kept the earlier run's `rec.json` wherever the new job left none. BO smoke (bo.py init --force writes `bo_1` again): B002's job died, and bo.py read 2026-11-28's old-builder record as this run's car (legal, T 0.774); rebuilt in confirm it is illegal (half span 38.2, no rear support) | `carhybrid.yml` collect empties the folder of every case the run re-ran before copying. The BO smoke's model saw one stale car; its plumbing result stands, its numbers do not |
| R8 | Both `car/parts` shards that build a whole car took the 16 GB test runner down (memory grew ~2.5 GB/s; stack dumps): `appendage.occupancy` cast every grid column at once on a foam cut by a dense grown wedge, and `joints._wall_near_mm` ran trimesh's `signed_distance` against the marching-cubes wedge. Misread at first as runs cancelled by a newer push | occupancy in chunks of 4000 columns (same result); distances to the wedge by a KD tree on its vertices and a dense sample of its faces; `wing_loft.to_trimesh`'s written check only for the kept strut. The whole engine suite green at e29d82b (run 47397521093) |
| R9 | Smoke results on the merged engine: evolution `gsmk` (arch A) ran 3 generations by itself: 4 of 4 seeds legal, 2 of 4 children (S0005: T6.1 corridor + T8.6.1, before R2; L0007: `cut_boxes failed`). BO ran search → confirm → done (B000 22.2 ± 0.6 ms ahead of REF_L0039 on 3 paired frames; its model saw one stale car, R7). The loop's line stage, from the stored fz_smoke gradient injected past its failed F3 gate: all 8 step cars legal and scored, judged "too big" (best +0.50 ± 0.33 ms), stopped after 1 iteration as set. Exact tests: wing gradient 15 pass / 6 held of 21 (14 / 21 before), layout link 18 of 18, level set 0.98–1.01. integ5 rebuilt twice: the same verdicts, masses within 1 mg | – |
| R6 | integ4 (geo_final_a's cars on R2 + R4): team + 13 of 18, the same 13 as geo_final. OS4 now misses T8.7 by 0.012 mm when the 20-build placement budget runs out | budget not raised for one car |

## 6h. 2026-12-07..09: Phase C driver verification (`a24ba69e`) and Stage 1 — Test R (`surfaces` vs. `levelset`, `Q2` + `Q18`)

Full report, per-generation logs, paired statistics, and finalist renders are in [`docs/RESULTS_PHASE_C_AND_TEST_R.md`](RESULTS_PHASE_C_AND_TEST_R.md).

| # | finding | decision / what was done |
|---|---|---|
| C1 | Pre-flight code audit on `claude/geo-fix-engine` caught missing `GN.builder()` and stale parent metadata in `evolve.py:bo_children()`, root `subtree_control` exit in `memcap.sh`, and `0.1 mm` over-merge / unguarded midpoint subdivision in `joints.py`/`mesh_fairing.py` | Fixed in `a24ba69e`; verified `tests.yml` 13/13 (`47661345964`) and `carhybrid_tests.yml` 3/3 (`47661345993`) GREEN. `DISPATCH_PAUSED` stays intact on `claude/geo-fix-engine` |
| C2 | Phase C end-to-end driver smokes on free GitHub Actions (`$0.00` GCP, 96 builds + 74 `2.12 M` scores + 4 adjoints): **0 engine errors, 0 OOM kills, 0 lost runners**. C.1 BO (`claude/phase-c-bo`, `47661543491`/`47679465477`/`47696524401`) ran Sobol → 6-GP+EI (`4/4` legal) → 4-frame `bo_confirm` (`20/20`, `B000 = 0.74141 s`, `-28.87 ± 0.66 ms` vs. `REF_L0039`, `-46.28 ± 0.74 ms` vs. `REF_team`). C.2+C.3 Evo+`BO-4` (`claude/phase-c-evo`, `47664627972`/`47681869770`/`47699723822`) ran `g0→g2→done` with `20/20` level-set `fitback` at `0.000%` `y=0` air; however `BO-4` (`bo:operator`) children were **`0/4` legal** vs. `9/12` (`75%`) for ordinary mutations (layout transplant broke rear-wing/support fit) | All drivers verified production-ready; C.3 `BO-4` legality finding motivates Stage 2 (Test L: `BO-0` vs. `BO-2/3/4`) before keeping BO inside evolution |
| C3 | C.4a `adjx1` (`47661547226`) calibrated hosted coarse adjoint on `team` (`5,2,3,4`): `bg_div = 10.0` (50.4 k cells) passed `F1 = -0.0018%`, `F2 = 0.00006 mN`, `F3 D/L = 694/657` at `10.39 GB` peak inside 12 GB container cap (`bg 12.889` hit cap at `13.05 GB`). C.4b `loop.py` (`47670967697`/`47676514492`) achieved **`0%` box clipping** at `0.5 r = 0.25 mm` and accepted `a2` at **`-22.50 ± 0.35 ms` (`-65.1 SE`, `meas/pred = 0.592`; `a05`/`a1` `0.81`)** | **`BG_DIV_HOSTED_COARSE = 10.0` locked** for hosted GitHub coarse adjoints |
| T1 | **Stage 1 — Test R (`Q2`, `surfaces` vs. `levelset`):** `evolve.py init R --arch A --kinds surfaces,levelset --seeds 8 --gens 6 --jobs 20` (`claude/stage1-test-r @ d434dcd0`, `136` evo jobs + `28`-case paired 4-frame `confirm_R` `48281584120`). `148/148` consecutive jobs (`g1–g6` + `confirm_R`) had `0` engine errors and `0` OOMs; `76/76` level-set `fitback` checks had `0.000%` `y=0` air. Pre-registered 4-frame head-to-head: **`L0094` (`levelset`, `0.75222 s`) beat `S0081` (`surfaces`, `0.75496 s`) by `-2.734 ± 0.368 ms` (`t = -7.43 SE`, winning 4/4 frames)** and beat `REF_team` (`0.78777 s`) by **`-35.54 ± 0.24 ms` (`-151.2 SE`)**. All 3 `levelset` finalists (`L0094`, `L0095`, `L0106`) beat `#1 surfaces`. Physics decomposition: `L0094` gained `~15 ms` via higher/rearward CG (`com_x=171.2, com_z=25.19`) while `L0095` (`0.75369 s`) achieved lowest drag (`0.4585 N`) and lift (`+0.1400 N`) of all 7 cars | **`levelset` WINS Test R (`≥ 3 SE` gate passed at `-7.43 SE`).** Retire `surfaces` from Stage 2 (Test L) and Stage 3 (Bake-Off); run all downstream stages on **`levelset` only**. Wire **`R5` level-set `loop.py` support** before Stage 3 polish/bake-off |
| T2 | Test R secondary questions: **`Q18`** — all 6 finalists descended from `seed:team`, while `pods` was the strongest non-team generator (`10` legal descendants into `g5–g6`); **`Q20`** — `shape` mutations hit `95.5%` legal and `57.1%` improved parent (`med -1.10 ms`); **`B8`** — evolution's own `layout` mutations improved parent `52.4%` (`med -1.23 ms`, best `-31.34 ms` without BO). Compute throughput: 20 free GitHub runners ran 20-car gens in `~2.8 h` (`$0.00`) vs. `~5.7 h` (`~$2.40`) on 1 × 10-worker GCP `n2-highmem-64` spot (40 OpenFOAM ranks saturating RAM bandwidth); total Test R GCP spend `~$8.30`, `0` active VMs | Keep `shape` mutations (`Q20`) and `pods` diversity seeds (`Q18`); for multi-arm Stage 2 (Test L), run separate arms concurrently across 20 free GH runners + optional 1 GCP spot VM for ~1.5× speedup with zero merge overhead |

## 7. Known open problems (not decisions, but recorded so they are not lost)

- **Geometry engine, after the Phase 1 repair and Phase 2 so far (2026-11-30 to 2026-12-03, §6f):**
  - *Legal at the hand-over (geo_final_a / _b, the same commit built twice, identical verdicts):* the team car and
    13 of 18 G3 seeds (OL1-OL5, OS0, OS1, OS2, OS5, OS6, OS7, OS8, OS9).
  - *Still failing:* OL0 (T8.7 to the nose and body, not placed within the 20-build cap); OS3 (the supports' flush
    underside, 0.01 / 0.08 mm over the team gate); OS10 and OS11 (floors far above the axle: 19 and 27 mm against
    13.8; the support engine cannot reach them; Phase 5's routing from high floors); OS4 (passes every rule, but its
    CFD solid has the rear wing floating, 1980 mm3: the export joins a wing and its tip struts piece by piece, and their
    0.3 mm overlap reads as 'only touching'. Uniting the pieces first fixed that but killed the runner twice on OS4
    (memory, about 69 min, geo_final_a / _b), so it was reverted; to be fixed with a memory trace).
  - *geo_final_a / _b:* every car that finished in both gave the same verdict; OS6 (legal in run b and in every
    batch before) lost its runner in run a too, the only other job to; OS6's peak was 7.6 GB of the runner's 16.
  - *Cargo height:* 14-24 mm stays the default (O12); how the searches would choose a height is for later.
  - *T6.1 along the whole car (O12):* checked; the team car passes (the audit's 3.9 mm nose was wrong).
  - *Fixed since first listed here:* OS9 (the referee misread its chamber, P14), OS6 (a cavity counted as floating,
    P13), OS4's rear wing split in the referee (the piece reaching the centre is the wing), the axle height (Q1), the finalist joints'
    hang (Q2), the placement time (capped at 20 builds, not a clock: deterministic).
  - *Rear wing export* and *finalist sliver wedges:* fixed (§6g R4).
  - *Nose mass:* a nose without pylons is weighed as a 0.8 mm shell, one with pylons solid; which matches the print
    settings is the owner's call.
  - *Q4 (above) was measured on the engine before the repair:* redone on the merged engine (§6g R5): CSG 13, LP 12,
    unprojected 10 of 18.
- **The loop's step saturates the number box (2026-12-04, §6g R9):** on the fz_smoke gradient, 359 of the 513
  surface-moving numbers of the 24,9,12,9 grid sit at +-1 already at the shortest step (0.25 mm RMS of surface motion),
  so the cars the loop builds are not along the direction it computed; 207 numbers move no surface (zero metric) yet
  carry a small gradient and take huge, clipped components. Either the box is tight for this grid or the metric
  (taken on the frozen fixture) does not match the merged engine's numbers. Affects 03, A's polish and C before any
  adjoint question; to be checked with the box's surface motion per unit.
- **Run-to-run mass:** the same layout on the same commit built twice weighs up to 1 mg differently (integ5): the
  verdicts agree; where the wobble comes from is open.
- **cut_boxes still fails on some bodies:** a level-set child (L0007, evolution smoke) was refused with the body
  uncut, after the wider offsets (R1).
- **Surfaces fitback is lossy (2026-11-30, from Q4):** the genome written back from a built surfaces car is a median
  0.5–0.7 mm from the built surface, 4–4.5 mm at the 90th percentile (level set: 0.09 / 0.4 mm). Lamarckian
  inheritance passes this on, so each generation of a surfaces car drifts from what was built and scored. Locate where
  the 90th-percentile tail is (cavities? the nose? the rear?) and whether a finer refit or a residual term fixes it;
  until then, Q5 (Lamarck vs Baldwin) is partly a test of this error for surfaces.

- ~~The halo joint~~: fixed (V5).
- **Bugs found and fixed in the inherited code** (none of them visible in the unit tests that existed):
  - `grad.py` applied u twice. `make_car` records the built body; every loop gradient after the first accepted step
    was taken on a body displaced 2u.
  - the loop's trust radius was dimension-dependent; L1.
  - wing numbers at a topology boundary never moved, although the docs said they did; L14.
  - two arms shared one state file; L17.
  - `constraints.surface_maps` built its "exact linear" Jacobian through a clamp.
  - BO: the five issues in BO.md's table.
- **Motif cars, real builder (X7b), 2026-11-28:**
  - Built as given: 0 of 4 legal.
    - Surfaces: the halo face not joined, T5.5 wall, team-number room, halo pocket.
    - Level set: no wheel support could be built where the channel removed the floor.
  - With rule CSG (G6b) and the axle fade (X11): 1 of 4 legal. The level-set tunnel is legal, with a 2.4 mm channel
    kept in the built car. Still illegal:
    - level-set catamaran: the halo face joint, the nose-joint bond;
    - surfaces catamaran: 6 checks;
    - surfaces tunnel: no front support.
  - The channel kept after CSG and the build: 0–2.4 mm of the seeds' 1.5–7.8 mm. The rules' required solid near the
    centre line (the cargo from z ≈ 13 mm, the marking-room deck) does cap it.
  - The halo-face joint is the most common remaining failure. An 8 mm joint is shorter than one surfaces control
    spacing (~11 mm), so the genome cannot draw it: a 24 mm joint is under test (V5).
- **Front wheel-support stress** (`P4.load_front_bearing_sag` / `P4.load_front_arm_stress`) fails on two different cars
  (L01 with vend1's wing; the level-set version of the team body). The support engine sizes the support for the
  body it lands on. If evolved bodies hit it often, the engine's sizing search needs widening (a builder change).
- **Surfaces seeds and legality.** The first projected streamline seed (built before the joint fix) was illegal: its
  rear wing's supports found no landing (`rw_supported`, `attached_rwing`). How often evolved bodies leave the wing
  nowhere to land is to be measured; if often, the wing engine needs a landing search over the body as it is.
- **The wing gradient's exact test (2026-11-28, team wing on the level-set team body).**
  - *Reference.* The test compared the chain with the parts' summed volume. The chain integrates over the union's
    surface, so the reference is now the union's volume (`Built.union_volume_mm3`, manifold3d). Points on or within
    0.05 mm of another part are dropped: they are not on the flow surface.
  - *Each point moves with its own part.* `wing_grad.py` took the signed distance to the union (max over the parts).
    Then strut-side points just under the wing read as moving whenever a build lowered the wing over them. Now
    each point takes the signed distance to its own part. rw_chord: 0.896 → 0.900 (passes).
  - *The real cause for rw_rise: the map is not smooth.* The support engine redesigns the strut on each build. As
    the wing rises, the strut's top moves a steady 0.68 mm per step, but its foot moves 0.26 mm, then 0.98 mm. The
    volume stays smooth: one-sided +966 and +1058 mm³ per unit. The surface motion does not: the one-sided chains read
    −308 and +1605. No linear map fits such a number, and the central difference landed at 0.66 of the truth.
  - *Decision W1: hold non-smooth numbers.* `wing_grad.py` compares the one-sided motions on the exposed metric
    sample. A number whose two motions differ by more than 0.5 of their mean size is held, like a topology change
    (L14; the loop's `held_numbers`). Each row records the value, so the threshold can be checked per car.
    - *Why not make the foot smooth instead:* the foot is the support engine's landing search, a discrete design
      (variants, sizing iterations). Making it continuous is a builder rewrite with its own legality risk. Held
      numbers still move: through the line search (measured steps) and evolution's discrete moves.
  - *Full test on the team wing (21 numbers):* all 13 strut numbers are smooth (0.03–0.29) and pass. Of the 8 wing
    numbers, 6 read 2.00 or near it: one side of their step did not move the surface at all. That is a clip in the
    builder (the chord against the room behind Ref B, the lift at 0), not a jump. Two numbers on a one-sided path
    were never checked: rw_lift at 0.14 of the truth, rw_half_span at 0.83.
  - *Decision W2: a clipped side is a bound.* If one side moves the surface less than 5 % as much as the other, the
    number takes the moving side's derivative. `wing_grad.json` reports the clipped side, and `loop.direction`
    treats it as an active face (`faces`), as at x = ±1: the number is held only while the descent pushes into the
    clip. Every one-sided number (range edge, topology change, clip) also gets one more build at half the step,
    and is held if the two one-sided motions disagree by more than 0.5.
- **Seeds from `hash()` (fixed 2026-11-29).** Python randomizes `hash()` of a str per process. Two places used it as
  if it were stable:
  - `org_gates.py` seeded gate G3's random control directions from it, so rerunning the step drew different ones;
  - `test_evolve.py`'s synthetic masses and areas came from it, so `test_aws_backend_waits_for_both_halves` failed
    on about 1 run in 10 (hash seeds 13, 25, 26 of 40).

  Both now use `zlib.crc32`.
  - *W3 (2026-11-29): motion measured along each point's normal where the signed distance fails.* The full test on the new code: the
    strut numbers pass (ratios 0.95–1.11, plus 1.51 on rwsup_mid_z's 10 mm³). But rw_lift is linear (0.09 on the
    half-step check) and still reads 0.15 of the truth. So the measurement is biased. When a strut lengthens, its
    old top lies inside the new strut, and a signed distance from inside a thin part reaches the nearest side wall,
    not the moved top. `Built.nd` measures each part's displacement along the point's base normal, out to ±3 mm,
    and falls back to the signed distance where the line misses. A rerun on rw_lift, rw_rise, rw_half_span,
    rwsup_out, rw_chord and rwsup_chord (control) decides; rw_rise's earlier non-smooth reading may be partly
    this bias too.
    - First rerun: rw_chord passes (0.928; its clipped side found) and the control too (1.006). But rw_lift read
      −0.50 and rwsup_out turned non-smooth. Near the wing's thin trailing edge, the normal line also meets the
      opposite face a fraction of a mm away. A hit now counts only on a face within 60° of the point's own normal.
    - Second rerun: rw_half_span passes (0.90), the control too (1.03); rw_lift reads 0.23 on a linear map (0.15).
    - *The volume test was ill-conditioned for such numbers.* The builds are deterministic (the same design twice:
      identical meshes). The exact geometric difference of the base and raised wing shows the strut translating:
      +238 and −224 mm³, a net of 14 (6 % of the motion). The test asked the chain to reproduce a small difference of
      two large terms: a 1 % error in the motion becomes 16 % of the net. A drag gradient does not cancel this way.
      The exact test now has a second reference with no such cancellation: the union's z-moment, ∫(z − z_c) dV,
      whose chain is ∮ (z − z_c) V_n dA by the divergence theorem. A number passes if both match.
    - Full run with both references: rw_lift's z-moment matches (0.965) while its volume reads 0.12, confirming
      the cancellation. But the normal-line motion made 7 strut numbers non-smooth (0.7–1.2) that were smooth with
      the signed distance (0.03–0.30): on the struts' curved fillets the line finds another patch facing the same
      way. Now the normal line is used only where the point ends up inside the moved part, the one place the
      signed distance is wrong. The volume reference is skipped when its net is under 20 % of the gross motion
      ∮|V_n| dA. Rerunning all 21.
    - **Result (2026-11-29): 14 of 21 numbers get a derivative that matches the rebuilt union.**
      - Wing: rw_chord (z-moment 0.995, volume 0.93), rw_half_span (0.98), rw_lift (0.96), rw_tip_chord_ratio (1.04).
      - Struts: 10 of 13. The z-moments of rwsup_leave, arrive, chord, thick, flare, round, mid_y, mid_z and swell
        are 0.99–1.04; rwsup_mid_x is 0.70, the weakest. Its change is small, so it passes only on the 2 % allowance.
      - Held as not linear over the step (they move by the line search's measured steps and by evolution):
        rw_x_le, rw_rise, rw_rise_p, rw_sweep and rw_sweep_p (where the wing sits, and its sweep), and rwsup_out and
        rwsup_fwd (where the strut root sits). The builder redesigns the supports for these, in jumps.
      - The run also caught a bug: at a range edge, round-off left a step of 3e-16 instead of 0, and it was divided
        by (rw_chord read about 10^15). A step under 1e-6 is now no step.

- **Local builds were missing pymeshlab (found 2026-11-28).** The support engine uses it in some variants and
  swallowed the ImportError. Without it, every such variant "could not be built", and cars read illegal for no
  geometric reason. Example: the surfaces tunnel's "no variant of the front support".
  - The runners and the cloud machines install it, so their verdicts stand.
  - Local verdicts before 23:00 UTC are suspect wherever a support failed.
  - `make_car.py` now refuses to start without pymeshlab.
  - The support engine now names each variant's failure in its error (it said nothing before).
- **Support sizing (fixed 2026-11-28).** `build_axle_sized` stopped growing as soon as the saddle depth passed
  10 mm. The deep-saddle variants (×2.5 and ×4 of 3 mm) start at 7.5 and 12 mm, so the ×4 variant was never sized:
  the team car with the 24 mm joint kept a 2 mm arm, with sag 0.378 mm against the 0.15 mm limit. The caps now
  limit growth only (`max(cap, starting value)`). The size is clamped at the cap instead of the loop stopping before it.
- **X11b (tried and reverted, 2026-11-29): Ref A as a motif fade station.**
  - *Why it was tried:* both catamarans failed the nose-joint bond. Their glued faces at Ref A were 113 and 131 mm²,
    at 0.63 and 0.58 MPa against the foam's 0.5 (team car: 259 mm², 0.17 MPa). The motif reaches Ref A at about half
    strength.
  - *Result:* with motifs faded at Ref A, the same seeds gave exactly the same faces (113 and 131 mm²). The channel
    was never the cause. The catamaran's base body (the `pods` generator) is narrow at Ref A.
  - *Reverted:* a fade that changes nothing would be an unjustified parameter.
  - *Open:* how often seeds and children fail the nose joint is to be measured (org_noise, evolution). They are
    discarded as illegal until then. A body-side remedy (a required core at Ref A, sized from the joint's load
    case) is the candidate, if that rate is high.
- **The 24 mm halo joint (V5).**
  - Team car: the face is 100 % backed.
  - Surfaces catamaran: the face is now joined; still failing the nose-joint foam and bond stresses.
  - OS0 with CSG: 96.8 % backed. It misses at the face's outer edge (y 11.2–12.2, z 30.8–33.8), not along the
    joint's length: an edge effect that a longer joint does not cure. Open.
  - With CSG, OS0's earlier failure is gone (on the runner, the rear wing found no landing on the LP-projected body).
- **plumb2 (GitHub run 46191728681, commit 29b4387, before rule CSG and the 24 mm joint), 2026-11-28:**
  - Team car, bg 4.2: meshed (119 k cells, Mesh OK), then `decomposePar` died with SIGFPE in `boundBox`. This is
    the known intermittent crash of coarse layered meshes (audit/README 2026-11-27; ROUTES 2026-11-21).
    `fine_adjoint.sh` retries it, but matched only the wording "died with <Signals.SIGFPE". This run printed
    "OpenFOAM stage failed (exit -8)", so the case stopped on its first try. Both wordings now match, with up to 4 tries.
  - Level-set streamline genome: illegal on the runner (`T4.4.4_halo_fits_pocket`), with the 8 mm joint and no CSG.
    Locally, the same seed built legal before the joint change. To be rebuilt with the current default.
  - L01 with its wing: lost about 2 h 40 min into DAFoam. The job failed with its step still "in progress", left no
    artifact, and its logs are gone (404). The runner itself died, as plumb1's did. With 8 GB of container swap,
    an adjoint that outgrows the machine swaps to disk until the runner's agent stops answering. Hosted runners now
    give the container 12 GB and no swap, so such an adjoint is killed inside its container and the job still
    reports. Relaunched as `plumb3` with the current code.
- **plumb3 (GitHub run 46207085251, 2026-11-29: the current code).**
  - Team car and L01 (bg 4.2, about 120 k cells): scored, steady (F2 0.08 and 0.04 mN). DAFoam's primal on the kept
    state agrees with the pipeline's score: drag 266.63 against 266.74 mN and 260.86 against 260.88 mN, lift 173.28
    against 173.18 and 105.67 against 105.69. F1 would pass; the job stopped before it was computed.
  - Both adjoints were then killed by the 12 GB cap, cleanly, with every log kept. They died at "Checking if Coloring
    file exists": the Jacobian colouring of the Krylov adjoint, at about 150 kB per cell (about 18 GB for 120 k cells).
    The fixed-point adjoint, which needs no colouring, does not support k-ω SST in DAFoam v5.1.1 (vendored ROUTES,
    2026-11-20). So a hosted adjoint needs a mesh of about 70 k cells: plumb4 tries bg_div 3.4.
  - Level-set streamline genome: built **legal** (rule CSG, the 24 mm joint; illegal in plumb2). Its decomposePar
    SIGFPE was deterministic: 4 of 4 meshings died, each at processor 3, on a mesh checkMesh passed. The scotch cut,
    not the mesh, triggers it. `seedhybrid/patch_adj.py` now cuts the same mesh again by hierarchical (along x)
    when decomposePar dies; this changes only which core owns which cell.
- **org_noise (GitHub run 46190219907, same commit):** OS0 failed its build on all 4 frames (`rw_supported`,
  `attached_rwing`: the rear wing found no landing on the LP-projected body). It is the same failure as the first
  surfaces seed, so the wing landing is now a repeated failure, not a one-off. OL2 frame 0 scored; the other 19
  jobs were still running.
- **The L01 car with vend1's wing numbers is illegal** on the local build (front wheel-support stresses); legal on
  GitHub's earlier build of the same case. Non-determinism near a limit, to be checked.
- **The level-set path** had a bug (the lattice box clamped φ ≥ 0: an empty body). Fixed, not yet rebuilt.
- **`genome_grad.py`** has not yet run on DAFoam output; its exact test is to be redone with the fix above.
