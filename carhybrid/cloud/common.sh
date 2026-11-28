#!/bin/bash
# Shared by carhybrid/cloud/gcp/launch.sh and carhybrid/cloud/oci/launch.sh (the AWS launcher is carhybrid/aws/launch.sh).
# Source after setting WORKD, BATCH, STORE (gs:// or oci:// bucket URI); provides:
#   package          the batch's manifest.json and code.tgz in $WORKD, exactly as aws/launch.sh packs them (its
#                    DRY_RUN mode is the one packer); sets RUN_ID, NCASES, MAX_HOURS
#   queue_if_worker  a live worker's heartbeat (< 3 min) -> the run is uploaded and queued, prints RUN_ID=, exit 0
#   upload           code.tgz and manifest.json to $STORE/runs/$RUN_ID/
#   boot_script <cloud> <file> <cli install lines>   the machine's boot script: fetch the code, start the runner
#   name_of          a cloud-safe instance name for the run
. "$(dirname "${BASH_SOURCE[0]}")/store.sh"
say() { echo "[launch] $*"; }

package() {
  local root; root=$(git rev-parse --show-toplevel)
  if [ -n "${RESUME:-}" ]; then
    RUN_ID=$RESUME
    store_cp "$STORE/runs/$RUN_ID/manifest.json" "$WORKD/manifest.json" || { echo "no run $RESUME in $STORE/runs/"; exit 1; }
  else
    ( cd "$root" && CONF=/nonexistent DRY_RUN=1 KEEP_DRY="$WORKD" WORKER=0 bash carhybrid/aws/launch.sh "$BATCH" > "$WORKD/package.log" 2>&1 ) \
      || { tail -20 "$WORKD/package.log"; exit 1; }
    RUN_ID=$(python3 -c "import json; print(json.load(open('$WORKD/manifest.json'))['run_id'])")
  fi
  NCASES=$(python3 -c "import json; print(len(json.load(open('$WORKD/manifest.json'))['cases']))")
  local mh; mh=$(python3 -c "import json; print(json.load(open('$WORKD/manifest.json')).get('aws_max_hours') or '')")
  MAX_HOURS=${MAX_HOURS:-${mh:-$(( NCASES * 8 > 48 ? 48 : NCASES * 8 ))}}
  [ "${WORKER:-1}" = 1 ] && MAX_HOURS=${MAX_HOURS_WORKER:-48}
  PREFIX=$STORE/runs/$RUN_ID
}

upload() {
  if [ -z "${RESUME:-}" ]; then
    store_cp "$WORKD/code.tgz" "$PREFIX/code.tgz" && store_cp "$WORKD/manifest.json" "$PREFIX/manifest.json"
  else
    store_rm "$PREFIX/DONE" 2>/dev/null || true
  fi
}

queue_if_worker() {
  [ "${WORKER:-1}" = 1 ] || return 0
  local hb alive
  hb=$(store_cp "$STORE/worker.json" - 2>/dev/null || true)
  alive=$(python3 -c "import json,sys,time; h=json.loads(sys.argv[1] or '{}'); print(h['instance_id'] if h.get('state') in ('idle','busy') and time.time()-h.get('updated_epoch',0) < 180 else '')" "$hb" 2>/dev/null || true)
  [ -n "$alive" ] || return 0
  upload
  echo "{\"run_id\": \"$RUN_ID\", \"instance_id\": \"$alive\", \"worker\": true, \"queued\": \"$(date -u +%FT%TZ)\"}" \
    | store_cp - "$PREFIX/instance.json"
  echo "$RUN_ID" | store_cp - "$STORE/queue/$RUN_ID"
  say "queued for the running worker $alive (no new machine)"
  echo "RUN_ID=$RUN_ID"
  exit 0
}

name_of() {   # lower case letters, digits, hyphens; <= 63 characters
  echo "ch-$RUN_ID" | tr 'A-Z_' 'a-z-' | tr -cd 'a-z0-9-' | cut -c1-63 | sed 's/-$//'
}

boot_script() {   # <cloud> <out file> <lines that install the cloud's CLI>
  local cloud=$1 out=$2 install=$3
  cat > "$out" <<EOF
#!/bin/bash
# carhybrid DAFoam machine, run $RUN_ID ($cloud; carhybrid/cloud/$cloud/launch.sh)
exec > /var/log/carhybrid-boot.log 2>&1
set -x
export CLOUD=$cloud STORE=$STORE RUN_ID=$RUN_ID BUCKET=${BUCKET:-} MAX_HOURS=$MAX_HOURS WORKER=${WORKER:-1} \\
       WORKER_IDLE_MIN=${WORKER_IDLE_MIN:-30} OCI_NS=${OCI_NS:-} OCI_CLI_AUTH=${OCI_CLI_AUTH_INSTANCE:-} PATH=\$PATH:/snap/bin:/opt/ocicli/bin
$install
mkdir -p /opt/ch && cd /opt/ch
. /dev/stdin <<'STORE'
$(cat "$(dirname "${BASH_SOURCE[0]}")/store.sh")
STORE
if ! { store_cp $STORE/runs/$RUN_ID/code.tgz code.tgz && store_cp $STORE/runs/$RUN_ID/manifest.json manifest.json && tar -xzf code.tgz; }; then
  store_cp /var/log/carhybrid-boot.log $STORE/runs/$RUN_ID/boot.log; shutdown -h now; exit 1
fi
nohup bash /opt/ch/repo/carhybrid/aws/instance_run.sh > /opt/ch/instance.log 2>&1 &
EOF
}
