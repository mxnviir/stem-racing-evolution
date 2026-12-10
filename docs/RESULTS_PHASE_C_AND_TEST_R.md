# Phase C & Stage 1 (Test R) — Verified Test Report & Decision Record

**Date:** 2026-12-07 – 2026-12-09
**Integrated Base Branch:** `claude/geo-fix-engine @ a24ba69e` (`tests.yml` 13/13 GREEN `47661345964`, `carhybrid_tests.yml` 3/3 GREEN `47661345993`, `carhybrid/DISPATCH_PAUSED` intact)
**Run Branches:** `claude/phase-c-bo`, `claude/phase-c-evo`, `claude/phase-c-loop`, `claude/stage1-test-r @ d434dcd0`
**Master Plan:** [`docs/TEST_PLAN_HYBRID.md`](TEST_PLAN_HYBRID.md) · **Decision Log:** [`docs/DECISIONS.md`](DECISIONS.md) (§6h)

---

## Executive Summary

1. **Phase C (End-to-End Driver Smokes) — 100% PASSED (`$0.00` GCP):**
   - Proved every optimisation driver (`bo.py`, `evolve.py` + `bo_children()`, `adjx1` coarse adjoint calibration, and `loop.py`) runs autonomously end-to-end on real `2.12 M`-cell OpenFOAM CFD with `memcap.sh` OOM protection.
   - **Reliability:** `0` engine errors, `0` OOM kills, `0` lost runners across **96 builds + 74 `2.12 M` scores + 4 DAFoam adjoints**.
   - **Locked parameter:** `BG_DIV_HOSTED_COARSE = 10.0` (50.4 k cells, `10.39 GB` peak inside 12 GB container cap, `0%` box clipping at `0.5 r = 0.25 mm`, `-22.50 ± 0.35 ms` / `-65.1 SE` in 1 trust-region iteration).
2. **Stage 1 — Test R (`surfaces` vs. `levelset`, `Q2` + `Q18`) — `levelset` WINS DECISIVELY (`t = -7.43 SE`):**
   - Ran **164 real `2.12 M` OpenFOAM CFD jobs** (`136` evolution jobs across `g0–g6` + `28` paired 4-frame `confirm_R` jobs; total GCP spend `~$8.30`, `0` active VMs remaining).
   - **Pre-registered `≥ 3 SE` paired head-to-head verdict:** Best `levelset` (**`L0094`: `0.75222 s`**) beat best `surfaces` (**`S0081`: `0.75496 s`**) by **`-2.734 ± 0.368 ms` (`t = -7.43 SE`)**, winning **all `4/4` CFD frames**. All 3 `levelset` finalists (`L0094`, `L0095`, `L0106`) beat the #1 `surfaces` car.
   - **vs. Team Baseline (`REF_team`: `0.78777 s`):** `L0094` is **`-35.544 ± 0.235 ms` (`-151.2 SE`)** faster.
   - **Pipeline lock-in:** Retire `surfaces` from Stage 2 (**Test L**) and Stage 3 (**Hybrid Bake-Off**); run all subsequent stages on **`levelset` only** (wiring `R5` level-set genome support into `loop.py` before Stage 3 polish/bake-off).

---

## Part 1 — Phase C: End-to-End Driver Smokes (Why Each Ran & What Passed)

**Why Phase C ran:** After repairing the geometry engine (`cut_boxes`, referee legality, Boolean-free level-set `fitback`, and pre-flight fixes in `a24ba69e` — `GN.builder()` + metadata stripping in `evolve.py:bo_children()`, `memcap.sh` root `subtree_control || true`, and `mesh_fairing.py` midpoint subdivision guard), Phase C verified that every optimisation driver chains cleanly (`collect → advance → dispatch`) on real `2.12 M` OpenFOAM CFD without OOMs, crashes, or stale records before spending compute on full multi-generation campaigns.

