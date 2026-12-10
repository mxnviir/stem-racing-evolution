# Master Test & Verification Plan — Whole-Car Hybrid Optimisation

Living test ledger covering every verification stage from the repaired geometry engine through finalising the full hybrid optimisation algorithm (`surfaces` vs. `levelset`, BO placement `BO-0..5`, adjoint proposal validation, and Architecture `A / B / C / D / E` bake-off).

**Sources synthesised:** `docs/DECISIONS.md` (`B1–B8`, `X12`, `§6f–§6g`, `Z35–Z37`), `carhybrid/ARCHITECTURES.md` (`§1–§9`), `carhybrid/EVOLUTION.md`, `methods/README.md`, and `docs/VERIFY_2026-12-05.md` (`claude/geo-verify-renders`).

**Hard ground rules for every test below:**
- **Zero local compute:** No builds, renders, meshes, OpenFOAM, DAFoam, or `pytest` locally. Free GitHub-hosted `ubuntu-24.04` runners only.
- **Zero cloud spend by default:** Never dispatch `carhybrid_cloud.yml`, AWS, GCP, or OCI (`--grad-backend github`) unless the owner explicitly authorises cloud spend for a specific named test.
- **Branch hygiene:** Never touch `main`, `claude/geo-engine-merged`, or `claude/focused-turing-sk9uhe`. Keep `carhybrid/DISPATCH_PAUSED` intact on `claude/geo-fix-engine` and all shared branches; remove it only on dedicated, owner-approved run branches.

---

## Status Overview

| Stage | Scope | Status | Owner Approval Gate |
|---|---|---|---|
| **Phase A** | Engine & driver fixes (`cut`, `referee`, `bolo`, `evo`) + unit/synthetic tests | **DONE** (`claude/geo-fix-engine @ a24ba69e`: `tests.yml` `47661345964` 13/13 GREEN, `carhybrid_tests` `47661345993` 3/3 GREEN) | Complete |
| **Phase B** | 54-car geometry integration sweep (`47625747416`) + targeted follow-up fixes | **DONE** (`a24ba69e` verified green) | Complete |
| **Phase C** | End-to-end driver smoke tests (`bo`, `evo + BO-4`, `adjx1` + `loop`) | **DONE — 100% PASS** (`$0.00` GCP, `0` errors / `0` OOMs across 96 builds + 74 `2.12 M` scores + 4 adjoints; `BG_DIV_HOSTED_COARSE = 10.0` locked; see [`RESULTS_PHASE_C_AND_TEST_R.md`](RESULTS_PHASE_C_AND_TEST_R.md)) | Complete |
| **Stage 1 (Test R)** | Best 3D body representation (`surfaces` vs. `levelset`, `Q2` + `Q18`) | **DONE — `levelset` WINS (`-7.43 SE`)** (`claude/stage1-test-r @ d434dcd0`, 164 CFD jobs, `confirm_R` `48281584120` 30/30 GREEN: `L0094` `0.75222 s` beats `S0081` `0.75496 s` by `-2.734 ± 0.368 ms` across 4/4 frames and `REF_team` by `-35.54 ms`; see [`RESULTS_PHASE_C_AND_TEST_R.md`](RESULTS_PHASE_C_AND_TEST_R.md)) | Complete (`surfaces` retired) |
| **Stage 2 (Test L)** | Best BO placement or retire BO (`BO-0` vs. `BO-2/3/4`, `DECISIONS B8` / `Q3`) — **`levelset` only** | **NEXT (Awaiting Owner Approval)** | Requires explicit owner approval (4-arm vs. 3-arm, GH vs. hybrid GH+GCP) |
| **Stage 3 (Hybrid Verification & Bake-off)** | Adjoint proposal gate (`G3`: 100k vs. 2M unlayered) → `R5` level-set `loop.py` support + plumbing smokes (`B/D/polish/loop`) → `A` vs. `B` vs. `D` (vs. `C`) bake-off (`Q1`) on **`levelset` only** | Pending Stage 2 + `G3` | Requires explicit owner approval per layer |
| **Stage 4 (Production & Finalist)** | Full campaign on winning method (`levelset` + Test L winner + Stage 3 winner) → final polish → CNC + 3D-print manufacturing verification | Pending Stage 3 | Requires explicit owner approval |

