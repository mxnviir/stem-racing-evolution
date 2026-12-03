# The geometry engine: what it is, how it is built, where it sits, what it still needs

Written 2026-11-30. It describes the code as it is on `claude/focused-turing-sk9uhe`; decisions are referenced by
their ids in `docs/DECISIONS.md`.

"The geometry engine" here is everything between **a set of numbers** (a genome, or a layout's genes) and **a car**:
- built;
- judged legal or illegal by an independent referee;
- weighed, with its centre of mass;
- delivered as one closed solid for the CFD.

Every search, every gradient and every score in the project passes through it. If it is wrong, slow or brittle,
everything above it is too.

---

## 1. Where it sits in the pipeline

```
                 ┌──────────────── searches (decide the numbers) ─────────────────┐
                 │  bo.py (layout BO) · evolve.py (evolution, A/B/D) · bilevel.py │
                 │  loop.py (adjoint line search) · org_gates.py (G3 / G4)        │
                 └───────────────┬─────────────────────────────▲──────────────────┘
                                 │ genome / genes              │ race time, legality, gradients
                                 ▼                             │
 ┌──────────────────────── GEOMETRY ENGINE ─────────────────────────────────────┐
 │ carhybrid/make_car.py      genome -> build arguments (layout, body, wing and     │
 │                            support numbers); genome.py rule_csg / project / none │
 │ search/layout/layout_car   genes -> run_car.py arguments; record (rec.json)      │
 │ car/build/run_car.py       one whole car: BODY (Part 1) + PARTS (Part 4)         │
 │                            [+ joints for finalists] -> mass -> REFEREE           │
 │ car/build/legality.py      the referee (independent of Part 1)                  │
 │ layout_car.export_cfd      one closed solid: body_full.stl + wheels              │
 │ carhybrid/adapt.py         -> OpenFOAM half car (car_half.stl, wheels, assembly) │
 │ carhybrid/genome.py        fitback: the built car written back into the genome   │
 └───────────────┬────────────────────────────────▲─────────────────────────────────┘
                 │ half car                       │ the body field and its derivative
                 ▼                                │ (freeform.surfaces, LevelSetBody.basis,
 ┌──────── CFD (scores and gradients) ────────────┴───────────────────────────────┐
 │ audit/run_case.py: OpenFOAM score, 4 frames (GitHub runners, ~13 min per car)    │
 │ fine_adjoint.sh: score + DAFoam drag/lift adjoint (AWS, 512 GiB)                 │
 │ grad.py / genome_grad.py / wing_grad.py: surface sensitivities -> d(race time)/d │
 │ (each number), through the engine's own field (+ mass and COM: com_grad.py)      │
 └──────────────────────────────────────────────────────────────────────────────────┘
```

Three things leave the engine and are used by others. Each is a contract:
1. **The verdict** (`rec.json`): legal, or the named failed checks. Mass, race mass, COM, lead, parts.
2. **The CFD solid**: one closed, watertight piece with the wheels separate, in the car frame (metres, x from the nose
   tip).
3. **The field** the body was drawn from. The gradient maps differentiate the body through it (`grad.py` through
   `freeform.surfaces`, `genome_grad.py` through `LevelSetBody.basis`). If the built surface is not the field's zero
   set, a gradient points at a body that was never built.

And one thing comes back: **fitback**. The genome is rewritten as the car that was built (Lamarckian inheritance,
DECISIONS G6), so a child inherits what the rule masks and the milling did to its parent.

---

## 2. What decides a car (the inputs)

| Input | Size | Where | Moved by |
|---|---|---|---|
| Layout genes | 12 | `search/layout/layout_genes.py`, `layout_params.json` | BO (bo.py), evolution |
| Wing and support shape numbers | 35 | `genome["shape"]` (rear wing shape, rear struts, front chord and pylons, wheel supports) | evolution; the rear wing also by the adjoint (14 of 21) |
| Body, millable surfaces | 720 (24 × 9 top/bottom, 24 × 12 side) | `car/body/freeform.py` | evolution, the adjoint |
| Body, 3-D level set | 17,328 (76 × 12 × 19, 4 mm lattice) | `car/body/levelset_body.py` | evolution, the adjoint |
| Support fields | 1,600 rear + 288 front | `car/parts/support_field.py` | evolution (grow / cut / reshape) |
| Fixed hardware | – | official halo and helmet, wheels, cartridge, model block | nobody: measured CAD |

---

## 3. One build, stage by stage

`run_car.py` builds one car in about 10 minutes on 4 cores, with 5–11 GB peak memory. GitHub runs 20 in parallel,
about 13 minutes per batch. Searches build with `--no-joints` and a fixed skin. A finalist is rebuilt with the
glue joints and the manufacturing files.

### 3.1 Decode (search/layout, carhybrid/make_car.py)
- Genes become a layout: W, x_front, halo position, rear length, nose, wings, supports, tethers.
- The genome's shape numbers go over the layout (`layout_genes.decode(x, shape)`).
- Its body goes in as `--freeform-json` (surfaces or level set).
- Its support fields go in with the wings (`make_car.genome_parts`).
- Before building, `genome.py` combines the genome with the rules one of three ways (Q4):
  - `csg`, the default: rule air cut out, required solid blended in, on the field's values;
  - `lp`: projection of the numbers onto the rule rows;
  - `none`: built as given.

### 3.2 Body: Part 1 (car/body)
**One level-set grid for the whole car** (`unified_phi.py`): 1 mm cells in the searches, finer for finalists. The
body is where φ < 0. Its parts:

| Step | Module | What it does |
|---|---|---|
| Legal envelope | `bounding_volumes.py`, `geometry_contract.py` | the region the body may occupy (block, Ref A / B, heights) |
| **Forced air** (always cut) | `unified_phi`, `wheel_visibility_zones`, `halo_pocket`, `halo_seat`, `fixed_hardware` | T7.9 zones, wheel keep-clear, the halo's ball-cut seat and the air over it (T4.4.3), the halo's front and side view air (T4.4.2), the cartridge bore, axle holes, the block's underside slot |
| **Forced solid** (always kept) | `virtual_cargo`, `unified_phi`, `fixed_hardware`, `halo_seat`, `param_body` | T4.2 virtual cargo (at `z = 14..24 mm` directly below the halo pocket floor by default; another height with `--cargo-z-mm` / `z_base_mm`; `--pin-cargo-below-halo` / `pin_below_halo=True` pins it below the halo explicitly; no search moves its height yet, owner O12); T4.6 / T4.7 marking room (a 33 × 17 mm side wall, a 17 × 11 mm number deck); axle supports; T5.5's 3 mm wall round the chamber; the halo → canister loft joint (one ball wide, V5); the **halo seat's 3 mm walls to the rim (V12)**; the nose stub and the bars that join stray pieces |
| The drawn body | `freeform.field`, `levelset_body.phi`, `param_body.phi_mm` | the genome's own shape, with the halo region's 27.175 mm soft cap |
| Machining | `machining.make_machinable` | the team's process: 3-axis, 4 setups (top, bottom, left, right), 6.35 mm ball; every concave corner ≥ R3.175; every air cell reachable along a tool axis |
| Clean-up | `param_body._close_pinches`, `_drop_islands`, bars | no pinches; one body; pieces holding required solid are joined, not dropped |
| Sizing | `run_car.build_car` | finalists: a skin offset searched (secant) until the car as made weighs 48.2 g. Searches: a fixed skin, with the rest as lead in the T1.22 container |
| Surface | `surface_extraction.py` | marching cubes on the grid (the half body, closed at y = 0) |
| **Exact booleans** | `exact_zones.cut_boxes` | what the 1 mm grid cannot draw, done on the mesh: the block slot and T7.9 boxes, the App. ix ballast container (V10), the halo seat and view air, the T4.2 cargo hull, the loft joint, the seat's walls (V12). The mesh, not the grid, is what gets judged and made |
| Clamp | `run_car._clamp_to_official_block` | inside the official block as the referee places it |
| Mass | `unified_phi.compute_mass_com`, `ballast.py` | foam cells, the container's volume taken off, lead at its fill's centroid |

### 3.3 Parts: Part 4 (car/parts)
`assembly.build` places every non-body part on that body. Each part engine designs its part for this body and has
its own gates.

| Part | Module | Designed by | Gates |
|---|---|---|---|
| Nose | `nose.py`, `body/nose_split.py` | foam or printed, decided per car; a tenon into the foam | bond stress, tenon walls |
| Front wing | `front_wing_engine.py` | 1 or 2 pieces, the chord and its struts into the nose (shape numbers) | T8.5–T8.7, strut stress |
| Front supports as a field | `support_field.build_front` | evolution's field (u = 0: the engine's struts) | joined, stress, T8.6.1 (one central break, R13) |
| Rear wing | `rear_wing_engine.py` | span, chord, sweep, rise, taper; struts **through the tips only** (V11) | T9.4–T9.6, stress, clear of its own span |
| Rear supports as a field | `support_field.build_rear` | evolution's field: touches the wing only at the tips' ends, 5 mm clear elsewhere | joined, stress (voxel FE, both load signs), chamber keep |
| Wheel supports | `support_engine.py` | sized for their loads, from this body's floor | fit, machining from below, foam bearing, sag |
| Wheels, halo, tethers, hubcaps | `wheel.py`, `hardware_geometry.py`, ... | fixed or placed | – |