| Test ID | Why It Ran (Question / Gate) | Branch & Command | Pool & Run IDs | Status | Verified Metrics |
|---|---|---|---|---|---|
| **CI-1 / CI-2** | Confirm pre-flight repairs (`a24ba69e`) keep full unit + geometry + driver suites green | `claude/geo-fix-engine @ a24ba69e` | GH Actions (`47661345993`, `47661345964`) | **PASS** | `carhybrid_tests` `3/3` GREEN; `tests.yml` `13/13` GREEN |
| **C.1 — BO Smoke** | Verify Sobol → 6-GP decomposed `Model` + MC-EI (`mode: model`) → 4-frame `bo_confirm` → `bo.py layouts` export autonomously with `memcap.sh` | `claude/phase-c-bo`: `bo.py init --budget 16 --batch 4 --initial 12 --force` | GH Actions (`bo_1` `47661543491`, `bo_2` `47679465477`, `bo_confirm` `47696524401`) | **PASS** | `bo_1`: `9/12` timed (`75%`, `0` engine errors); `bo_2` (`mode: model`): **`4/4` legal (`100%`)**; `bo_confirm`: **`20/20` timed** (`status=done`, `0` OOM); **`B000` (`0.74141 s`)** beat `REF_L0039` by `-28.87 ± 0.66 ms` (`-43.5 SE`) and `REF_team` by `-46.28 ± 0.74 ms` (`-62.8 SE`) |
| **C.2 + C.3 — Evo + `BO-4` Smoke** | Verify `viability()` prescreening, Boolean-free `fitback` (`≤ 1%` `y=0` air), multi-frame `genome_given`, autonomous `g0→g2→done`, and `bo_children()` (`BO-4`) live on built genomes | `claude/phase-c-evo`: `evolve.py init smk --arch A --kinds surfaces,levelset --seeds 8 --gens 2 --jobs 16 --bo-children 4` | GH Actions (`g0` `47664627972`, `g1` `47681869770`, `g2` `47699723822`) | **PASS** *(+ C.3 finding)* | `g0` `11/16`, `g1` `13/16` (`81.3%`), `g2` `9/16` (`0` errors, `0` OOM, `build ≤ 10.26 GB`); **`20/20` level-set `fitback` = `0.000%` `y=0` air**; `8/8` multi-frame `genome_given` consistent. **C.3 finding:** `bo_children()` ran crash-free, but **`BO-4` children were `0/4` legal** vs. `9/12` (`75%`) for ordinary mutations (transplanting distant 12-D layouts onto evolved bodies broke rear-wing/support fit) |
| **C.4a — `adjx1` Coarse Adjoint Calibration** | Find the finest `BG_DIV_HOSTED_COARSE` that passes `F1/F2/F3` inside a 16 GB hosted runner (`DAF_MEM=12g`) | `claude/phase-c-loop`: `bg_div` `8.0 / 10.0 / 12.889` on `team` (`5,2,3,4`) | GH Actions (`47661547226`) | **PASS** | **`BG_DIV_HOSTED_COARSE = 10.0` locked:** 50.4 k cells, `F1 = -0.0018%`, `F2 = 0.00006 mN`, `F3 D/L = 694/657` (reason 2), peak `10.39 GB` (`39.8 min`); `bg 8.0` passed (`7.17 GB`); `bg 12.889` cleanly hit cap at `13.05 GB` |
| **C.4b — Standalone `loop.py` Smoke** | Verify 1 full gradient → `direction()` (`0%` box clipping at `0.5 r`) → `2.12 M` line stage (`a05 / a1 / a2`) → accept + trust-radius update | `claude/phase-c-loop`: `loop.py init team 5,2,3,4 --arm smk --grad-backend github --max-iter 1 --force` | GH Actions (`grad` `47670967697`, `line` `47676514492`) | **PASS** | `grad`: `F1/F2/F3 PASS`, `10.54 GB` (`25.6 min`), **`0%` box clipping** (`moved = 0.2500 mm`). `line`: all 3 steps legal & faster (`a05` `-11.57 ms`, `meas/pred = 0.807`; `a1` `-20.91 ms`, `0.810`; **`a2` ACCEPTED `-22.50 ± 0.35 ms`, `-65.1 SE`, `0.592`**), radius `0.5 → 1.0 mm`, clean stop |

---

## Part 2 — Stage 1: Test R (`surfaces` vs. `levelset`, `Q2` + `Q18`)

### Why Test R Ran
Test R answered the primary representation question (`ARCHITECTURES.md §4–5, Q2`): do millable 2D height-map B-splines (**`surfaces`**, `24 × 9 × 12`) or free 3D signed-distance fields (**`levelset`**, `76 × 12 × 19` on a 4 mm lattice) produce faster legal cars under real `2.12 M`-cell OpenFOAM CFD?