---

## Phase A & Phase B — Geometry Engine & Driver Verification (Baseline Complete)

### Already Verified Green
- **Cut fix (`cut_boxes`):** Centre-plane 0.2 µm slit eliminated (`halo_seat.py`, `exact_zones.py`), floor-only seat clamp (`SEAT_FLOOR_GROW_MAX_MM = 3e-4`), zero-volume/zero-area sliver safety net (`_without_slivers`). `0` refused uncut in 28-car cut sweep (`47547664024`).
- **Referee fix (`legality.py`):** T5.6 chamber-wall exit, T8.8 nose-break exemption, per-component `attached_tethers`, `T1.22_ballast_container_enclosed` (passed **52/53 = 98.1%** in Phase B; no forced foam shell needed), T5.5 wall confirmed non-flaky (**22/22 = 100.0%** solid).
- **Determinism:** `team_search`, `OS5`, `OL1` built twice → **`0.000 mg`** mass diff, `0.0000 mm` COM/wing-z diff, **`all_files_identical: True`**.
- **Boolean-free level-set `fitback`:** Ground-truth `y = 0` interior air dropped from `52–56%` to **`0.000%` on `OL4`** (`0/11,776`) and **`0.026%` on `OL1`** (`4/15,163`).
- **Core search legality (`47625747416`):** `team_search`, `OS0`, `OS5`, `OL1`, `OL4` all **LEGAL** (5/5); `bo_1` layouts **9/12 LEGAL (75.0%)** (above pre-regression `integ4` baseline `13/18 = 72.2%`).
- **Locked-in owner decisions:** Keep F01 organic freedom as-is; keep per-component `attached_tethers`; no forced foam shell for `T1.22`.

### Three Pre-Phase-C Targeted Fixes + Verification Test
Before launching Phase C smokes, fix the 3 exact bugs caught by the 54-car Phase B sweep:
1. **`car/parts/joints.py:523-532` (`team_finalist`):** Prevent `seat_cut_fallback` from chopping a rectangular box through the tapered halo wall (`team_halo_walled` 43.8% air + `machined_min_wall` 0.008 mm at `[70.15, -12.51, 25.25]`).
2. **`car/parts/support_engine.py:447-468` (Sobol keep-out grazing):** Trim the rear support saddle cleanly against `keep_out_mm` so `0.001–0.011 mm³` grid-grazing specks stop failing `P4.fit_rear_clear_of_chamber_wall` (hit 8/23 Sobol cars; 4 failed *only* that speck).
3. **`carhybrid/evolve.py:bo_children()` (~460-465):** Add `GN.viability()` pre-check on `BO-3`/`BO-4` children.

- **Verification test (Step B.1):**
  - Full `tests.yml` + `carhybrid_tests.yml` green on `claude/geo-fix-engine`.
  - Targeted rebuild of `team_finalist` (with manufacturing joints) + the 4 Sobol cars that only failed the keep-out speck (`rnd_R02`, `rnd_R12`, `rnd_R14`, `rnd_R18`).
  - **Pass gate:** `team_finalist` 100% LEGAL (all 203 checks including `machined_min_wall`, `team_halo_walled`, `T1.22`, `T5.5`, F02 printed supports `< 0.05 mm³` foam overlap); `rnd_R02/R12/R14/R18` all LEGAL.

---

## Phase C — End-to-End Driver Smoke Tests *(Hard Stop Boundary for Handoff Agent)*

Purpose: prove each optimisation driver runs autonomously in real `2.12 M`-cell OpenFOAM CFD (`collect → advance → dispatch`) with `memcap.sh` OOM protection and zero engine-bug failures, on dedicated branches branched from `claude/geo-fix-engine` (removing `DISPATCH_PAUSED` only on those smoke branches).

