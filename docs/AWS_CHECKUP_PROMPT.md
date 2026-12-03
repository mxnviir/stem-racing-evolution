You are taking over the AWS test campaign of a STEM Racing car optimiser with no earlier context. A previous agent
launched it and is gone. **Your first job is to find out what happened to the run `fz_f0`. Then work out what is
left, and do it, or set it up for the owner's approval.** Think and troubleshoot yourself; don't assume anything ran
as planned. Report what you verified and how, never "should be fine".

## The project in one paragraph

Repository `mxnviir/stem-racing-evolution`, branch `claude/focused-turing-sk9uhe`. Push only to that branch; open no
pull requests. The optimiser improves the car with adjoint CFD gradients (DAFoam) of drag and lift.

The AWS tests answer one question: **is the adjoint gradient right and usable on the production mesh?** They run on
**frozen geometry**:
- `carhybrid/fixtures/*.tgz` were built once at commit `011b7d9` and checked legal; their sha256 is in
  `manifest.json`.
- `launch.sh` ships the repository as it was at that commit, plus the test harness from HEAD.
- The tests never build geometry.

Before anything else, read:
- `docs/AWS_TESTS.md`: the tests, gates, decision table §5, ETA, and the phase-2 cut (Z8);
- `carhybrid/aws/README.md` §3: status, fetch, resume, worker mode, safety stops;
- `docs/AWS_DEPLOY_PROMPT.md`: the previous agent's brief. Its hard rules apply to you too.
- `docs/AWS_DEPLOY_Z4.md`: the mesh rule Z4 that decides phase 2;
- `docs/DECISIONS.md` rows Z1–Z9.

## Hard rules (short version; the full list is in AWS_DEPLOY_PROMPT.md)

1. **Never modify `car/`, `search/` or `cfd/`.** That is the geometry engine; another person owns it. Never rebuild a
   fixture.
2. **Never change a gate, threshold or pre-registered rule to make a test pass.** That covers F1 ≤ 2 %, F3's 1e-6
   GMRES tolerance, fd_check's "right sign and 0.5 ≤ ratio ≤ 2", Z4's cosine ≥ 0.9, and the T4 verdict. A failed gate
   is a result: record it with its numbers.
3. **Infrastructure failures are yours to fix,** in the harness only: `carhybrid/aws/*`, `carhybrid/cloud/*`,
   `fine_adjoint.sh`, `fd_check.*`, `request.json`. Fix the root cause, test what you can, then commit and push with
   the reason. Resume with `RESUME=<run id>`.
4. **Money: ask the owner before you launch anything.** There is a 120 USD spend cap (DECISIONS Z9): a cost-guard
   Lambda terminates everything and writes `costguard/STOP` above it. Before any launch, tell the owner:
   - the spend so far,
   - what you want to run,
   - its estimated hours and cost.

   Never leave an instance running idle. Delete nothing in S3 without asking.
5. **No secrets in the repository.** The user's personal details stay private.

## Where things are

- **AWS:** region **us-east-1**. The spot quota allows one 64-vCPU machine at a time: **r6a.16xlarge spot**, 32
  physical cores, 512 GB.
- **Configuration:** `~/.config/carhybrid/aws.env` on the computer the previous agent launched from. It holds
  `BUCKET`, `REGION` and `COSTGUARD_BUCKET`.
  - If you are not on that computer, or have no AWS CLI credentials, **stop and ask the owner for access.** Don't
    guess bucket names.
- **Results in S3:** `s3://$BUCKET/runs/<run_id>/`. Each run holds:
  - `status.json`, `instance.log`, `current_job.log`;
  - `out/<case>/` for each finished case;
  - `interrupted/<time>/<case>/` if spot reclaimed the machine;
  - `DONE` when the run ended normally.
- **Runs:**
  - `fz_smoke_20261130T171232Z`: finished, fetched and committed.
    - Results are in `carhybrid/results/fz_smoke/`.
    - F1 and F2 passed. F3 missed at the 6,000-iteration GMRES cap, which was expected on this coarse mesh.
    - DAFoam peaked at 34 GB at 130 k cells.
  - `fz_f0_20261130T175750Z`: queued onto the same worker instance, which took it at **2026-11-30 18:14 UTC**.
    - It is the team car at 0.74 M, 1.24 M and 2.12 M cells, plus fd_check at 1.24 M and 2.12 M.
    - Expected 12–16 h on this machine; worst case 30–35 h.
    - That instance's hard stop was 36 h after 17:22 UTC, i.e. **2026-12-02 05:22 UTC**. The hard stop alone does
      not explain an instance missing after ~12 h.
    - **Nothing from fz_f0 is in git yet.**

## Step 1: what happened to fz_f0

The owner can no longer see the instance, about 12 h after fz_f0 started. Find out which of these it was, with
evidence:

| Cause | How to tell |
|---|---|
| **The batch stopped on a failed gate.** This is likely if fz_f0 was launched without `STOP_ON_FAIL=0`: F3 may miss at 0.74 M as it did in smoke. The worker then idles 30 min and powers off. | `status.json` per-case exits and gates; `instance.log`; `DONE` |
| **It finished**, e.g. faster than estimated, or the memory guard skipped 2.12 M. | `DONE`; `out/*/fine_adjoint.json`; `out/*/skipped.json` |
| **Spot interruption.** | `interrupted/` in the run's S3 prefix; status "interrupted: spot …" |
| **Cost guard tripped.** | `aws s3 ls s3://$COSTGUARD_BUCKET/costguard/`: is there a STOP file? Also the Lambda's ledger and CloudWatch logs |
| **A crash or harness bug.** | the last lines of `instance.log` and `current_job.log`; the case's `job.log`, `dafoam.log`, `prodcheck.log` |
| **Something else: the instance is still running** (wrong region or console filter). | `aws ec2 describe-instances --region us-east-1 --filters Name=tag-key,Values=carhybrid-run`, and ap-south-1 too |

Commands, run from a full clone (not shallow) after `git pull`:

```bash
bash carhybrid/aws/status.sh fz_f0_20261130T175750Z
```

```bash
TAIL=200 bash carhybrid/aws/status.sh fz_f0_20261130T175750Z
```

```bash
bash carhybrid/aws/fetch.sh fz_f0_20261130T175750Z
```

`fetch.sh` puts the results in `carhybrid/results/fz_f0/` and the logs in `_aws/<run id>/`. Commit and push whatever
finished, even partial results.

Also check:
- **Is anything still costing money?** Running instances, and kept EBS volumes; the cost guard keeps disks on purpose
  when it trips.
- **The real spend so far.** Compare the guard's ledger with Cost Explorer.

## Step 2: decide what is left, by the rules

Per fz_f0 case, record:
- cells and peak GB, against the memory guard's prediction;
- wall time per phase;
- GMRES iterations and final residual for drag and lift;
- F1, F2, F3;
- fd_check ratios at both step sizes, and the curvature.

Then:
- **A case is missing** (interrupted, crashed, or never ran because an earlier case stopped the batch): resume it with
  `RESUME=fz_f0_20261130T175750Z STOP_ON_FAIL=0 bash carhybrid/aws/launch.sh fz_f0`.
  - `RESUME` skips finished cases.
  - A case whose gradient exists but whose fd_check does not re-runs fd_check alone.
  - Ask the owner first, with the cost.
- **The 2.12 M case was skipped for memory:** report the fitted memory law and the largest mesh that fits. Smoke's
  34 GB at 130 k cells extrapolates to 280–480 GB at 2.12 M, against a 471 GB limit. Then follow `docs/AWS_TESTS.md`
  §5 for that case. Z4's comparison then exits 2, so don't improvise the next step; report it.
- **F3 missed at 2.12 M:** the predefined fallback is `fz_gmres`. Don't invent solver settings.
- **All of fz_f0 is done:**

  ```bash
  python carhybrid/mesh_compare.py carhybrid/results/fz_f0/fz_f0_team_bg12.889_k0 carhybrid/results/fz_f0/fz_f0_team_bg10.23_k0 carhybrid/results/fz_f0/mesh_compare.json
  ```

  - Exit 0: phase 2 is `fz_p2_m` (1.24 M).
  - Exit 1: phase 2 is `fz_p2` (2.12 M).
  - Exit 2: find out why from the logs, and report.

  Never run both.

**Phase 2 (DECISIONS Z8):** the team car on frame 1, plus organic seeds OS0, OS1, OL0 and OL1, each with fd_check.
- Afterwards, run `python carhybrid/aws/t4_verdict.py carhybrid/results/<batch>/*`:
  - exit 0: G3 passes;
  - exit 1: G3 fails;
  - exit 3: run `fz_org_OL4` (or `fz_org_OL4_m`) as well;
  - exit 2: a result is missing.
- Estimated time on this machine: about **16–27 h at 1.24 M**, or **26–43 h at 2.12 M**.
- At roughly 1–1.5 USD/h spot, check what is left under the 120 USD cap first. If it doesn't fit, tell the owner
  before you start, and propose what to drop or defer.

## Step 3: also outstanding (no AWS needed)

- **`carhybrid/results/fz_noise/` (GitHub run 46467214916) is in git but not analysed.**
  - It contains the 6 fixtures scored on frames 0–3 at 2.12 M (bg 12.889), plus the team car at 1.24 M.
  - Compute, per car, the frame-to-frame scatter of drag, lift and race time: SD, range, and the SE of a 2-frame mean.
  - Record it in DECISIONS as the G4 noise row, and in AWS_TESTS.
  - It is the yardstick for fd_check's measured drag changes: is the measured change well above the scatter?
  - It also gives frame 1 vs frame 0 for T3's cosine context.
- **Don't start evolution campaigns or the adjoint loop.** Both need the geometry engine to build legal cars; dispatch
  is paused (`carhybrid/DISPATCH_PAUSED`), and that is the owner's call.

## Report

**Write and push `docs/AWS_RESULTS.md`:** one table row per case:
- cells, peak GB and the predicted GB;
- phase times;
- GMRES iterations and residuals;
- F1, F2, F3;
- fd_check ratios and curvature.

Add the cost so far, what happened to the instance and why, every harness fix with its reason, and the revised ETA
and cost of what is left.

**Add verdict rows to `docs/DECISIONS.md`:** F0 (the memory law), F3 at production, fd_check, and Z4's outcome.

**Then tell the owner, plainly:**
- what happened to the instance;
- what finished, with numbers;
- what you fixed;
- what it cost;
- what is left, with hours and dollars;
- what you need them to approve.