- **Protocol (`claude/stage1-test-r`):**
  - `evolve.py init R --arch A --kinds surfaces,levelset --seeds 8 --gens 6 --jobs 20` (no BO, no gradients; identical 5 seed families `streamline / blobs / pods / cppn / team`; 50/50 job share `g0–g4`, adaptive `[30–70%]` `g5–g6`).
  - Followed by **`confirm_R`** (Run `48281584120`): the top 3 `surfaces` + top 3 `levelset` (ranked by `evolve.py` posterior mean) + `REF_team` re-scored fresh across **all 4 CFD frames (`k = 0..3`)** = 28 paired jobs.
- **Pre-registered decision rule (`docs/TEST_PLAN_HYBRID.md`):** One representation wins outright if its best car beats the other's best by **`≥ 3 SE`** paired across the 4 frames; all downstream stages (Test L + Stage 3 Bake-Off) then run on the winner only.

### Pre-Registered 4-Frame Paired Head-to-Head Results (`confirm_R`, `28/28` GREEN)

*`0` failures, `0` OOMs (`build ≤ 11.43 GB`, `score ≤ 4.35 GB`), `12/12` level-set `fitback` `y=0` air = `0.000%`.*

| Rank | ID | Kind | Legal | Dry Mass (g) | Race Mass (g) | `D20` (N) | `L20` (N) | `k0` (s) | `k1` (s) | `k2` (s) | `k3` (s) | **Mean `T` (s)** | `SD` (ms) | **vs. `REF_team` (paired)** |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **1** | **`L0094`** | **`levelset`** | `4/4` | `47.76` | `69.35` | `0.5337` | `+0.1832` | `0.75254` | `0.75217` | `0.75168` | `0.75251` | **`0.75222`** | `0.40` | **`-35.54 ± 0.24 ms` (`-151.2 SE`)** |
| **2** | **`L0095`** | **`levelset`** | `4/4` | `47.86` | `69.35` | **`0.4585`** | **`+0.1400`** | `0.75335` | `0.75533` | `0.75331` | `0.75278` | **`0.75369`** | `1.12` | **`-34.08 ± 0.71 ms` (`-48.2 SE`)** |
| **3** | **`L0106`** | **`levelset`** | `4/4` | `44.37` | `69.35` | `0.4752` | `+0.1972` | `0.75420` | `0.75485` | `0.75423` | `0.75622` | **`0.75487`** | `0.95` | **`-32.89 ± 0.26 ms` (`-126.8 SE`)** |
| **4** | **`S0081`** | `surfaces` | `4/4` | `41.19` | `69.35` | `0.4826` | `+0.2084` | `0.75490` | `0.75475` | `0.75549` | `0.75469` | **`0.75496`** | `0.37` | **`-32.81 ± 0.36 ms` (`-92.2 SE`)** |
| **5** | **`S0066`** | `surfaces` | `4/4` | `41.39` | `69.35` | `0.4862` | `+0.2079` | `0.75837` | `0.75863` | `0.75913` | `0.75920` | `0.75883` | `0.40` | `-28.93 ± 0.18 ms` (`-159.7 SE`) |
| **6** | **`S0097`** | `surfaces` | `4/4` | `44.94` | `69.35` | `0.4845` | `+0.1866` | `0.75980` | `0.75991` | `0.75901` | `0.76041` | `0.75978` | `0.58` | `-27.99 ± 0.21 ms` (`-134.7 SE`) |
| — | **`REF_team`** | `team` | `4/4` | `50.68` | `71.83` | `0.4677` | `+0.2113` | `0.78748` | `0.78757` | `0.78756` | `0.78846` | `0.78777` | `0.46` | baseline |

| Paired Comparison (`levelset − surfaces`) | Mean `ΔT` (ms) | Paired `SE` (ms) | `t`-stat (`SE`) | Per-Frame `ΔT` (`k0..k3`, ms) | Verdict |
|---|---:|---:|---:|---|---|
| **`L0094 − S0081` (Primary Gate)** | **`-2.734`** | `0.368` | **`-7.43 SE`** | `[-2.37, -2.57, -3.81, -2.19]` | **PASS (`levelset` WINS)** |
| `L0094 − S0066` | `-6.611` | `0.334` | `-19.79 SE` | — | `levelset` wins |
| `L0094 − S0097` | `-7.557` | `0.154` | `-49.15 SE` | — | `levelset` wins |
| `L0095 − S0081` | `-1.265` | `0.629` | `-2.01 SE` | — | `levelset` #2 beats `surfaces` #1 |
| `L0106 − S0081` | `-0.084` | `0.607` | `-0.14 SE` | — | `levelset` #3 ties/edges `surfaces` #1 |

