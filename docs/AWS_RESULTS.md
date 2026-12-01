# AWS results

Status on 2026-12-01 06:15 UTC. Written by the agent that took over from the deploy agent (brief:
`docs/AWS_CHECKUP_PROMPT.md`). Every number below was read from S3, EC2, CloudTrail, the cost guard's ledger or the
committed result files; how is said for each.

## 1. What happened to fz_f0 (run `fz_f0_20261130T175750Z`)

**A spot interruption after 53 minutes, not a 12-hour run.** Nothing has run since 2026-11-30 19:09 UTC.

| time (UTC, 2026-11-30) | event | evidence |
|---|---|---|
| 17:22 | instance `i-08247a6e283fb0c41` (r6a.16xlarge spot, us-east-1c) started for `fz_smoke`, after `InsufficientInstanceCapacity` in 1a, 1b, 1d and 1f | CloudTrail `RunInstances` (13 calls, 12 refused) |
| 17:54 | the deploy agent, by hand from its own computer: set the root volume to **survive termination** (`deleteOnTermination=false`) and tagged it `carhybrid-fz_smoke_…-disk`; changing shutdown to "stop" was refused (spot) | CloudTrail `ModifyInstanceAttribute` ×2, `CreateTags`; not recorded anywhere in the repository |
| 18:14:39 | the worker took `fz_f0` from the queue; case `fz_f0_team_bg8.12_k0` started | `instance.log` |
| 18:28:49 | score done (617,196 cells, 846 s); F2 **fails** (span 1.504 mN); DAFoam starts | `current_job.log`, `phases.log` |
| 19:07:11 | **spot interruption notice** `{"action":"terminate","time":"2026-11-30T19:09:06Z"}`; partial case saved to `interrupted/20261130T190711Z/` | `instance.log`, `INTERRUPTED`, `status.json` ("interrupted: spot 20261130T190711Z") |
| 19:07:25 | "saved; terminating" | `instance.log` |

Ruled out, with the check:
- **Failed gate stopping the batch:** no. The manifest has `stop_on_fail: false`, there is no `DONE`, and the case
  never reached F1/F3.
- **Finished:** no. There is no `DONE` and `out/` is empty.
- **Cost guard:** no. There is no `costguard/STOP`, the ledger says `"stopped": false`, and the guard is still
  updating every 10 min (last update 06:11 UTC on 12-01).
- **Crash or harness bug:** no. The log ends with the harness's own interruption handler, which worked as designed
  (Z7).
- **Still running:** no. `describe-instances` and `describe-spot-instance-requests` return nothing in us-east-1 or
  ap-south-1. Cost Explorer's usage shows **1.785 spot-hours** of r6a.16xlarge on 11-30, which is exactly 17:22 →
  19:09.

**Why nothing resumed:** by design. An interrupted run waits for `RESUME=<run id>` (README §3, Z7). There is no
automatic relaunch, so the queue sat empty from 19:09.

**Still billing:** EBS volume `vol-0f82d350397f5713c`, 500 GB gp3, `available` (detached) in us-east-1c, kept by the
17:54 manual change. It costs about 0.055 USD/h (1.3 USD/day; 0.80 USD so far by the ledger). It holds the dead
instance's root disk: the OS, OpenFOAM, the DAFoam image and the partial 0.74 M working folder. The harness cannot
reuse it, and the partial case's logs are already in S3. **It has not been deleted: that needs the owner's yes.**

## 2. fz_f0 per case

Fetched with `fetch.sh` into `carhybrid/results/fz_f0/_aws/fz_f0_20261130T175750Z/`, including the interrupted
case's partial logs. No case finished.

