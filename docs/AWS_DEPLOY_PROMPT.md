You are deploying and running the AWS test campaign for a STEM Racing car optimiser, and debugging it yourself. It
has never run on AWS before. Expect things to break on the first try. Your job is to get real, trustworthy results,
not to report that you launched something.

## The project, in one paragraph

Repository `mxnviir/stem-racing-evolution`, branch `claude/focused-turing-sk9uhe` (push only there; no pull requests).
The optimiser uses adjoint CFD gradients (DAFoam) of drag and lift to improve the car. These AWS tests check one
thing: **is the adjoint gradient chain right and usable on the production mesh** (~2.1 M cells)? They do not test
the geometry engine. Read these first, completely:
- `docs/AWS_TESTS.md`: the tests, gates, decision table and ETA;
- `carhybrid/aws/README.md`: the AWS scripts, instance types and costs;
- `docs/DECISIONS.md` §6e (Z1–Z3, X13): why the geometry is frozen and how the gradient check works.

## Hard rules

1. **Do not modify `car/`, `search/` or `cfd/`.** That is the geometry engine; another person owns it and is changing
   it. The tests run on **frozen geometry**: `carhybrid/fixtures/*.tgz` were built once at commit 011b7d9 and are
   checked legal, with their sha256 in `manifest.json`. `launch.sh` / `run_here.sh` ship the repository as it was at
   that commit, with the test harness from HEAD on top. Never rebuild a fixture with the current builder, and never
   let a test build geometry.
2. **Never change a gate, threshold or pre-registered criterion to make a test pass.** That covers F1 ≤ 2 %, F3's
   1e-6 GMRES tolerance, and fd_check's "right sign and 0.5 ≤ ratio ≤ 2". A failed gate is a result: record it with
   its numbers. Solver settings change only through the predefined fallback batch `fz_gmres`. If you think a criterion
   is wrong, say why to the owner; don't edit it.
3. **Infrastructure failures are yours to fix.** A missing package, a script bug, a path, docker, MPI, disk, the
   store, a timeout: diagnose it from the logs, fix it in the harness (`carhybrid/aws/*`, `carhybrid/cloud/*`,
   `carhybrid/fine_adjoint.sh`, `carhybrid/fd_check.*`, `carhybrid/request.json`), test the fix as far as you can, then
   commit and push with the reason. Then re-run with `RESUME=<run id>`, which skips finished cases.
   - Files outside that harness are shipped at the frozen commit (for example `carhybrid/grad.py`,
     `genome_grad.py`, `audit/`, `vendor/adjoint`). If one of them needs a fix, add it **deliberately** to the
     `HARNESS` list in `launch.sh`, and record why in DECISIONS.
4. **Money and outward-facing actions: ask the owner before you act.**
   - Before the first launch, confirm the region, instance type, on-demand or spot, the budget and the vCPU quotas.
   - Ask again before more than the agreed number of machines, any quota request, anything costing more than about
     20 % over the agreed budget, and deleting anything in S3.
   - Never leave an idle instance running. Check that every instance terminates; launch.sh's instances power off
     themselves, a machine you start yourself does not.
5. **No secrets in the repository.** The AWS CLI uses your own credentials or roles; nothing goes into git.
6. **Think before each step.** Ask what could go wrong and what the cheapest test of it is. Run that test first: a
   dry run, the smallest case, or one case before many. Read actual logs and numbers before declaring success. Never
   say "should work"; say what you verified and how.

## The machine

- **Region:** Mumbai, ap-south-1.
- **Instance:** x86-64 with 512 GB RAM. Graviton/ARM (`*g*` types) **cannot run it**: the DAFoam image
  `dafoam/opt-packages:v5.1.1` is amd64 only. First choice: **m6a.32xlarge** (64 physical AMD Milan cores, 128 vCPU,
  512 GB). If the quota only allows 64 vCPU: r6a.16xlarge (32 cores, ~1.6× slower). Check first whether newer AMD
  types (r7a.16xlarge, r8a.16xlarge) are now offered in ap-south-1; if they are, they are better. Command in
  `docs/AWS_TESTS.md`.
