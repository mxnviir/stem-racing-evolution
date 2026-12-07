#!/bin/bash
# Launch Stage 1 — Test R continuation (g2 -> g6 -> 4-frame paired confirm) on GCP Toronto spot
# (n2-highmem-64: 64 vCPU / 32 physical cores / 512 GB RAM / 240 GB disk, spot-only by default,
# MIG size 1 for automatic preemption resume, hard MAX_HOURS self-delete).
#
#   bash carhybrid/cloud/gcp/launch_test_r.sh
set -euo pipefail

ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"
CONF=${CONF:-$HOME/.config/carhybrid/gcp.env}
if [ "${DRY_RUN:-0}" != 1 ]; then
  [ -f "$CONF" ] || { echo "no $CONF: run carhybrid/cloud/gcp/gcp_setup.sh first"; exit 1; }
fi
[ -f "$CONF" ] && . "$CONF"

PROJECT=${PROJECT:-dry-run-project}
BUCKET=${BUCKET:-dry-run-bucket}
SA_EMAIL=${SA_EMAIL:-dry-run-sa}
NETWORK=${NETWORK:-carhybrid}
STORE="gs://$BUCKET"

. carhybrid/cloud/store.sh
say() { echo "[launch_test_r] $*"; }

RUN_ID=${RESUME:-${RUN_ID:-testr_$(date -u +%Y%m%d_%H%M%S)}}
PREFIX="$STORE/runs/$RUN_ID"
T=${TYPE:-n2-highmem-64}
REGIONS=${REGIONS:-northamerica-northeast2,asia-south2,europe-west8}
ONDEMAND_REGIONS=${ONDEMAND_REGIONS:-}
WORKERS=${WORKERS:-10}
MAX_HOURS=${MAX_HOURS:-20}
MAX_LAUNCHES=${MAX_LAUNCHES:-12}
DISK=${DISK_GB:-240}
START_WAIT_S=${START_WAIT_S:-300}
DEADLINE_EPOCH=$(( $(date +%s) + MAX_HOURS * 3600 ))

WORKD=$(mktemp -d)
trap 'rm -rf "$WORKD"' EXIT

if [ -z "${RESUME:-}" ] || [ "${REPACK:-0}" = 1 ]; then
  if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    say "WARNING: uncommitted changes in $ROOT are NOT shipped (archive uses HEAD $(git rev-parse --short HEAD))"
  fi
  mkdir -p "$WORKD/repo"
  git archive HEAD | tar -x -C "$WORKD/repo" --exclude="carhybrid/results" --exclude="audit/results"
  mkdir -p "$WORKD/repo/carhybrid/results"
  tar -czf "$WORKD/code.tgz" -C "$WORKD" repo
  say "packaged HEAD $(git rev-parse --short HEAD) -> code.tgz ($(du -h "$WORKD/code.tgz" | cut -f1))"
fi

NAME=$(echo "ch-$RUN_ID" | tr 'A-Z_' 'a-z-' | tr -cd 'a-z0-9-' | cut -c1-63 | sed 's/-$//')

cat > "$WORKD/startup.sh" <<EOF
#!/bin/bash
# carhybrid Stage 1 Test R runner on GCP, run $RUN_ID
exec > /var/log/carhybrid-boot.log 2>&1
set -x
export CLOUD=gcp STORE=$STORE RUN_ID=$RUN_ID BUCKET=$BUCKET WORKERS=$WORKERS \\
       GCP_MIG=$NAME DEADLINE_EPOCH=$DEADLINE_EPOCH MAX_LAUNCHES=$MAX_LAUNCHES \\
       PATH=\$PATH:/snap/bin:/usr/local/bin
command -v gcloud || snap install google-cloud-cli --classic
mkdir -p /opt/ch && cd /opt/ch
if ! { gcloud storage cp --quiet $PREFIX/code.tgz code.tgz && tar -xzf code.tgz; }; then
  gcloud storage cp --quiet /var/log/carhybrid-boot.log $PREFIX/boot.log 2>/dev/null || true
  shutdown -h now; exit 1
fi
nohup bash /opt/ch/repo/carhybrid/cloud/gcp/test_r_run.sh > /opt/ch/instance.log 2>&1 &
EOF

say "run $RUN_ID as group $NAME; $T spot, ${DISK} GB, WORKERS=$WORKERS; regions $REGIONS; spot-only=$([ -z "$ONDEMAND_REGIONS" ] && echo yes || echo no); deadline $(TZ=Asia/Dubai date -d "@$DEADLINE_EPOCH" '+%F %H:%M GST') ($MAX_HOURS h); $PREFIX/"

if [ "${DRY_RUN:-0}" = 1 ]; then
  say "DRY_RUN: startup.sh"
  cat "$WORKD/startup.sh"
  exit 0
fi

