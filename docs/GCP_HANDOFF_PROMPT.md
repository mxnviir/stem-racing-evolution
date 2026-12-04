# Handoff: the adjoint test campaign moves to Google Cloud (state at 2026-12-04 20:00 GST)

You are taking over the cloud test campaign of a STEM Racing car optimiser. Until now it ran on AWS; **the owner
wants it to continue on Google Cloud (GCP), not AWS.** Read this whole file first, then every document in §3, before
you act. **All times you give the owner are in Gulf Standard Time (GST = UTC+4).** Cloud logs are in UTC.

## 1. How to work with the owner (unchanged from `docs/AWS_HANDOFF_PROMPT.md` §1; read it there too)

- **Be a critical colleague, not a yes-man.** If the owner proposes something the evidence argues against, say so
  plainly, with the numbers, before doing it.
- **Ask before every critical decision:** any launch or spend (give the spend so far, the cost and the hours); any
  gate, threshold or protocol change (record it in `docs/DECISIONS.md` *before* the result it affects); stopping or
  deleting anything; live edits on a running machine. Give your recommendation first, then one or two alternatives and
  what each costs.
- **Fix infrastructure problems yourself** (harness only, §2), test them, and tell the owner what and why.
- **Report what you measured and how; never present a guess as a result.** Mark estimates as estimates. Tell the owner
  at once when something fails.

## 2. Hard rules

1. **Never modify `car/`, `search/` or `cfd/`.** Never rebuild a fixture (`carhybrid/fixtures/*.tgz`, frozen at commit
   `011b7d9`).
2. **Never change a gate or threshold to make a test pass:** F1 ≤ 2 %; F2 / F2m ≤ 0.10 mN; F3: GMRES to 1e-6 relative
   within 6,000 iterations; fd_check: right sign and 0.5 ≤ measured / predicted ≤ 2; Z4's cosine ≥ 0.9; the T4
   verdict. A failed gate is a result.
3. **Infrastructure is yours, in the harness only:** `carhybrid/aws/*`, `carhybrid/cloud/*`, `carhybrid/fine_adjoint.sh`,
   `carhybrid/fd_check.*`, `carhybrid/patch_daf.py`, `carhybrid/request.json`, `audit/run_case.py`. Frozen-code changes
   go through `patch_daf.py` patches; a new harness file must be added to the launcher's HARNESS list. Test locally
   (stubbed harness, `docs/AWS_HANDOFF_PROMPT.md` §7), run `python carhybrid/aws/plan.py preflight`, commit, push.
4. **Money: the owner's instruction is that GCP must not charge them: free credits only.** See §5. No launch until
   you have verified, from the billing account itself, what credits exist, what they cover and when they expire, and a
   hard stop is in place that deletes every carhybrid machine before the credits run out. A GCP budget alone only
   sends alerts; it does not stop spending.
5. **Git:** push only to `claude/focused-turing-sk9uhe`; no pull requests. **Another Claude session pushes to the same
   branch: always `git fetch` and merge before you push.** Conflicts so far: `audit/run_case.py` and DECISIONS row
   numbers (take the next free Z number; Z26 is the last one at the time of writing).
6. **No secrets in the repository.** Keep the owner's personal details private (no name or e-mail in commits, logs or
   requests to outside services).

## 3. Read these first

| file | what it holds |
|---|---|
| `docs/AWS_HANDOFF_PROMPT.md` | the AWS campaign's state, rules, tools and the planned next step (`fz_diag_snap`) |
| `docs/AWS_PLAN.md` | the plan, decision tree, costs, the owner's decisions D1–D7, §10 the deferred unsteady route |
| `docs/AWS_RESULTS.md` | every AWS run's numbers |
| `docs/DECISIONS.md` rows **Z1–Z26** | every rule and decision, with reasons (Z24 parallel meshing, Z25 fz_long, Z26 `methods/`) |
| `docs/AWS_TESTS.md` | the tests, gates and decision table §5 |
| `carhybrid/cloud/README.md` | the multi-cloud design: one runner, one storage interface, per-cloud launchers |
| `carhybrid/cloud/gcp/gcp_setup.sh`, `carhybrid/cloud/gcp/launch.sh` | the GCP setup and launcher (never run for real) |
| `carhybrid/aws/instance_run.sh`, `carhybrid/aws/autoresume.sh` | the machine-side runner (shared by all clouds) and the AWS-only relauncher |
| `carhybrid/aws/README.md` §3 | status, fetch, resume, safety stops |
| `methods/README.md` | the optimisation methods and what blocks each |