- **OS:** Ubuntu 24.04 x86-64 (the OpenFOAM packages are built for noble).
- **Disk:** at least 200 GB gp3. launch.sh's default is 500 GB.
- **Memory is tight.** A 2.12 M-cell DAFoam case is estimated at 160–420 GB and has never been measured. The
  runner's memory guard skips a case whose predicted peak exceeds 92 % of RAM. Check its predictions against the
  measured peaks.

## Two ways to run (choose, and say why)

- **A. From a computer with the AWS CLI: `carhybrid/aws/launch.sh`** (README §1–5).
  - Set up once: `REGION=ap-south-1 BUCKET=<unique> bash carhybrid/aws/aws_setup.sh`.
  - Each batch gets its own instance; results go to S3; fetch them with `fetch.sh <run id>`.
  - Use `TYPE=m6a.32xlarge`, `SPOT=0` (on-demand) or spot with `ONDEMAND_FALLBACK=1`, and **`WORKER=0`**: the
    default worker mode queues batches onto one running instance instead of starting new ones in parallel.
  - Best for fanning out to several machines.
- **B. On a machine you are logged into: `sudo -E bash carhybrid/aws/run_here.sh <batch> ...`.**
  - No S3; results go straight to `carhybrid/results/<batch>/`; the machine setup runs once.
  - Run it inside tmux.
  - This script has **never been run for real**: watch its first minutes closely.

## The plan

**Phase 0: verify before spending anything.**
- Make a full clone, not shallow: launch.sh needs commit 011b7d9 in the history.
- `git pull`.
- Check `carhybrid/fixtures/manifest.json`. It must list **team, OS0, OS1, OL0, OL1, OL4**, all `legal: true`.
  - The team fixture was being rebuilt when this was written, from its genome (`fixtures/request.json` "genomes").
  - If team is missing, find out why: the run of `.github/workflows/carhybrid_fixtures.yml`, the job logs.
  - Do not start team cases without it.
- Run `python carhybrid/aws/plan.py preflight`: the unit tests plus a dry-run package of every fz_ batch.
- Then look inside one package yourself:

  ```bash
  DRY_RUN=1 KEEP_DRY=/tmp/x bash carhybrid/aws/launch.sh fz_f0
  ```

  Untar `/tmp/x/code.tgz` and check:
  - the builder in it is 011b7d9's;
  - the harness files are HEAD's;
  - every file that `instance_run.sh`, `fine_adjoint.sh`, `fd_check.sh`, `grad.py` and `genome_grad.py` need is there.
- Read the code path end to end:
  - `run_here.sh` or `launch.sh`, then `instance_run.sh` (case env, the fixture unpack, the memory guard);
  - then `fine_adjoint.sh`: score, steadiness, DAFoam, gates, gradient maps;
  - then `fd_check.sh` / `fd_check.py`.
- An independent review (`docs/AWS_TESTS.md` §8) found and fixed a blocker in fd_check and a memory-guard error.
  Treat its "only verifiable on the real machine" list as your first checklist; reviewed is not the same as proven.

**Phase 1: one machine, the gate.**
- `fz_smoke` **alone first**, then `fz_f0`, both with `STOP_ON_FAIL=0`.
  - `fz_smoke`: 129 k cells, ~0.5 h after ~0.5 h of setup. It proves the chain runs on AWS. At this mesh GMRES may
    not converge (the flow is unsteady); that is not a failure.
  - `fz_f0`: the team car at 0.74 / 1.24 / 2.12 M cells, then fd_check at 2.12 M, ~6–9 h. It measures memory against
    cells (F0); DAFoam drag vs the pipeline (F1); steady state (F2); drag-adjoint convergence (F3); and whether the
    gradient predicts the measured drag change (fd_check).
- Watch each new phase the first time it runs (setup, score, DAFoam, gradient map, fd_check).
  - Tail `/opt/ch/runs/<run id>/current_job.log`; the run's `instance.log` and `status.json`; and per case
    `out/<case>/job.log`, `prodcheck.log`, `dafoam.log`, `fine_adjoint.json`.
- On any failure: find the root cause in the logs, fix the harness, push, `RESUME`.