ACTIVE_VMS=$(gcloud compute instances list --project "$PROJECT" --format='value(name)' 2>/dev/null | wc -l)
if [ "$ACTIVE_VMS" -gt 0 ]; then
  say "ERROR: $ACTIVE_VMS active VM(s) already running in project $PROJECT (64-vCPU quota):"
  gcloud compute instances list --project "$PROJECT" --format='table(name,zone,status,machineType)'
  exit 1
fi

if [ -z "${RESUME:-}" ] || [ "${REPACK:-0}" = 1 ]; then
  store_cp "$WORKD/code.tgz" "$PREFIX/code.tgz"
fi
store_rm "$PREFIX/DONE" 2>/dev/null || true
store_rm "$PREFIX/INTERRUPTED" 2>/dev/null || true

template() {
  local tpl=$1 mk=$2
  local market=(--provisioning-model=SPOT --instance-termination-action=STOP)
  [ "$mk" = STANDARD ] && market=(--provisioning-model=STANDARD)
  gcloud compute instance-templates describe "$tpl" --project "$PROJECT" >/dev/null 2>&1 && \
    gcloud compute instance-templates delete "$tpl" --project "$PROJECT" --quiet
  gcloud compute instance-templates create "$tpl" --project "$PROJECT" --machine-type "$T" "${market[@]}" \
    --service-account "$SA_EMAIL" --scopes cloud-platform \
    --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud --boot-disk-size "${DISK}GB" \
    --boot-disk-type pd-balanced --network "$NETWORK" --metadata-from-file startup-script="$WORKD/startup.sh" \
    --labels "carhybrid-run=$(echo "$RUN_ID" | tr 'A-Z_' 'a-z-' | cut -c1-63)" >/dev/null
}

running() {
  gcloud compute instance-groups managed list-instances "$NAME" --region "$1" --project "$PROJECT" \
    --format='value(instanceStatus)' 2>/dev/null | grep -qx RUNNING
}

try_regions() {
  local tpl=$1 mk=$2 R Z t0
  for R in ${3//,/ }; do
    Z=$(gcloud compute machine-types list --project "$PROJECT" --filter="name=$T AND zone~^$R-" \
          --format='value(zone.basename())' 2>/dev/null | sort | paste -sd,)
    [ -n "$Z" ] || { say "$R: no zone offers $T"; continue; }
    gcloud compute instance-groups managed create "$NAME" --project "$PROJECT" --region "$R" --size 1 \
      --template "$tpl" --zones "$Z" --target-distribution-shape any --instance-redistribution-type none >/dev/null \
      || { say "$R: MIG create failed"; continue; }
    say "$R ($Z, $mk): MIG created; waiting up to ${START_WAIT_S}s for RUNNING"
    t0=$(date +%s)
    while [ $(( $(date +%s) - t0 )) -lt "$START_WAIT_S" ]; do
      if running "$R"; then
        STARTED=$R; MARKET=$mk; return 0
      fi
      sleep "${POLL_S:-15}"
    done
    say "$R: no $mk capacity in ${START_WAIT_S}s; deleting MIG and trying next region"
    gcloud compute instance-groups managed delete "$NAME" --region "$R" --project "$PROJECT" --quiet >/dev/null 2>&1 || true
  done
  return 1
}

STARTED=""; MARKET=""
template "$NAME" SPOT
try_regions "$NAME" spot "$REGIONS" || true

if [ -z "$STARTED" ] && [ -n "$ONDEMAND_REGIONS" ]; then
  say "no spot capacity in $REGIONS: trying on-demand in $ONDEMAND_REGIONS"
  template "$NAME-od" STANDARD
  try_regions "$NAME-od" on-demand "$ONDEMAND_REGIONS" || true
fi

if [ -z "$STARTED" ]; then
  for x in "$NAME" "$NAME-od"; do
    gcloud compute instance-templates delete "$x" --project "$PROJECT" --quiet >/dev/null 2>&1 || true
  done
  say "ERROR: no region started a machine (spot-only); code remains at $PREFIX/code.tgz"
  exit 1
fi

echo "{\"run_id\": \"$RUN_ID\", \"group\": \"$NAME\", \"region\": \"$STARTED\", \"type\": \"$T\", \"market\": \"$MARKET\", \"cloud\": \"gcp\", \"workers\": $WORKERS, \"head_sha\": \"$(git rev-parse HEAD)\", \"deadline_epoch\": $DEADLINE_EPOCH, \"max_launches\": $MAX_LAUNCHES, \"started\": \"$(date -u +%FT%TZ)\"}" \
  | store_cp - "$PREFIX/instance.json"

say "$MARKET machine RUNNING in $STARTED (group $NAME)"
echo "RUN_ID=$RUN_ID"
echo "  status:  gcloud storage cat $PREFIX/status.json"
echo "  log:     gcloud storage cat $PREFIX/instance.log | tail -40"
echo "  stop:    gcloud compute instance-groups managed delete $NAME --region $STARTED --project $PROJECT --quiet"