**Joints** (`joints.py`, finalists only): every printed part becomes a positive glued into a milled pocket. The
machined body file gets the exact halo seat and the container cut (the seat as Part 1 cuts it since 2026-11-29; it
was a 50 × 25 mm box).

### 3.4 The referee (car/build/legality.py)
- About 190 checks, measured the way a scrutineer would on the built files.
- It is **independent** of Part 1: its rule geometry is typed from the regulations (`rules_constants.py`).
  `test_independence.py` checks that it imports nothing from Part 1 and reads the same numbers.
- Team rules are checks too:
  - `team_halo_walled`, `team_halo_face_joined`, `team_rear_supports_at_tips`;
  - T9.5.1 and T8.6.1 as the owner reads them (R13).
- A failed check is named with where it failed. Nothing is waived silently: the searches waive only
  T3.6_mass (met by lead) only (T5.1_diameter was waived until 2026-12-03: the exact bore cut now makes it 18.17-18.18 mm), listed in
  `layout_car.WAIVED_PREFIXES`.

### 3.5 Out to the CFD
- `layout_car.export_cfd` unites everything into one closed solid (`body_full.stl`), with the wheels separate.
- `adapt.py` cuts the y ≥ 0 half exactly and writes the OpenFOAM case: rotating wheels, a 0.3 mm wheel sink.