| Smoke Test | Branch & Command | Budget | What It Verifies (Pass Gate) |
|---|---|---|---|
| **C.1 — BO smoke** | `claude/geo-smoke-bo`: `bo.py init --budget 10 --batch 4 --initial 6 --force` | 10 search + confirm (~18–22 CFD jobs) | Sobol `bo_1` → 6-GP decomposed `Model` fit → `bo_2` → 4-frame `bo_confirm` → `done` autonomously; `memcap.sh` prevents OOM runner deaths; engine failures excluded from model & budget; `bo.py layouts` exports valid JSON. |
| **C.2 — Evolution smoke** | `claude/geo-smoke-evo`: `evolve.py init smk --arch A --kinds surfaces,levelset --seeds 2 --gens 2 --jobs 8` | 2 seeds × 2 kinds × 2 gens (~16 CFD jobs) | `viability()` prescreening, Boolean-free `fitback` (`≤ 1%` `y = 0` air), `genome_given` multi-frame consistency, `outcome()` error-vs-illegal ranking, autonomous `g0 → g1 → done`. |
| **C.3 — BO-inside-Evolution sanity check (optional in C)** | Small 2-gen smoke with `--bo-children 2` (or tested in C.2) | ~12–16 CFD jobs | Confirms `evolve.py:bo_children()` (`BO-3`/`BO-4`) runs cleanly on real built genomes with `GN.viability()` and produces legal CFD-scored children. |
| **C.4 — Coarse Adjoint Calibration (`adjx1`) + Loop smoke** | `claude/geo-smoke-loop`: (a) re-run `adjx1` (`team`, `5,2,3,4`, `coarse_state.py` at `bg_div` 8 / 10 / 12.889); (b) `loop.py init team 5,2,3,4 --arm smk --grad-backend github --max-iter 1 --force` | 3 coarse adjoints + 1 grad + 3–4 line-stage scores | (a) Team car builds legal and identifies finest `BG_DIV_HOSTED_COARSE` that passes F1/F3 inside 12 GB RAM (replacing placeholder `10` in `loop.py`). (b) 1 loop iteration completes grad → `direction()` (`0%` box clipping at `0.5 r`) → judged `2.12 M` line stage → verdict + radius update cleanly. |

> [!IMPORTANT]
> **HARD STOP AFTER PHASE C:** Once Phase C smokes complete, the handoff agent **must stop**, compile a verified Phase C report (every run ID, legality rate, `memcap` peaks, `fitback` centre-plane air, box-clipping count, `BG_DIV_HOSTED_COARSE` finding, and any anomalies), and hand back for review and explicit owner approval before starting **Stage 1 (Test R)** or **Stage 2 (Test L)**.

---

## Stage 1 — Test R: Best 3D Body Representation (`surfaces` vs. `levelset`, `Q2` + `Q18`)

- **Docs:** `carhybrid/EVOLUTION.md §2`, `carhybrid/ARCHITECTURES.md §4–§5, §8 (Q2, Q18)`.
- **Question:** Do millable height-map B-splines (`surfaces`: `24 × 9 × 12`) or 3-D signed-distance fields (`levelset`: `76 × 12 × 19` on 4 mm lattice) produce faster legal cars on real `2.12 M` CFD?
- **Protocol (100% free on GitHub, zero gradients required):**
  - Run `evolve.py init R --arch A --kinds surfaces,levelset --seeds 8 --gens 6 --jobs 20` (50/50 job share between `surfaces` and `levelset`, `BO-0`, same 5 seed families `streamline / blobs / pods / cppn / team`, same CFD frames & runners; ~110–120 CFD scores, ~1 day).
  - Re-score the **top 3 cars of each representation** (by posterior mean) on **all 4 CFD frames (`k = 0..3`)**, paired with the team car.
- **Decision rule (pre-registered):**
  - One representation wins if its best car beats the other's best by **`≥ 3 SE`** paired across 4 frames; all subsequent tests run on the winner only.
  - Otherwise both stay in the search and evolution's adaptive share allocates jobs by improvement.
- **Additional questions settled automatically by Test R:**
  - `Q18` (seed families): which generators survive into elites (informs whether to keep or drop `pods`).
  - `Q20` (wing/support shape numbers): improvement rate of `shape` mutations vs. body moves.
  - `B8` diagnostic: whether evolution's own layout mutations already reduce race time without BO.
  - Code dependency check (`R5`/`I3`): if `levelset` wins, build level-set loop arm support (`loop.py` on level-set genomes, ~1 day) before running Arch A polish or Arch C in Stage 3.
