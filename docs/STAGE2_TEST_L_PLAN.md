# Stage 2 — Test L Deployment & Execution Plan (`BO-0` vs. `BO-2` vs. `BO-3` vs. `BO-4`)

**Status:** READY TO LAUNCH — **NOT LAUNCHED YET** (Owner locked **Option A (`6` gens) + Hybrid GH/GCP** on 2026-12-10; hardened GCP scripts `carhybrid/cloud/gcp/test_l_{case,run}.sh` & `launch_test_l.sh` prepared; standing by for explicit launch go-ahead + `gh auth login`).
**Base Branch:** `claude/geo-fix-engine` (`carhybrid/DISPATCH_PAUSED` intact)
**Representation:** **`levelset` only** (winner of Stage 1 Test R at `t = -7.43 SE`; see [`RESULTS_PHASE_C_AND_TEST_R.md`](RESULTS_PHASE_C_AND_TEST_R.md))
**Owner Scope Decision (2026-12-10):** Full **4-arm** Test L (`BO-0`, `BO-2`, `BO-3`, `BO-4`; skipping `BO-1` which is structurally dominated by `BO-2` and failed `0/20` on the coupled body-layout benchmark).

---

## 1. Objective & Pre-Registered Decision Rule

**Question (`docs/TEST_PLAN_HYBRID.md`, `DECISIONS B8` / `Q3`):**
On `levelset`, should Bayesian Optimization (BO) over the 12 layout numbers exist at all (`BO-2 / BO-3 / BO-4`), or should pure evolution (`BO-0`) handle layout + 3D body + wing/support mutations on its own?

- **Controlled setup:** All 4 arms run `--arch A` (zero gradients), `--kinds levelset`, `--seeds 10` (2 seeds × 5 generator families `streamline / blobs / pods / cppn / team`), `--gens 6 --jobs 20` (6 evolved generations of 20 = 120 evolved cars per arm), and identical RNG seed `--seed 20261210`.
- **Shared `g0` optimization (`-20` redundant jobs, zero `g0` noise variance):** Because `BO-0`, `BO-3`, and `BO-4` have identical `g0` seeds (`L0001..L0010`) and frames (`k = j % 4`) with no `--layouts`, `g0` is scored **once** (`10` jobs), copied identically into `L0`, `L3`, and `L4`, and advanced into `g1`. `BO-2` runs its own `g0` (`10` seeds) framed onto BO's exported top layouts `L2_layouts.json`.
- **Final confirmation (`confirm_L`):** Re-score **each arm's best car (by posterior mean) + `REF_team`** fresh in one batch across **all 4 CFD frames (`k = 0..3`)** = **20 jobs** (1 single free GitHub Actions wave).
- **Pre-registered decision rule:**
  1. Fastest arm wins outright if its best car beats the next-fastest arm by **`≥ 3 SE`** paired across 4 frames.
  2. Within `< 3 SE`, the cheaper/simpler placement wins — **`BO-0` (no BO) wins any tie** over staged BO (`BO-2`), and if inline BO children (`BO-3` / `BO-4`) do not beat ordinary mutations, **retire BO completely**.
  3. **`BO-5` (bilevel BO)** and **`Q19` (decomposed GP inside `bo_children`)** are built/tested *only* if `BO-4` beats `BO-0`.

---

## 2. Isolated Branches & Exact CLI Commands

Every arm gets its own branch branched from `claude/geo-fix-engine` (removing `carhybrid/DISPATCH_PAUSED` only on active GitHub-dispatched run branches):

| Component | Branch | Exact CLI Init Command | Unique CFD Jobs | Notes |
|---|---|---|---:|---|
| **Upfront BO** *(feeds `BO-2`)* | `claude/stage2-test-l-bo` | `bo.py init --budget 48 --batch 8 --initial 16 --seed 1 --force` | **68** (`16` Sobol + `4×8` GP-EI + `20` `bo_confirm`) | Exports `L2_layouts.json` via `bo.py layouts carhybrid/evolve/L2_layouts.json --top 4` (`bo_confirm` = top 3 + `REF_L0039` + `REF_team` × 4 frames) |
| **`BO-0`** *(Control — no BO)* | `claude/stage2-test-l-bo0` | `evolve.py init L0 --arch A --kinds levelset --seeds 10 --gens 6 --jobs 20 --seed 20261210` | **130** (`10` shared `g0` + `120` `g1–g6`) | Pure `levelset` evolution |
| **`BO-2`** *(Upfront BO warm start)* | `claude/stage2-test-l-bo2` | `evolve.py init L2 --arch A --kinds levelset --seeds 10 --gens 6 --jobs 20 --seed 20261210 --layouts carhybrid/evolve/L2_layouts.json` | **130** (`10` `g0` + `120` `g1–g6`) | Same RNG seed `20261210`, framed onto BO's top 3 confirmed layouts (charged the 68 BO jobs too) |
| **`BO-3`** *(Champion-body BO)* | `claude/stage2-test-l-bo3` | `evolve.py init L3 --arch A --kinds levelset --seeds 10 --gens 6 --jobs 20 --seed 20261210 --bo-children 2 --bo-mode champion` | **120** *(reuses shared `g0`)* | 2 BO layout children/gen fitted only to current best body (`body_from`) |
| **`BO-4`** *(Body-conditioned BO)* | `claude/stage2-test-l-bo4` | `evolve.py init L4 --arch A --kinds levelset --seeds 10 --gens 6 --jobs 20 --seed 20261210 --bo-children 2 --bo-mode operator` | **120** *(reuses shared `g0`)* | 2 BO layout children/gen from GP over `(12 layout genes + PCA body descriptors)` |
| **`confirm_L`** *(Paired 4-Frame Gate)* | `claude/stage2-test-l-bo0` | `carhybrid/evolve/batches/confirm_L.json` (non-`evo_` batch name!) | **20** (`4` arm winners + `REF_team` × `k=0..3`) | Non-`evo_` name ensures `carhybrid.yml` commits results cleanly without firing `evolve.py advance` |

