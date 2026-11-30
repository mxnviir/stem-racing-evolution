#!/bin/bash
# Run AWS test batches on THIS machine (one you already have: an EC2 instance you started, or any x86-64 Ubuntu 24.04
# box with enough memory), with no S3 bucket, no IAM and no new instance. The same runner as launch.sh's instances
# (instance_run.sh: the same setup, the same per-case job, the same gates), its storage a local folder.
#
#   sudo -E bash carhybrid/aws/run_here.sh fz_smoke fz_f0 fz_p1f fz_org_adj      (from the repository root)
#
# Batches run in the order given; a batch that stops on a failed gate (F1 or F3 missed, a job failed) stops the list
# (STOP_ON_FAIL=0 runs every case anyway). Results land in carhybrid/results/<batch>/ as GitHub's collect step would
# leave them: commit and push them. The machine setup (packages, OpenFOAM v2412, Python 3.11, the DAFoam image, ~25 min)
# runs once; later batches reuse it. RESUME=<run id> re-runs a stopped batch and skips its finished cases.
#   W (default /opt/ch): the work folder (meshes, states: ~50-100 GB free disk needed for a 2.1 M-cell case)
set -uo pipefail
ROOT=$(git rev-parse --show-toplevel); cd "$ROOT"
[ "$(id -u)" = 0 ] || { echo "run as root: sudo -E bash carhybrid/aws/run_here.sh <batches>"; exit 1; }
[ $# -ge 1 ] || { echo "usage: run_here.sh <batch> [<batch> ...]"; exit 1; }
W=${W:-/opt/ch}; STORE_DIR=$W/store; mkdir -p "$W/runs" "$STORE_DIR"
SETUP_DONE=$W/setup_done                                   # holds the venv of the run that set the machine up
say() { echo "[run_here $(date -u +%T)] $*"; }
say "$(nproc) vCPU, $(lscpu -p=Core,Socket 2>/dev/null | grep -v '^#' | sort -u | wc -l) physical cores," \
    "$(awk '/MemTotal/{printf "%.0f", $2/1048576}' /proc/meminfo) GB RAM, $(df -h "$W" | awk 'NR==2{print $4}') free in $W"
for BATCH in "$@"; do
  if [ -n "${RESUME:-}" ]; then
    RUN_ID=$RESUME; RW=$W/runs/$RUN_ID
    [ -f "$RW/manifest.json" ] || { say "no run $RESUME in $W/runs"; exit 1; }
  else
    TMPD=$(mktemp -d)
    DRY_RUN=1 KEEP_DRY=$TMPD bash carhybrid/aws/launch.sh "$BATCH" > "$TMPD/launch.log" 2>&1 \
      || { cat "$TMPD/launch.log"; say "$BATCH: could not be packaged"; exit 1; }
    RUN_ID=$(python3 -c "import json; print(json.load(open('$TMPD/manifest.json'))['run_id'])")
    RW=$W/runs/$RUN_ID; mkdir -p "$RW"
    mv "$TMPD/manifest.json" "$TMPD/code.tgz" "$RW/"; grep -E "code:|cases:" "$TMPD/launch.log"; rm -rf "$TMPD"
    tar -xzf "$RW/code.tgz" -C "$RW"
  fi
  say "$BATCH: run $RUN_ID in $RW"
  if [ -f "$SETUP_DONE" ]; then SKIP=1; VENV_USE=$(cat "$SETUP_DONE"); else SKIP=0; VENV_USE=$RW/venv; fi
  # MEM_HISTORY: earlier fz_ batches' measured peaks feed the memory guard (instance_run.sh)
  ( export W=$RW RUN_ID STORE=file://$STORE_DIR BUCKET=local NO_POWEROFF=1 WORKER=0 SKIP_SETUP=$SKIP VENV=$VENV_USE CLOUD=local \
           MEM_HISTORY=$ROOT/carhybrid/results
    bash "$RW/repo/carhybrid/aws/instance_run.sh" ) 2>&1 | tee -a "$RW/instance.log"
  PHASE=$(python3 -c "import json; print(json.load(open('$RW/status.json')).get('phase', '?'))" 2>/dev/null || echo "?")
  [ "$SKIP" = 0 ] && [ -f "$RW/venv/bin/activate" ] && [[ "$PHASE" != failed:* ]] && echo "$RW/venv" > "$SETUP_DONE"
  mkdir -p "carhybrid/results/$BATCH"
  cp -r "$STORE_DIR/runs/$RUN_ID/out/." "carhybrid/results/$BATCH/" 2>/dev/null || true
  cp "$RW/status.json" "carhybrid/results/$BATCH/_status_$RUN_ID.json" 2>/dev/null || true
  say "$BATCH: $PHASE; results in carhybrid/results/$BATCH/"
  python3 - "$RW/status.json" <<'PY'
import json, sys
s = json.load(open(sys.argv[1]))
for n, c in (s.get("cases") or {}).items():
    print(f"  {n}: " + ", ".join(f"{k} {v}" for k, v in c.items() if v is not None))
PY
  case "$PHASE" in done) ;; *) say "stopping the list: $BATCH ended '$PHASE' (fix, then RESUME=$RUN_ID)"; exit 1;; esac
  unset RESUME
done
say "all done: commit carhybrid/results and push"