### Physics Decomposition: Two Distinct `levelset` Breakthroughs

Evaluating `race_fn` at fixed aerodynamics (`D20 = 0.48 N`, `L20 = +0.20 N`, `race_mass_g = 69.35 g`) isolates non-aero dynamics (CG height/longitudinal position → thrust pitching torque & wheel friction) from aerodynamics:

| Car | `T` @ fixed aero (`0.48 N, +0.20 N`) | Aero `ΔT` (ms) | `com_x` (mm) | `com_z` (mm) | Mechanism |
|---|---:|---:|---:|---:|---|
| **`L0094`** | **`0.74241 s`** | `+10.13 ms` | **`171.2`** | **`25.19`** | Mutated `rwing.support` shifted printed mass rearward and upward toward the `31 mm` CO₂ thrust line, cutting `~15 ms` of nose-down pitching torque / front-wheel friction despite `0.534 N` drag. |
| **`L0095`** | `0.75751 s` | **`-4.15 ms`** | `166.2` | `24.18` | Pure aero champion: smooth organic 3D body + sleek rear pylon achieved lowest drag (`0.4585 N`) and lowest lift (`+0.1400 N`) of all 7 cars (beating `REF_team` `0.4677 N`). |
| **`S0081`** | `0.75449 s` | `+0.41 ms` | `161.1` | `24.38` | Best `surfaces` car; 2D height-map representation produced faceted nose creases and could not match either `L0094`'s CG or `L0095`'s drag. |

**Combined headroom:** Pairing `L0094`'s mass/CG distribution (`0.7424 s`) with `L0095`'s low-drag organic aero (`-4.2 ms`) projects toward **`~0.738 s`** (`~50 ms` faster than `REF_team`).

### Secondary Pre-Registered Findings (`Q18`, `Q20`, `B8`)

