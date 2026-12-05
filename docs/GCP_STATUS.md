# Google Cloud: what was set up, what ran, what is left

State at **2026-12-05 18:00 GST**. All times are Gulf Standard Time (GST = UTC+4); Google's logs are in UTC.
The campaign moved from AWS to Google Cloud on 2026-12-04 (`docs/GCP_HANDOFF_PROMPT.md`). Decisions are in
`docs/DECISIONS.md` rows **Z27–Z31**; this file is the overview.

## 1. The account

| item | value | how it was read |
|---|---|---|
| project | `tokyo-amphora-516715-h2` ("My Project 35000"), no organisation above it | `gcloud projects list`, `get-ancestors` |
| billing account | `018C88-01900E-8DFB5F`, open, USD; paid on credits (owner) | `gcloud billing accounts describe` |
| credits | **amount and expiry not yet read** (no API returns them; needs the console's Billing → Credits page) | — |
| sign-in | the owner's `gcloud` user login on the owner's computer (no service-account key) | `gcloud auth list` |
| APIs enabled | Compute Engine, Cloud Storage, Billing Budgets (+ the Cloud Run / Build / Scheduler / Artifact Registry ones from the deleted cost guard: enabled, unused, free) | `gcloud services list` |

### Quotas (read 2026-12-05 with `gcloud compute project-info describe` / `regions describe`)

| quota | limit | note |
|---|---|---|
| CPUs, all regions (`CPUS_ALL_REGIONS`) | **64** (was 12; raised by the owner on 2026-12-05) | one 64-vCPU machine at a time |
| CPUs per region | 100–200 | Toronto 100 |
| N2 CPUs, Toronto | 100 | |
| Preemptible CPUs | 0 = not set: spot uses the ordinary CPU quotas | |
| GPUs | 0 | not needed |

### Machine and prices

- **Machine: `n2-highmem-64` spot**: 64 vCPU = **32 physical cores** (Intel, hyperthreaded), 512 GB RAM, x86-64.
  The owner chose it on 2026-12-05 ("our CPU quota is 64 only"). 64 real cores would need `n2-highmem-128` with
  hyperthreading off (0.76 USD/h, 864 GB) and a 128-vCPU quota.
- **Spot list prices** (Cloud Billing Catalog API, monthly history June–December 2026), USD/h for n2-highmem-64:
  Toronto (northamerica-northeast2) **0.42**, steady since June (0.42–0.49); Delhi (asia-south2) 0.50; Milan
  (europe-west8) 0.66; the big US regions rose from 1.49 to 2.51 over the same months. On-demand in Toronto: 4.62.
  ARM machines (C4A, N4A, T2A) are never used: OpenFOAM's packages and the DAFoam image are x86 only.
- Google publishes no spot availability or interruption rates; price is only a hint. Start tests are the measurement.

## 2. What exists in the project

| resource | purpose |
|---|---|
| bucket `gs://carhybrid-gcp-9370ff64` (Toronto) | code, manifests, checkpoints, results, logs: `runs/<run_id>/…` |
| network `carhybrid` | **no firewall rules: no inbound traffic at all**; outbound allowed |
| service account `carhybrid-dafoam` | the machines: read/write the bucket; custom role `carhybridSelfDelete` (delete itself or its own instance group) |
| budget "carhybrid GCP cap 200 USD" | e-mails the billing admin at 50 %, 90 %, 100 % of actual spend and 100 % forecast; credits excluded so credit-paid use counts (Z28) |
| network `default` | made by Google when Compute was enabled; **4 inbound rules incl. SSH and RDP from the internet**; unused by the runs (no machine is on it); deleting the 4 rules waits for the owner |

**Deleted on the owner's instruction (Z28):** the cost guard (a Cloud Run function every 10 min with its own ledger
and a STOP flag). Its function, schedule, service account, permissions, image repository and upload buckets were all
removed. **The 200 USD cap is now only the budget's e-mails: nothing stops a machine automatically at 200 USD.**
What bounds spend instead: spot machines only; the 64-vCPU quota (one machine); each run's deadline; asking the owner
before every launch.

## 3. How a run works on Google Cloud (harness, `carhybrid/cloud/gcp/launch.sh`, `carhybrid/aws/instance_run.sh`)

1. `bash carhybrid/cloud/gcp/launch.sh <batch>` packs the frozen code + harness (from the local clone, no GitHub
   needed), uploads it, creates an **instance template** and a **managed instance group of one machine** (Z29).
2. **Regions, in order (owner 2026-12-05):** Toronto → Delhi → Milan. The group may use any zone of the region
   offering the machine type; if no machine is RUNNING after 5 min, the group is deleted and the next region is tried.
3. **Preemption (Z27):** the machine polls Google's metadata every 2 s; on the ~30 s notice it saves, in order, the
   INTERRUPTED flag, any finished adjoint result not yet uploaded, then status and logs (cut off at 25 s). Google then
   **stops** the machine (its disk is kept) and the group **starts it again by itself** when capacity returns; the
   runner resumes from the newest checkpoint (score + DAFoam case; colouring; each finished adjoint function).
4. **It ends itself:** every boot counts itself (`launches.txt`); the machine deletes its own group when the run is
   done, after 6 launches, or at the run's deadline (launch + MAX_HOURS, a timer fires mid-case too).
5. **Progress:** every minute the machine uploads `status.json`, `instance.log`, the case log and `progress.txt`
   (the score's iteration, DAFoam's stage and its latest GMRES residuals).

Watch, fetch, stop:

```bash
bash carhybrid/cloud/status.sh gcp <run_id>
```

