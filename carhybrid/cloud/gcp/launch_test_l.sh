#!/bin/bash
# Launch Stage 2 — Test L GCP arm (shared g0 + L3 g1..g6 + L4 g1..g3) on GCP Toronto spot
# (n2-highmem-64: 64 vCPU / 32 physical cores / 512 GB RAM / 240 GB disk, SPOT-ONLY enforced,
# MIG size 1 for automatic preemption resume, hard MAX_HOURS=58 self-delete).
#
#   bash carhybrid/cloud/gcp/launch_test_l.sh
#   DRY_RUN=1 bash carhybrid/cloud/gcp/launch_test_l.sh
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
say() { echo "[launch_test_l] $*"; }

RUN_ID=${RESUME:-${RUN_ID:-testl_$(date -u +%Y%m%d_%H%M%S)}}
PREFIX="$STORE/runs/$RUN_ID"
T=${TYPE:-n2-highmem-64}
REGIONS=${REGIONS:-northamerica-northeast2,asia-south2,europe-west8}
ONDEMAND_REGIONS=""   # Hard safety lock: SPOT-ONLY always
WORKERS=${WORKERS:-10}
L4_MAX_GEN=${L4_MAX_GEN:-3}
MAX_HOURS=${MAX_HOURS:-58}
MAX_LAUNCHES=${MAX_LAUNCHES:-14}
DISK=${DISK_GB:-240}
START_WAIT_S=${START_WAIT_S:-300}
DEADLINE_EPOCH=$(( $(date +%s) + MAX_HOURS * 3600 ))

if [ "${DRY_RUN:-0}" != 1 ]; then
  for req in carhybrid/evolve/L3/state.json carhybrid/evolve/L4/state.json; do
    git cat-file -e "HEAD:$req" 2>/dev/null || { say "ERROR: $req missing in HEAD ($(git rev-parse --short HEAD)); init & commit L3 + L4 on the launch branch first"; exit 1; }
  done
fi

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
# carhybrid Stage 2 Test L runner on GCP, run $RUN_ID
exec > /var/log/carhybrid-boot.log 2>&1
set -x
export CLOUD=gcp STORE=$STORE RUN_ID=$RUN_ID BUCKET=$BUCKET WORKERS=$WORKERS L4_MAX_GEN=$L4_MAX_GEN \\
       GCP_MIG=$NAME DEADLINE_EPOCH=$DEADLINE_EPOCH MAX_LAUNCHES=$MAX_LAUNCHES \\
       PATH=\$PATH:/snap/bin:/usr/local/bin
command -v gcloud || snap install google-cloud-cli --classic
mkdir -p /opt/ch && cd /opt/ch
if ! { gcloud storage cp --quiet $PREFIX/code.tgz code.tgz && tar -xzf code.tgz; }; then
  gcloud storage cp --quiet /var/log/carhybrid-boot.log $PREFIX/boot.log 2>/dev/null || true
  shutdown -h now; exit 1
fi
nohup bash /opt/ch/repo/carhybrid/cloud/gcp/test_l_run.sh > /opt/ch/instance.log 2>&1 &
EOF

say "run $RUN_ID as group $NAME; $T spot-only, ${DISK} GB, WORKERS=$WORKERS, L4_MAX_GEN=$L4_MAX_GEN; regions $REGIONS; deadline $(TZ=Asia/Dubai date -d "@$DEADLINE_EPOCH" '+%F %H:%M GST') ($MAX_HOURS h); $PREFIX/"

if [ "${DRY_RUN:-0}" = 1 ]; then
  say "DRY_RUN: startup.sh"
  cat "$WORKD/startup.sh"
  exit 0
fi

# Guard 1: no active carhybrid VMs already running
ACTIVE_CH=$(gcloud compute instances list --project "$PROJECT" --filter="name~^ch-" --format='value(name)' 2>/dev/null | grep -c . || true)
if [ "$ACTIVE_CH" -gt 0 ]; then
  say "ERROR: $ACTIVE_CH active carhybrid VM(s) already running in project $PROJECT:"
  gcloud compute instances list --project "$PROJECT" --filter="name~^ch-" --format='table(name,zone,status,machineType)'
  exit 1