- **`Q18` (Seed-family survival):** Legal scored descendants across `g0–g6` were `team` (`73`), **`pods` (`10`, survived into `g5–g6` on `levelset`)**, `streamline` (`3`), `blobs` (`3`), `cppn` (`2`). All 6 `confirm_R` finalists descended from `seed:team` (`L0013` / `S0005`); `pods` was the strongest non-team diversity generator.
- **`Q20` (`shape` mutations):** **`95.5%` legal** (`21/22`) and **`57.1%` improved parent** (`med ΔT = -1.10 ms`) — directly produced `L0094`, `L0095`, and `L0106`. Keep enabled.
- **`B8` (Evolution's own `layout` mutations):** **`80.8%` legal** (`21/26`), **`52.4%` improved parent** (`med ΔT = -1.23 ms`), and drove the single largest leap (`L0013 → L0045`: **`-31.34 ms`**) with zero BO.
- **Full operator table (`g1–g6` children vs. parent):**

| Operator Tag | Children (`n`) | Legal (`%`) | Improved Parent (`%`) | Median `ΔT` (ms) | Best Step `ΔT` (ms) |
|---|---:|---:|---:|---:|---:|
| `ripple` | `31` | `77.4%` | `58.3%` | `-1.31` | `-27.00` |
| `shape` (`Q20`) | `22` | `95.5%` | `57.1%` | `-1.10` | `-26.98` |
| `layout` (`B8`) | `26` | `80.8%` | `52.4%` | `-1.23` | `-31.34` |
| `bump` | `55` | `90.9%` | `44.0%` | `+0.88` | `-27.00` |
| `offset` | `26` | `84.6%` | `40.9%` | `+2.98` | `-31.34` |
| `cross` | `17` | `82.4%` | `35.7%` | `+1.91` | `-3.28` |
| `support` | `16` | `62.5%` | `20.0%` | `+5.34` | `-27.00` |

### Complete Test R Generation & Compute Log (`164/164` Jobs)

| Stage | Batch | Compute Pool | Run ID | Started (GST) | Finished (GST) | Legal / Total | Errors / OOM | `share` (S / L) | Best `surfaces` (s) | Best `levelset` (s) |
|---|---|---|---|---|---|---:|---|---|---:|---:|
| `g0` | `evo_R_g0` (16 seeds) | GitHub Actions (16 runners, `$0.00`) | `47811478139` | Dec 7 15:34 | Dec 7 18:30 | `11/16` (`68.8%`) | 1 `no_record` / `0` OOM | 50 / 50 | `0.76809` | `0.78863` |
| `g1` | `evo_R_g1` (20 jobs) | GitHub Actions (20 runners, `$0.00`) | `47842615977` | Dec 7 18:30 | Dec 7 21:19 | `16/20` (`80.0%`) | `0` err / `0` OOM | 50 / 50 | `0.76152` | `0.78598` |
| `g2` | `evo_R_g2` (20 jobs) | GCP Toronto spot (`n2-highmem-64`, 10w) | `testr_20261207_172844` | Dec 7 21:36 | Dec 8 03:12 | `17/20` (`85.0%`) | `0` err / `0` OOM | 50 / 50 | `0.76197` | `0.75823` |
| `g3` | `evo_R_g3` (20 jobs) | GCP Toronto spot (`n2-highmem-64`, 10w) | `testr_20261207_172844` | Dec 8 03:12 | Dec 8 09:00 | `18/20` (`90.0%`) | `0` err / `0` OOM | 50 / 50 | `0.76069` | `0.75746` |
| `g4` | `evo_R_g4` (20 jobs) | GCP Toronto spot (`n2-highmem-64`, 10w) | `testr_20261207_172844` | Dec 8 09:00 | Dec 8 17:04 | `19/20` (`95.0%`) | `0` err / `0` OOM *(preempted @ 19/20, auto-resumed in 92s)* | 50/50 → 30/70 | `0.75915` | `0.75622` |
| `g5` | `evo_R_g5` (20 jobs) | GitHub Actions (20 runners, `$0.00`) | `48130510008` | Dec 8 22:28 | Dec 9 01:51 | `19/20` (`95.0%`) | `0` err / `0` OOM (`build ≤ 11.42 GB`) | 30/70 → 58/42 | `0.75458` | `0.75214` |
| `g6` | `evo_R_g6` (20 jobs) | GitHub Actions (20 runners, `$0.00`) | `48169814102` | Dec 9 01:51 | Dec 9 04:40 | `15/20` (`75.0%`) | `0` err / `0` OOM (`build ≤ 11.43 GB`) | 58 / 42 | `0.75476` | `0.75231` |
| `confirm` | `confirm_R` (28 jobs) | GitHub Actions (20 runners, `$0.00`) | `48281584120` | Dec 9 14:29 | Dec 9 19:48 | `28/28` (`100%`) | `0` err / `0` OOM (`build ≤ 11.43 GB`) | — | `0.75496` (`S0081`) | **`0.75222`** (`L0094`) |

- **Empirical compute finding:** 20 free GitHub runners finished 20-car generations in **`~2.8 h` (`$0.00`)** vs. **`~5.7 h` (`~$2.40`)** on a single 10-worker `n2-highmem-64` spot VM (40 OpenFOAM MPI ranks saturating host memory bandwidth). For multi-arm campaigns like Test L, assigning separate arms simultaneously to free GitHub runners + 1 GCP spot VM gives ~1.5× wall-clock speedup with zero merge overhead.
- **Engine reliability:** `148/148` consecutive jobs (`g1–g6` + `confirm_R`) with `0` engine errors and `0` OOM kills; **`76/76` level-set `fitback` checks = `0.000%` `y=0` centre-plane air**.

---

## Part 3 — Stage 1 Finalist Renders (`docs/renders/2026-12-09/`)

- **#1 Overall — `L0094` (`levelset`, `0.75222 s`, `-35.54 ms` vs. `REF_team`):**
  ![L0094](renders/2026-12-09/testR_L0094.png)
- **#2 Overall & Lowest-Drag Aero — `L0095` (`levelset`, `0.75369 s`, `D20 = 0.4585 N`):**
  ![L0095](renders/2026-12-09/testR_L0095.png)
- **Best `surfaces` — `S0081` (`surfaces`, `0.75496 s`, `+2.73 ms` slower than `L0094`):**
  ![S0081](renders/2026-12-09/testR_S0081.png)
- **Additional archived renders:** [`testR_L0106.png`](renders/2026-12-09/testR_L0106.png), [`testR_REF_team.png`](renders/2026-12-09/testR_REF_team.png).
