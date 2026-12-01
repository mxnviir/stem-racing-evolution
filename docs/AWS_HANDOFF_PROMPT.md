# Handoff: the AWS adjoint test campaign (state at 2026-12-01 21:45 GST)

You are taking over the AWS test campaign of a STEM Racing car optimiser. Two agents before you ran it. The owner
changed the AWS access key, so you start with a fresh environment. Read this whole file first, then the documents in
§3. **All times you give the owner are in Gulf Standard Time (GST = UTC+4).** AWS logs are in UTC.

## 1. How to work with the owner (read this twice)

**Do not be a yes-man.** The owner wants a critical colleague, not an agreeable one.

- **If the owner proposes something the evidence argues against, say so plainly, with the numbers, before doing it.**
  Examples from today:
  - Fill level 2 "because memory allows": it fit, at 416 GB of 494, and then broke down.
  - Averaging only the last 8–10 oscillation cycles: the data showed no gain and more noise.
- **Ask before every critical decision. Do not decide these alone:**
  - anything that costs money (every launch; give the spend so far, the estimate and the hours);
  - any gate, threshold or pre-registered rule; record a change in `docs/DECISIONS.md` **before** the result it
    affects;
  - a change of protocol (iterations, mean-flow settings, solver settings, meshing);
  - stopping or deleting anything (instances, volumes, anything in S3);
  - live edits on a running instance.
- **When you ask:** give your recommendation first, one or two alternatives, and what each costs and decides. Keep it
  short.
- **Never** present a hypothesis as a finding. Say what you measured, how, and what is still unverified.
  - Several of today's explanations were wrong at first: the "80-minute" score estimate, and "the breakdown does not
    depend on the fill level".
  - Check before you claim.
- **Do the obvious infrastructure work yourself:** a harness bug, a missing package, a merge. Report it afterwards.
- **Report promptly and plainly** when something fails. The owner asked to be told at once if a run fails the same
  way as before.

## 2. Hard rules (unchanged from `docs/AWS_DEPLOY_PROMPT.md` and `docs/AWS_CHECKUP_PROMPT.md`)

1. **Never modify `car/`, `search/` or `cfd/`.** The geometry engine belongs to another person. Never rebuild a
   fixture (`carhybrid/fixtures/*.tgz`, frozen at commit `011b7d9`).
2. **Never change a gate or threshold to make a test pass:**
   - F1 ≤ 2 %;
   - F2 / F2m ≤ 0.10 mN;
   - F3: GMRES to 1e-6 relative within 6,000 iterations;
   - fd_check: right sign and 0.5 ≤ measured / predicted ≤ 2;
   - Z4's cosine ≥ 0.9;
   - the T4 verdict.

   A failed gate is a result.
3. **Infrastructure is yours to fix, in the harness only:** `carhybrid/aws/*`, `carhybrid/cloud/*`,
   `carhybrid/fine_adjoint.sh`, `carhybrid/fd_check.*`, `carhybrid/patch_daf.py`, `carhybrid/request.json`,
   `audit/run_case.py`. Frozen-code changes go through `patch_daf.py` patches, and any new harness file must be added
   to `launch.sh`'s HARNESS list. Test locally (the stubbed-harness approach in §7), commit and push with the reason.
4. **Money:** a 120 USD cap (DECISIONS Z9). The cost-guard Lambda terminates everything above it and writes
   `costguard/STOP`. Ask before every launch. Never leave an instance idle.
5. **Git:**
   - Push only to `claude/focused-turing-sk9uhe`; no pull requests.
   - **Another Claude session pushes to the same branch** (meshing tests, `fz_long`, `fz_mesh`), so always
     `git fetch` + merge before pushing.
   - Conflicts so far: `audit/run_case.py`, and DECISIONS row numbers. Take the next free Z number.
6. **No secrets in the repository.** Keep the owner's personal details private.

## 3. Read these first

| file | what it holds |
|---|---|
| `docs/AWS_PLAN.md` | the plan, decision tree, ETAs and costs, the owner's decisions D1–D7, §10 the deferred unsteady route |
| `docs/AWS_RESULTS.md` | every run's numbers (§1 the 30 Nov interruption; §2b, 2c, 2d today's runs; §4 the fz_noise analysis) |
| `docs/DECISIONS.md` rows **Z1–Z23** | every rule and decision, with reasons; Z10–Z23 are from 1 Dec |
| `docs/AWS_TESTS.md` | the tests, gates and decision table §5 |
| `carhybrid/aws/README.md` §3 | status, fetch, resume, safety stops |
| `carhybrid/ARCHITECTURES.md` | how evolution and the adjoint are meant to combine (A–E) |

## 4. Where things stand

**The question:** is the adjoint (DAFoam) drag gradient right and usable on the production mesh (2.12 M cells)?
**Today's answer: not yet; the adjoint does not converge.**