| case | cells | peak GB (guard's prediction) | score | DAFoam primal | colouring + PC | GMRES D | GMRES L | F1 | F2 | F3 | fd_check |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fz_f0_team_bg8.12_k0 (0.74 M) | 617,196 | ≥ 87.7 at the interruption, during DAFoam's colouring (guard: "no prediction yet") | 846 s, converged | 62 s; D_half 229.18 mN | 1,555 s colouring + 390 s dRdWTPC | **interrupted** after 200 its: 1.142e-2 → 1.105e-2 (0.88 s/it) | not reached | (−1.19 %, primal only, not the gate's final number) | **FAIL** 1.504 mN (gate ≤ 0.10) | not reached | n/a (no fd at 0.74 M) |
| fz_f0_team_bg10.23_k0 (1.24 M) | n/a | n/a | not started | | | | | | | | |
| fz_f0_team_bg12.889_k0 (2.12 M) | n/a | n/a | not started | | | | | | | | |
| *for reference: fz_smoke (0.13 M)* | 129,999 | 34.2 | 138 s | 17 s | (within adjoint) | 6,000 its (cap), 1.59e-2, 1,589 s | 6,000 its (cap), 3.66e-2, 1,104 s | 0.06 % pass | 0.059 pass | **miss** | n/a |

What the partial case already shows:
- **Memory:** 87.7 GB whole machine at 617 k cells, during DAFoam's colouring. The baseline was 5.2–5.8 GB.
  Through smoke's 34.2 GB at 130 k, a straight line gives 19.9 GB + 109.8 GB per M cells: about **156 GB at 1.24 M**
  and **253 GB at 2.12 M**, under the 471 GB limit. This is not F0's verdict: the 0.74 M peak is a lower bound (the
  case had not reached L), and only one production-size point exists.
- **GMRES:** the drag adjoint fell 3.2 % in 200 iterations, against a 1e-6 tolerance. Smoke and plumb4 stalled the
  same way and ran to the 6,000-iteration cap. **F3 is not judged on a partial run.** The ETA below assumes the cap
  is reached at every size, because that is what every measured run so far has done.
- **F1 on the primal:** DAFoam's drag is 229.18 mN, against the pipeline's 231.94 mN (−1.19 %). The gate's own value
  comes from the finished case.

## 2b. fz_f0_2m_i3k: the 2.12 M team score at 3,000 iterations (2026-12-01, run fz_f0_2m_i3k_20261201T082752Z)

r8a.16xlarge spot, 64 ranks. Score wall time 2,149 s: meshing ~21 min on one core, 3,000 iterations ~14 min. Peak
10.1 GB (score only). **F2 failed**, so **no adjoint ran** (rule `f2_required`, DECISIONS Z14).

| iterations | drag spread of the last 500 (5 blocks of 100), mN | lift spread, mN |
|---|---|---|
| 1,000 | 4.56 | 9.09 |
| 1,500 | 1.99 | 6.26 |
| 2,000 | 2.94 | 6.57 |
| 2,500 | 4.12 | 8.13 |
| 3,000 | **1.36** (gate ≤ 0.10) | 2.96 |

Read from `force_history.json` (all 3,000 iterations):
- **The drag oscillates and does not decay.**
  - Dominant period ~61 iterations (autocorrelation 0.48).
  - Over iterations 1,000–3,000: SD 2.96 mN, range 222.5–239.3 mN. Lift SD 9.7 mN.
  - The 100-iteration block means wander between 228.3 and 232.5 mN.
- **Long averages are stable:** iterations 1,000–2,000 average 229.73 mN and 2,000–3,000 average 229.67 mN.
  The protocol score (the last 800 iterations) is 229.14 mN, block SE 0.17.
- Conclusion: more iterations do not make this flow steady; it is an unsteady flow computed with a steady solver.
  The owner decides the approach (`docs/AWS_PLAN.md` D1); the mean-flow adjoint over a long window is proposed.

## 2c. fz_f0_2m_mf: the first mean-flow adjoint (2026-12-01, run fz_f0_2m_mf_20261201T092228Z, r8a.16xlarge, 64 ranks)

**Score: 3,000 iterations, averaged over 1,500–3,000.** Wall time 2,163 s.

| check | result | gate | verdict |
|---|---|---|---|
| F2 (last 500 iterations) | spread 3.89 mN | ≤ 0.10 mN | FAIL (reported) |
| F2m (window halves) | 230.86 / 230.58 mN, difference 0.28 | ≤ 0.10 mN | FAIL (reported, not a gate, Z16) |
| score | 230.72 mN (window mean) | — | — |
| **F1** | DAFoam 236.46 mN vs pipeline 230.72 | ≤ 2 % | **FAIL: +2.49 %** |
| **F3** | see below | 1e-6 | **FAIL: both solves broke down** |

F1's likely cause, unverified:
- DAFoam's 1 primal iteration moves the state away from the mean: the averaged fields are not a steady solution, and
  the pressure correction acts on them.
- The drag of the mean flow is not exactly the mean drag, since the wall terms are nonlinear.

**DAFoam at ILU fill level 2 (set live, Z18).** DAFoam wall time 3,248 s.

| stage | result |
|---|---|
| colouring | ~37 min |
| drag adjoint | 7.6231e-3 → 7.6225e-3 in 100 iterations; at iteration 200 PETSc reason **−5 (DIVERGED_BREAKDOWN)**, residual printed as 6.578e-313 |
| lift adjoint | 1.8268e-2 → 1.8264e-2; the **same breakdown** at iteration 200 with the identical residual |
| solver speed | 0.83 s per GMRES iteration |
| peak memory | **416.5 GB** of 494 |

- The identical nonsense residual in both functions points to a numerical failure of the fill-2 preconditioner, not
  to the flow.
- The stored gradients are essentially the solver's starting guess and are **not usable**.

**Stopped by the owner at 15:19 GST** at the start of fd_check, which would have checked a broken-down gradient. Saved:
- DAFoam's full log, the memory record and the runScript as run, in `_aws/<run>/manual_stop/`;
- checkpoints 1 and 2 in S3, the seed for `fz_mf_fill` (Z21).

## 2d. fz_mf_fill: the mean-flow adjoint at ILU fill 1 and 0 (2026-12-01, run fz_mf_fill_20261201T113828Z, r8a.16xlarge)

- Both cases were seeded from fz_f0_2m_mf's mesh, mean flow and colouring (Z17): no score, no colouring recomputed.
- GMRES restart 200, tolerance 1e-6, at most 6,000 iterations: unchanged from fz_f0_2m_mf.
- fd_check was skipped because F3 failed (rule `fd_only_if_f3`).

| fill | function | iterations | PETSc reason | residual: start → end | drop | wall time |
|---|---|---|---|---|---|---|
| 2 (fz_f0_2m_mf) | D | 200 | −5 breakdown (at the 1st restart) | 7.623e-3 → 7.622e-3 | −0.01 % | 2,930 s incl. setup |
| 2 | L | 200 | −5 breakdown (at the 1st restart) | 1.827e-2 → 1.826e-2 | −0.04 % | 173 s |
| 1 | D | 200 | −5 breakdown (at the 1st restart) | 7.623e-3 → 7.505e-3 | −1.5 % | 698 s |
| 1 | L | 400 | −5 breakdown (at the 2nd restart) | 1.827e-2 → 1.579e-2 | −13.6 % | 326 s |
| **0** | D | **6,000 (cap)** | −3 (iteration limit) | 7.623e-3 → 7.461e-3 | **−2.1 %** | 5,691 s |
| **0** | L | **6,000 (cap)** | −3 (iteration limit) | 1.827e-2 → 1.760e-2 | **−3.7 %** | 5,191 s |

**F3 fails at every fill level.**
- At fill 1 and 2 GMRES breaks down at a restart.
- At fill 0 it never breaks down but stagnates: −2 % in the first 200 iterations, then ~0.1 % over the next 5,800.
- To pass, the residual has to fall a million-fold. The kept "gradients" are the solver's initial guess plus at most
  a few percent: **not usable**.

**Other numbers:**
- F1 +2.49 % for both cases (DAFoam 236.46 mN against the window mean 230.72 mN; the same mean state).
- Peak memory: 402 GB at fill 1, 388 GB at fill 0 (416.5 GB at fill 2).
- 0.8–0.95 s per GMRES iteration on 64 cores.

**Reading** (an interpretation; see DECISIONS Z22):
- The breakdowns come with a fill level of 1 or more: the stronger ILU preconditioners turn numerically unstable on
  this system.
- The stagnation at fill 0 is the classic sign of a nearly singular linear system. That is what the literature
  expects for a steady adjoint linearised around an oscillating flow or its time average.
- With this flow, the steady discrete adjoint does not converge with any GMRES/ILU setting tried.

## 3. Cost

| item | USD | source |
|---|---|---|
| r6a.16xlarge spot, 1.785 h | 2.46 | cost guard ledger (1.3423 USD/h, matches 1.785 × 1.3423 = 2.40 plus the ledger's per-tick rounding) |
| 500 GB gp3, still accruing | 0.80 at 06:11 | ledger |
| **ledger total** | **3.26** | `costguard/ledger.json` |
| guard's estimate (ledger + 10 % + 2 USD), what it compares with the 120 USD cap | 5.59 | ledger |
| Cost Explorer | 0.00 | "Estimated": the usage is recorded (1.785 spot-h, 12.3 Lambda GB-s), but not yet priced or covered by credits. CE lags by up to a day (Z9). |

The guard trips when its estimate reaches 120 USD, which is a ledger of about 107 USD. About **104 USD** of ledger
spend is left.

## 4. fz_noise: frame scatter on the frozen fixtures (GitHub run 46467214916)

28 scores: the 6 fixtures on frames 0–3 at bg 12.889 (2.10–2.19 M cells), plus the team car at bg 10.23
(1.18 M cells). All converged. Race time uses the frozen tree's race model (`search/layout/race.py` at `011b7d9`,
read-only), with whole-car D20 = 2 × drag_mN / 1000 and L20 likewise (grad.py's convention). It reproduces the
team car's documented dT/dD20 ≈ 185 ms/N: 1.48 mN × 0.185 ≈ 0.27 ms, against the 0.28 ms computed.
Script: `carhybrid/aws/noise_scatter.py`. Numbers: `carhybrid/results/fz_noise/noise_summary.json`.

Half-car drag and lift are in mN; race time is in ms. SE2 is the standard error of a 2-frame mean (SD/√2).

| car | cells (M) | drag mean | drag SD | drag range | drag SE2 | lift mean | lift SD | lift range | T mean (s) | T SD | T range | T SE2 | frame 1 − frame 0: drag / lift / T |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| team bg12.889 | 2.11 | 229.98 | 0.74 | 1.65 | 0.52 | 87.6 | 6.7 | 16.3 | 0.76535 | 0.28 | 0.64 | 0.20 | −0.48 / −1.2 / −0.17 |
| team bg10.23 | 1.18 | 231.69 | 1.26 | 3.03 | 0.89 | 81.1 | 7.0 | 14.4 | 0.76601 | 0.45 | 1.07 | 0.32 | +3.03 / +14.1 / +1.07 |
| OS0 | 2.10 | 287.10 | 4.03 | 9.37 | 2.85 | 168.1 | 6.2 | 13.7 | 0.82862 | 1.57 | 3.66 | 1.11 | −7.15 / +1.2 / −2.78 |
| OS1 | 2.14 | 247.65 | 4.80 | 11.10 | 3.39 | 88.3 | 7.6 | 15.7 | 0.81627 | 1.80 | 4.15 | 1.27 | −8.04 / −9.7 / −3.00 |
| OL0 | 2.15 | 238.48 | 1.18 | 2.60 | 0.83 | 73.9 | 7.6 | 15.8 | 0.84787 | 0.42 | 0.94 | 0.30 | +2.60 / +2.9 / +0.94 |
| OL1 | 2.15 | 237.05 | 3.68 | 8.03 | 2.60 | 105.3 | 10.0 | 20.3 | 0.81249 | 1.32 | 2.87 | 0.93 | +8.03 / +18.5 / +2.87 |
| OL4 | 2.19 | 242.46 | 4.40 | 10.38 | 3.11 | 117.1 | 8.6 | 17.2 | 0.88240 | 1.64 | 3.90 | 1.16 | −6.92 / −12.0 / −2.55 |

**Pooled at 2.12 M** (unpaired frame scatter, as in G4 / E15):

| | race time | drag | lift |
|---|---|---|---|
| all 6 cars, 18 dof | **1.32 ms** | 3.52 mN | 7.9 mN |
| the 5 organic seeds, 15 dof | 1.44 ms | 3.84 mN | 8.1 mN |

What it means:
1. **The scatter is about twice G4's.** G4 measured 0.65 ms on 14 dof (2026-11-29, older builds of the seeds), and
   `evolve.NOISE_PRIOR_S` is 0.69 ms. The ratio of variances is (1.32 / 0.65)² = 4.1 on (18, 14) dof, so p ≈ 0.004.
   The scatter depends strongly on the car: the team car and OL0 are at 0.3–0.4 ms, while OS0, OS1, OL1 and OL4 are
   at 1.3–1.8 ms. With 3 dof each, a per-car SD is itself uncertain by about ±40 %. Nothing has been changed; the
   prior is the owner's call, and evolution is paused.
2. **The yardstick for fd_check.** fd_check's step predicts 1.5 % of drag (3.45 mN on the team car), so 1.7 mN at
   a/2. Its measured central difference (D₊ − D₋)/2 has noise σ ≈ SD/√2 *if* each moved car's score scatters like a
   new frame. In that case the pass band (ratio 0.5–2) is missed by noise alone with these chances:
   - team car at 2.12 M: 0.1 % at a, 5 % at a/2;
   - team car at 1.24 M: 2.5 % at a, 19 % at a/2;
   - OL0: 16 % at a/2;
   - OS0, OS1, OL1, OL4: **29–43 % at a, 58–68 % at a/2**.

   This is an upper bound. The four fd scores use the same frame (k0), and a ≤ 1 mm move keeps most of the mesh, so
   their noise should be partly shared; fz_f0's curvature term, (D₊ + D₋)/2 − D₀, will measure how much. It still
   means that **T4's "fd_check on ≥ 4 of 5" may be decided by mesh noise on the organic seeds.** The rule is
   unchanged; this is recorded so the result is read with it.
3. **F2 (block-mean span ≤ 0.10 mN) fails on all 28 production scores.** The spans are 0.46–13.7 mN; the median is
   3.3 mN. Smoke at 130 k passed (0.059 mN). F2 is a gate in Z4 ("both passed F1, F2 and F3"), so unless
   fz_f0's 1.24 M and 2.12 M scores behave unlike all 28 of these, `mesh_compare.py` will exit 1 (keep 2.12 M)
   whatever the cosine. The cost of phase 2 is planned on that basis. The gate is unchanged.
4. **Frame 1 against frame 0 (T3 context):** for the team car at 2.12 M the two frames agree to −0.48 mN drag and
   −0.17 ms; at 1.24 M they differ by 3.0 mN and 1.1 ms. These are force differences only. T3's question is the
   cosine of the gradients, which needs fz_p2's k1.
5. **The coarser mesh moves the team car's score by +1.71 mN drag, −6.5 mN lift and +0.66 ms**, from 1.24 M to
   2.12 M frame means. The race-time shift is 2.3 times its 2.12 M frame SD.

## 5. Harness

- **No harness fix was needed for this failure.** The spot interruption was handled as designed: the partial case was
  saved and the instance terminated within the 2-minute notice.
- **Fixed (2026-12-01, DECISIONS Z12):** the gradient is now stored before fd_check (an interruption during fd_check
  recomputed the whole gradient on resume). Added score and colouring checkpoints, and `carhybrid/aws/autoresume.sh`,
  which relaunches an interrupted run within about a minute. All tested locally with the real harness scripts and
  stubbed CFD; see Z12 for what is still unverified on AWS.
- **Found, not changed (no failure yet):** on AWS, the memory guard sees only the current run's cases. `launch.sh`
  excludes `carhybrid/results` and never sets `MEM_HISTORY` (only `run_here.sh` does). So a new phase-2 run starts
  with "no prediction yet", despite AWS_TESTS §3's "every later case is predicted from three measured points". With
  ~250 GB extrapolated at 2.12 M against 471 GB, this is not a safety issue now. It should be fixed before anything
  near the limit runs.
- **Launch note:** without `WORKER=1`, `fz_f0`'s own hard stop is 24 h (`_fz_f0_aws_max_hours`). That is about the
  central ETA below, so a resume should pass `MAX_HOURS=40`.
- **Local config:** `~/.config/carhybrid/aws.env` was rebuilt in this session from the account: the only bucket,
  `costguard/` inside it, and SG, profile and subnets read from the deploy agent's `RunInstances` calls in CloudTrail.

## 6. What is left, ETA and cost

The rates are measured at 617 k cells on 32 ranks. They are scaled to the cells of the fz_noise meshes (1.18 M and
2.11 M), with GMRES cost per iteration ∝ cells^0.77–1.0 (the exponent between smoke and 0.74 M is 0.77). The
estimates assume GMRES runs to the 6,000 cap for both D and L (L takes 0.69× D's time, from smoke). Colouring is
taken as ∝ cells.

| case | score | colouring + PC | GMRES D + L | fd_check | total |
|---|---|---|---|---|---|
| 0.74 M (rerun from the start) | 0.24 h | 0.54 h | 2.5 h | n/a | **≈ 3.3 h** |
| 1.24 M | 0.5 h | 1.0 h | 4.1–4.8 h | ≈ 0.8 h | **≈ 6.5–7.1 h** |
| 2.12 M | 0.85 h | 1.9 h | 6.5–8.5 h | ≈ 1.4 h | **≈ 10.6–12.7 h** |
| **fz_f0 resume** (+ 0.4 h setup) | | | | | **≈ 21–24 h** |

These times are about 2.5 to 3 times the plan's 5.5–8.5 h, but inside the brief's 12–16 h (worst case 30–35 h)
for this 32-core machine. Almost all of the gap is GMRES running to its cap.

| next step | when | machine-h | USD at 0.9–1.35 USD/h spot (+ 500 GB disk) |
|---|---|---|---|
| **resume fz_f0** | now | 21–24 | **20–34** |
| fz_gmres (restart 400, then ILU fill 1 if room) | if F3 misses at 2.12 M (AWS_TESTS §5; very likely from all runs so far) | ≈ 2 × 9–12 | 17–33 |
| phase 2 `fz_p2` (2.12 M: team k1 + OS0, OS1, OL0, OL1, each with fd_check) | only if F3 converges at 2.12 M and fd_check passes; Z4 → 2.12 M (F2) | 53–64 (+ OL4 11–13 if t4_verdict exits 3) | 50–90 |
| phase 2 `fz_p2_m` (1.24 M) | only if Z4 exits 0, which needs F2 to pass | 33–36 | 31–50 |

- **Budget:** about 104 USD of ledger is left. fz_f0 fits. fz_f0 followed by fz_gmres fits (37–67 USD).
- **fz_f0 + fz_p2 does not reliably fit:** 70–124 USD, before any interruption.
- **Spot risk:** an interruption loses the running case's progress (no checkpoints). In the 2.12 M case that is up to
  ~12 h, or 11–16 USD. The cheapest AZs now are us-east-1f (0.62), 1a (0.80) and 1d (0.82 USD/h); 1c, where the
  last instance ran, is 1.31.
