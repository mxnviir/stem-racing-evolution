# AWS tests: what runs, how to run it, what to do with the results

Owner, 2026-11-30: *"AWS is here. Get me a report with all of the tests, how to execute them, what to do, and an ETA on a
64-core 768 GB machine [later: 512 GB]. The tests must not use the geometry engine and other unproved parts of the repo, only the things
we are actually testing."*

## 1. The rule: frozen geometry, nothing built

The AWS tests check the **adjoint gradient chain**:
1. the production-mesh score;
2. DAFoam's drag and lift adjoints on that mesh;
3. the convergence gates;
4. the gradient's correctness;
5. the maps from surface sensitivities to the genome's numbers.

The geometry engine (`car/`, `search/`, `cfd/`) is still being changed by someone else. Its latest commit (d803a53)
crashes every car it builds (section 7). So the tests never run it:

| | how |
|---|---|
| **The cars are fixtures.** | The team car and the 5 organic seeds are built **once**, on GitHub, with the whole repository at commit `011b7d9`. That is the last commit before the geometry engine was handed over; on it these 6 cars built legal (org_build2 and org_cand, 2026-11-29). Each car is checked legal and committed as `carhybrid/fixtures/<car>.tgz` with its sha256 (`carhybrid_fixtures.yml`). On the machine, each case unpacks its fixture and checks the hash; **no test builds anything**. |
| **The code is frozen too.** | `launch.sh` / `run_here.sh` ship the repository as it was at `011b7d9`. This keeps the gradient maps reading the same body parametrisation the fixtures were built with. Only the test harness is taken from the current branch on top: the AWS scripts, `fine_adjoint.sh`, `fd_check`, the batch definitions and the fixtures. Later builder commits cannot change a result. |
| **The gradient check needs no builder.** | `carhybrid/fd_check.py` (new) moves the fixture's CFD surface directly along the adjoint's drag gradient, by +a, −a, +a/2 and −a/2. It scores the four moved cars with the same pipeline, frame and mesh settings, and compares the measured drag change with the adjoint's prediction. This replaces G3's "along vs against" step, which needed the builder to make the stepped cars. |
| **Left out on purpose** | `wing_grad.py`, which rebuilds the rear wing for its finite differences. Also: the loop's line search, the evolution campaigns and the bake-off. Each builds new geometry at every step, so they wait until the geometry engine builds legal again. |

## 2. The tests, in order

All run on one machine, one case at a time, using every physical core. A 2.12 M-cell case needs a few hundred GB of
the machine's 512, so two cases at once cannot run.

| # | batch | cases | what it proves | gate | stop rule |
|---|---|---|---|---|---|
| T0 | fixtures (GitHub, automatic) | team, OS0, OS1, OL0, OL1, OL4 | the frozen cars exist and are legal | team legal | already triggered |
| T1 | `fz_smoke` | team, 129 k cells | the whole chain on your machine: setup, score with state kept, DAFoam D and L, the gradient map, the results files | everything ran | any job failure: fix setup first. Run with `STOP_ON_FAIL=0`: at 129 k cells the flow is unsteady and GMRES may not converge (it stalled at 65 k on GitHub). That is not a failure here. |
| T2 | `fz_f0` | team at 0.74 / 1.24 / 2.12 M cells (frame 0) + **fd_check** at 1.24 M and 2.12 M | **F0** peak memory against cells; **F1** DAFoam drag within 2 % of the pipeline's; **F2** steady state; **F3** the drag adjoint's GMRES converges (1e-6); **gradient check** | F1–F3 at 2.12 M; fd_check passes | run with `STOP_ON_FAIL=0` so all three sizes report. **If F3 misses at 2.12 M → run `fz_gmres`, not T3/T4.** |
| T3 | `fz_p1f` | team at 2.12 M, frames 1, 2, 3 | the gradient is the same on 4 mesh frames: its direction is above mesh noise. This is what the loop's steps rely on. | F1–F3 on each; cosine of the 4 gradients | stops on a missed F1/F3 |
| T4 | `fz_org_adj` | 5 organic seeds (2 surfaces, 3 level set) at 2.12 M, each + **fd_check** | **G3 without the builder**: the adjoint converges on organic shapes, not only the team car, and its predictions hold there. It exercises both gradient maps (`grad.py` for surfaces, `genome_grad.py` for level sets). | F3 on ≥ 4 of 5 and fd_check on ≥ 4 of 5 | `STOP_ON_FAIL=0` (judge all 5) |
| (T2b) | `fz_gmres` | team at 2.12 M: first a longer GMRES restart (400; ~+35 GB), then a fuller preconditioner (ILU fill 1: more memory, run only if T2 left > 100 GB free) | only if F3 missed in T2: does a stronger solver converge? | F3 | n/a |

