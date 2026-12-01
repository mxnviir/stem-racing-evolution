# AWS test plan: where we are, what runs next, outcomes, time and cost

Written 2026-12-01, 12:45 GST (08:45 UTC). **All times are Gulf Standard Time (GST = UTC+4).** AWS logs are in
UTC. Costs are spot prices in us-east-1, and every estimate is marked as one. Detailed numbers are in
`docs/AWS_RESULTS.md`; the decisions and their reasons are in `docs/DECISIONS.md` (rows Z1–Z14, G4n, F0, F3p).

---

## 1. The question the AWS tests answer

**Is the adjoint (DAFoam) gradient of drag right, and usable, on the production mesh (2.12 M cells)?**

If it is, the optimiser can improve the car with gradients. If it is not, evolution runs without them. The tests
use **frozen cars**: fixtures built once at commit `011b7d9`, checked legal and hashed. They never run the geometry
engine.

---

## 2. What happened so far

| when (GST) | event | result |
|---|---|---|
| 30 Nov 21:22 | `fz_smoke` (130 k cells) | chain works end to end. F1 and F2 pass. **F3 misses:** drag and lift solvers ran to the 6,000-iteration cap. |
| 30 Nov 22:14 | `fz_f0` started (0.74 / 1.24 / 2.12 M) | **spot interruption after 53 min** (23:07), during the 0.74 M adjoint. Nothing ran for 11 h: resuming was manual then. |
| 1 Dec 10:00 | checkup | cause proven from S3, CloudTrail and usage records. A 500 GB disk had been kept by hand: **deleted**. |
| 1 Dec 10:51 | `fz_f0_2m` (2.12 M only; 0.74 M dropped, Z11) | r6a and r7a had no spot capacity; it ran on **r8a.16xlarge** (64 cores, 512 GB, ~3.5 USD/h). |
| 1 Dec 11:21 | its 1,000-iteration score | drag 228.94 mN. **F2 failed:** drag still drifting by 1.51 mN against the 0.10 mN gate; lift by 5.9 mN. |
| 1 Dec 12:18 | **stopped** (owner) | 1,000 iterations is not enough to converge the steady flow, and the adjoint depends on it (Z14) |
| 1 Dec 12:31 | **`fz_f0_2m_i3k` started** | same case, **3,000-iteration** steady score; adjoint only if F2 passes. **Running now.** |

**Spend so far: 9.49 USD** (cost guard ledger at 12:44). The guard stops everything when its estimate (ledger
+ 10 % + 2 USD) reaches 120 USD. That leaves about **98 USD** of ledger spend.

---

## 3. What we learned (measured, not assumed)

1. **The steady flow had not settled after 1,000 iterations.**
   - F2 failed at 0.74 M (1.50 mN), at 2.12 M (1.51 mN) and on all 28 earlier production scores (0.46–13.7 mN).
   - Only the coarse 130 k mesh passed.
   - Whether 3,000 iterations settles it, or the flow is genuinely unsteady, is what is running now.
2. **The adjoint solver has always stalled** on that unsettled flow:
   - 130 k: both solves to the 6,000 cap;
   - 0.74 M: −3 % in 200 iterations, against the factor of a million F3 needs.
   - A drifting flow gives the solver no fixed point to linearise about. That is why the steady flow comes first.
3. **Where the time goes at 2.12 M on 64 cores:**

   | stage | time | why |
   |---|---|---|
   | meshing (snappyHexMesh) | **21 min** | single core, by design in the frozen meshing code, which documents a parallel-meshing bug |
   | solver | 4.7 min per 1,000 iterations (0.28 s each) | iterations depend on each other: more cores make each one faster but cannot run them side by side |
   | DAFoam colouring | ~0.5–1 h (estimate) | one-off per mesh |
   | adjoint solve | 0.5–2.5 h per function (estimate) | depends on convergence |

   RAM does not speed CFD up; it only has to fit.
4. **Memory:**
   - 88 GB at 0.62 M, measured. A straight line through it and the 130 k point gives **~253 GB at 2.12 M**, so
     512 GB machines are needed; 256 GB ones are not safe.
   - This run gives the first real 2.12 M number.
5. **Noise** (fz_noise, 1,000-iteration scores):
   - frame-to-frame race-time scatter is **1.32 ms**, twice the earlier 0.65 ms;
   - the organic cars are noisier than the team car;
   - for four of the organic cars, fd_check could fail on noise alone (DECISIONS G4n);
   - this may shrink with better-converged scores. It is not yet re-measured at 3,000 iterations.
6. **Capacity:**
   - spot quota is **64 vCPU only in us-east-1** (5–8 vCPU in every other region; 16 vCPU on-demand), so only
     one large machine at a time;
   - r6a and r7a often have no capacity; r8a (fastest) has costed 3.5 USD/h in us-east-1a.