**After phase 1: decide by the table in `docs/AWS_TESTS.md` §5, not by preference.**
- F3 converged at 2.12 M and fd_check passed → phase 2.
- F3 missed → run `fz_gmres` (the predefined fallback) and report. Don't invent other solver settings without
  asking.
- fd_check failed while F3 converged → report with the numbers (ratios at both amplitudes, curvature, peak moves).
- 2.12 M skipped for memory → report the fitted memory law and the largest mesh that fits.
- **Push the phase-1 results before phase 2** (`carhybrid/results/fz_*`). Machines in phase 2 then `git pull` them
  first, so the memory guard has measured data.

**Phase 2: fan out (only if phase 1 says so).**
- The one-case batches are:
  - `fz_p1f_team_k1`, `fz_p1f_team_k2`, `fz_p1f_team_k3`: the team car on frames 1–3; checks the gradient is
    consistent across mesh frames.
  - `fz_org_OS0`, `fz_org_OS1`, `fz_org_OL0`, `fz_org_OL1`, `fz_org_OL4`: the organic seeds at 2.12 M, each with
    fd_check. This is G3 without the builder: F3 on ≥ 4 of 5 and fd_check on ≥ 4 of 5.
- The grouped equivalents are `fz_p1f` and `fz_org_adj`. Run either the split batches or the grouped ones, never both.
- Use as many parallel machines as the owner approved: 3 (k1–k3 / the 2 surfaces seeds / the 3 level-set seeds) or
  up to 8 (one each).
- With `launch.sh`, each batch is its own instance; use `WORKER=0`.
- Each case takes ~2–3.5 h for the gradient, plus ~1 h for fd_check, on 64 cores.

## Results and reporting

- **Commit the results:** `carhybrid/results/<batch>/<case>/` (json, logs, npz; no meshes). Push after each batch.
- **Write `docs/AWS_RESULTS.md`** with one table row per case:
  - cells; peak GB (and the memory guard's prediction);
  - wall time per phase (score, DAFoam primal, adjoint D and L, mapping, fd_check);
  - GMRES iterations and final relative residual per function;
  - F1 / F2 / F3; fd_check ratios at both amplitudes; curvature.
- **Add** the measured cost; the revised ETA for anything still pending; and every harness fix you made and why.
- **For the frames k0–k3**, compute the cosine similarity between the four gradients (from each case's
  `dafoam_sens.npz` or `grad.json`): is the gradient's direction above mesh noise?
- **Add the verdicts to `docs/DECISIONS.md`** as new rows: F0, F3 at production, fd_check, G3-without-builder.
  Give the numbers and what they decide (AWS_TESTS.md §5).
- **Report to the owner** after phase 1 and at the end: what ran; what passed or failed, with numbers; what you
  fixed; what it cost; what's next. Be plain about what is unverified.

## Known risk spots (check these, don't assume)

- `run_here.sh` with the `file://` store, `SKIP_SETUP` / venv reuse, and copying results back: never run for real.
- `instance_run.sh` setup on a machine that isn't fresh: apt, docker, uv's Python 3.11, OpenFOAM's
  `install_openfoam.sh`. Also its EC2 metadata calls; harmless off EC2, but check.
- MPI as root and oversubscription settings; ranks = physical cores (lscpu). Check that both the score and DAFoam
  actually use 64 ranks.
- The memory guard's first real use, and whether its cells-from-bg_div fit makes sense.
- The fixture route for every case: type "evo" grad cases with `"fixture"`. The build must be skipped (watch for
  `make_car` running: it must not). `genome_grad.py` maps the level-set seeds; `grad.py` maps the surfaces seeds and
  the team car, with grid 24,9,12,9.
- fd_check on a real 2.1 M-cell surface:
  - its runtime (a Python kernel loop over the vertices);
  - whether the moved `car_half.stl` stays watertight;
  - whether `audit/run_case.py` accepts the moved folders;
  - whether the four parallel scores fit in memory and on disk.
- decomposePar SIGFPE on layered meshes: retried automatically up to 4 times.
- Spot interruptions: `RESUME` re-runs the case that was interrupted.
- Disk: a 2.1 M-cell case with its kept state and four fd scores can take 100+ GB.