- **Verified Outcome (2026-12-09, `claude/stage1-test-r @ d434dcd0`, full details in [`docs/RESULTS_PHASE_C_AND_TEST_R.md`](RESULTS_PHASE_C_AND_TEST_R.md)):**
  - **`levelset` WON decisively (`-7.43 SE`):** `L0094` (`0.75222 s`) beat `S0081` (`0.75496 s`) by **`-2.734 ± 0.368 ms`** across all `4/4` frames (`confirm_R`, Run `48281584120`, 30/30 GREEN), and beat `REF_team` (`0.78777 s`) by **`-35.54 ± 0.24 ms` (`-151.2 SE`)**. All 3 `levelset` finalists (`L0094`, `L0095`, `L0106`) beat `#1 surfaces`.
  - **Consequence locked:** Stage 2 (Test L) and Stage 3 run on **`levelset` only**; **`R5` level-set `loop.py` support is now required** before Stage 3 polish/bake-off.
  - **`Q18`:** `team` produced all 6 finalists; `pods` was the strongest non-team generator (`10` legal descendants into `g5–g6`). **`Q20`:** `shape` mutations hit `95.5%` legal and `57.1%` improved parent — kept. **`B8`:** evolution's own `layout` mutations improved parent `52.4%` of the time (best leap `-31.34 ms`).

---

## Stage 2 — Test L: Best BO Placement — or Retiring BO Completely (`DECISIONS B8` / `Q3`)

- **Docs:** `carhybrid/ARCHITECTURES.md §4b`, `docs/DECISIONS.md (B8, X12 redone)`.
- **Question:** Should Bayesian Optimisation exist at all (`BO-2 / BO-3 / BO-4 / BO-5`), or should evolution handle the 12 layout variables on its own (`BO-0`)?
- **Protocol (100% free on GitHub, zero gradients required; run on winning representation from Test R):**
  1. **Shared upfront BO stage** (for `BO-2`, and `BO-1` if included): `bo.py init --budget 48 --batch 8 --initial 16` → `bo_confirm` (12 runs) = **60 CFD scores**, exporting `bo.py layouts L.json`.
  2. **Equal-budget evolution arms** from the **exact same starting seeds** (**6 gens × 20 jobs = 120 CFD scores each**):
     - **`BO-0` (No BO — evolution alone):** default `evolve.py` (control).
     - **`BO-2` (Standalone BO warm start):** `evolve.py --layouts L.json` (charged the 60-score BO stage as well).
     - **`BO-3` (Champion-body BO operator):** `evolve.py --bo-children 2 --bo-mode champion` (0 extra stage cost).
     - **`BO-4` (Body-conditioned BO operator):** `evolve.py --bo-children 2` (GP over 12 layout numbers + PCA body descriptors trained on all evolved cars; 0 extra stage cost).
     - *(Note: `BO-1` `--freeze-layout` is structurally dominated by `BO-2` and failed 0/20 on the toy benchmark — skip unless owner wants the verbatim 5-arm Test L.)*
  3. Re-score each arm's best car on **all 4 CFD frames (`k = 0..3`)** paired head-to-head; also log **BO-child win rate vs. ordinary mutation-child win rate** for `BO-3` and `BO-4`.
- **Decision rule (pre-registered):**
  - Fastest best car wins if it beats the next by **`≥ 3 SE`** paired across 4 frames.
  - Within that margin, the **cheaper placement wins** — **`BO-0` (no BO) wins any tie** over staged BO, and if `BO-3`/`BO-4` children do not beat ordinary mutations, retire BO completely.
  - **`BO-5` (bilevel BO)** (~1 day to build) is built and tested **only if `BO-4` beats `BO-0` here**.
  - **`Q19` (decomposed `D/L/M/Z` GP inside `bo_children`)** is upgraded **only if `BO-4` wins** and direct-$T$ GP proves noisy.

---

## Stage 3 — Verifying the Full Hybrid Algorithm (Adjoint Proposal Gate + Architecture Bake-Off)