fi

# Guard 2: verify >= 64 vCPUs free under CPUS_ALL_REGIONS
FREE_VCPUS=$(gcloud compute project-info describe --project "$PROJECT" --format="json(quotas)" | python3 -c '
import json, sys
for q in json.load(sys.stdin)["quotas"]:
    if q["metric"] == "CPUS_ALL_REGIONS":
        print(int(q["limit"] - q["usage"]))
        break
')
if [ "${FREE_VCPUS:-0}" -lt 64 ]; then
  say "ERROR: only ${FREE_VCPUS:-0} free vCPUs under CPUS_ALL_REGIONS (need 64 for $T)"
  exit 1
fi

if [ -z "${RESUME:-}" ] || [ "${REPACK:-0}" = 1 ]; then
  store_cp "$WORKD/code.tgz" "$PREFIX/code.tgz"
fi
store_rm "$PREFIX/DONE" 2>/dev/null || true
store_rm "$PREFIX/INTERRUPTED" 2>/dev/null || true

template() {
  local tpl=$1
  gcloud compute instance-templates describe "$tpl" --project "$PROJECT" >/dev/null 2>&1 && \
    gcloud compute instance-templates delete "$tpl" --project "$PROJECT" --quiet
  gcloud compute instance-templates create "$tpl" --project "$PROJECT" --machine-type "$T" \
    --provisioning-model=SPOT --instance-termination-action=STOP \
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
  local tpl=$1 R Z t0
  for R in ${2//,/ }; do
    Z=$(gcloud compute machine-types list --project "$PROJECT" --filter="name=$T AND zone~^$R-" \
          --format='value(zone.basename())' 2>/dev/null | sort | paste -sd,)
    [ -n "$Z" ] || { say "$R: no zone offers $T"; continue; }
    gcloud compute instance-groups managed create "$NAME" --project "$PROJECT" --region "$R" --size 1 \
      --template "$tpl" --zones "$Z" --target-distribution-shape any --instance-redistribution-type none >/dev/null \
      || { say "$R: MIG create failed"; continue; }
    say "$R ($Z, spot): MIG created; waiting up to ${START_WAIT_S}s for RUNNING"
    t0=$(date +%s)
    while [ $(( $(date +%s) - t0 )) -lt "$START_WAIT_S" ]; do
      if running "$R"; then
        STARTED=$R; return 0
      fi
      sleep "${POLL_S:-15}"
    done
    say "$R: no spot capacity in ${START_WAIT_S}s; deleting MIG and trying next region"
    gcloud compute instance-groups managed delete "$NAME" --region "$R" --project "$PROJECT" --quiet >/dev/null 2>&1 || true
  done
  return 1
}

STARTED=""
template "$NAME"
try_regions "$NAME" "$REGIONS" || true

if [ -z "$STARTED" ]; then
  gcloud compute instance-templates delete "$NAME" --project "$PROJECT" --quiet >/dev/null 2>&1 || true
  say "ERROR: no region started a spot machine; code remains at $PREFIX/code.tgz"
  exit 1
fi

echo "{\"run_id\": \"$RUN_ID\", \"group\": \"$NAME\", \"region\": \"$STARTED\", \"type\": \"$T\", \"market\": \"spot\", \"cloud\": \"gcp\", \"workers\": $WORKERS, \"l4_max_gen\": $L4_MAX_GEN, \"head_sha\": \"$(git rev-parse HEAD)\", \"deadline_epoch\": $DEADLINE_EPOCH, \"max_launches\": $MAX_LAUNCHES, \"started\": \"$(date -u +%FT%TZ)\"}" \
  | store_cp - "$PREFIX/instance.json"

say "spot machine RUNNING in $STARTED (group $NAME)"
echo "RUN_ID=$RUN_ID"
echo "  status:  gcloud storage cat $PREFIX/status.json"
echo "  log:     gcloud storage cat $PREFIX/instance.log | tail -40"
echo "  stop:    gcloud compute instance-groups managed delete $NAME --region $STARTED --project $PROJECT --quiet && gcloud compute instance-templates delete $NAME --project $PROJECT --quiet"
