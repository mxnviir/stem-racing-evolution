#!/bin/bash
# Launch one batch of production-mesh DAFoam cases on Google Cloud: the same batch, code, runner
# (carhybrid/aws/instance_run.sh) and results layout as the AWS launcher. carhybrid/cloud/README.md.
#
#   bash carhybrid/cloud/gcp/launch.sh <batch>
#
# The machine runs in a MANAGED INSTANCE GROUP OF SIZE 1 (DECISIONS Z29, owner 2026-12-05: runs restart on their own,
# without an agent session): a spot machine that Google preempts is stopped (its disk kept) and the group starts it
# again when capacity returns (Google allows only STOP, not DELETE, for spot machines in a group). The restarted machine
# resumes the run from its checkpoints (instance_run.sh:
# finished cases are skipped, the newest checkpoint restored). Each machine counts its launch in the run's folder; the
# group is ended (deleted) by the machine itself when the run is DONE, when the run's deadline passes, or after
# MAX_LAUNCHES launches, so it never restarts a finished or over-time run.
#
# Environment (optional): TYPE (one machine type; default n2-highmem-64), REGIONS (tried in order; default
#   Toronto, Delhi, Milan), START_WAIT_S (300), MAX_HOURS (the run's deadline from launch, every relaunch included; default the batch's
#   "aws_max_hours" note, else 8 h per case, at most 48), MAX_LAUNCHES (6), DISK_GB (240; 200 for fz_smoke),
#   RESUME=<run_id> (a new group on an earlier run), DRY_RUN=1.
# Needs ~/.config/carhybrid/gcp.env from gcp_setup.sh (PROJECT, BUCKET, SA_EMAIL, NETWORK, REGION, ZONES).
set -euo pipefail
BATCH=${1:?usage: launch.sh <batch>}
ROOT=$(git rev-parse --show-toplevel); cd "$ROOT"
CONF=${CONF:-$HOME/.config/carhybrid/gcp.env}
if [ "${DRY_RUN:-0}" != 1 ]; then [ -f "$CONF" ] || { echo "no $CONF: run carhybrid/cloud/gcp/gcp_setup.sh first"; exit 1; }; fi
[ -f "$CONF" ] && . "$CONF"
PROJECT=${PROJECT:-dry-run-project}; BUCKET=${BUCKET:-dry-run-bucket}; NETWORK=${NETWORK:-carhybrid}
# regions tried in order until a machine starts (owner 2026-12-05: "if you can't do it in Toronto, do it in other
# regions"): the cheapest open to this project for n2-highmem-64 spot, Jun-Dec 2026 catalog prices (USD/h): Toronto
# 0.42, Delhi 0.50, Milan 0.66. REGIONS overrides; the bucket stays in Toronto (cross-region transfer: cents per run).
REGIONS=${REGIONS:-northamerica-northeast2,asia-south2,europe-west8}
START_WAIT_S=${START_WAIT_S:-300}           # a region whose group has no RUNNING machine after this is given up
# no spot capacity in any of them (owner 2026-12-05: "it just starts an on demand machine in the cheapest region"):
# the same machine type ON DEMAND, cheapest regions first (catalog, 2026-12-05: n2-highmem-64 4.19 USD/h in us-central1,
# us-east1, us-west1; about 10x spot). ONDEMAND_REGIONS="" turns it off; SKIP_SPOT=1 goes straight to on-demand.
ONDEMAND_REGIONS=${ONDEMAND_REGIONS-us-central1,us-east1,us-west1}
STORE=gs://$BUCKET
WORKER=0                                    # one run per group; the group ends with the run
WORKD=$(mktemp -d); trap 'rm -rf "$WORKD"' EXIT
. carhybrid/cloud/common.sh
MAX_HOURS_SET=${MAX_HOURS:-}                # given by hand (package fills MAX_HOURS from the batch otherwise)
package
# n2-highmem-64: 64 vCPU (32 physical cores), 512 GB; the cheapest 512 GB spot type in Toronto over Jun-Dec 2026
# (catalog prices, owner's report 2026-12-05). The smoke case runs on it too: it checks the real machine type.
T=${TYPE:-n2-highmem-64}
# 240 GB: pd-balanced counts against the per-region SSD quota, 250 GB in every region used (a 500 GB disk was refused
# in Delhi, QUOTA_EXCEEDED, 2026-12-05); the 2.12 M case needs ~150 GB free (AWS_TESTS §3)
DISK=${DISK_GB:-240}; [ "$BATCH" = fz_smoke ] && DISK=${DISK_GB:-200}
MAX_LAUNCHES=${MAX_LAUNCHES:-6}
DEADLINE_EPOCH=$(( $(date +%s) + MAX_HOURS * 3600 ))
if [ -n "${RESUME:-}" ]; then        # a resumed run keeps its deadline unless MAX_HOURS is given again
  OLD=$(store_cp "$PREFIX/instance.json" - 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("deadline_epoch", ""))' 2>/dev/null || true)
  [ -n "$OLD" ] && [ -z "${MAX_HOURS_SET:-}" ] && [ "$OLD" -gt "$(date +%s)" ] && DEADLINE_EPOCH=$OLD
