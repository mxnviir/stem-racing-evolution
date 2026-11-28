# Production-mesh DAFoam on AWS, Google Cloud or Oracle Cloud

The 2.1 M-cell adjoint needs ~315 GB of memory, which no GitHub runner has. The same batch can run on any of three
clouds. All three share:
- the packing (`aws/launch.sh`'s manifest and code archive);
- the machine-side runner (`aws/instance_run.sh`: setup as the GitHub workflow, every case with `fine_adjoint.sh`,
  results to the bucket as each case ends, worker mode, self-termination);
- the storage interface (`cloud/store.sh`: s3://, gs://, oci://);
- the results layout (`<bucket>/runs/<run_id>/out/<case>/`, fetched into `carhybrid/results/<batch>/`).

Only the start of a machine and its sign-in differ.

| | AWS | Google Cloud | Oracle Cloud |
|---|---|---|---|
| One-time setup | `carhybrid/aws/aws_setup.sh` | `carhybrid/cloud/gcp/gcp_setup.sh` | `carhybrid/cloud/oci/oci_setup.sh` |
| Launch a batch | `carhybrid/aws/launch.sh <batch>` | `carhybrid/cloud/gcp/launch.sh <batch>` | `carhybrid/cloud/oci/launch.sh <batch>` |
| Status / results | `aws/status.sh`, `aws/fetch.sh` | `cloud/status.sh gcp <run>`, `cloud/fetch.sh gcp <run>` | `cloud/status.sh oci <run>`, `cloud/fetch.sh oci <run>` |
| Default machines (≥ 450 GB) | m7a.32xlarge, r7a.16xlarge, … (aws/README §6) | c3d-highmem-90 (708 GB), n2d-highmem-64, n2-highmem-64, m3-megamem-64 | VM.Standard.E5.Flex, VM.Standard.E4.Flex at 64 OCPU (128 vCPU) and 512 GB |
| Spot | spot (≤ 5 % interruption band) | `--provisioning-model=SPOT`, deleted on preemption | preemptible, terminated on preemption |
| Hard stop | `shutdown -h +N` in user data (terminates) | `--max-run-duration`, then deleted | a timer in the boot script terminates the machine |
| How the machine ends | shutdown = terminate | deletes itself (custom role `carhybridSelfDelete`) | terminates itself (instance principal, `INSTANCE_DELETE` only) |
| Inbound network | security group with no rules | VPC `carhybrid` with no firewall rules | VCN `carhybrid`, security list without ingress |
| Machine's permissions | the bucket; nothing else | the bucket; deleting itself | the bucket; terminating itself |
| GitHub sign-in (`carhybrid_cloud.yml`) | OIDC → role, no key | Workload Identity Federation, no key | API key in secrets (OCI cannot take GitHub's token directly) |

## Choosing a cloud for the automation

Set the repository variable `CARHYBRID_CLOUD` to `aws` (the default), `gcp` or `oci`, plus the variables (and, for
Oracle, the secrets) the cloud's setup script prints. Then every production-mesh stage goes there:
- the adjoint loop's grad stages (`loop.py` exit 4);
- the evolution's gradient halves (`NEXT_AWS_BATCH`);
- the gate batches (`org_adj`).

The workflow is `.github/workflows/carhybrid_cloud.yml`. One cloud at a time: a run started on one cloud is
waited for and resumed on that cloud.

## Prices and capacity (not checked here: look before the first launch)

Spot and preemptible prices and availability change by region and hour. The per-cloud scripts try their machine
lists in order, and each list can be overridden:
- AWS and GCP: `TYPE=...`;
- Oracle: `SHAPES=...`, plus `OCPUS` and `MEM_GB`.

Quotas:
- AWS's spot vCPU limit is described in aws/README §1.
- GCP: "Preemptible CPUs" and the machine family's CPUs in the region.
- Oracle: the shape's core limit in each availability domain, under Governance → Limits.

## What has been tested

- **The storage interface:** with a fake S3 (the worker loop claims and runs a queued run through it).
- **The GCP and Oracle launchers in dry-run mode:** packing, boot script, embedded storage functions, which parse
  and load.
- **The AWS launcher in dry-run mode.**

None of the three has started a real machine yet.