Measured on 2026-12-01 (details: `docs/AWS_RESULTS.md` §2b–2d, DECISIONS Z14–Z22):

1. **The steady flow never settles.**
   - F2 failed at 1,000 and at 3,000 iterations (1.36–4.6 mN against 0.10).
   - The drag oscillates: ~61-iteration period, SD 3 mN, range 222–239 mN.
   - Means over 1,000 iterations agree to 0.06 mN.
2. **The owner chose the mean-flow adjoint** (Z16): 3,000 iterations, fields averaged over 1,500–3,000
   (`fieldAverage`), DAFoam started from the means with 1 primal iteration. F2m, whether the window's two halves agree
   within 0.10 mN, is reported but not a gate. Measured: 0.28 mN.
3. **F3 fails at every ILU fill level** (Z21, Z22):

   | fill | drag adjoint | lift adjoint |
   |---|---|---|
   | 2 | breakdown (PETSc −5) at iteration 200 | breakdown at 200 |
   | 1 | breakdown at 200 (−1.5 %) | breakdown at 400 (−13.6 %) |
   | 0 | no breakdown, but stagnates: 6,000 iterations, −2.1 % | −3.7 % |

   - Interpretation: fill ≥ 1 is numerically unstable on this system; fill 0 is stable but the system is nearly
     singular.
   - The gradients are not usable.
4. **F1 fails at +2.49 %** in mean-flow mode: DAFoam 236.46 mN against the window mean 230.72 mN. The likely cause is
   DAFoam's one primal iteration moving the averaged state, plus drag(mean flow) ≠ mean drag. Unverified.
5. **Not done yet:**
   - fd_check (never ran on a usable gradient);
   - the 1.24 M case and rule Z4;
   - phase 2 (second frame, organic cars, G3).
6. **Spend: ~31 USD** of the 120 USD cap (ledger at `s3://carhybrid-dafoam-3aade72a/costguard/ledger.json`).
   No instance is running. All scheduled checks are disabled.
7. **AWS blocked the account at 21:40 GST:** `RunInstances` returned "This account is currently blocked and not
   recognized as a valid account". The owner has since changed the key.
   - **A dry run still says "would have succeeded" while blocked.** Dry runs check permissions, not the account's
     standing.
   - Only a real launch shows whether the block is gone, so ask before the first one.

**The other session's work** (not yours, but read it):
- `fz_long`: longer scores on GitHub.
- `fz_mesh`: a parallel versus single-core snappyHexMesh test. Results are in `carhybrid/results/fz_mesh/` (GitHub run
  46624325824) and the pre-registered criteria are in DECISIONS Z20. I did not see an analysis yet.
- **Meshing stays single-core on AWS** unless the owner decides otherwise (Z17).

## 5. What to do, in order

1. **Set up access** (§6) and check it: `aws sts get-caller-identity`; `aws s3 ls s3://carhybrid-dafoam-3aade72a/`;
   no running instances; the cost guard is alive (its ledger updates every 10 min).
2. **Ask the owner whether the account block is resolved.** Then run the ready diagnostic, **only with their go-ahead**.
   - What it is: batch `fz_diag_snap` (DECISIONS Z23): the steady adjoint on the **un-averaged** 2.12 M snapshot.
   - Seed: fz_f0_2m's checkpoints, i.e. the state, DAFoam case and colouring, so no score and no colouring.
   - Settings: ILU fill 0, drag only, at most 2,000 GMRES iterations.
   - Cost: ~45 min, ~3 USD on r8a.
   - Launch:

     ```bash
     TYPE=r8a.16xlarge,r7a.16xlarge,r6a.16xlarge WORKER=0 STOP_ON_FAIL=0 MAX_HOURS=4 bash carhybrid/aws/launch.sh fz_diag_snap
     ```

   - Watch it with SSM (§7) and report the residual trend: drop per 100 iterations, against ~20 % per 100 needed.
   - Fill 0 on the averaged flow managed −2 % in 200 iterations, then ~0 %.
3. **Decide with the owner, from the diagnostic.** Give a recommendation, not a menu.
   - **If the snapshot also stagnates:** the steady adjoint does not work for this car's flow, whatever state it is
     given. The options:
     - the time-averaged **unsteady** route (`docs/AWS_PLAN.md` §10; ~5–10 extra hours and 18–35 USD per case on r8a,
       several days to build; judged by fd_check, not F3);
     - drop the adjoint for now. Evolution guided by CMA-ES or the GP surrogate (`bo_model.MapGP`), with the adjoint
       at most a later mutation bias once a gradient passes fd_check. The owner likes this idea: gradients steer
       mutations, but are not the sole decider.
   - **If the snapshot converges:** the averaging is the problem. Investigate the mean-flow state, e.g. DAFoam's 1
     primal iteration, or the fields that are averaged.
   - **Push back** on more GMRES/ILU variants: fill 0–2 and both kinds of failure are measured. More solver tweaks
     are unlikely to turn −2 % into a million-fold drop. Say so if they are proposed.