```bash
RESULTS_DIR=carhybrid/results/<batch>_gcp bash carhybrid/cloud/fetch.sh gcp <run_id>
```

```bash
gcloud compute instance-groups managed delete <group> --region <region> --project tokyo-amphora-516715-h2
```

(`RESULTS_DIR` keeps a GCP run from overwriting AWS's results of the same batch.)

## 4. What ran

| when (GST) | what | result | cost (list-price estimate) |
|---|---|---|---|
| 12-04 20:56–21:02 | start tests, Turin: 8 and 12 vCPU, spot and on-demand | all 4 started in 10–19 s; 16 vCPU refused by the 12-vCPU quota | < 0.05 USD |
| 12-05 10:07 | start test, Toronto: n2-highmem-64 spot | started in 18 s (zone a) | < 0.01 USD |
| 12-05 11:01–11:45 | **`fz_smoke`** (team, 130 k cells, whole chain; Z30) | **passed the chain.** Setup 3 min; 129,999 cells, 219.80 mN (AWS 219.84); F1 +0.085 % pass, F2 0.068 mN pass, F3 misses (D and L to the 6,000 cap, as on AWS and as T1 allows); drag adjoint 1,347 s on 32 ranks (AWS 1,589 s on 64); peak 34.7 GB; gradient cosine with AWS 0.9998. Results: `carhybrid/results/fz_smoke_gcp/` | ~0.34 USD |
| 12-05 17:36 → | **`fz_diag_snap`** (Z23, Z31), run `fz_diag_snap_20261205T133519Z` | see §5 | — |

**Spend so far on Google Cloud: about 0.4 USD at list prices** (an estimate; Google's billing figure lags by hours).
AWS: 31.00 USD, not counted in the 200 USD cap.

Problems found by these runs, all fixed:
- Google refuses spot machines that are *deleted* on preemption inside a group; they must be *stopped* (found with a
  0-machine test group before any launch).
- The machine could not delete its own group (`compute.instanceGroups.delete` was missing from its role); the
  fallback, resize to 0, worked, so nothing ran on. Permission added; not yet confirmed on a real run end.
- The first fz_diag_snap group was placed in Toronto zone b only and Google had no capacity there for 13 min (6
  refusals). Groups now use any zone, and the launcher falls back to other regions.
- `fetch.sh` would have overwritten AWS's smoke results (same case name): `RESULTS_DIR` added.

## 5. Running now: `fz_diag_snap`

**The question (Z23):** does the steady adjoint converge on the plain, un-averaged 2.12 M flow? On the time-averaged
flow it did not, at any ILU fill level (Z21, Z22: fill 0 fell only 2.1 % in 6,000 GMRES iterations).

- **Owner's choices (Z31):** the seed (score + DAFoam case + colouring) is **recomputed on Google Cloud**, not
  copied from S3 (the AWS sign-in on this computer had expired); **64 DAFoam ranks** (the same domain split as every
  AWS adjoint), score on 32; ILU fill 0, drag only, at most 2,000 GMRES iterations; deadline 6 h from 17:36 (23:35).
- **Stages (estimates, not measured at 2.12 M on this machine):** setup ~3 min; meshing on one core 25–35 min; score
  1,000 iterations 5–10 min; DAFoam primal + colouring 40–75 min; GMRES 40–65 min. About 2–3 h, 1–1.5 USD.
- **What to read:** the GMRES residual per 100 iterations. Convergence needs about −20 % per 100; the averaged flow
  managed −2 % in the first 200, then about 0.

## 6. What is left

1. **Finish `fz_diag_snap`** and recommend the next step from it (`docs/AWS_HANDOFF_PROMPT.md` §5.3):
   - it also stagnates → the steady adjoint does not work for this car's flow; the options are the time-averaged
     unsteady route (`docs/AWS_PLAN.md` §10) or evolution without gradients, the adjoint at most a later polish;
   - it converges → the averaging is what breaks it; investigate the mean-flow state.
   - Do not propose more GMRES/ILU variants: fill 0–2 are measured.
2. **Owner decisions still open:**
   - the credit amount and expiry (the 200 USD cap must stay below them);
   - delete the 4 inbound firewall rules of the `default` network (recommended);
   - optionally an automatic stop at 200 USD (a small function on the budget's 100 % alert; the owner declined it for
     now) and a second budget that e-mails the moment credits run out;
   - O11's wording ("production-mesh P0 adjoint" for a 113,082-cell case), asked earlier, not answered;
   - parallel meshing (Z24 passed its criteria; adopting it is the owner's call).
3. **Not yet seen for real:** a group restarting a machine after an actual preemption; a machine deleting its own
   group with the new permission; a machine in Delhi or Milan writing to the Toronto bucket.
4. **Known gap:** a machine stopped by a preemption that gets no capacity back before its deadline stays stopped with
   its disk (~0.075 USD/h for 500 GB) until its group is deleted. Check `gcloud compute instance-groups managed list`
   after any run that ended early.
5. **Later, unchanged from AWS:** fd_check on a usable gradient; the 1.24 M case and rule Z4; phase 2 (second frame,
   organic cars, G3). Evolution and the adjoint loop wait for the geometry engine (dispatch paused).
6. **Small harness items from AWS** (`docs/AWS_HANDOFF_PROMPT.md` §5.4): the "restoring from $CK" log line; a case
   stopped after the score (`f2_required`) does not save its flow state.
7. **This computer:** the GitHub sign-in expired on 2026-12-05 (`gh auth login`); commits since then are local until
   it is renewed. The AWS CLI's sign-in has expired too (`aws login`).