## 4. Where things stand

**The question:** is the adjoint (DAFoam) drag gradient right and usable on the production mesh (2.12 M cells)?
**Answer so far: not yet; the steady adjoint does not converge at 2.12 M.**

1. **The steady flow never settles** (Z14–Z16, Z19, Z25). F2 fails on every production score at every length up to
   4,000 iterations, on the team car and the organic seeds; the drag oscillates (~61-iteration period, SD ~3 mN on the
   team car). Long means are stable (protocol score within frame noise of the long mean, Z25).
2. **The mean-flow adjoint (Z16) fails F3 at every ILU fill level** (Z21, Z22): fill 2 and 1 break down (PETSc −5),
   fill 0 stagnates (−2.1 % in 6,000 iterations). F1 fails at +2.49 % in mean-flow mode (cause unverified).
3. **Coarse gradients** (checked 2026-12-03; files under `carhybrid/results/`):
   - the only converged one is **P0, team car, 113,082 cells** (2.83e-2 → 2.80e-8, 1,753 iterations, PETSc 2). Its
     direction was confirmed on the production mesh by P1 (drag step along vs against: −29.6 ± 2.8 mN whole car,
     10.5 SE; beat both random steps; P1-D met), with a non-linear size (slope 1.42; +17.1 mN against +8.8 predicted).
   - **No gradient has ever converged on an organic or evolved car.** plumb3's level-set seed crashed in decomposePar;
     plumb4's level-set seed (65 k cells) stalled (0.75× in 6,000 iterations, F3 fail), and its dR/dXv ran out of
     memory; the team car stalled the same way at 65 k and 130 k cells. Evolution ran generation 0 only, no gradients.
   - DECISIONS O11 calls P0 "the production-mesh P0 adjoint"; DAFoam's log says 113,082 cells. The owner has been
     asked whether to correct the wording (not answered yet; do not edit O11 without a yes).
4. **Meshing:** parallel hierarchical snappyHexMesh passed Z20's pre-registered criteria on both cars, 2–2.7× faster
   (Z24). **Adopting it is the owner's decision** (Z20); until they decide, meshing stays single-core (Z17).
5. **Not done:** the `fz_diag_snap` diagnostic (Z23), fd_check on a usable gradient, the 1.24 M case and rule Z4,
   phase 2 (second frame, organic cars, G3). Evolution and the adjoint loop wait for the geometry engine (dispatch
   paused, `carhybrid/DISPATCH_PAUSED`).

### AWS: paused, do not launch there

- AWS flagged the account as compromised on 2026-12-01 at 21:40 GST: `RunInstances` and every Lambda call are refused.
  CloudTrail shows every call with the old key came from the agent's own cloud environment (160.79.106.x); the owner
  is filing a support case. **The owner moved the campaign to GCP; do not start AWS machines.**
- Nothing runs or bills on AWS (all 17 regions checked 2026-12-02). Spend: **31.00 USD** of the 120 USD cap (guard
  ledger). The cost-guard Lambda cannot run while the block lasts.
- **S3 reads still work** (checked 2026-12-04). The seed checkpoints for `fz_diag_snap` are there:
  `s3://carhybrid-dafoam-3aade72a/runs/fz_f0_2m_20261201T063221Z/ckpt/fz_f0_team_bg12.889_k0/ckpt_l1.tar` (458 MB) and
  `ckpt_l2.tar` (1.07 GB). Copying them to GCS costs AWS egress (~0.09 USD/GB, ~0.14 USD; an estimate): ask first.
- A Stockholm security group `sg-0d1d356572fb9b7c0` (no inbound) was created on 2026-12-01 for a later AWS move; it
  costs nothing.

## 5. Google Cloud: what is known, what is not

### Access: there is none yet

- `gcloud` is installed, but **this session had no Google credentials**: `CLOUDSDK_AUTH_ACCESS_TOKEN` holds a
  `proxy-…` placeholder that Google rejects ("invalid_token"), and the environment has no network secret for Google.
- Google's API tokens expire after an hour, so a fixed token does not work. The usual way for an unattended session
  is a **service-account key** (JSON) that `gcloud auth activate-service-account --key-file` reads. Ask the owner to
  provide one the way this environment's documentation describes (call `read_documentation` with topic
  `environment.secrets`; never ask for a key in the chat). Tell them which environment variable you will read, and
  that a key in an environment variable is readable by commands in every session on that environment.