4. **Small harness items found today, not yet done.** Do them when convenient and say so:
   - `instance_run.sh` prints "restoring … from $CK" when it actually restores from a seed (`$SRC`): cosmetic.
   - A case that stops after the score (F2_REQUIRED) does not save its flow state: checkpoint 1 is written only after
     make_case. That cost one re-run today.
   - `autoresume.sh` runs as a background job in the session, limited to 2 h. A run longer than that needs it
     restarted.
5. **Not now:** evolution campaigns and the adjoint loop. They need the geometry engine to build legal cars; dispatch
   is paused (`carhybrid/DISPATCH_PAUSED`), and that is the owner's call.

## 6. Access and configuration

- **AWS CLI:** `pip install awscli`. Credentials come from the environment (`AWS_ACCESS_KEY_ID`, …).
- **The `Key` user's permissions:**
  - group `Key`, with AdministratorAccess;
  - organisation SCPs restrict regions; us-east-1 works;
  - the IAM policy simulator shows false "explicitDeny"s because of those SCPs: trust real calls, not the simulator.
- **`~/.config/carhybrid/aws.env`** (no secrets) must contain:

  ```
  REGION=us-east-1
  BUCKET=carhybrid-dafoam-3aade72a
  COSTGUARD_BUCKET=carhybrid-dafoam-3aade72a
  PROFILE_NAME=carhybrid-dafoam
  SG_ID=sg-079bc5090af9e2487
  SUBNET_ID=subnet-0b14874276769af49
  ```

  That subnet is us-east-1a, where r8a had capacity. The default subnets for the other zones come from
  `aws ec2 describe-subnets --filters Name=default-for-az,Values=true`.
- **Capacity and quota:**
  - The spot quota is 64 vCPU, in us-east-1 only (5–8 elsewhere); on-demand is 16 vCPU.
  - r6a and r7a often have no spot capacity. r8a.16xlarge (64 cores, 512 GB, ~3.5 USD/h in 1a) has started every
    time.
  - 256 GB machines are not safe for 2.12 M adjoints: 388–416 GB was measured.

## 7. Tools built on 2026-12-01 (all in the repository)

- **Checkpoints and resume** (Z12, Z13):
  - `ckpt_l1` = the score and the DAFoam case;
  - `ckpt_l2` = the renumbered case and the colouring;
  - `dafoam_done_<f>` = each finished adjoint function.
  - All go to `s3://…/runs/<run>/ckpt/<case>/`. `RESUME=<run>` restores them.
  - `seed_ckpt` (Z17) starts a case from another run's checkpoints, for the same car, mesh and frame.
- **`carhybrid/aws/autoresume.sh <batch> <run>`:** relaunches on a spot notice. Run it in the background with the
  maximum timeout.
- **Live view without touching a run:** AWS SSM `send-command` (`AWS-RunShellScript`) on the instance. The instance
  profile has AmazonSSMManagedInstanceCore. Useful files:
  - the force history of the running score:
    `/opt/ch/repo/adj/part2-simulation/cfd_case_template/runs/run_*/postProcessing/forces/0/force.dat`;
  - DAFoam's log: `/opt/ch/tmp/fine_adjoint/dafoam.out`, with the lines "ILU PC Fill Level", "Main iteration … KSP
    Residual norm" and "DAFOAM adjoint D/L: {…}".
- **Case keys** (`request.json`), each with its DECISIONS row:

  | key | DECISIONS |
  |---|---|
  | `score_iters` | Z14 |
  | `stop_when_steady` | Z15 |
  | `meanflow_start` | Z16 |
  | `daf_primal_iters` | — |
  | `pc_fill` | Z18 |
  | `funcs` | — |
  | `gmres_iters` | — |
  | `f2_required` | Z14 |
  | `seed_ckpt` | Z17 |
  | `fd_only_if_f3` | Z21 |

- **Testing harness changes without AWS:**
  - unpack a dry-run package (`DRY_RUN=1 KEEP_DRY=<dir> bash carhybrid/aws/launch.sh <batch>`);
  - run `carhybrid/aws/instance_run.sh` with `SKIP_SETUP=1 STORE=file://<dir> CLOUD=local NO_POWEROFF=1 WORKER=0`,
    stubbing the score, make_case, DAFoam and fd_check;
  - preflight: `python carhybrid/aws/plan.py preflight` (89 tests). Run it before every push.

## 8. First message to the owner

After §5.1, tell the owner in a few lines:
- what you verified (access, nothing running, spend, whether the guard is alive);
- that the diagnostic is ready, with its cost;
- the one question you need answered: is the AWS account block resolved, and may you launch the ~3 USD diagnostic?
