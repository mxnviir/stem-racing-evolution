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
# Environment (optional): TYPE (one machine type; default n2-highmem-64), REGION and ZONES (from gcp.env; default
#   Toronto), MAX_HOURS (the run's deadline from launch, every relaunch included; default the batch's
#   "aws_max_hours" note, else 8 h per case, at most 48), MAX_LAUNCHES (6), DISK_GB (500; 200 for fz_smoke),
#   RESUME=<run_id> (a new group on an earlier run), DRY_RUN=1.
# Needs ~/.config/carhybrid/gcp.env from gcp_setup.sh (PROJECT, BUCKET, SA_EMAIL, NETWORK, REGION, ZONES).
set -euo pipefail
BATCH=${1:?usage: launch.sh <batch>}
ROOT=$(git rev-parse --show-toplevel); cd "$ROOT"
CONF=${CONF:-$HOME/.config/carhybrid/gcp.env}
if [ "${DRY_RUN:-0}" != 1 ]; then [ -f "$CONF" ] || { echo "no $CONF: run carhybrid/cloud/gcp/gcp_setup.sh first"; exit 1; }; fi
[ -f "$CONF" ] && . "$CONF"
PROJECT=${PROJECT:-dry-run-project}; BUCKET=${BUCKET:-dry-run-bucket}; NETWORK=${NETWORK:-carhybrid}
REGION=${REGION:-northamerica-northeast2}
ZONES=${ZONES:-$REGION-a,$REGION-b,$REGION-c}
STORE=gs://$BUCKET
WORKER=0                                    # one run per group; the group ends with the run
WORKD=$(mktemp -d); trap 'rm -rf "$WORKD"' EXIT
. carhybrid/cloud/common.sh
MAX_HOURS_SET=${MAX_HOURS:-}                # given by hand (package fills MAX_HOURS from the batch otherwise)
package
# n2-highmem-64: 64 vCPU (32 physical cores), 512 GB; the cheapest 512 GB spot type in Toronto over Jun-Dec 2026
# (catalog prices, owner's report 2026-12-05). The smoke case runs on it too: it checks the real machine type.
T=${TYPE:-n2-highmem-64}
DISK=${DISK_GB:-500}; [ "$BATCH" = fz_smoke ] && DISK=${DISK_GB:-200}
MAX_LAUNCHES=${MAX_LAUNCHES:-6}
DEADLINE_EPOCH=$(( $(date +%s) + MAX_HOURS * 3600 ))
if [ -n "${RESUME:-}" ]; then        # a resumed run keeps its deadline unless MAX_HOURS is given again
  OLD=$(store_cp "$PREFIX/instance.json" - 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("deadline_epoch", ""))' 2>/dev/null || true)
  [ -n "$OLD" ] && [ -z "${MAX_HOURS_SET:-}" ] && [ "$OLD" -gt "$(date +%s)" ] && DEADLINE_EPOCH=$OLD
fi
NAME=$(name_of)
boot_script gcp "$WORKD/startup.sh" "command -v gcloud || snap install google-cloud-cli --classic
export GCP_MIG=$NAME GCP_REGION=$REGION DEADLINE_EPOCH=$DEADLINE_EPOCH MAX_LAUNCHES=$MAX_LAUNCHES"
say "batch $BATCH -> run $RUN_ID ($NCASES cases) as group $NAME; $T spot, ${DISK} GB; zones $ZONES;" \
    "deadline $(TZ=Asia/Dubai date -d "@$DEADLINE_EPOCH" '+%F %H:%M GST') ($MAX_HOURS h); at most $MAX_LAUNCHES launches; $PREFIX/"
if [ "${DRY_RUN:-0}" = 1 ]; then say "DRY_RUN: startup script"; head -40 "$WORKD/startup.sh"; exit 0; fi
upload
store_rm "$PREFIX/INTERRUPTED" 2>/dev/null || true
# the template: spot, stopped on preemption (the group then starts it again), no inbound network (NETWORK has no
# firewall rules), the machine's own service account (the bucket; ending its own group)
gcloud compute instance-templates describe "$NAME" --project "$PROJECT" > /dev/null 2>&1 && \
  gcloud compute instance-templates delete "$NAME" --project "$PROJECT" --quiet
gcloud compute instance-templates create "$NAME" --project "$PROJECT" --machine-type "$T" \
  --provisioning-model=SPOT --instance-termination-action=STOP \
  --service-account "$SA_EMAIL" --scopes cloud-platform \
  --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud --boot-disk-size "${DISK}GB" \
  --boot-disk-type pd-balanced --network "$NETWORK" --metadata-from-file startup-script="$WORKD/startup.sh" \
  --labels "carhybrid-run=$(echo "$RUN_ID" | tr 'A-Z_' 'a-z-' | cut -c1-63)" > /dev/null
gcloud compute instance-groups managed create "$NAME" --project "$PROJECT" --region "$REGION" --size 1 \
  --template "$NAME" --zones "$ZONES" --target-distribution-shape any-single-zone \
  --instance-redistribution-type none > /dev/null
echo "{\"run_id\": \"$RUN_ID\", \"group\": \"$NAME\", \"region\": \"$REGION\", \"type\": \"$T\", \"cloud\": \"gcp\"," \
     "\"deadline_epoch\": $DEADLINE_EPOCH, \"max_launches\": $MAX_LAUNCHES, \"started\": \"$(date -u +%FT%TZ)\"}" \
  | store_cp - "$PREFIX/instance.json"
say "group $NAME created: Google starts the machine, and starts it again after a preemption"
echo "RUN_ID=$RUN_ID"
echo "  status:  bash carhybrid/cloud/status.sh gcp $RUN_ID"
echo "  results: bash carhybrid/cloud/fetch.sh gcp $RUN_ID"
echo "  stop:    gcloud compute instance-groups managed delete $NAME --region $REGION --project $PROJECT"