**fd_check's pre-registered verdict.** At both step sizes, the measured central difference (D₊ − D₋)/2 has the
predicted sign, and measured / predicted is between 0.5 and 2. The step is sized so the predicted change is 1.5 % of
the drag (≈ 3.5 mN), with the longest surface move kept between 0.25 mm (smaller is below what remeshing resolves) and 1 mm. The pipeline's time-averaging error is ≈ 0.1 mN, so the
test can see a wrong gradient.
The raw numbers are kept as well (`fd_check.json`):
- predicted and measured drag and lift changes;
- the ratio;
- the curvature, (D₊ + D₋)/2 − D₀;
- the moves' peak and RMS.

## 3. ETA on 64 physical cores and 512 GB

How these were made:
- From the measured hosted runs: the 2.12 M-cell score took 1.9 h on 4 vCPU; DAFoam's GMRES took 0.48 s per
  iteration on 4 ranks at 65 k cells.
- Scaled by cells and cores, with the README §6 model.
- The largest unknown is GMRES's iteration count on the production mesh (1,500–6,000 per function, two functions).
  T2 measures it, and the later ETAs can then be re-estimated.

| | per item | count | total |
|---|---|---|---|
| machine setup (packages, OpenFOAM, Python, DAFoam image) | 0.4 h | once | 0.4 h |
| T1 `fz_smoke` | 0.3–0.6 h | 1 | **0.5 h** |
| T2 `fz_f0` | 0.74 M: 0.8–1.2 h; 1.24 M: 1.2–2 h + fd_check ~0.5 h; 2.12 M: 2–3.5 h + fd_check 0.75–1 h (4 scores in parallel, 16 cores each) | 1 | **5.5–8.5 h** |
| T3 `fz_p1f` | 2–3.5 h (at 1.24 M if Z4 allows: 1.2–2 h) | 3 | **6–10.5 h** (3.5–6 h) |
| T4 `fz_org_adj` | 2.75–4.5 h (gradient + fd_check; at 1.24 M: 1.7–2.5 h) | 5 | **14–22.5 h** (8.5–12.5 h) |
| **all of it, back to back** | | | **≈ 26–42 h of machine time: about 1½ days** |
| (T2b `fz_gmres`, only if needed) | 2.5–4 h | 2 | 5–8 h |

- **Time does not depend on the RAM**: the same 26–42 h with 512 GB as with 768, as long as the cases fit.
- **Memory is the risk with 512 GB.** The coarse runs extrapolate to 160–420 GB at 2.12 M cells, and the README's
  per-cell model to ~370–420 GB. Both fit, but the top of the range leaves ~90 GB, and nothing at 2.12 M has been
  measured yet. Guarded three ways:
  - **Order:** `fz_f0` runs 0.74 M, then 1.24 M, then 2.12 M.
  - **The memory guard** (new in `instance_run.sh`): before each case it fits peak memory against cells from every
    case already measured, in this batch and earlier `fz_` batches. If the case's predicted peak exceeds 92 % of RAM
    (~470 GB), it **skips** the case: it is recorded as `skipped: memory` instead of being killed hours in. After
    `fz_f0`, every later case is predicted from three measured points.
  - **If 2.12 M does not fit:** the mesh the adjoint can afford on 512 GB is the largest the fit allows. That is a
    finer-than-1.24 M mesh: re-run with that `bg_div`. The score's own production mesh is unchanged; the gradient
    would then come from a slightly coarser mesh. That is a decision to record, and it is measured by fd_check
    either way.
  - Swap would not save it: DAFoam paging to disk would take days.
- **fz_gmres on 512 GB:** a longer restart costs ~35 GB more, so it runs first. A fuller preconditioner can cost far
  more, so it runs only if `fz_f0` left room.
- **The machine:** on EC2, 64 cores with 512 GB is **r7a.16xlarge**: 64 vCPU = 64 physical cores (AMD Genoa),
  512 GiB, ~4.9 USD/h on-demand, ~1.5 USD/h spot in Ohio. Other 512 GB types: m7a.32xlarge (128 cores, faster, ~7.4
  USD/h), r8a.16xlarge.