---

## 4. The test running now: `fz_f0_2m_i3k`

The team car at 2.12 M cells, frame 0, on one r8a.16xlarge.

| step | what | gate | expected finish (GST, estimate) |
|---|---|---|---|
| 1. score | mesh (21 min) + **3,000 iterations** (~14 min). Score = mean of the last 800 iterations; also records F2's spread at 1,000 / 1,500 / 2,000 / 2,500 / 3,000 iterations | **F2:** last 500 iterations, 5 blocks of 100, spread ≤ 0.10 mN | **~13:10** |
| — | **if F2 fails: the run stops here** (rule set by the owner before the result, Z14) | — | ~13:10, ≈ 3 USD |
| 2. DAFoam primal | re-solves the flow from the score's state | **F1:** DAFoam drag within 2 % of the pipeline's | ~13:20 |
| 3. colouring + preconditioner | one-off setup for the adjoint | — | ~13:45–14:15 |
| 4. drag adjoint | GMRES to 1e-6, at most 6,000 iterations | **F3:** drag solve converges | early read ~14:15–14:45; verdict **~15:30–16:45** |
| 5. lift adjoint | same, for lift | (informative) | ~17:30–18:45 |
| 6. gradient map | sensitivities → the car's 720 shape numbers (`grad.json`) | — | minutes |
| 7. **fd_check** | move the surface along the gradient (±a, ±a/2), re-score the 4 cars (3,000 iterations each) | right sign and 0.5 ≤ measured/predicted ≤ 2 at both step sizes | **~19:00–20:15** |

Cost if everything runs: **≈ 27 USD**.

### What protects it (spot interruptions; DECISIONS Z7, Z12, Z13)

- **Saved as the run goes** (S3, `runs/<run>/ckpt/<case>/`):
  - after the score: the score's results and the DAFoam case;
  - after colouring: the renumbered case and its colouring;
  - after each adjoint function: that function's gradient and solver record, within 10 s;
  - after the gradient: the whole gradient, **before** fd_check.
- **At the 2-minute notice:** logs and any not-yet-stored small files are saved (14 s measured). Then the machine
  terminates.
- **`carhybrid/aws/autoresume.sh`** (running in this session):
  - checks every 30 s and launches the replacement on the notice itself;
  - order: r6a → r7a → r8a, cheapest zone first, at most 6 launches, never past the cost guard;
  - the new machine restores the newest checkpoint and continues.
- **Worst loss per interruption:**
  - the score (~40 min), or
  - the colouring (≤ 1 h), or
  - one adjoint solve (≤ ~2.5 h; a solve cannot be resumed half-way), or
  - fd_check (≤ ~1.5 h).
- **Restart time:** ~5–6 min from the notice to computing again: about a minute to launch and boot, ~3 min
  setup, then the checkpoint download.
- **Watching:** an hourly check (:55 GST) restarts the monitor if it stops, and fetches and commits the results at
  the end.
- **The weak point:** the monitor lives in this cloud session. If the session ends, the checkpoints stay in S3 and
  the run is resumed by hand (§9).

---

## 5. Outcomes of this run and what follows

```
3,000-iteration score
├── F2 FAILS ──────────── the flow is unsteady, not under-iterated
│                         -> stop (≈ 3 USD). No adjoint on an unsteady flow.
│                         -> OWNER DECIDES the approach before any more AWS (§7, decision D1)
└── F2 PASSES ─── adjoint ─┬── F3 MISSES (drag solve stalls)
                           │     -> fz_gmres: longer restart, then fuller preconditioner (pre-registered, Z3)
                           │        ├── converges -> fd_check on it, then the F3-pass branch
                           │        └── misses -> adjoint not usable as is: evolution without gradients;
                           │                      fixing the adjoint becomes its own investigation
                           └── F3 PASSES
                                 ├── fd_check FAILS -> report the ratios and curvature; a larger step separates
                                 │                     noise from error. No phase 2.
                                 └── fd_check PASSES -> THE CORE CLAIM HOLDS on the production mesh
                                                       -> fz_f0_1m -> rule Z4 -> phase 2 (§6)
```

| outcome | likelihood (judgement) | what it means | next | when | cost |
|---|---|---|---|---|---|
| F2 fails at 3,000 | plausible: the drag still oscillated at 1,000 rather than creeping | steady RANS + steady adjoint do not fit this car's flow | owner decision D1 | today ~13:10 | ~3 USD |
| F2 passes, F3 misses | possible | settled flow, but the solver is too weak | `fz_gmres` (2 runs at 2.12 M) | tomorrow ~midday | 17–35 USD |
| F2, F3 and fd_check pass | the hoped-for result | gradient right on the production mesh | `fz_f0_1m`, then phase 2 | 3–4 days | §6 |
| F3 passes, fd_check fails | possible (noise) | gradient converged but does not predict drag | report; no phase 2 | today evening | — |

