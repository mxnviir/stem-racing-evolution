#!/bin/bash
# Launch one batch of production-mesh DAFoam cases on Google Cloud (Compute Engine, spot by default): the same batch,
# code, runner (carhybrid/aws/instance_run.sh) and results layout as the AWS launcher. carhybrid/cloud/README.md.
#
#   bash carhybrid/cloud/gcp/launch.sh <batch>
#
# Environment (optional): TYPE (a comma list of machine types tried in order), ZONES (comma list), SPOT=0 (standard),
#   RESUME=<run_id>, MAX_HOURS, DISK_GB (500), WORKER=1 (default: the machine stays up for queued runs), DRY_RUN=1.
# Needs ~/.config/carhybrid/gcp.env from gcp_setup.sh (PROJECT, ZONES, BUCKET, SA_EMAIL, NETWORK).
set -euo pipefail
BATCH=${1:?usage: launch.sh <batch>}
ROOT=$(git rev-parse --show-toplevel); cd "$ROOT"
CONF=${CONF:-$HOME/.config/carhybrid/gcp.env}
if [ "${DRY_RUN:-0}" != 1 ]; then [ -f "$CONF" ] || { echo "no $CONF: run carhybrid/cloud/gcp/gcp_setup.sh first"; exit 1; }; fi
[ -f "$CONF" ] && . "$CONF"
PROJECT=${PROJECT:-dry-run-project}; BUCKET=${BUCKET:-dry-run-bucket}; NETWORK=${NETWORK:-carhybrid}
ZONES=${ZONES:-us-central1-a,us-central1-b,us-central1-c,us-central1-f}
STORE=gs://$BUCKET
WORKD=$(mktemp -d); trap 'rm -rf "$WORKD"' EXIT
. carhybrid/cloud/common.sh
package
# >= 450 GB for the 2.1 M-cell adjoint (~315 GB measured target, FINE_ADJOINT.md); the smoke test fits in 64 GB
DEFAULT_TYPES=c3d-highmem-90,n2d-highmem-64,n2-highmem-64,m3-megamem-64
[ "$BATCH" = aws_smoke ] && DEFAULT_TYPES=n2d-highmem-8,n2-highmem-8
TYPES=${TYPE:-$DEFAULT_TYPES}
boot_script gcp "$WORKD/startup.sh" 'command -v gcloud || snap install google-cloud-cli --classic'
NAME=$(name_of)
say "batch $BATCH -> run $RUN_ID ($NCASES cases) as $NAME; types $TYPES; zones $ZONES; hard stop $MAX_HOURS h; $STORE/runs/$RUN_ID/"
if [ "${DRY_RUN:-0}" = 1 ]; then say "DRY_RUN: startup script"; cat "$WORKD/startup.sh" | head -30; exit 0; fi
# the cost guard (carhybrid/cloud/gcp/costguard, DECISIONS Z28): no launch or queueing while its STOP flag exists, nor
# while the guard is not running (its ledger older than GUARD_MAX_AGE_S, 30 min: it updates every 10 min)
if store_exists "$STORE/costguard/STOP"; then
  say "the cost guard has stopped all runs ($STORE/costguard/STOP): nothing launched or queued"; exit 1; fi
GUARD_AGE=$(store_cp "$STORE/costguard/ledger.json" - 2>/dev/null | python3 -c 'import datetime as d, json, sys
print(int((d.datetime.now(d.timezone.utc) - d.datetime.fromisoformat(json.load(sys.stdin)["updated"])).total_seconds()))' 2>/dev/null || true)
if [ -z "$GUARD_AGE" ] || [ "$GUARD_AGE" -gt "${GUARD_MAX_AGE_S:-1800}" ]; then
  say "the cost guard is not running (ledger age: ${GUARD_AGE:-no ledger} s): nothing launched; carhybrid/cloud/gcp/costguard/setup.sh"; exit 1; fi
queue_if_worker
upload
MARKET=(--provisioning-model=SPOT --instance-termination-action=DELETE)
[ "${SPOT:-1}" = 1 ] || MARKET=(--provisioning-model=STANDARD --instance-termination-action=DELETE)
STARTED=""
IFS=, read -r -a TL <<< "$TYPES"; IFS=, read -r -a ZL <<< "$ZONES"
for T in "${TL[@]}"; do
  for Z in "${ZL[@]}"; do
    # --max-run-duration: the hard stop (the machine is deleted after it, whatever happens)
    if OUTP=$(gcloud compute instances create "$NAME" --project "$PROJECT" --zone "$Z" --machine-type "$T" \
        "${MARKET[@]}" --max-run-duration="${MAX_HOURS}h" --service-account "$SA_EMAIL" --scopes cloud-platform \
        --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud --boot-disk-size "${DISK_GB:-500}GB" \
        --boot-disk-type pd-balanced --network "$NETWORK" --metadata-from-file startup-script="$WORKD/startup.sh" \
        --labels "carhybrid-run=$(echo "$RUN_ID" | tr 'A-Z_' 'a-z-' | cut -c1-63)" --format="value(name)" 2>&1); then
      STARTED="$Z:$T"; break 2
    fi
    say "$T in $Z did not start: $(echo "$OUTP" | tail -1 | cut -c1-200)"
  done
done
[ -n "$STARTED" ] || { say "no machine type / zone could start (capacity or quota): nothing launched"; exit 1; }
echo "{\"run_id\": \"$RUN_ID\", \"instance_id\": \"$NAME\", \"zone\": \"${STARTED%%:*}\", \"type\": \"${STARTED#*:}\", \"cloud\": \"gcp\", \"started\": \"$(date -u +%FT%TZ)\"}" \
  | store_cp - "$PREFIX/instance.json"
say "machine $NAME started: ${STARTED#*:} in ${STARTED%%:*}"
echo "RUN_ID=$RUN_ID"
echo "  status:  bash carhybrid/cloud/status.sh gcp $RUN_ID"
echo "  results: bash carhybrid/cloud/fetch.sh gcp $RUN_ID"
echo "  stop:    gcloud compute instances delete $NAME --zone ${STARTED%%:*} --project $PROJECT"