- **Disk:** ~150 GB free, for the meshes, the kept state, scratch and the ~10 GB DAFoam image.
- **"64 cores" means physical cores.** On a machine whose 64 are vCPUs with hyperthreading (32 physical: Intel, or
  AMD 6th generation such as r6a), expect about 1.7× the times above.
- **Cost:** on an EC2 r7a/m7a-class machine at roughly 1.5–5 USD/h, all of it is about 40–200 USD (spot at the low end).

## 4. How to run it

### On the machine you have (no S3, no IAM: `run_here.sh`)

Requirements:
- x86-64 Ubuntu 24.04: the OpenFOAM packages are built for it, and DAFoam's Docker image is amd64;
- root (sudo);
- outbound internet: apt, PyPI, Docker Hub, GitHub;
- ~150 GB free in `/opt`.

**1. Get the code:**

```bash
git clone -b claude/focused-turing-sk9uhe https://github.com/mxnviir/stem-racing-evolution.git
```

```bash
cd stem-racing-evolution
```

**2. Check the fixtures are in.** Every car should say `legal: true`. They are being built now; `git pull` if the
file is missing.

```bash
cat carhybrid/fixtures/manifest.json
```

**3. Run everything** in a `tmux` session, so it survives your SSH connection dropping. One case at a time; results
land in `carhybrid/results/<batch>/`; the first batch also sets the machine up.

```bash
tmux new -s aws
```

```bash
sudo -E STOP_ON_FAIL=0 bash carhybrid/aws/run_here.sh fz_smoke
```

Read its result first (section 8: it is the only real test of setup, OpenFOAM and DAFoam). Then:

```bash
sudo -E STOP_ON_FAIL=0 bash carhybrid/aws/run_here.sh fz_f0
```

**4. Read T2's verdict** (section 5). If F3 passed at 2.12 M:

```bash
sudo -E STOP_ON_FAIL=0 bash carhybrid/aws/run_here.sh fz_p1f fz_org_adj
```

If F3 missed at 2.12 M:

```bash
sudo -E STOP_ON_FAIL=0 bash carhybrid/aws/run_here.sh fz_gmres
```

**5. Hand the results back.** Push them from the machine (it needs your GitHub login there):

```bash
git add carhybrid/results && git commit -m "AWS frozen tests: results" && git push origin claude/focused-turing-sk9uhe
```

Or copy `carhybrid/results/fz_*` to a computer that can push.

**Watching and resuming.** Each running case's log is `/opt/ch/runs/<run id>/current_job.log`; `tail -f` it. Each
batch prints its gates per case when it ends. `RESUME=<run id>` re-runs a stopped batch and skips its finished cases.
Detach from tmux with Ctrl-b d; come back with `tmux attach -t aws`.

### Or: let the scripts start EC2 instances themselves (`launch.sh`, S3)

`carhybrid/aws/README.md` §1–3. Run `aws_setup.sh` once, then for each batch:

```bash
TYPE=<instance type> STOP_ON_FAIL=0 bash carhybrid/aws/launch.sh fz_f0
```

Then fetch the results:

```bash
bash carhybrid/aws/fetch.sh <run id>
```

The same frozen code and fixtures are shipped. Use this when you want spot pricing and self-terminating instances.

## 5. What to look at (and what I do with it)

`carhybrid/results/<batch>/<case>/fine_adjoint.json` has every gate and number in one place. `python carhybrid/aws/plan.py status` reads them all.