fi
NAME=$(name_of)
boot_script gcp "$WORKD/startup.sh" "command -v gcloud || snap install google-cloud-cli --classic
export GCP_MIG=$NAME DEADLINE_EPOCH=$DEADLINE_EPOCH MAX_LAUNCHES=$MAX_LAUNCHES"
say "batch $BATCH -> run $RUN_ID ($NCASES cases) as group $NAME; $T spot, ${DISK} GB; regions $REGIONS;" \
    "deadline $(TZ=Asia/Dubai date -d "@$DEADLINE_EPOCH" '+%F %H:%M GST') ($MAX_HOURS h); at most $MAX_LAUNCHES launches; $PREFIX/"
if [ "${DRY_RUN:-0}" = 1 ]; then say "DRY_RUN: startup script"; head -40 "$WORKD/startup.sh"; exit 0; fi
upload
store_rm "$PREFIX/INTERRUPTED" 2>/dev/null || true
# the template (global: any region): spot, stopped on preemption (the group then starts it again), no inbound network
# (NETWORK has no firewall rules), the machine's own service account (the bucket; ending its own group)
template() {   # <name> <SPOT|STANDARD>
  local market=(--provisioning-model=SPOT --instance-termination-action=STOP)
  [ "$2" = STANDARD ] && market=(--provisioning-model=STANDARD)
  gcloud compute instance-templates describe "$1" --project "$PROJECT" > /dev/null 2>&1 && \
    gcloud compute instance-templates delete "$1" --project "$PROJECT" --quiet
  gcloud compute instance-templates create "$1" --project "$PROJECT" --machine-type "$T" "${market[@]}" \
    --service-account "$SA_EMAIL" --scopes cloud-platform \
    --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud --boot-disk-size "${DISK}GB" \
    --boot-disk-type pd-balanced --network "$NETWORK" --metadata-from-file startup-script="$WORKD/startup.sh" \
    --labels "carhybrid-run=$(echo "$RUN_ID" | tr 'A-Z_' 'a-z-' | cut -c1-63)" > /dev/null
}
running() {   # the group's machine is RUNNING
  gcloud compute instance-groups managed list-instances "$NAME" --region "$1" --project "$PROJECT" \
    --format='value(instanceStatus)' 2>/dev/null | grep -qx RUNNING   # instanceStatus, not status (2026-12-05: the
  # wrong field never read RUNNING, and two running machines were deleted as "no capacity")
}
try_regions() {   # <template> <market label> <regions>: sets STARTED to the first region with a RUNNING machine
  local tpl=$1 mk=$2 R Z t0
  for R in ${3//,/ }; do
    Z=$(gcloud compute machine-types list --project "$PROJECT" --filter="name=$T AND zone~^$R-" \
          --format='value(zone.basename())' 2>/dev/null | sort | paste -sd,)
    [ -n "$Z" ] || { say "$R: no zone offers $T"; continue; }
    # shape ANY: the group may place (and re-place) its one machine in any of these zones with capacity
    gcloud compute instance-groups managed create "$NAME" --project "$PROJECT" --region "$R" --size 1 \
      --template "$tpl" --zones "$Z" --target-distribution-shape any --instance-redistribution-type none > /dev/null \
      || { say "$R: the group could not be created"; continue; }
    say "$R ($Z, $mk): group created; waiting up to $START_WAIT_S s for a machine"
    t0=$(date +%s)
    while [ $(( $(date +%s) - t0 )) -lt "$START_WAIT_S" ]; do
      running "$R" && { STARTED=$R; MARKET=$mk; return 0; }
      sleep "${POLL_S:-15}"
    done
    say "$R: no $mk machine started in $START_WAIT_S s (capacity): deleting this group, next region"
    gcloud compute instance-groups managed delete "$NAME" --region "$R" --project "$PROJECT" --quiet > /dev/null 2>&1 || true
  done
  return 1
}
STARTED=; MARKET=
if [ "${SKIP_SPOT:-0}" != 1 ]; then template "$NAME" SPOT; try_regions "$NAME" spot "$REGIONS" || true; fi
if [ -z "$STARTED" ] && [ -n "$ONDEMAND_REGIONS" ]; then
  say "no spot capacity in $REGIONS: on-demand (about 10x the spot price) in $ONDEMAND_REGIONS"
  template "$NAME-od" STANDARD; try_regions "$NAME-od" on-demand "$ONDEMAND_REGIONS" || true
fi
if [ -z "$STARTED" ]; then
  for x in "$NAME" "$NAME-od"; do gcloud compute instance-templates delete "$x" --project "$PROJECT" --quiet > /dev/null 2>&1 || true; done
  say "no region started a machine: nothing runs (run $RUN_ID's code stays in the bucket; RESUME=$RUN_ID later)"; exit 1
fi
echo "{\"run_id\": \"$RUN_ID\", \"group\": \"$NAME\", \"region\": \"$STARTED\", \"type\": \"$T\", \"market\": \"$MARKET\", \"cloud\": \"gcp\"," \
     "\"deadline_epoch\": $DEADLINE_EPOCH, \"max_launches\": $MAX_LAUNCHES, \"started\": \"$(date -u +%FT%TZ)\"}" \
  | store_cp - "$PREFIX/instance.json"
say "$MARKET machine running in $STARTED; a spot machine is started again after a preemption (in that region)"
echo "RUN_ID=$RUN_ID"
echo "  status:  bash carhybrid/cloud/status.sh gcp $RUN_ID"
echo "  results: bash carhybrid/cloud/fetch.sh gcp $RUN_ID"
echo "  stop:    gcloud compute instance-groups managed delete $NAME --region $STARTED --project $PROJECT"