### 3.6 Back into the genome
- `genome.fitback` re-reads the built body into the genome's numbers. Surfaces: coefficients through the sampled
  heights, `spline_filter` (fixed 2026-11-29: it stored the samples as coefficients and shrank the body each round).
  Level set: the built body's signed distance at the lattice nodes, prefiltered.
- It also records the built wings' and the body's anchor points, where evolution grows support legs.

---

## 4. What the engine has to do (its requirements)

| # | Requirement | Why | Status |
|---|---|---|---|
| E1 | Every car it calls legal is legal, by the regulations as the owner reads them | a disqualified car is worthless | **referee: yes on every check written; its edge-case test suite is stale (71 of 106 fail on old fixtures)** |
| E2 | Any legal design the numbers describe is built as described | the search must reach the real optimum, not the engine's habits | **partly**: forced boxes and engine fallbacks still decide some shapes (§5.2) |
| E3 | A random seed builds legal often enough | every illegal seed is a wasted slot; G3 needs 6 legal organic seeds | **no**: 5 of 18 seeds legal (surfaces 2 of 12, level set 3 of 6) |
| E4 | Manufacturable by the team's process | the car has to be milled and printed | body: yes (machining model); joints: finalists only; the support fields have no milled pocket yet |
| E5 | Deterministic | paired comparisons, noise estimates, caching | yes (seeded sampling everywhere) |
| E6 | The built surface is the field's zero set, up to the grid | gradients must point at the built body | yes within ~0.5 mm, except where exact booleans add or cut (seat, walls, container, cargo) |
| E7 | Mass and COM exact | 7.5 ms per gram and ~15 ms per mm of COM height (R12) | yes (cells + exact container volume + lead at its fill's centroid) |
| E8 | One closed solid for the CFD | the mesher refuses anything else | yes, or refused by name |
| E9 | Fast and cheap | about 200 builds per architecture in the bake-off | ~10 min / car, 20 in parallel on GitHub: fine |
| E10 | Fitback keeps what was built | Lamarckian inheritance | yes since the coefficient fix (surfaces still lose ~9 % of the team seed's cells at a 24 × 9 grid: the representation's resolution) |

---

## 5. What is solid, and what is not

### 5.1 Confirmed by real builds
- The team car: legal, 0 of 191 checks failed, with today's halo walls and tip struts (`carhybrid/results/
  support_field_test_2026-11-29/local/rec_team_halo_ring.json`).
- GitHub build-only batches at scale: sfield1/3/3b/3c, org_build, org_cand, 18 seeds, 18 support variants.
- CFD export and adaptation of legal cars: 6 seeds × 4 frames scored (org_noise).
- Exact geometry against the drawing: the App. ix container measured on a built car (22.7 × 12.7 × 6.35, R3.175).

### 5.2 Weak or unproven: the work list
Ordered by what blocks the most.

**G1. The random seeds' legal rate (E3).** The 13 illegal seeds of 18, by cause:

| Cause | Seeds | Where to fix |
|---|---|---|
| no tip strut can land (body close under the wing; owner's tip-only rule) | 4 | rear wing engine: search more strut paths (out past the tip, down outside the body's side), or let the field grow the tip legs in the seed; the rule stays |
| wheel-support fit / machining / foam bearing on organic bodies | 4 | `support_engine.py`: it was tuned on lofted bodies; organic floors (channels, curved undersides) break its fit |
| nose outside T8.5.1's 15 mm / 25 mm box | 3 | the body's own nose (freeform / level set) is not capped to T8.5.1 ahead of Ref A; it should be a rule mask like the others |
| nose + front wing not one solid (printed front assembly) | 2 | the union of the nose and its wing fails on some seeds: a boolean or a gap where the struts meet the nose |
| build crash | 2 | to be read from their logs (OL2, OS11) |

**G2. Forced shapes that are not rules (E2).** These decide part of the body's shape and give it its "square"
look:
- the marking room (a flat 33 × 17 mm side wall and a 17 × 11 mm deck);
- the axle-support blocks;
- the cargo hull;
- the nose stub and its bars.

They stand in for rules the referee checks anyway: T4.6 decal room, T4.7 number room, T4.2 cargo, one body. Replacing
each forced box with its referee check, and letting the search find a shape that passes, is the owner's open
question from 2026-11-29 (not yet answered). The halo walls (V12) and the T5.5 wall are rules or owner requirements,
and stay.

**G3. Exact-boolean fallbacks.** When `cut_boxes` cannot produce a volume it keeps the uncut mesh and records
`cut_failed` (OL2: its halo walls and face backing were then missing). A fallback should be retried with other
offsets, or the car refused by name, never judged on an uncut body.

**G4. The support fields (V9, V11).**
- No gradient (1,888 numbers moved by evolution only).
- No milled pocket joint (glued on the foam's surface).
- Voxel FE at 0.5 mm reads stresses at re-entrant stair-step corners.
- Grown supports weigh 2–5 g.
- Their T9.6 clear air is checked by the referee only, not built into the field's zone past the tip's 5.5 mm.

**G5. Part engines still parametric (R3).**
- Wheel supports, nose split and joint, tether guides: shaped by numbers, not by the CFD.
- The front wing's freedoms the owner allows (V4: sweep, dihedral, taper, end plates, up to 3 elements) are not built.

**G6. The referee's own test suite.** `car/build/tests/test_rules_edges.py`: 71 of 106 fail. They fail the same on
the commit before today's work: stale fixtures, and the old strict T9.5.1. It must be brought back to green to be a
safety net for E1.

**G7. Resolution.**
- The search grid is 1 mm. Features under a cell come from the exact booleans or not at all.
- The surfaces representation (24 × 9 × 12) cannot hold the team seed's shape to better than ~9 % of its cells.
- Finalists are rebuilt on the fine grid; the scores of the two grids have not been compared on organic cars.

**G8. Not measured yet.** Whether the engine's field derivative (E6) is accurate enough for the production
adjoint's steps. The exact gradient tests pass on synthetic cases; the first real check is G3 on AWS.

---

## 6. What it needs, in order

1. **Seed legality (G1)**, on GitHub, free. Fix the four causes above, measured on the same 18 seeds, until at least
   2 in 3 build legal. This unblocks G3 and every evolution run.
2. **The referee's edge suite back to green (G6).** Update the fixtures to R13 and today's rules, so E1 is guarded.
3. **No silent fallbacks (G3).** Retry or refuse the uncut mesh.
4. **The forced boxes (G2)**, if the owner agrees: one at a time, each replaced by its referee check, with the legal
   rate (1) as the measure.
5. **The support fields (G4)**: the T9.6 zone in the field, then the milled pocket joint; their gradient later (with
   the front wing's, Q20).
6. **Part engines (G5)**, once the bake-off has picked an architecture: those that matter most to its winning cars
   first.

The AWS stages (`carhybrid/aws/plan.py`) do not wait for 1–6: G1 (the AWS chain) and G2 (memory and time) use the
team car, which builds legal today.