| result | means | next |
|---|---|---|
| T2: F1 ≤ 2 %, F3 converged at 2.12 M, fd_check passes | the adjoint gradient is right on the production mesh: **the core claim of the pipeline holds** | T3 + T4. First run `python carhybrid/mesh_compare.py carhybrid/results/fz_f0/fz_f0_team_bg12.889_k0 carhybrid/results/fz_f0/fz_f0_team_bg10.23_k0` (DECISIONS Z4, pre-registered). Exit 0: run the `*_m` batches (`fz_p1f_team_k1_m` … `fz_org_OL4_m`, 1.24 M: about half the time and memory). Exit 1: run the 2.12 M batches |
| T2: F3 misses at 2.12 M | DAFoam's adjoint does not converge on our flow with the current solver settings | `fz_gmres`; if that misses too, the adjoint arm is not usable as is. Evolution then runs without gradients (architectures A/E), and the solver choice becomes its own investigation. |
| T2: F3 converges but fd_check fails (wrong sign, or ratio outside 0.5–2) | the solver converged to a gradient that does not predict the drag: a discretisation mismatch between DAFoam and the scoring mesh, or the score's remeshing noise is larger than the step | check the curvature and the per-step ratios; a larger step (`fd_target`) separates noise from error |
| T2: F0 peak memory | sets the mesh sizes the adjoint can afford (memory against cells) | recorded in DECISIONS |
| T3: the four frames' gradients agree (cosine) | steps along a single frame's gradient are real, not mesh noise | the loop's step rule (FINE_ADJOINT.md) |
| T4: ≥ 4 of 5 converge and check | **G3 passes**: the adjoint works on organic shapes, so the memetic architectures (B, C, D) stay in the bake-off | when the geometry engine builds legal again: the R campaign and the bake-off |
| T4: fails | gradients only on near-team shapes | architecture A (gradient polish of a finished car) only |

When results are pushed, I'll read them and record the verdicts in `docs/DECISIONS.md` with the numbers. Then I'll
set the next stage from the table, without hand-picking.

### Phase 2 on one machine (owner 2026-11-30, DECISIONS Z8)

The spot quota allows one 64-vCPU machine (r6a.16xlarge, us-east-1) at a time, so phase 2 is cut to what decides
something:
- **T3: team car, frame 1 only.** The loop averages gradients over frames and judges every step on other frames, so a
  gradient that works on one frame only cannot be accepted. T3 only predicts the loop's efficiency, and the cosine
  between frames 0 (`fz_f0`) and 1 answers that. Frames 2 and 3 are computed by the loop when it starts at the team car.
- **T4: stop early.** OS0, OS1, OL0 and OL1 run first. `python carhybrid/aws/t4_verdict.py carhybrid/results/<batch>/*`
  then gives the verdict:
  - exit 0: passes;
  - exit 1: fails;
  - exit 3: still open, so run OL4 (`fz_org_OL4` or `fz_org_OL4_m`, the same mesh);
  - exit 2: a result is missing (infrastructure, rerun).
  The verdict is always the one all five would give (`carhybrid/tests/test_t4_verdict.py` checks every outcome). It
  saves one case in most outcomes.
- **The batches:** `fz_p2` (2.12 M) and `fz_p2_m` (1.24 M) hold OS0, OS1, OL0, OL1 and team k1, with the same case
  definitions as `fz_org_*` and `fz_p1f_team_k1`. Rule Z4's exit picks one of them; never both, and not with
  `fz_p1f` / `fz_org_adj`.
- **Unchanged:** `fz_f0`, including the 0.74 M case, and both of Z4's gradient checks.

### Measured noise on the fixtures (fz_noise, 2026-12-01; DECISIONS G4n, `docs/AWS_RESULTS.md` §4)

- Frame-to-frame scatter at 2.12 M, pooled over the 6 fixtures (frames 0–3): race time 1.32 ms on 18 dof, drag 3.52 mN,
  lift 7.9 mN (half car). The team car is the quietest: 0.74 mN drag, 0.28 ms; OS0, OS1, OL1 and OL4 are at 3.7–4.8 mN.
- For fd_check (predicted change ≈ 1.5 % of drag): if a moved car's score scattered like a new frame, noise alone
  would miss the 0.5–2 band at a/2 5 % of the time on the team car at 2.12 M, 19 % at 1.24 M, and 58–68 % on OS0,
  OS1, OL1 and OL4. This is an upper bound: fd scores share frame k0. Read T4's fd_check count with it.
- F2 (span ≤ 0.10 mN) failed on all 28 production scores, so Z4 will most likely keep 2.12 M.

## 6. What still waits (not AWS now)

Everything that builds new cars waits for the geometry engine to build legal cars again:
- the evolution campaigns gA0, gAL, gA3, gA4, gAr, gAb and gAf;
- the loop's line search;
- the R campaign and the bake-off;
- BO on the newer car.

Dispatch is paused (`carhybrid/DISPATCH_PAUSED`).

## 7. Why the geometry engine is out (2026-11-30)

The builder commit d803a53, "Geometry engine Phase 1", built **0 of 18** seed candidates; 5 of 18 were legal before it.
Every one crashes the same way:

```
support_engine: no variant of the front support could be built (x_axle 55.4 mm, z_axle 13.8 mm;
8x IndexError: too many indices for array: array is 1-dimensional, but 2 were indexed)
```

All 8 design variants of the front wheel support fail inside `car/parts/support_engine.build_axle_sized`. The commit
changed `saddle()` / `slot_ceiling()` there: a new `z_cap` from `_columns(keep_out_tm, ...)`. The builder's own test
suite (`tests` workflow) also fails on that commit. I did not touch it (it belongs to the other person); the evolution
runs generation-0 builds of gA0 and gAL already started on the old builder were mostly illegal or are invalid now, and
will be restarted from generation 0 once the builder is fixed, so every campaign compares on one builder.

## 8. Independent review (2026-11-30) and what was fixed

A separate agent ran the harness end to end in a container, with OpenFOAM and DAFoam replaced by stubs. It used the
real fixtures, frozen code, gradient maps and file store. Its verdict on the version reviewed: **would not run as
planned.** Fixed since:

| finding | severity | fix |
|---|---|---|
| fd_check's distance test (`signed_distance`, a ray-cast containment check without embree) needed ~7–25 MB and 30–100 ms **per point**: out of memory with 1,540 points, terabytes at the real ~100 k | blocker | unsigned `closest_point` distance in chunks, computed only for points near a wheel (only the absolute value was ever used). Retesting at full scale then found a second out-of-memory, in the smoothing kernel (every neighbour list at once): now in chunks. **On the real team mesh** (483 k faces, 90 k synthetic sensitivity points): 460 s on 4 cores, 7.7 GB peak, all four moved surfaces watertight. It also showed that a 1.5 % predicted change can come from a move too small to resolve, so the longest move is now kept between 0.25 and 1 mm (pre-registered before any result) |
| The memory guard's cell-count fit included the 129 k-cell smoke point and predicted 2.50 M cells at bg 12.889 (really 2.12 M): it would skip the key 2.12 M case whenever the true peak was over ~390 GB | likely failure | the known cell counts per bg_div (team car: 0.129 / 0.74 / 1.24 / 2.121 M); fits only on cases ≥ 0.5 M cells. Retested on the reviewer's scenario: predicts 412 GB at 2.12 M (true 412), runs it |
| `RESUME` re-patched an already-patched tree (patch_adj.py is not idempotent) and stopped; failed cases were skipped as "finished" | likely failure | RESUME unpacks a fresh copy of the shipped code; only a case with its product (grad.json) counts as finished |
| With STOP_ON_FAIL=0, a completely failed `fz_smoke` did not stop `fz_f0` | likely waste | run_here stops the list when every case of a batch failed, and flags memory-guard skips loudly |
| fd score logs were not kept (`file://` sync not recursive); the 1 mm cap was per axis; later batches depended on the first run's venv folder; no OS or disk check; plan.py commands without STOP_ON_FAIL=0 | minor | all fixed: recursive sync, cap on the move's length, one venv at `/opt/ch/venv`, run_here refuses non-x86 or < 150 GB free and warns off Ubuntu 24.04 |
| Memory at 2.12 M: ~340–420 GB from plumb4's ~140–150 kB per cell plus 64 ranks and the Krylov basis; fits under 471 GB with 50–130 GB margin. `fz_gmres`'s ILU fill 1 probably does **not** fit (colouring alone ran out at 120 k cells on 16 GB) | risk | as planned: the guard measures it; fill 1 runs last and only with room |

Verified OK by the review:
- the shipped archive is the frozen tree plus the harness; `grad.py`, `genome_grad.py`, `audit/`, `vendor/adjoint`,
  `fine_adjoint.sh` and `patch_daf.py` are byte-identical between the frozen commit and HEAD;
- the patches apply;
- all 6 fixtures match their sha256 and hold every file the job reads; the build is skipped;
- the gradient maps run from the frozen code on the fixtures in ~30 s;
- the whole harness runs with the CFD stubbed: gates, maps, fd_check's 4 parallel scores and judge, store, status;
- no EC2 or S3 calls in run_here mode.

**Still only verifiable on the real machine:**
- apt, OpenFOAM and Docker setup;
- the 64-rank score;
- DAFoam's real output, memory and GMRES convergence;
- the fd scores' timing.

**Run `fz_smoke` on its own first** (`run_here.sh fz_smoke`). It is the cheap test of exactly these.