- Roles the key needs (keep it minimal, on the one project): Compute Admin, Storage Admin, Service Account User,
  Service Usage Admin (to enable APIs), Billing Account Viewer on the billing account (to read credits), and whatever
  the cost stop in §5d needs (Pub/Sub, Cloud Run functions or Cloud Scheduler). Some newer Google organisations block
  service-account key creation by default (`iam.disableServiceAccountKeyCreation`); a personal project outside an
  organisation is not affected. If keys are blocked, ask the owner how they want to sign in.

### a. Can the account run 64-core / 512 GB or 256 GB machines? Check, do not assume

What Google documents for its **Free Trial** (verify against the current documentation and the account; this is from
memory, not checked here): at most **8 vCPUs running at once**, no GPUs, and **no quota increases** until the
account is upgraded to a paid ("full") account. If that holds, no machine large enough for these tests (2.12 M
adjoints measured 388–416 GB of RAM on AWS) can run on a free-trial account. Upgrading keeps the unused credits, but
after that **charges beyond the credits go to the owner's card**: tell the owner this plainly, with the numbers,
before they decide.

Check, in this order, and report each with how you read it:
1. the billing account's type (free trial or paid), its credits (amount left, expiry, which services and SKUs they
   cover: spot VMs, disks, network egress, Cloud Storage), from the Cloud Billing API or the owner's console;
2. quotas per region: `CPUS`, `PREEMPTIBLE_CPUS` (spot uses it where it is set), the machine family's own quota
   (`N2D_CPUS`, `C3D_CPUS`, `N2_CPUS`, `C4D_CPUS`, …), the global `CPUS_ALL_REGIONS`, `SSD_TOTAL_GB` /
   `DISKS_TOTAL_GB`, `IN_USE_ADDRESSES`: `gcloud compute regions describe <region>` and
   `gcloud compute project-info describe`;
3. which machine types exist in which zones (`gcloud compute machine-types list --filter=...`).

### b. Which machines

- **On GCP one vCPU is a hyperthread on almost every family** (half a physical core). A 64-vCPU machine has 32 cores.
  The runner defaults to one MPI rank per physical core (`instance_run.sh`), so a 64-vCPU GCP machine runs 32 ranks.
- RAM needed, measured on AWS: 2.12 M cells, the adjoint at ILU fill 0 peaked at **388 GB**, fill 1 at 402 GB, fill 2
  at 416.5 GB; a score alone ~10 GB. **256 GB machines are not safe for 2.12 M adjoints.** They may be enough for
  scores, the coarse smoke test and possibly the 1.24 M adjoint (a straight-line estimate from 388 GB gives ~230 GB at
  1.24 M: too close to call; measure first).
- 512 GB-class types to price and check (all hyperthreaded unless noted): `n2d-highmem-64` (64 vCPU, 512 GB, AMD),
  `n2-highmem-64` (512 GB, Intel), `n4-highmem-64`, `c4d-highmem-64` (~496 GB), `c3d-highmem-60` (480 GB: tight),
  `c3d-highmem-90` (708 GB), `m3-megamem-64` (976 GB). 256 GB: `n2d-highmem-32`, `n2-highmem-32`.
  The launcher's default list (`c3d-highmem-90,n2d-highmem-64,n2-highmem-64,m3-megamem-64`) has never been checked
  against quotas or prices.
- **Prices:** read live spot prices (Cloud Billing Catalog API, or the pricing pages) per region and pick the cheapest
  region and zone with capacity; report them. Spot prices on GCP change at most about once a month, unlike AWS.
- **Rank count changes the solver.** The seed checkpoint's colouring was built for 64 ranks
  (`daf/dRdWColoring_64.bin`); with another rank count DAFoam recomputes it (~37 min at 2.12 M on AWS) and the block
  preconditioner's subdomains differ, so GMRES convergence is not strictly comparable with the 64-rank AWS runs. For
  `fz_diag_snap` either run 64 ranks (on 64 vCPU that uses hyperthreads; a case field `np`) or accept the recompute.
  That is a protocol choice: ask the owner.

### c. Spot VMs and restarting on their own

What GCP does (verify in the current docs): a spot VM can be preempted at any time with **~30 s notice** (the
metadata key `instance/preempted` turns TRUE and an ACPI shutdown follows); there is no 24 h limit on spot VMs; the
launcher sets `--instance-termination-action=DELETE` and `--max-run-duration` as the hard stop.