*Applies assuming unlayered DAFoam adjoint (`100 k` free GitHub and/or `2 M` unlayered GCP) converges cleanly (`DECISIONS Z36–Z37`; note layered-mesh steady adjoint is closed by `Z36`).*

### Layer 3.1 — Adjoint Proposal Gate & Single-Step Mechanics (Before Any Full Bake-Off)
*(Can run in parallel with Test R / Test L — does not need them first.)*

1. **Gate `G3` — Multi-Shape Convergence & Proposal Validation (`org_adj` + `org_p1` / `Z37` `fd_check`):**
   - **Convergence check:** Run unlayered `upwind` DAFoam on 6 diverse organic shapes (`team`, `OS0`, `OS1`, `OL0`, `OL1`, `OL4`) — diagnose and resolve the `linear_block_gs.py` error seen on `OS1`/`OL1`/`OL4` in `47619399672` (`OS0` already converged in 2,730 iters, `3.37e-8`).
   - **100k vs. 2M proposal check (`fd_check` / `org_p1`):** On converged shapes, build `base`, `±h` along `δ` (`h = 0.5 mm` RMS), and `2` random directions, and score ALL of them on the untouched **`2.12 M` layered `linearUpwind` production judge**.
   - **Pass bar (`ARCHITECTURES.md §1`):** `≥ 5 of 6` organic shapes converge AND along-gradient beats against-gradient by **`≥ 3 SE`** on `≥ 4 of 6`. Compares free 100k GitHub vs. 2M unlayered GCP proposals to choose the cost-effective gradient source.
   - **Fork:** If `G3` fails (unlayered proposals do not reliably improve real `2.12 M` race time on organic shapes), stop adjoint architectures here and finalise on **pure Evolution (Test R winner + Test L winner)**.
2. **Real-DAFoam Gradient Map Verification (`R8`):**
   - Run `grad.py`, `genome_grad.py`, and `wing_grad.py` on real organic DAFoam output (previously only verified on exact synthetic tests); inspect `grad.json`, `grad_metric.npz`, and held-surface shares.
3. **Standalone Trust-Region Loop Verification (`loop.py`):**
   - 1–2 full iterations on a real car (`team` / `OS0`): real gradient → `direction()` (`0%` box clipping at `0.5 r`) → 3 step cars (`0.5 r / 1.0 r / 2.0 r`) → paired `2.12 M` scores → `measured_over_predicted` → accept/reject + trust radius update.
   - **Optional control (`LOOP L18`):** 1 random-direction arm on the same car, confirming the adjoint direction beats random steps on identical trust-region machinery.
   - **Optional wing arm (`loop.py --wing`):** verifies the 25 rear-wing/strut numbers (`Q15`, `Q20`) on real gradients.
4. **1–2 Generation Smokes of Each Hybrid Architecture (Never Run on Real Cars Yet):**
   - **Arch B smoke (`evolve.py --arch B`):** verifies two-part generation hand-off (`evo` + gradient batch), gradient children (`0.5 r`, `1.0 r`) entering the population, and per-elite trust-radius updates.
   - **Arch D smoke (`evolve.py --arch D`):** verifies `screened_children()` ranking 200 cheap mutations with real `grad.json`, sending top 6 + 2 random calibration children to `2.12 M` CFD, and checks **Spearman rank correlation** between predicted and measured $\Delta T$.
   - **Arch A polish smoke (`evolve.py polish`):** verifies handing evolution's top finalist into `loop.py` (including level-set loop support `R5` if `levelset` won Test R).
   - *(Arch C `bilevel.py` smoke only if we plan to include C in Layer 3.2.)*

### Layer 3.2 — Architecture Bake-Off (`Q1`, `ARCHITECTURES.md §5`)
*(Requires Test R winner + Test L winner + Layer 3.1 passing.)*

- **Contenders (equal budgets, exact same starting seeds, winning 3D body + winning BO placement):**
  - **Arch A (Explore → Polish, control):** Pure evolution, then `evolve.py polish` (`loop.py`) on top finalists at the end.
  - **Arch B (Memetic, `--arch B`):** Gradient children injected every generation on top elites.
  - **Arch D (Adjoint-Screened, `--arch D`):** 1 gradient per parent screens 200 mutations → CFD on top 6 predicted + 2 random calibration children.
  - **Arch C (`bilevel.py`, optional):** Full inner `loop.py` per individual (~3× cost; include only if B/D show large gradient gains).
  - **Arch E (Gradient-enhanced surrogate, unbuilt):** Build (~2–3 days) **only** if A–D leave a clear gap.
