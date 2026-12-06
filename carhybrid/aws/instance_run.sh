#!/bin/bash
# On the EC2 instance (started by launch.sh's user data, as root): set the machine up exactly as the GitHub workflow's
# case job does, run every case of the manifest with carhybrid/fine_adjoint.sh one after another, copy each case's
# results to S3 the moment it ends, and power off (= terminate) at the end.
#
# Layout: /opt/ch/manifest.json, /opt/ch/repo (this repository at the launched commit) (the builder vendored in it)
# and repo/adj (adjoint code at ADJ_SHA) inside it, as the workflow checks them out.
# S3 (s3://$BUCKET/runs/$RUN_ID/): instance.log and status.json (every minute), out/<case>/ (each case's outputs
# as the workflow's collect step keeps them: json, logs, npz, png, md), DONE when the batch has ended.
#   SKIP_SETUP=1  (tests, and a worker's later runs) skip package installs; NO_POWEROFF=1 keep the machine up at the
#   end; WORKER=1 take queued runs after this one (worker_loop); VENV the Python environment; AWS_CMD (tests) the aws
#   binary.
set -uo pipefail
W=${W:-/opt/ch}; R=$W/repo; M=$W/manifest.json
VENV_DIR=${VENV:-$W/venv}                                  # the worker's later runs reuse this one
# CLOUD aws | gcp | oci (carhybrid/cloud/README.md); STORE the bucket's URI (s3://, gs://, oci://)
CLOUD=${CLOUD:-aws}
STORE=${STORE:-s3://${BUCKET:?}}
PREFIX=$STORE/runs/${RUN_ID:?}
AWS=${AWS_CMD:-aws}
. "$(dirname "$(readlink -f "$0")")/../cloud/store.sh"
export PATH=$PATH:/snap/bin
say() { echo "[instance $(date -u +%FT%TZ)] $*"; }
status() {   # status.json: phase, current case, finished cases with their exit codes and gates
  python3 - "$W/status.json" "$1" "${2:-}" <<'PY'
import json, sys, time
p, phase, case = sys.argv[1:4]
try: s = json.load(open(p))
except Exception: s = {"cases": {}}
s.update({"phase": phase, "current": case or None, "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
json.dump(s, open(p, "w"), indent=1)
PY
}
progress() {   # live progress (owner 2026-12-05: "updates of which tests are running and how much their progress is done";
  # GCP machines take no inbound connections, so nothing can be read from them live): the score's latest iteration and
  # drag (force.dat), and DAFoam's latest stage and GMRES residual lines, from the last 2 MB of its log
  local f d=$W/tmp/fine_adjoint/dafoam.out
  f=$(ls -t "$R"/adj/part2-simulation/cfd_case_template/runs/run_*/postProcessing/forces/0/force.dat 2>/dev/null | head -1)
  [ -n "$f" ] && tail -1 "$f" | awk '{printf "score: iteration %s, Fx %s N\n", $1, $2}' | tr -d '()'
  [ -f "$d" ] && tail -c 2000000 "$d" | grep -E "Main iteration|ILU PC Fill Level|Coloring|olouring|DAFOAM adjoint|Total iterations|Solving|Primal" | tail -4
  true
}
push_status() { store_cp "$W/instance.log" "$PREFIX/instance.log" 2>/dev/null
                store_cp "$W/status.json" "$PREFIX/status.json" 2>/dev/null
                progress > "$W/progress.txt" 2>/dev/null; [ -s "$W/progress.txt" ] && store_cp "$W/progress.txt" "$PREFIX/progress.txt" 2>/dev/null
                [ -f "$W/current_job.log" ] && store_cp "$W/current_job.log" "$PREFIX/current_job.log" 2>/dev/null; true; }
instance_id() {   # this machine's id on its cloud (heartbeat, self-termination)
  local tok
  case "$CLOUD" in
    gcp) curl -s -m 5 -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/instance/name ;;
    oci) curl -s -m 5 -H "Authorization: Bearer Oracle" http://169.254.169.254/opc/v2/instance/id ;;
    *) tok=$(curl -s -m 5 -X PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 300" 2>/dev/null)
       curl -s -m 5 -H "X-aws-ec2-metadata-token: $tok" http://169.254.169.254/latest/meta-data/instance-id ;;
  esac 2>/dev/null
}
end_group() {   # GCP managed group (DECISIONS Z29): delete the group (and with it this machine), so nothing is recreated
  local rg=${GCP_REGION:-}                                # this machine's own region (the launcher may fall back across regions)
  [ -n "$rg" ] || rg=$(curl -s -m 5 -H "Metadata-Flavor: Google" "${GCE_MD:-http://metadata.google.internal/computeMetadata/v1}/instance/zone" | awk -F/ '{print $NF}' | sed 's/-[a-z]$//')
  say "ending the managed instance group $GCP_MIG in $rg: $1"; push_status
  gcloud compute instance-groups managed delete "$GCP_MIG" --region "$rg" --quiet \
    || gcloud compute instance-groups managed resize "$GCP_MIG" --region "$rg" --size 0 --quiet
}
self_terminate() {   # AWS: shutdown terminates (launch.sh's shutdown behaviour); GCP / OCI: the machine deletes itself
  case "$CLOUD" in
    gcp) if [ -n "${GCP_MIG:-}" ]; then end_group "run ended"
         else local zone; zone=$(curl -s -m 5 -H "Metadata-Flavor: Google" http://metadata.google.internal/computeMetadata/v1/instance/zone | awk -F/ '{print $NF}')
              gcloud compute instances delete "$(instance_id)" --zone "$zone" --quiet; fi ;;
    oci) oci compute instance terminate --instance-id "$(instance_id)" --force --auth instance_principal ;;
  esac
  sync; shutdown -h now
}
# ---------------------------------------------------------------- worker mode (WORKER=1, the default from launch.sh)
# After its own batch the instance stays up and takes the next queued run (launch.sh puts a marker in
# s3://$BUCKET/queue/ instead of starting an instance while a worker's heartbeat is fresh), reusing this machine's
# setup (OpenFOAM, Python, the DAFoam image: ~25 min saved per run). Idle for WORKER_IDLE_MIN minutes -> power off.
heartbeat() {
  local iid
  iid=$(instance_id)
  [[ "$iid" =~ ^(i-[0-9a-f]+|ocid1\..*|[a-z][-a-z0-9]{0,62})$ ]] || iid=unknown
  printf '{"instance_id": "%s", "state": "%s", "run": "%s", "updated_epoch": %s}\n' "${iid:-unknown}" "$1" "${2:-}" "$(date +%s)" \
    | store_cp - "$STORE/worker.json" 2>/dev/null || true
}
worker_loop() {
  local idle=0 Q W2
  while :; do
    heartbeat idle
    Q=$(store_ls "$STORE/queue/" | sort | head -1)
    if [ -n "$Q" ] && store_rm "$STORE/queue/$Q"; then
      say "worker: run $Q"
      W2=/opt/ch/runs/$Q; rm -rf "$W2"; mkdir -p "$W2"
      if store_cp "$STORE/runs/$Q/code.tgz" "$W2/code.tgz" && \
         store_cp "$STORE/runs/$Q/manifest.json" "$W2/manifest.json" && tar -xzf "$W2/code.tgz" -C "$W2"; then
        heartbeat busy "$Q"
        ( export W=$W2 RUN_ID=$Q SKIP_SETUP=1 NO_POWEROFF=1 WORKER=0 VENV=$VENV_DIR CLOUD STORE
          bash "$W2/repo/carhybrid/aws/instance_run.sh" ) > "$W2/instance.log" 2>&1
        say "worker: run $Q ended"
      else
        say "worker: run $Q has no code in S3: skipped"
      fi
      rm -rf "$W2"; idle=0
    else
      sleep 60; idle=$((idle + 1))
      [ "$idle" -ge "${WORKER_IDLE_MIN:-30}" ] && { say "worker: idle ${WORKER_IDLE_MIN:-30} min: stopping"; break; }
    fi
  done
  heartbeat stopped
}
finish() {
  status "${1:-done}"; say "end: ${1:-done}"; push_status
  echo "${1:-done}" | store_cp - "$PREFIX/DONE"
  case "${1:-done}" in failed:*) ;; *) [ "${WORKER:-0}" = 1 ] && worker_loop;; esac   # a broken machine takes no more work
  [ "${NO_POWEROFF:-0}" = 1 ] || self_terminate
  exit 0
}
store_cp "$PREFIX/status.json" "$W/status.json" > /dev/null 2>&1 || true   # a resumed run keeps its record
status setup
( while :; do sleep 60; push_status; done ) & PUSHER=$!
# GCP managed instance group of size 1 (carhybrid/cloud/gcp/launch.sh, DECISIONS Z29): Google recreates a preempted
# machine by itself, and every machine starts here. It counts its launch (launches.txt in the run's folder), and ends
# the group instead of running when the run is already DONE, after MAX_LAUNCHES launches, or past DEADLINE_EPOCH (the
# run's hard stop, every relaunch included). A timer ends the group at the deadline while a case is running.
if [ "$CLOUD" = gcp ] && [ -n "${GCP_MIG:-}" ]; then
  if store_exists "$PREFIX/DONE"; then [ "${NO_POWEROFF:-0}" = 1 ] || end_group "the run is already DONE ($(store_cp "$PREFIX/DONE" - 2>/dev/null))"; exit 0; fi
  LAUNCHES=$( { store_cp "$PREFIX/launches.txt" - 2>/dev/null || true; echo "$(date -u +%FT%TZ) $(instance_id)"; } )
  echo "$LAUNCHES" | grep . | store_cp - "$PREFIX/launches.txt"; NLAUNCH=$(echo "$LAUNCHES" | grep -c .)
  store_rm "$PREFIX/INTERRUPTED" 2>/dev/null || true       # the flag belongs to the machine before this one
  LEFT=$(( ${DEADLINE_EPOCH:-0} - $(date +%s) ))
  say "launch $NLAUNCH of ${MAX_LAUNCHES:-6}; the run's deadline in $(( LEFT / 60 )) min"
  [ "$NLAUNCH" -gt "${MAX_LAUNCHES:-6}" ] && finish "failed: gave up after $(( NLAUNCH - 1 )) launches (MAX_LAUNCHES ${MAX_LAUNCHES:-6})"
  [ "$LEFT" -le 0 ] && finish "stopped: the run's deadline had passed"
  ( sleep "$LEFT"; say "the run's deadline is reached"; finish "stopped: the run's deadline (MAX_HOURS) was reached" ) & DEADLINER=$!