What the harness does **not** do on GCP yet (build, test locally, then report):
1. **The preemption watch is AWS-only** (`instance_run.sh` starts `spot_watch` only for `CLOUD=aws`). Add a GCP watch
   on `instance/preempted` that runs the same save-and-mark-interrupted handler. It must finish inside ~30 s (the AWS
   handler took 14 s); everything large is already uploaded as it is made (checkpoints 1–3, Z12, Z13).
2. **There is no relauncher for GCP** (`autoresume.sh` is AWS-only). The owner wants runs to **restart on their own,
   without depending on an agent session.** Options to weigh (recommend one, with cost):
   - a managed instance group of size 1 with a spot template: GCP recreates a preempted machine by itself; the
     machine must resize the group to 0 when the batch ends, or GCP restarts it forever;
   - a small always-free `e2-micro` watchdog VM (free-tier regions only; verify) running an `autoresume.sh` port;
   - Cloud Scheduler + a Cloud Run job doing the same check every few minutes.
   Whatever runs must respect the cost stop (5d), give up after a fixed number of launches, and resume with
   `RESUME=<run>` from the checkpoints. A resumed case restores the newest checkpoint (Z12, Z13, Z17).
3. **Checkpoints and seeds on GCS:** `cloud/store.sh` supports `gs://`, but checkpoint/seed restore has only run with
   S3 and `file://`. Test it with the stubbed harness and `STORE=gs://…` before a real run.
4. **The GCP launcher has never started a machine.** The first real launch should be a cheap smoke run (a 130 k-cell
   case on a small machine, `aws_smoke`-style) before any 2.12 M case.

### d. Making sure it does not charge the owner

- GCP budgets **alert, they do not cap**. To stop spending, something has to act: Google documents a budget →
  Pub/Sub → function pattern that deletes the VMs or disables billing on the project (disabling billing stops every
  paid service in the project and can delete resources: tell the owner before choosing it).
- Port the AWS cost guard's idea (`carhybrid/aws/costguard/handler.py`: its own ledger of running machines × price,
  checked every 10 min, deletes everything and writes a STOP flag at the cap) and set the cap **below the credits
  left**, with margin for billing lag (GCP billing data can lag by hours). The launcher must refuse to launch while
  the STOP flag exists. Test it with a dry run before any real machine.
- Ask the owner for the cap in USD and record it in DECISIONS before the first launch.

## 6. What to do, in order

1. **Get access** (§5 "Access"). Verify: identity, project, billing account and credits, APIs enabled (Compute,
   Storage, Billing, Service Usage).
2. **Report to the owner** (short): the credits (amount, expiry, coverage); whether the account is free-trial or
   paid; the quotas that matter; whether 64-vCPU / 512 GB and 32-vCPU / 256 GB machines are allowed now; the cheapest
   region and zone with live spot prices for the candidate types. If the free-trial limit blocks large machines, say
   so and give the options with their risk of charges.
3. **Build the GCP infrastructure** (§5c, §5d) once the owner agrees with the plan: setup (`gcp_setup.sh`: bucket,
   service account, network with no inbound rules, self-delete role), the cost stop, the preemption watch, the
   relauncher. Test locally (stubbed harness), run the preflight, commit, push, and report what you built and how it
   was tested.
4. **Smoke run on GCP** (with the owner's go-ahead): cheapest small spot machine, 130 k cells, the whole chain. Report
   setup time, cost and whether results landed in GCS.
5. **The diagnostic `fz_diag_snap`** (DECISIONS Z23; `docs/AWS_HANDOFF_PROMPT.md` §5.2–5.3), with the owner's
   go-ahead: copy the seed checkpoints from S3 to GCS (ask; ~0.14 USD AWS egress, an estimate) or rerun the score and
   colouring on GCP (~1.5–2 h more). Decide the rank count with the owner (§5b). Watch the GMRES residual (a drop of
   ~20 % per 100 iterations is what convergence would need; fill 0 on the averaged flow managed −2 % in 200, then ~0).
   Then recommend the next step from the result, as `docs/AWS_HANDOFF_PROMPT.md` §5.3 lays out (push back on more
   GMRES/ILU variants).
6. **Small harness items still open from AWS** (`docs/AWS_HANDOFF_PROMPT.md` §5.4): the "restoring from $CK" log
   line; a case stopped after the score (`f2_required`) does not save its flow state; the AWS relauncher's 2 h session
   limit.

## 7. First message to the owner

After §6.1–6.2, in a few lines: what access you have; the credits and whether they cover spot VMs; whether the large
machines are allowed; the cheapest place to run; what infrastructure you will build and what it will cost (zero
should be the answer); and the one decision you need from them.