- **Budget:** Equal per architecture (e.g., `200` GitHub `2.12 M` scores + `30` gradients each, interleaved on runners).
- **Measured metrics:**
  1. Best car by posterior mean, re-scored on **all 4 CFD frames (`k = 0..3`)** paired against every other architecture's best car and the team car.
  2. Progress curve (best race time vs. CFD scores & gradients spent).
  3. Adjoint calibration (`measured / predicted` for A/B; Spearman correlation for D).
  4. Legality share & archive diversity (cells held).
- **Decision rule (pre-registered):** Fastest best car wins if it beats the next by **`≥ 3 SE`** paired across 4 frames; on a tie, the cheaper/simpler architecture wins.

---

## Stage 4 — Full Production Campaign, Renders & Finalist Manufacturing

1. **Full campaign:** Run the finalised method (`Test R winner` + `Test L winner` + `Stage 3 winner`) to full budget on a fresh dedicated branch.
2. **Finalist polish:** Run `loop.py` on the top car(s) until convergence (`r < 0.1 mm`) if adjoint proposals passed `G3`.
3. **Finalist manufacturing verification (Layer 3.3):**
   - Build the winning car **with full manufacturing joints** (`run_car.py --support engine`, without `--no-joints`): `machined_body.stl`, `printed_support_front.stl`, `printed_support_rear.stl`, `printed_front_assembly.stl`, `printed_rwing.stl`, `mass_report.json`.
   - Pass **100% of competition + manufacturing checks** (zero overlap, `machined_min_wall`, `team_halo_walled`, `T1.22`, `T5.5`, `T5.6`, `T6.1`, `T8.8`, `attached_tethers`).
   - Confirm 4-frame `2.12 M` CFD race time improvement over the team car (`≥ 3 SE`).
4. **Documentation & renders (Phase D):** Multi-view renders + contact sheets under `docs/renders/<date>/`, `docs/DECISIONS.md §6h`, and updated `methods/01..03` READMEs.

---

## Appendix — Complete Accounting of Secondary Open Choices (`ARCHITECTURES.md §8`)

| ID | Choice | Status / When Tested |
|---|---|---|
| `G4` | Organic frame noise (`org_noise`) | **DONE** (`0.65 ms` on 14 dof, 2026-11-29) |
| `Q4` | Rule CSG vs. LP projection vs. none (`q4m_rules`) | **DONE** (`13 / 12 / 10` of 18 legal → rule CSG kept, `DECISIONS §6g R5`) |
| `Q18`, `Q20` | Seed families (`pods`) & 35 wing/support shape numbers | Measured automatically inside **Test R** (+ `loop.py --wing` in Layer 3.1) |
| `Q5` | Lamarckian (default) vs. Baldwinian (`--inheritance baldwin`) | Optional secondary ablation (6 gens each, after main method chosen) |
| `Q6–Q8` | Archive type (QD vs. `(μ+λ)` vs. novelty), descriptors (shape vs. CFD pressure), size/dim | Optional secondary ablation |
| `Q9` | Context re-tuning (`--retune`) | Off by default (synthetic: 50% vs. 70%); optional real-car check |
| `Q10` | Fixed vs. self-adaptive mutation step sizes | Optional (~2 h code) |
| `Q11` | `1`-frame + confirm (default) vs. `2`-frame always (`--frames 2`) | Optional secondary ablation |
| `Q12–Q17`, `Q19` | Method-specific hyperparameters (D pool/strength, C pop×iters, loop re-lines, held wings, rep share, level-set spacing, decomposed GP in BO-4) | Tested only if their parent method wins |
| Efficiency item | Build-once-per-car job (avoid rebuilding the same car 2–4× across frames in BO confirm & loop line stage) | High-leverage workflow optimisation before large Test L / Bake-off runs |