The other session's free GitHub runs (`fz_long`: team 2,000 iterations at 2.12 M and 4,000 at 1.24 M; OL4, OL1 and
OS0 at 2,000) add F2-against-iterations curves at no AWS cost. Read them beside this run.

---

## 6. Everything after that (only on the F3 + fd_check pass branch)

Pre-registered (AWS_TESTS §5, DECISIONS Z4, Z8). One case at a time, one 64-vCPU machine.

| order | batch | cases | answers | rule that decides | time on r8a / r6a (estimate) | cost r8a / r6a |
|---|---|---|---|---|---|---|
| 1 | `fz_f0_1m` | team at 1.24 M + fd_check | can the cheaper mesh replace 2.12 M for gradients? | Z4: `mesh_compare.py`, cosine ≥ 0.9 **and** F1–F3 and fd_check on both meshes. Exit 0 → 1.24 M; exit 1 → 2.12 M | ~5 h / ~9 h | ~17 / ~9 USD |
| 2a | `fz_p2` (Z4 exit 1) or `fz_p2_m` (exit 0) | team on frame 1 (T3) | the gradient's direction is real, not mesh noise (cosine with frame 0) | informative (Z8) | 1 case: ~7.5 h / ~14 h | ~27 / ~13 USD |
| 2b | same batch | organic cars OS0, OS1, OL0, OL1, each + fd_check (T4, G3) | the adjoint works on organic shapes, not only the team car | `t4_verdict.py`: exit 0 = G3 passes, 1 = fails, 3 = run OL4, 2 = a result missing | 4 cases: ~30 h / ~55 h | ~105 / ~50 USD |
| 3 | `fz_org_OL4` | only if `t4_verdict.py` exits 3 | breaks a 3-of-4 tie | same | +7.5 h / +14 h | +27 / +13 USD |

- **Budget fit:**
  - after this run, about 70–95 USD is left;
  - phase 2 at 2.12 M fits only on **r6a** (~70–85 USD with `fz_f0_1m`), not on r8a (~150 USD);
  - so phase 2 waits for r6a capacity: the monitor already tries r6a first.
- **Elapsed time:** about 3–4 days back to back on r6a; longer if r6a capacity is short.
- **What G3 decides:**
  - pass → the memetic architectures (B, C, D in `carhybrid/ARCHITECTURES.md`) stay in the bake-off;
  - fail → gradients only to polish finished near-team cars (architecture A).

### Not AWS, and waiting on someone else

- **The adjoint loop, the evolution campaigns** (gA0, gAL, gA3, gA4, gAr, gAb, gAf), **the R campaign and the
  bake-off** all build new cars. They wait until the geometry engine (`car/`, `search/`, `cfd/`, owned by someone
  else) builds legal cars again. Dispatch is paused (`carhybrid/DISPATCH_PAUSED`).
- **The evolution's noise prior** (`evolve.NOISE_PRIOR_S`, 0.69 ms) is below the 1.32 ms now measured. It is the
  owner's call, best made after re-measuring noise at the new iteration count.

---

## 7. Decisions the owner needs to make

| # | decision | when | recommendation |
|---|---|---|---|
| D1 | ~~the approach for an unsteady flow~~ **decided (Z16): F2 failed at 3,000 (1.36 mN, oscillating). From now on the mean-flow adjoint: 3,000 iterations (or fewer if steady), means over 1,500–3,000, F2m reported, not a gate.** Options were: Options: average over a longer window; a time-accurate (unsteady) solve and adjoint; review F2's threshold, before seeing adjoint results; or no adjoint and evolution without gradients | at ~13:10 if F2 fails | decide before any further AWS spend |
| D2 | ~~3,000 iterations as the standard score for every remaining case~~ | **decided (Z15):** every remaining case and its fd_check scores use up to 3,000 iterations, stopping earlier once the last 500 iterations' drag passes F2's test (from iteration 1,000) | the running `fz_f0_2m_i3k` keeps its plain 3,000 |
| D3 | re-measure noise (fz_noise) at the new iteration count | before trusting fd_check on organic cars | yes, on GitHub (free) |
| D4 | **decided (Z17): meshing stays single-core for now; fd_check keeps fresh meshes; fz_gmres reuses fz_f0_2m_mf's mesh, mean flow and colouring.** Was: parallel meshing (21 min → ~3–5 min per score). It changes the mesh compared with earlier scores and is untested here | any time | test it on its own, not inside a gate run |
| D5 | quota increase requests (us-east-2 spot, us-east-1 on-demand) for parallel machines; the cost guard must then cover those regions | any time | worth requesting: free, and AWS can take days |
| D7 | ~~ILU fill level~~ | **decided (Z18): fill level 2 for every mean-flow adjoint, set live on the running case** | — |
| D6 | 256 GB machines (m7a / m6a) as a last fallback | now | drop them for 2.12 M cases: ~253 GB predicted |