fi
# ---------------------------------------------------------------- spot interruption (AWS deploy 2026-11-30, owner:
# "if it is given that you have 2 minutes remaining ... it actually saves all of the important stuff and then
# terminates the instance"). EC2 posts spot/instance-action ~2 min before it reclaims a spot instance. Every 5 s this
# asks the metadata service; on the notice it saves the running case's partial outputs, its job log, the score /
# DAFoam logs, the memory record and the phase times to $PREFIX/interrupted/<time>/<case>/, marks the run
# INTERRUPTED (never DONE), and shuts down (= terminates). Finished cases are in out/ already. The partial files go to
# interrupted/, NOT out/: RESUME skips a case whose out/<case>/fine_adjoint.json exists, and a case killed during
# fd_check already has one locally. RESUME=<run id> then re-runs only the interrupted case. A rebalance
# recommendation (an earlier, softer signal) only pushes the status and logs. SPOT_WATCH=0 turns it off; IMDS (tests)
# the metadata endpoint.
IMDS=${IMDS:-http://169.254.169.254}
imds_get() {   # path -> body on stdout, exit 0 only on HTTP 200
  local tok code
  tok=$(curl -s -m 3 -X PUT "$IMDS/latest/api/token" -H "X-aws-ec2-metadata-token-ttl-seconds: 300" 2>/dev/null)
  code=$(curl -s -m 3 -o "$W/.imds_body" -w '%{http_code}' -H "X-aws-ec2-metadata-token: $tok" "$IMDS/latest/meta-data/$1" 2>/dev/null)
  [ "$code" = 200 ] && cat "$W/.imds_body"
}
save_interrupted() {   # $1 = the notice; everything here must fit well inside the 2 minutes
  local name ts dst wk o f
  name=$(cat "$W/current_name" 2>/dev/null || echo none); ts=$(date -u +%Y%m%dT%H%M%SZ)
  dst=$PREFIX/interrupted/$ts/$name; wk=$W/tmp/fine_adjoint; o=$R/out/$name
  say "SPOT INTERRUPTION notice: $1; saving case $name to $dst, then terminating"
  status "interrupted: spot $ts" "$name"
  python3 - "$W/status.json" "$name" "$ts" <<'PY'
import json, sys
p, n, ts = sys.argv[1:4]
s = json.load(open(p)); s.setdefault("cases", {}).setdefault(n, {}).update({"interrupted": "spot " + ts})
s.setdefault("interruptions", []).append({"case": n, "time": ts})
json.dump(s, open(p, "w"), indent=1)
PY
  # order = what a resume needs most, first (GCP gives ~30 s, AWS 2 min): the INTERRUPTED flag, then any finished
  # adjoint function not yet in storage (hours of GMRES each), then status and logs
  echo "$1" | store_cp - "$PREFIX/INTERRUPTED" 2>/dev/null
  for x in D L; do                                        # a finished adjoint function not yet in storage (checkpoint 3)
    [ -f "$wk/daf/dafoam_done_$x.json" ] && ! store_exists "$PREFIX/ckpt/$name/dafoam_done_$x.json" \
      && store_cp "$wk/daf/dafoam_done_$x.npz" "$PREFIX/ckpt/$name/dafoam_done_$x.npz" \
      && store_cp "$wk/daf/dafoam_done_$x.json" "$PREFIX/ckpt/$name/dafoam_done_$x.json" && say "flushed adjoint $x checkpoint"
  done
  push_status                                             # status, instance log, the job log
  mkdir -p "$W/interrupted"; f=$W/interrupted
  [ -f "$W/current_job.log" ] && cp "$W/current_job.log" "$f/job.log"
  for x in phases.txt mem.tsv make_case.log; do [ -f "$wk/$x" ] && cp "$wk/$x" "$f/${x%.*}.log"; done
  # the tail of DAFoam's log: 50 MB on AWS (2 min), 5 MB on GCP (~30 s); SAVE_LOG_BYTES overrides
  [ -f "$wk/dafoam.out" ] && tail -c "${SAVE_LOG_BYTES:-$([ "$CLOUD" = gcp ] && echo 5000000 || echo 50000000)}" "$wk/dafoam.out" > "$f/dafoam_partial.log"
  echo "$1" > "$f/spot_notice.json"
  store_sync_results "$f" "$dst" 2>/dev/null
  [ -d "$o" ] && store_sync_results "$o" "$dst/out" 2>/dev/null   # the case's own partial results (json, logs, npz)
  [ -d "$o/fd" ] && store_sync_results "$o/fd" "$dst/out/fd" 2>/dev/null
  say "saved; terminating"; push_status
}
spot_watch() {
  local n rebal=0
  while :; do
    if n=$(imds_get spot/instance-action) && [ -n "$n" ]; then
      ( save_interrupted "$n" ) & local sp=$! i
      for i in $(seq 100); do kill -0 $sp 2>/dev/null || break; sleep 1; done   # at most 100 s of the 120
      kill $sp 2>/dev/null
      [ "${NO_POWEROFF:-0}" = 1 ] || { sync; shutdown -h now; }
      return
    fi
    if [ $rebal = 0 ] && imds_get events/recommendations/rebalance > /dev/null; then
      rebal=1; say "spot rebalance recommendation (interruption risk raised): status and logs pushed"; push_status
    fi
    sleep "${SPOT_POLL_S:-5}"
  done
}
# GCP spot preemption (owner 2026-12-05: "if Google Cloud tells that they'll be terminating the instance, it backs up
# everything"). GCP sets the metadata value instance/preempted to TRUE and sends an ACPI shutdown; about 30 s later the
# machine is stopped hard (and deleted: --instance-termination-action=DELETE). Polled every GCP_POLL_S (2) s; on TRUE
# the same save_interrupted as AWS runs, cut off after GCP_SAVE_S (25) s, then shutdown. Large state (checkpoints 1-3)
# is uploaded as it is made, so the notice only has to move the flag, unsaved adjoint functions and logs. GCE_MD
# (tests) the metadata endpoint.
GCE_MD=${GCE_MD:-http://metadata.google.internal/computeMetadata/v1}
gcp_watch() {
  local v
  while :; do
    v=$(curl -s -m 3 -H "Metadata-Flavor: Google" "$GCE_MD/instance/preempted" 2>/dev/null)
    if [ "$v" = TRUE ]; then
      ( save_interrupted "{\"cloud\": \"gcp\", \"preempted\": \"$(date -u +%FT%TZ)\"}" ) & local sp=$! i
      for i in $(seq "${GCP_SAVE_S:-25}"); do kill -0 $sp 2>/dev/null || break; sleep 1; done
      kill $sp 2>/dev/null
      [ "${NO_POWEROFF:-0}" = 1 ] || { sync; shutdown -h now; }
      return
    fi
    sleep "${GCP_POLL_S:-2}"
  done
}
WATCHER=
if [ "$CLOUD" = aws ] && [ "${SPOT_WATCH:-1}" = 1 ]; then spot_watch & WATCHER=$!; fi   # its lines go to the instance log
if [ "$CLOUD" = gcp ] && [ "${SPOT_WATCH:-1}" = 1 ]; then gcp_watch & WATCHER=$!; fi
trap 'kill $PUSHER $WATCHER ${DEADLINER:-} 2>/dev/null' EXIT
say "run $RUN_ID on $(nproc) cores, $(awk '/MemTotal/{printf "%.0f", $2/1048576}' /proc/meminfo) GB RAM;" \
    "$(df -h / | awk 'NR==2{print $4}') disk free; hard stop after ${MAX_HOURS:-?} h"

# ---------------------------------------------------------------- 1. the machine (as the workflow's setup step)
cd "$R" || finish "failed: no code at $R"
PY_DEPS=$(python3 -c "import json; print(json.load(open('$M'))['py_deps'])")
if [ "${SKIP_SETUP:-0}" != 1 ]; then
  export DEBIAN_FRONTEND=noninteractive
  for i in 1 2 3 4 5 6; do timeout 300 apt-get update -q && break; sleep 20; done
  for i in 1 2 3 4; do apt-get install -y -q git curl ca-certificates docker.io libopengl0 libglu1-mesa libegl1 libgl1 \
       libgomp1 libxkbcommon0 && break; sleep 30; done
  systemctl enable --now docker
  # Python 3.11, as actions/setup-python gives the workflow (the pinned deps are tested there): uv's standalone build
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh || finish "failed: uv install"
  uv python install 3.11 && uv venv -q --allow-existing -p 3.11 "$VENV_DIR" || finish "failed: python 3.11"
  . "$VENV_DIR/bin/activate"
  # shellcheck disable=SC2086
  uv pip install -q $PY_DEPS || finish "failed: python deps"
  OF_DEBS=$W/ofdebs bash adj/.github/scripts/install_openfoam.sh || finish "failed: OpenFOAM install"
  for i in 1 2 3; do docker pull -q dafoam/opt-packages:v5.1.1 && break; sleep 30; done
  docker image inspect dafoam/opt-packages:v5.1.1 > /dev/null || finish "failed: DAFoam image"
else
  [ -f "$VENV_DIR/bin/activate" ] || finish "failed: no Python environment at $VENV_DIR (SKIP_SETUP=1 needs the one setup made)"
  . "$VENV_DIR/bin/activate"
fi
python seedhybrid/patch_adj.py adj || finish "failed: patch_adj"
# before the first score, not only before DAFoam (fine_adjoint.sh applies it again; idempotent): M1 fixes the score's
# decomposePar (carhybrid/patch_daf.py)
python carhybrid/patch_daf.py adj || finish "failed: patch_daf"
# the builder is vendored in the repository (no run-time patches)
# OpenFOAM's bashrc reads unset variables: source it without -u (as the workflow, whose steps have no -u)
set +u; [ -f /usr/lib/openfoam/openfoam2412/etc/bashrc ] && . /usr/lib/openfoam/openfoam2412/etc/bashrc; set -u
export OMPI_MCA_rmaps_base_oversubscribe=1 OMPI_MCA_hwloc_base_use_hwthreads_as_cpus=1 \
       OMPI_ALLOW_RUN_AS_ROOT=1 OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1
RUNNER_NAME="ec2-$(cat /sys/devices/virtual/dmi/id/board_asset_tag 2>/dev/null || hostname)"; export RUNNER_NAME RUNNER_ENVIRONMENT=aws-ec2
say "setup done: $(python --version 2>&1), OpenFOAM $([ -f /usr/lib/openfoam/openfoam2412/etc/bashrc ] && echo v2412 || echo MISSING)," \
    "docker $(docker --version 2>/dev/null | cut -d, -f1)"
push_status

# ---------------------------------------------------------------- 2. the cases, one at a time
# each case's environment = the workflow's fine_adjoint step env (same defaults)
python3 - "$M" "$W/cases" <<'PY'
import json, shlex, sys
from pathlib import Path
m = json.load(open(sys.argv[1])); d = Path(sys.argv[2]); d.mkdir(exist_ok=True)
dom = json.dumps(m["domain_m"])
for i, c in enumerate(m["cases"]):
    g = lambda k, v="": "" if c.get(k) is None else str(c.get(k)).lower() if isinstance(c.get(k), bool) else str(c.get(k))
    u = c.get("u", "zero"); u = u if isinstance(u, str) else json.dumps(u)
    lay = c.get("layout", "team"); lay = lay if isinstance(lay, str) else json.dumps(lay)
    env = {"NAME": c["name"], "LAYOUT": lay, "U": u or "zero", "K": g("k") or "0",
           "BG_DIV": g("bg_div") or str(m["bg_div"]), "GRID": g("grid"), "NP": g("np"), "SCORE_NP": g("score_np"),
           "WING": g("wing"), "WING_GRAD": g("wing_grad"),
           "GENOME": g("genome") if c.get("type") == "evo" else "", "GENOME_KIND": g("kind") if c.get("type") == "evo" else "",
           "GENOME_PROJECT": g("project"),
           "GATE_DOMAIN_JSON": dom, "DAF_PRIMAL_ONLY": "1" if c.get("primal_only") else "",
           "DAF_FUNCS": g("funcs") or "D,L", "DAF_PRIMAL_ITERS": g("daf_primal_iters") or "300",
           "DAF_GMRES_TOL": g("gmres_tol") or "1e-6", "DAF_GMRES_ITERS": g("gmres_iters") or "6000",
           "DAF_GMRES_RESTART": g("gmres_restart") or "200", "DAF_PC_FILL": g("pc_fill") or "0",
           "DAF_PC_LEVEL": g("pc_level") or "1",
           # frozen geometry (carhybrid/fixtures, owner 2026-11-30): the car is unpacked, nothing is built
           "FIXTURE": g("fixture"),
           # the geometry-free gradient check after the case (carhybrid/fd_check.sh)
           "FD": "1" if c.get("fd") else "", "FD_TARGET": g("fd_target"), "FD_SIGMA_MM": g("fd_sigma_mm"),
           # owner 2026-12-01 (DECISIONS Z14): the score's iterations (audit/run_case.py; also the fd scores) and
           # "no adjoint on a flow that failed F2"
           "SCORE_ITERS": g("score_iters"), "F2_REQUIRED": "1" if c.get("f2_required") else "",
           # owner 2026-12-01 (DECISIONS Z15): stop the score once the last 500 iterations' drag passes F2's test
           "SCORE_STOP_STEADY": "1" if c.get("stop_when_steady") else "",
           # owner 2026-12-01 (DECISIONS Z16): the mean-flow adjoint: the score averages its fields from this iteration
           # (patch_daf MF1-MF3), DAFoam starts from the means, gate F2m (fine_adjoint.sh)
           "CARHYBRID_MEANFLOW_START": g("meanflow_start"),
           # owner 2026-12-01 (DECISIONS Z17): start from another case's stored score, mean flow and colouring
           "SEED_CKPT": g("seed_ckpt"), "FD_ONLY_IF_F3": "1" if c.get("fd_only_if_f3") else "",
           # owner 2026-12-05 (DECISIONS Z35): first-order upwind steady adjoint (fd_check stays production linearUpwind)
           "DAF_UPWIND": "1" if c.get("daf_upwind") else "",
           # owner 2026-12-06 (DECISIONS Z37): unlayered fine mesh + upwind primal for adjoint (fd_check stays layered linearUpwind)
           "CARHYBRID_NO_LAYERS": "1" if c.get("no_layers") else "",
           "CARHYBRID_SCORE_RES": g("score_res"),
           "CFD_DIV_U": g("cfd_div_u")}
    (d / f"{i:02d}_{c['name']}.env").write_text("".join(f"export {k}={shlex.quote(v)}\n" for k, v in env.items()))
PY
STOP_ON_FAIL=$(python3 -c "import json; print(1 if json.load(open('$M')).get('stop_on_fail', True) else 0)")
# MPI ranks: one per PHYSICAL core (sparse CFD is memory-bandwidth bound: a second hyperthread per core adds little and
# each DAFoam rank costs its own ~0.5 GB of baseline memory). The score uses them all too: on GitHub it keeps the audit
# protocol's 4 ranks, but here its only job is the converged state DAFoam starts from (gate F1 compares DAFoam with
# it; the line search scores candidates on GitHub with 4 ranks), and 4 ranks would take ~2 h of a 64-192-core machine.
PHYS=$(lscpu -p=Core,Socket 2>/dev/null | grep -v '^#' | sort -u | wc -l); [ "$PHYS" -gt 0 ] 2>/dev/null || PHYS=$(nproc)
say "MPI ranks default: $PHYS (physical cores; $(nproc) vCPU)"
mkdir -p "$R/out" "$W/tmp"
for E in "$W"/cases/*.env; do
  ( . "$E"; echo "$NAME" ) > "$W/current_name"; NAME=$(cat "$W/current_name")
  status running "$NAME"; say "case $NAME: start"; push_status
  # resume (launch.sh RESUME=<run_id>): a case already finished in this run's S3 folder is not run again
  # (only a case that produced its product: fine_adjoint.json is written by failed cases too, which are run again;
  # review 2026-11-30)
  # a case with "fd": true is finished only with its gradient check's verdict too (fd_check.json; AWS deploy
  # 2026-11-30: a check stopped by an interruption or a harness bug is otherwise never run again)
  # When only the check is missing, the check alone runs again on the stored score and sensitivities (FD_ONLY): the
  # gradient itself is not recomputed.
  WANT_FD=$( . "$E"; echo "${FD:-}" ); FD_ONLY=
  if store_exists "$PREFIX/out/$NAME/grad.json" || store_exists "$PREFIX/out/$NAME/dafoam_primal.json"; then
    if [ -z "$WANT_FD" ] || store_exists "$PREFIX/out/$NAME/fd_check.json"; then
      say "case $NAME: already in storage, skipped"; continue; fi
    FD_ONLY=1; say "case $NAME: gradient in storage, its gradient check is not: running fd_check only"
  fi
  # memory guard (owner 2026-11-30: the machine has 512 GB): the case's peak predicted from the cases already measured
  # (this run's out/ and MEM_HISTORY, e.g. the repository's carhybrid/results): peak = a + b x cells, cells from
  # bg_div by the measured power law. A case predicted over MEM_FRAC (0.92) of RAM is skipped, not run into the OOM
  # killer hours in. MEM_GUARD=0 turns it off.
  if [ "${MEM_GUARD:-1}" = 1 ] && [ -z "$FD_ONLY" ]; then
    MEMV=$(python3 - "$E" "out" "${MEM_HISTORY:-}" "${MEM_FRAC:-0.92}" <<'PY'
import glob, json, re, sys
import numpy as np
env, here, hist, frac = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
kv = dict(re.findall(r"export (\w+)='?([^'\n]*)'?", open(env).read()))
bg = float(kv.get("BG_DIV") or 12.889)
ram = int(open("/proc/meminfo").read().split("MemTotal:")[1].split()[0]) / 1048576
pts = []
for f in glob.glob(f"{here}/*/fine_adjoint.json") + (glob.glob(f"{hist}/fz_*/*/fine_adjoint.json") if hist else []):
    try:
        j = json.load(open(f)); r = j.get("resources") or {}
        cells, pk = j.get("cells"), r.get("peak_GB_whole_machine")
        case = json.load(open(f.replace("fine_adjoint.json", "result.json"))).get("case") or {}
        b = float(case.get("bg_div")) if isinstance(case, dict) and case.get("bg_div") else None
        if cells and pk and not j.get("primal_only"):
            pts.append((float(cells), float(pk), b))
    except Exception:
        pass
# the case's cells: measured at this bg_div if any case was, else the team car's known counts (f0 note in
# request.json, p0's 2,121,126 at 12.889), else a power law on cases >= 0.5 M cells only (a 129 k-cell smoke point
# steepened the fit to 2.50 M at 12.889 and skipped a case that fits: review 2026-11-30)
KNOWN = {4.5: 0.129e6, 8.12: 0.74e6, 10.23: 1.24e6, 12.889: 2.121e6}
same = [c for c, _, b in pts if b and abs(b - bg) < 1e-3]
big = [(c, b) for c, _, b in pts if b and c >= 0.5e6]
if same:
    cells = float(np.mean(same))
elif any(abs(bg - k) < 1e-3 for k in KNOWN):
    cells = next(v for k, v in KNOWN.items() if abs(bg - k) < 1e-3)
elif len({b for _, b in big}) >= 2:
    p = np.polyfit(np.log([b for _, b in big]), np.log([c for c, _ in big]), 1)
    cells = float(np.exp(np.polyval(p, np.log(bg))))
elif pts:
    c0, _, b0 = max((x for x in pts if x[2]), key=lambda x: x[0], default=(pts[0][0], 0, bg))
    cells = c0 * (bg / b0) ** 2.4
else:
    cells = None
if cells is None or len({round(c) for c, _, _ in pts}) < 2:
    print(f"ok no prediction yet ({len(pts)} measured case(s)); RAM {ram:.0f} GB"); sys.exit()
# peak against cells: the cases >= 0.5 M cells when there are two, else all
use = [(c, pk) for c, pk, _ in pts if c >= 0.5e6]
if len({round(c) for c, _ in use}) < 2:
    use = [(c, pk) for c, pk, _ in pts]
a1, a0 = np.polyfit([c for c, _ in use], [pk for _, pk in use], 1)
pred = a0 + a1 * cells
print(("skip" if pred > frac * ram else "ok") + f" predicted {pred:.0f} GB at ~{cells / 1e6:.2f} M cells (RAM {ram:.0f} GB, limit {frac * ram:.0f})")
PY
)
    say "case $NAME: memory: $MEMV"
    if [[ "$MEMV" == skip* ]]; then
      mkdir -p "out/$NAME"; echo "{\"skipped\": \"memory: $MEMV\"}" > "out/$NAME/skipped.json"
      store_sync_results "out/$NAME" "$PREFIX/out/$NAME"
      python3 - "$W/status.json" "$NAME" "$MEMV" <<'PY'
import json, sys
p, n, why = sys.argv[1:4]
s = json.load(open(p)); s.setdefault("cases", {})[n] = {"exit": None, "skipped": "memory: " + why}
json.dump(s, open(p, "w"), indent=1)
PY
      continue
    fi
  fi
  ( . "$E"; NP=${NP:-$PHYS}; SCORE_NP=${SCORE_NP:-$PHYS}
    export NP SCORE_NP CAR=$W/car_$NAME RUNNER_TEMP=$W/tmp ADJ=adj EVO=. OUT=out/$NAME
    rm -rf "$CAR"
    if [ -n "${FIXTURE:-}" ]; then                # frozen geometry: unpacked and checked against the manifest, never built
      FX=carhybrid/fixtures/$FIXTURE.tgz
      [ -f "$FX" ] || { echo "no fixture $FX"; exit 1; }
      python3 -c "import hashlib, json, sys; m = json.load(open('carhybrid/fixtures/manifest.json'))['cars']['$FIXTURE'];
h = hashlib.sha256(open('$FX', 'rb').read()).hexdigest(); sys.exit(0 if h == m['sha256'] and m['legal'] else 'fixture $FIXTURE: sha256 or legality does not match the manifest')" || exit 1
      mkdir -p "$CAR" "$OUT"; tar -xzf "$FX" -C "$CAR"
      cp "$CAR/rec.json" "$OUT/"; [ -f "$CAR/genome.json" ] && cp "$CAR/genome.json" "$CAR/genome_in.json" "$OUT/" 2>/dev/null
      echo "fixture $FIXTURE: $(sha256sum "$FX" | cut -c1-12), built at $(python3 -c "import json; print(json.load(open('carhybrid/fixtures/manifest.json'))['frozen_sha'][:10])")"
    elif [ -n "${GENOME:-}" ]; then               # an evolution genome (carhybrid/EVOLUTION.md): projected, then built
      mkdir -p "$OUT"
      if [ "${GENOME_PROJECT:-}" = lp ]; then
        python -W ignore carhybrid/genome.py project "$GENOME" "$OUT/genome_in.json" "$OUT/project.json" 2>&1 | tail -2
      elif [ "${GENOME_PROJECT:-}" = none ]; then
        cp "$GENOME" "$OUT/genome_in.json"
      else
        python -W ignore carhybrid/genome.py csg "$GENOME" "$OUT/genome_in.json" || cp "$GENOME" "$OUT/genome_in.json"
      fi
      python -W ignore carhybrid/make_car.py . --genome "$OUT/genome_in.json" "$CAR" > "$OUT/make_car.log" 2>&1
      python -W ignore carhybrid/genome.py fitback "$OUT/genome_in.json" "$CAR/evo" "$OUT/genome.json" || cp "$OUT/genome_in.json" "$OUT/genome.json"
      cp "$CAR/rec.json" "$OUT/" 2>/dev/null || true
      python -W ignore carhybrid/genome.py descr "$CAR/evo" "$OUT/descr.json" "$OUT/genome.json" || true
    fi
    if [ -n "$FD_ONLY" ]; then                    # the stored case's score and sensitivities; the check only
      for f in result.json dafoam_sens.npz dafoam_sens.json fine_adjoint.json grad.json resources.json steady.json; do
        store_cp "$PREFIX/out/$NAME/$f" "$OUT/$f" 2>/dev/null || true; done
      NP=$PHYS bash carhybrid/fd_check.sh || echo "fd_check: could not be run"
      exit 0
    fi
    # checkpoints (spot interruptions, owner 2026-12-01): a resumed case does not redo what is stored. ckpt_l1 = the
    # score's outputs + the DAFoam case as make_case built it (after the score); ckpt_l2 = the DAFoam case after its
    # renumbering and Jacobian colouring (run_docker.sh keeps a colouring for the same mesh), written when DAFoam logs
    # the colouring complete. GMRES itself cannot be checkpointed (DAFoam restarts it). CKPT=0 turns both off.
    CK=$PREFIX/ckpt/$NAME; WK=$W/tmp/fine_adjoint; RD=$W/tmp/restore_$NAME; rm -rf "$RD"
    # SEED_CKPT=<run id>/<case> (owner 2026-12-01, DECISIONS Z17): a case on the SAME car, mesh size, frame and
    # protocol as an earlier case (fz_gmres: only the solver settings differ) starts from that case's stored score,
    # mean flow and colouring when it has no checkpoint of its own. Its adjoint solves are never taken from the seed.
    SRC=$CK
    SEED=$STORE/runs/${SEED_CKPT%%/*}/ckpt/${SEED_CKPT#*/}
    if ! store_exists "$CK/ckpt_l1.tar" && [ -n "${SEED_CKPT:-}" ] && store_exists "$SEED/ckpt_l1.tar"; then
      SRC=$SEED; echo "checkpoint: seeding from $SEED_CKPT (same mesh and flow; adjoint solved here)"
    fi
    if [ "${CKPT:-1}" = 1 ] && store_exists "$SRC/ckpt_l1.tar" && ! store_exists "$SRC/BAD" && ! store_exists "$CK/BAD"; then
      mkdir -p "$RD"; TAG=
      store_cp "$SRC/ckpt_l1.tar" "$RD/l1.tar" && tar -xf "$RD/l1.tar" -C "$RD" && TAG=ckpt_l1; rm -f "$RD/l1.tar"
      if [ -n "$TAG" ] && store_exists "$SRC/ckpt_l2.tar" && store_cp "$SRC/ckpt_l2.tar" "$RD/l2.tar"; then
        rm -rf "$RD/daf" && tar -xf "$RD/l2.tar" -C "$RD" && TAG=ckpt_l2; rm -f "$RD/l2.tar"
      fi
      if [ -n "$TAG" ] && [ -d "$RD/daf" ]; then              # + any adjoint function already finished (patch_daf D3)
        for x in D L; do
          if store_exists "$CK/dafoam_done_$x.json" && store_cp "$CK/dafoam_done_$x.npz" "$RD/daf/dafoam_done_$x.npz" \
             && store_cp "$CK/dafoam_done_$x.json" "$RD/daf/dafoam_done_$x.json"; then TAG="$TAG+$x"; fi
        done
      fi
      if [ -n "$TAG" ] && [ -d "$RD/daf" ]; then export FA_RESTORE_DIR=$RD FA_RESTORE_TAG=$TAG; echo "checkpoint: restoring $TAG from $CK"
      else echo "checkpoint: $CK could not be restored: the case runs from the start"; rm -rf "$RD"; fi
    fi
    CKW=
    if [ "${CKPT:-1}" = 1 ]; then
      export CKPT_LOCAL=$W/ckpt/$NAME; rm -rf "$CKPT_LOCAL"; mkdir -p "$CKPT_LOCAL"
      ( l1=; l2=; case "${FA_RESTORE_TAG:-}" in ckpt_l2*) l2=stored;; esac; [ -n "${FA_RESTORE_TAG:-}" ] && l1=stored
        while :; do                                       # until the case ends (killed below)
          for x in D L; do                                # checkpoint 3: an adjoint function the moment it is solved
            if [ -f "$WK/daf/dafoam_done_$x.json" ] && [ ! -f "$CKPT_LOCAL/done_$x" ]; then
              store_cp "$WK/daf/dafoam_done_$x.npz" "$CK/dafoam_done_$x.npz" && store_cp "$WK/daf/dafoam_done_$x.json" "$CK/dafoam_done_$x.json" \
                && { touch "$CKPT_LOCAL/done_$x"; echo "[ckpt $(date -u +%T)] checkpoint 3: adjoint $x solved and stored"; }
            fi
          done
          if [ -z "$l1" ] && [ -f "$CKPT_LOCAL/ckpt_l1.tar" ]; then
            store_cp "$CKPT_LOCAL/ckpt_l1.tar" "$CK/ckpt_l1.tar" && { l1=1; rm -f "$CKPT_LOCAL/ckpt_l1.tar"; echo "[ckpt $(date -u +%T)] checkpoint 1 (score + case) stored"; }
          fi
          if [ -n "$l1" ] && [ -z "$l2" ] && grep -q -F "Coloring... Completed" "$WK/dafoam.out" 2>/dev/null; then
            if ls "$WK"/daf/*[Cc]oloring* > /dev/null 2>&1; then
              tar -cf "$CKPT_LOCAL/ckpt_l2.tar" -C "$WK" --exclude='daf/processor*' --exclude='daf/log.*' daf \
                && store_cp "$CKPT_LOCAL/ckpt_l2.tar" "$CK/ckpt_l2.tar" \
                && { l2=1; echo "[ckpt $(date -u +%T)] checkpoint 2 (renumbered case + colouring $(ls "$WK"/daf/ | grep -i coloring | tr '\n' ' ')) stored, $(du -h "$CKPT_LOCAL/ckpt_l2.tar" | cut -f1)"; }
              rm -f "$CKPT_LOCAL/ckpt_l2.tar"
            else l2=none; echo "[ckpt] colouring complete but no colouring file in the case folder: no checkpoint 2"; fi
          fi
          sleep 10
        done ) & CKW=$!
    fi
    bash carhybrid/fine_adjoint.sh; RC_FA=$?
    [ -n "$CKW" ] && { sleep 1; kill "$CKW" 2>/dev/null; }
    rm -rf "$RD"
    # a case that failed after a restore never restores that checkpoint again (a broken one would fail every resume)
    [ "$RC_FA" != 0 ] && [ -n "${FA_RESTORE_TAG:-}" ] && echo "case failed after restoring $FA_RESTORE_TAG" | store_cp - "$CK/BAD"
    # the gradient goes to storage BEFORE its check (fix 2026-12-01): an interruption during fd_check then resumes as
    # fd_check only (FD_ONLY above) instead of recomputing the gradient; before, out/ was stored only at the case's end
    [ "$RC_FA" = 0 ] && { store_sync_results "$OUT" "$PREFIX/out/$NAME" && echo "gradient stored before fd_check"; }
    # fd_only_if_f3 (owner 2026-12-01, DECISIONS Z21): no gradient check on a drag adjoint that did not converge; the
    # skip is written as fd_check.json so a resume does not run it either
    if [ -n "${FD:-}" ] && [ "$RC_FA" = 0 ] && [ "${FD_ONLY_IF_F3:-}" = 1 ] && \
       ! python3 -c "import json, sys; sys.exit(0 if json.load(open('$OUT/fine_adjoint.json')).get('F3_pass') is True else 1)" 2>/dev/null; then
      echo '{"skipped": "F3 did not pass (fd_only_if_f3, DECISIONS Z21)", "pass": null}' > "$OUT/fd_check.json"
      echo "fd_check skipped: F3 did not pass"; FD=
    fi
    if [ -n "${FD:-}" ] && [ "$RC_FA" = 0 ]; then         # the geometry-free gradient check on the same car and frame
      NP=$PHYS bash carhybrid/fd_check.sh || echo "fd_check: could not be run"
    fi
    exit $RC_FA ) > "$W/current_job.log" 2>&1
  RC=$?
  # (an fd_check-only rerun keeps the case's own job.log in storage: its log goes beside it)
  mkdir -p "out/$NAME"; cp "$W/current_job.log" "out/$NAME/job${FD_ONLY:+_fd_only}.log"; rm -f "$W/current_job.log"
  # the results as the workflow's collect step keeps them (json, logs, npz up to 90 MB, renders), then to S3
  store_sync_results "out/$NAME" "$PREFIX/out/$NAME"
  GATES=$(python3 - "out/$NAME/fine_adjoint.json" <<'PY'
import json, sys
try: f = json.load(open(sys.argv[1]))
except Exception: f = {}
fd = {}
try: fd = json.load(open(sys.argv[1].replace("fine_adjoint.json", "fd_check.json")))
except Exception: pass
print(json.dumps({k: f.get(k) for k in ("F1_pass", "F2_pass", "F3_pass", "F1_dafoam_vs_pipeline_drag", "F2_span_mN",
                                        "pipeline_drag_mN", "dafoam_D_mN", "cells")}
                 | {"peak_GB": (f.get("resources") or {}).get("peak_GB_whole_machine"),
                    "wall_s": (f.get("resources") or {}).get("job_wall_s")}
                 | ({"FD_pass": fd.get("pass"), "FD_ratio": (fd.get("pairs", {}).get("p1") or {}).get("ratio")} if fd else {})))
PY
)
  python3 - "$W/status.json" "$NAME" "$RC" "$GATES" <<'PY'
import json, sys
p, n, rc, g = sys.argv[1:5]
s = json.load(open(p)); s.setdefault("cases", {})[n] = {"exit": int(rc), **json.loads(g)}
json.dump(s, open(p, "w"), indent=1)
PY
  say "case $NAME: exit $RC $GATES"; push_status
  rm -rf "$W/car_$NAME" "$W/tmp/fine_adjoint"
  # a gate known to be missed (False) or a failed job stops the batch: nothing downstream runs on a failed gate
  if [ "$STOP_ON_FAIL" = 1 ]; then
    if [ "$RC" != 0 ] || echo "$GATES" | grep -qE '"F[13]_pass": false'; then finish "stopped after $NAME (exit $RC)"; fi
  fi
done
finish "done"