**Total Unique CFD Jobs:** `68 + 10 + 120 + 130 + 120 + 120 + 20 = 588` CFD jobs.

---

## 3. Compute Execution Options

1. **Hybrid (Recommended — `~56–60 h` / `~2.4 days`, `~$22–$24` GCP):**
   - **Free GitHub Actions (`20` concurrent runners, `$0.00`):**
     - `0–2.8 h`: `bo_1` (`16` Sobol jobs)
     - `2.8–14.5 h`: `bo_2..bo_5` (`4×8` GP-EI) overlapped on spare runners with `BO-0` `g1..g3`
     - `14.5–17.3 h`: `bo_confirm` (`20` jobs) → export `L2_layouts.json`
     - `17.3–25.7 h`: `BO-0` `g4..g6` (`3×20`)
     - `25.7–45.0 h`: `BO-2` `g0..g6` (`10 + 6×20`)
     - `45.0–53.4 h`: `BO-4` `g4..g6` (`3×20`, handed off from GCP with full `genomes/` + `state.json` + `batches/` verified)
     - `53.4–56.2 h`: `confirm_L` (`20` paired jobs)
   - **1 × GCP Toronto Spot VM (`n2-highmem-64`, `northamerica-northeast2`, `10` workers, `np=4`, `$0.42/hr`, `ONDEMAND_REGIONS=""`):**
     - `0–2.8 h`: Shared `g0` (`10` seeds → sync to `L0`, `L3`, `L4`)
     - `2.8–36.4 h`: `BO-3` `g1..g6` (`6×20`)
     - `36.4–53.2 h`: `BO-4` `g1..g3` (`3×20`)
     - `53.2 h`: Pull `L3` + `L4` (including `carhybrid/evolve/*/genomes/`!), verify 0 missing genomes, **delete GCP MIG + template (`0` active VMs)**!
   - **GCP script hardening (`carhybrid/cloud/gcp/test_l_{case,run,launch}.sh`):** Copy/adapt from `origin/claude/stage1-test-r:carhybrid/cloud/gcp/test_r_*.sh`, adding **`timeout 5400` (90 min) around `make_car.py`** (matching `carhybrid.yml:113`), per-case `.case_done` GCS checkpointing, MIG preemption auto-resume, `DISK_GB=240`, `ONDEMAND_REGIONS=""`, and hard self-delete deadline (`58 h`).
2. **100% Free GitHub Actions (`~80–86 h` / `~3.4 days`, `$0.00`):** Run all waves sequentially/overlapped on the 20 free GitHub runners.
3. **Optional Speedup:** If the owner bumps GCP `CPUS_ALL_REGIONS` quota (currently `64`) to `128+` vCPUs or upgrades to GitHub Pro (`40` concurrent runners), wall-clock drops to `~1.3–1.7 days`.

---

## 4. Required Tracking & Stop Gate

- Maintain a live ledger (`stage2_test_l_ledger.md`) recording every batch, Run ID, pool, legality %, errors/OOMs, `fitback` `y=0` air, `BO-3`/`BO-4` child legality + `bo_prescreened_out` + win rate vs. ordinary mutations, and running GCP spend.
- **Hard Stop After `confirm_L`:** Compute the paired 4-frame verdict (`mean ± SE`, `t`-stat, `≥ 3 SE` gate), update `docs/TEST_PLAN_HYBRID.md`, `docs/DECISIONS.md`, and `docs/RESULTS_STAGE2_TEST_L.md`, verify **`0` active GCP VMs**, and **stop for explicit owner approval before Stage 3**.