---

## 8. Infrastructure changes made on 2026-12-01 (all in the harness, none in `car/`, `search/`, `cfd/`)

| change | why | tested |
|---|---|---|
| gradient stored before fd_check (Z12) | an interruption in fd_check used to recompute the whole gradient | local, real harness with stubbed CFD |
| score and colouring checkpoints (Z12) | a resume skipped nothing before | same |
| per-adjoint-function checkpoint in `patch_daf.py` D3 (Z13) | an interruption in the lift solve used to redo the drag solve | patched loop with a fake DAFoam; harness end to end |
| `autoresume.sh` (Z12, Z13) | the 30 Nov interruption sat unnoticed for 11 h | logic with a fake `aws` |
| `SCORE_ITERS`, `f2_required`, F2 spread by iterations (Z14) | owner: 3,000 iterations; adjoint only on a settled flow | stubbed harness; merged with the other session's `iters` |
| `fz_f0_2m`, `fz_f0_1m`, `fz_f0_2m_i3k` batches (Z11, Z14) | the split and the new protocol | preflight: 89 tests and every dry-run package |

**Not yet seen on real AWS:** DAFoam reading a restored colouring file, and checkpoint upload times at 2.12 M.

---

## 9. How to watch, fetch and resume (from a clone with AWS credentials and `~/.config/carhybrid/aws.env`)

Status:

```bash
bash carhybrid/aws/status.sh fz_f0_2m_i3k_20261201T082752Z
```

Keep it going through interruptions:

```bash
REPACK=0 bash carhybrid/aws/autoresume.sh fz_f0_2m_i3k fz_f0_2m_i3k_20261201T082752Z
```

Results into `carhybrid/results/fz_f0_2m_i3k/`:

```bash
bash carhybrid/aws/fetch.sh fz_f0_2m_i3k_20261201T082752Z
```

Manual resume: skips finished work and restores the checkpoints.

```bash
RESUME=fz_f0_2m_i3k_20261201T082752Z TYPE=r6a.16xlarge,r7a.16xlarge,r8a.16xlarge WORKER=0 MAX_HOURS=20 bash carhybrid/aws/launch.sh fz_f0_2m_i3k
```

Spend so far:

```bash
aws s3 cp s3://carhybrid-dafoam-3aade72a/costguard/ledger.json -
```

`aws.env` holds `REGION=us-east-1`, `BUCKET=COSTGUARD_BUCKET=carhybrid-dafoam-3aade72a`,
`PROFILE_NAME=carhybrid-dafoam`, `SG_ID=sg-079bc5090af9e2487` and a default `SUBNET_ID`. No secrets.

---

## 10. Deferred (owner 2026-12-01): a time-averaged UNSTEADY flow fed to the steady adjoint

Not built now; recorded so it is not lost.

**What it is.** The industrial route, e.g. Audi, SAE 2016-01-1615:
- Solve the flow time-accurately (unsteady RANS, `pimpleFoam`, or DES), so the oscillation is resolved in real
  time instead of being an artefact of steady iterations.
- Average the fields over many cycles.
- Feed the averaged state to the same steady adjoint we use now. It does **not** demand that the adjoint reach
  1e-6: fd_check judges the gradient.
- Usually with frozen turbulence (the eddy viscosity is held fixed in the adjoint).

**Extra compute** (estimate; no unsteady run of this car exists):
- Time step ~1e-5 s for 2.12 M cells with near-wall cells this small, and 3–5 inner iterations per step.
- An average over ~20 car lengths: 0.2 s at 20 m/s.
- That is ~20,000 steps, ≈ 60,000–100,000 steady-iteration equivalents against today's 3,000: **20–35× the flow
  solve**.
- **~5–10 extra hours per case on 64 cores: ~18–35 USD on r8a, ~8–15 USD on r6a.** The adjoint itself costs the same
  as now.
- Phase 2 (5 cases) would add 25–50 h.

**When to build it:**
- if the mean-flow adjoint (Z16) gives gradients that fail fd_check;
- or if the steady solver's averaged flow is suspected not to represent the real time-averaged flow (it is a steady
  solver's oscillation, not a resolved unsteady flow).

**What it needs:**
- an unsteady solver setup in the frozen pipeline: a harness patch like MF1–MF3;
- a time step and averaging-window study on the team car;
- a decision on frozen versus linearised turbulence;
- a budget well beyond the current cap.
