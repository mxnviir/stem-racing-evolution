#!/bin/bash
# On-VM autonomous orchestrator for Stage 2 — Test L (GCP Toronto n2-highmem-64 spot):
#   Phase 1: Shared g0 (evo_L3_g0, 10 seeds) -> immediately uploads $PREFIX/g0_results.tgz for BO-0 on GitHub
#   Phase 2: BO-3 (L3) g1..g6 (6x20 jobs) -> finishes L3 completely
#   Phase 3: BO-4 (L4) share g0 -> g1..L4_MAX_GEN (default g1..g3, advancing g3 -> writes evo_L4_g4 + genomes/)
#   Phase 4: Integrity check (0 missing genomes across L3 & L4) -> uploads test_l_results.tgz -> self-deletes MIG + template
#
# Preemption-safe: per-case .case_done GCS checkpointing, state_snapshot.tgz (including genomes/) after every advance(),
# 2s preemption watcher, 58h hard self-delete deadline, and MAX_LAUNCHES guard.
set -uo pipefail

W=${W:-/opt/ch}
REPO=$W/repo
VENV_DIR=$W/venv
SLOTS_DIR=$W/slots
ADJ_BASE=$W/adj_base
STORE=${STORE:?STORE}
RUN_ID=${RUN_ID:?RUN_ID}
PREFIX="$STORE/runs/$RUN_ID"
WORKERS=${WORKERS:-10}
L4_MAX_GEN=${L4_MAX_GEN:-3}
MAX_LAUNCHES=${MAX_LAUNCHES:-14}
DEADLINE_EPOCH=${DEADLINE_EPOCH:-$(( $(date +%s) + 58 * 3600 ))}
GCE_MD="http://metadata.google.internal/computeMetadata/v1"

. "$REPO/carhybrid/cloud/store.sh"
export PATH=$PATH:/snap/bin:/usr/local/bin

say() { echo "[test_l $(date -u +%FT%TZ)] $*"; }

update_status() {
  python3 - "$W/status.json" "$1" "${2:-}" <<'PY'
import json, sys, time
p, phase, detail = sys.argv[1:4]
try:
    s = json.load(open(p))
except Exception:
    s = {"batches": {}}
s.update({"phase": phase, "detail": detail or None, "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
json.dump(s, open(p, "w"), indent=1)
PY
}

push_status() {
  store_cp "$W/instance.log" "$PREFIX/instance.log" 2>/dev/null || true
  store_cp "$W/status.json" "$PREFIX/status.json" 2>/dev/null || true
  [ -f "$W/test_l_progress.json" ] && store_cp "$W/test_l_progress.json" "$PREFIX/test_l_progress.json" 2>/dev/null || true
  true
}

end_group() {
  local reason=${1:-done}
  local rg=${GCP_REGION:-}
  [ -n "$rg" ] || rg=$(curl -s -m 5 -H "Metadata-Flavor: Google" "$GCE_MD/instance/zone" | awk -F/ '{print $NF}' | sed 's/-[a-z]$//')
  say "ending managed instance group ${GCP_MIG:-none} in $rg: $reason"
  push_status
  if [ -n "${GCP_MIG:-}" ] && [ -n "$rg" ]; then
    gcloud compute instance-groups managed delete "$GCP_MIG" --region "$rg" --quiet \
      || gcloud compute instance-groups managed resize "$GCP_MIG" --region "$rg" --size 0 --quiet || true
    gcloud compute instance-templates delete "$GCP_MIG" --quiet 2>/dev/null || true
  else
    local nm zn
    nm=$(curl -s -m 5 -H "Metadata-Flavor: Google" "$GCE_MD/instance/name" 2>/dev/null || true)
    zn=$(curl -s -m 5 -H "Metadata-Flavor: Google" "$GCE_MD/instance/zone" 2>/dev/null | awk -F/ '{print $NF}' || true)
    [ -n "$nm" ] && [ -n "$zn" ] && gcloud compute instances delete "$nm" --zone "$zn" --quiet || true
  fi
  sync
  shutdown -h now
}

finish() {
  local msg=${1:-done}
  update_status "$msg"
  say "FINISH: $msg"
  push_status
  echo "$msg" | store_cp - "$PREFIX/DONE" 2>/dev/null || true
  end_group "$msg"
  exit 0
}

save_state_snapshot() {
  (
    cd "$REPO" && tar -czf "$W/state_snapshot.tgz.tmp" \
      carhybrid/evolve/L3 carhybrid/evolve/L4 carhybrid/evolve/batches carhybrid/request.json \
      -C "$W" test_l_progress.json status.json 2>/dev/null
  ) && mv "$W/state_snapshot.tgz.tmp" "$W/state_snapshot.tgz" \
    && store_cp "$W/state_snapshot.tgz" "$PREFIX/state_snapshot.tgz" 2>/dev/null || true
}

# Restore prior status if resuming after spot preemption
store_cp "$PREFIX/status.json" "$W/status.json" 2>/dev/null || true
store_cp "$PREFIX/test_l_progress.json" "$W/test_l_progress.json" 2>/dev/null || true

# Launch counter guard
LAUNCH_TAG="$(hostname)_$(date -u +%Y%m%dT%H%M%SZ)"
echo "$LAUNCH_TAG" | store_cp - "$PREFIX/launches/$LAUNCH_TAG" 2>/dev/null || true
NLAUNCH=$(store_ls "$PREFIX/launches/" | wc -l)
say "launch #$NLAUNCH (max $MAX_LAUNCHES); deadline epoch $DEADLINE_EPOCH (now $(date +%s)); L4_MAX_GEN=$L4_MAX_GEN"
if store_exists "$PREFIX/DONE"; then
  say "DONE already exists in GCS: ending group immediately"
  end_group "already done"
fi
if [ "$NLAUNCH" -gt "$MAX_LAUNCHES" ]; then
  finish "failed: exceeded MAX_LAUNCHES=$MAX_LAUNCHES"
fi
if [ "$(date +%s)" -ge "$DEADLINE_EPOCH" ]; then
  finish "failed: deadline already passed"
fi

# Background status pusher (60s), deadline watchdog (30s), and GCP preemption watcher (2s)
( while :; do sleep 60; push_status; done ) & PUSHER=$!
(
  while :; do
    if [ "$(date +%s)" -ge "$DEADLINE_EPOCH" ]; then
      say "DEADLINE REACHED: saving snapshot and ending group"
      save_state_snapshot
      finish "stopped: deadline reached"
    fi
    sleep 30
  done
) & DEADLINER=$!
(
  while :; do
    v=$(curl -s -m 3 -H "Metadata-Flavor: Google" "$GCE_MD/instance/preempted" 2>/dev/null || true)
    if [ "$v" = "TRUE" ]; then
      say "GCP PREEMPTION NOTICE: flushing state snapshot and status"
      echo "{\"preempted\": \"$(date -u +%FT%TZ)\"}" | store_cp - "$PREFIX/INTERRUPTED" 2>/dev/null || true
      save_state_snapshot
      push_status
      sync
      shutdown -h now
      exit 0
    fi
    sleep 2
  done
) & WATCHER=$!
trap 'kill $PUSHER $DEADLINER $WATCHER 2>/dev/null || true' EXIT

say "host: $(nproc) vCPU, $(awk '/MemTotal/{printf "%.0f", $2/1048576}' /proc/meminfo) GB RAM, $(df -h / | awk 'NR==2{print $4}') free, WORKERS=$WORKERS"
update_status setup "installing system, python 3.11, openfoam v2412 (no docker needed for arch A)"
push_status

# ------------------------------------------------------------------ 1. One-time machine setup (NO Docker!)
cd "$REPO" || finish "failed: missing $REPO"
PY_DEPS=$(python3 -c '
import re
t = open(".github/workflows/carhybrid.yml").read()
m = re.search(r"^\s*PY_DEPS:\s*(.+)$", t, re.M)
print(m.group(1).strip())
')

export DEBIAN_FRONTEND=noninteractive
if [ ! -f "$VENV_DIR/bin/activate" ] || [ ! -f /usr/lib/openfoam/openfoam2412/etc/bashrc ]; then
  for i in 1 2 3 4 5 6; do timeout 300 apt-get update -q && break; sleep 20; done
  for i in 1 2 3 4; do
    apt-get install -y -q git curl ca-certificates time libopengl0 libglu1-mesa libegl1 libgl1 libgomp1 libxkbcommon0 && break
    sleep 30
  done
  command -v uv >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh || finish "failed: uv install"
  uv python install 3.11 && uv venv -q --allow-existing -p 3.11 "$VENV_DIR" || finish "failed: python 3.11"
  . "$VENV_DIR/bin/activate"
  # shellcheck disable=SC2086
  uv pip install -q $PY_DEPS || finish "failed: python deps"
  rm -rf "$ADJ_BASE" && cp -r vendor/adjoint "$ADJ_BASE"
  OF_DEBS="$W/ofdebs" bash "$ADJ_BASE/.github/scripts/install_openfoam.sh" || finish "failed: OpenFOAM install"
else
  . "$VENV_DIR/bin/activate"
  [ -d "$ADJ_BASE" ] || cp -r vendor/adjoint "$ADJ_BASE"
fi

python seedhybrid/patch_adj.py "$ADJ_BASE" || finish "failed: patch_adj"
python carhybrid/patch_mesh.py "$ADJ_BASE" || finish "failed: patch_mesh"
python carhybrid/patch_daf.py "$ADJ_BASE" || finish "failed: patch_daf"
rm -rf "$REPO/adj" && cp -a "$ADJ_BASE" "$REPO/adj"

set +u
. /usr/lib/openfoam/openfoam2412/etc/bashrc
set -u
export OMPI_MCA_rmaps_base_oversubscribe=1 OMPI_MCA_hwloc_base_use_hwthreads_as_cpus=1
export OMPI_ALLOW_RUN_AS_ROOT=1 OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1
export REPO ADJ_BASE SLOTS_DIR

DOMAIN_JSON=$(python3 -c 'import json; print(json.dumps(json.load(open("carhybrid/request.json"))["domain_m"]))')
DEFAULT_BGDIV=$(python3 -c 'import json; print(json.load(open("carhybrid/request.json"))["bg_div"])')
export DOMAIN_JSON DEFAULT_BGDIV

say "setup complete: $(python --version 2>&1), OpenFOAM v2412"
rm -rf "$SLOTS_DIR" && mkdir -p "$SLOTS_DIR"

# Restore state snapshot from GCS if resuming after preemption
if store_exists "$PREFIX/state_snapshot.tgz"; then
  say "restoring state_snapshot.tgz from GCS"
  store_cp "$PREFIX/state_snapshot.tgz" "$W/state_snapshot.tgz"
  tar -xzf "$W/state_snapshot.tgz" -C "$REPO" 2>/dev/null || true
  [ -f "$REPO/test_l_progress.json" ] && mv "$REPO/test_l_progress.json" "$W/test_l_progress.json"
  [ -f "$REPO/status.json" ] && mv "$REPO/status.json" "$W/status.json"
fi
[ -f "$W/test_l_progress.json" ] || echo '{}' > "$W/test_l_progress.json"

stage_get() { python3 -c "import json,sys; print(json.load(open('$W/test_l_progress.json')).get(sys.argv[1], ''))" "$1"; }
stage_set() {
  python3 - "$W/test_l_progress.json" "$1" "$2" <<'PY'
import json, sys
p, k, v = sys.argv[1:4]
d = json.load(open(p)); d[k] = v; json.dump(d, open(p, "w"), indent=1)
PY
  save_state_snapshot
  push_status
}

# ------------------------------------------------------------------ 2. Parallel batch runner
run_batch() {
  local batch=$1
  local workers=${2:-$WORKERS}
  say "=== RUN BATCH $batch (workers=$workers) ==="
  update_status "batch:$batch" "workers=$workers"
  push_status
  python3 - "$batch" "$workers" "$REPO" "$PREFIX" "$W/status.json" <<'PY'
import concurrent.futures, json, queue, subprocess, sys, threading, time
from pathlib import Path

batch, workers, repo, prefix, status_p = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], Path(sys.argv[5])

def load_cases(b):
    for p in (repo / f"carhybrid/evolve/batches/{b}.json", repo / f"carhybrid/loop/batches/{b}.json"):
        if p.exists():
            return json.loads(p.read_text())
    r = json.loads((repo / "carhybrid/request.json").read_text())
    if b in r["batches"]:
        return r["batches"][b]
    raise SystemExit(f"batch {b} not found")

cases = load_cases(batch)
print(f"[pool {batch}] {len(cases)} cases, workers={workers}", flush=True)
slots = queue.Queue()
for i in range(workers):
    slots.put(i)
lock = threading.Lock()
done_cnt = 0
active = {}

def update_batch_status():
    with lock:
        try:
            s = json.loads(status_p.read_text())
        except Exception:
            s = {"batches": {}}
        s.setdefault("batches", {})[batch] = {
            "total": len(cases), "done": done_cnt, "active": dict(active),
            "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        s["updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        status_p.write_text(json.dumps(s, indent=1))

def gcs_exists(uri):
    return subprocess.run(["gcloud", "storage", "ls", uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

def run_one(c):
    global done_cnt
    name = c["name"]
    out = repo / "carhybrid" / "results" / batch / name
    gcs_dir = f"{prefix}/results/{batch}/{name}"
    slot = slots.get()
    t0 = time.time()
    try:
        with lock:
            active[name] = {"slot": slot, "started": time.strftime("%H:%M:%SZ", time.gmtime())}
        update_batch_status()
        if gcs_exists(f"{gcs_dir}/.case_done"):
            out.mkdir(parents=True, exist_ok=True)
            ok_dl = False
            for _try in range(3):
                r_dl = subprocess.run(["gcloud", "storage", "cp", "--quiet", f"{gcs_dir}/*", str(out) + "/"])
                if r_dl.returncode == 0 and (out / ".case_done").exists():
                    ok_dl = True
                    break
                time.sleep(5)
            if ok_dl:
                print(f"[pool {batch}] SKIP {name} (already done in GCS)", flush=True)
                return name, 0, 0.0
            print(f"[pool {batch}] WARN: failed to restore {name} from GCS; rerunning", flush=True)
        out.mkdir(parents=True, exist_ok=True)
        cj = out / "_case_input.json"
        cj.write_text(json.dumps(c, indent=1))
        log_f = out / "case_driver.log"
        with open(log_f, "w") as lf:
            proc = subprocess.run(
                ["bash", str(repo / "carhybrid/cloud/gcp/test_l_case.sh"), batch, str(cj), str(slot)],
                stdout=lf, stderr=subprocess.STDOUT, cwd=str(repo),
            )
        rc = proc.returncode
        for f in out.iterdir():
            if not f.is_file() or f.name == "_case_input.json":
                continue
            sz = f.stat().st_size
            if f.suffix in (".json", ".log", ".out", ".md", ".png") and sz < 5 * 1024 * 1024:
                subprocess.run(["gcloud", "storage", "cp", "--quiet", str(f), f"{gcs_dir}/{f.name}"], check=False)
            elif f.suffix == ".npz" and sz < 90 * 1024 * 1024:
                subprocess.run(["gcloud", "storage", "cp", "--quiet", str(f), f"{gcs_dir}/{f.name}"], check=False)
        (out / ".case_done").write_text(f"rc={rc}\n")
        subprocess.run(["gcloud", "storage", "cp", "--quiet", str(out / ".case_done"), f"{gcs_dir}/.case_done"], check=False)
        dt = round(time.time() - t0, 1)
        verdict = ""
        try:
            rec = json.loads((out / "rec.json").read_text()) if (out / "rec.json").exists() else {}
            res = json.loads((out / "result.json").read_text()) if (out / "result.json").exists() else {}
            verdict = f"legal={rec.get('legal')} drag_mN={res.get('drag_mN')} cells={res.get('cells')} wall_s={res.get('wall_s')}"
        except Exception:
            pass
        print(f"[pool {batch}] DONE {name} rc={rc} dt={dt}s {verdict}", flush=True)
        return name, rc, dt
    finally:
        with lock:
            active.pop(name, None)
            done_cnt += 1
        update_batch_status()
        slots.put(slot)

with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
    futs = [ex.submit(run_one, c) for c in cases]
    for fut in concurrent.futures.as_completed(futs):
        fut.result()
print(f"[pool {batch}] ALL {len(cases)} CASES FINISHED", flush=True)
PY
  push_status
}

# ================================================================== PHASE 1: SHARED g0 (evo_L3_g0, 10 seeds)
if [ "$(stage_get shared_g0)" != "done" ]; then
  say "================ PHASE 1: SHARED g0 (evo_L3_g0, 10 seeds) ================"
  run_batch "evo_L3_g0" "$WORKERS"
  # Immediately upload g0_results.tgz so BO-0 (L0) on GitHub can ingest it without waiting for L3 g1..g6
  (
    cd "$REPO" && tar -czf "$W/g0_results.tgz" \
      --exclude='*.stl' --exclude='*.vtu' --exclude='*.vtk' --exclude='*_case_input.json' \
      carhybrid/results/evo_L3_g0
  )
  store_cp "$W/g0_results.tgz" "$PREFIX/g0_results.tgz"
  say "uploaded $PREFIX/g0_results.tgz ($(du -h "$W/g0_results.tgz" | cut -f1))"
  set +e
  python carhybrid/evolve.py advance "carhybrid/results/evo_L3_g0" "gcp_${RUN_ID}" 2>&1 | tee "$W/evo_adv_evo_L3_g0.log"
  ARC=${PIPESTATUS[0]}
  set -e
  say "L3 advance(evo_L3_g0) rc=$ARC"
  [ "$ARC" -eq 0 ] || finish "failed: L3 advance(evo_L3_g0) rc=$ARC"
  stage_set shared_g0 done
fi

# ================================================================== PHASE 2: BO-3 (L3) g1 -> g6
if [ "$(stage_get L3)" != "done" ]; then
  say "================ PHASE 2: BO-3 (L3) g1 -> g6 ================"
  while :; do
    BATCH=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/L3/state.json")); print((st.get("pending") or {}).get("batch") or "")')
    STATUS=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/L3/state.json")); print(st.get("status") or "")')
    GEN=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/L3/state.json")); print(st.get("gen"))')
    say "L3 state: status=$STATUS gen=$GEN pending=$BATCH"
    [ -n "$BATCH" ] || break
    run_batch "$BATCH" "$WORKERS"
    set +e
    python carhybrid/evolve.py advance "carhybrid/results/$BATCH" "gcp_${RUN_ID}" 2>&1 | tee "$W/evo_adv_${BATCH}.log"
    ARC=${PIPESTATUS[0]}
    set -e
    say "L3 advance($BATCH) rc=$ARC"
    save_state_snapshot
    if [ "$ARC" -eq 3 ]; then
      break
    elif [ "$ARC" -ne 0 ]; then
      say "ERROR: L3 advance returned $ARC"
      finish "failed: L3 advance($BATCH) rc=$ARC"
    fi
  done
  python carhybrid/evolve.py status L3 2>&1 | tee "$W/evo_status_L3.log" || true
  stage_set L3 done
fi

# ================================================================== PHASE 3: BO-4 (L4) share g0 -> g1..L4_MAX_GEN
if [ "$(stage_get L4)" != "done" ]; then
  say "================ PHASE 3: BO-4 (L4) share g0 -> g1..g${L4_MAX_GEN} ================"
  # Ensure evo_L3_g0 results are present locally (in case of preemption before L4 share)
  if [ ! -d "$REPO/carhybrid/results/evo_L3_g0" ] && store_exists "$PREFIX/g0_results.tgz"; then
    store_cp "$PREFIX/g0_results.tgz" "$W/g0_results.tgz"
    tar -xzf "$W/g0_results.tgz" -C "$REPO"
  fi
  if [ "$(stage_get L4_g0_shared)" != "done" ]; then
    set +e
    python carhybrid/evolve.py share "carhybrid/results/evo_L3_g0" L4 2>&1 | tee "$W/evo_share_L4_g0.log"
    SRC=${PIPESTATUS[0]}
    set -e
    say "L4 share(evo_L3_g0) rc=$SRC"
    [ "$SRC" -eq 0 ] || finish "failed: L4 share(evo_L3_g0) rc=$SRC"
    stage_set L4_g0_shared done
  fi
  while :; do
    BATCH=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/L4/state.json")); print((st.get("pending") or {}).get("batch") or "")')
    STATUS=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/L4/state.json")); print(st.get("status") or "")')
    GEN=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/L4/state.json")); print(st.get("gen"))')
    say "L4 state: status=$STATUS gen=$GEN pending=$BATCH (stop after gen $L4_MAX_GEN)"
    [ -n "$BATCH" ] || break
    if [ "$GEN" -gt "$L4_MAX_GEN" ]; then
      say "L4 reached gen $GEN (> L4_MAX_GEN=$L4_MAX_GEN); ready for GitHub handoff ($BATCH)"
      break
    fi
    run_batch "$BATCH" "$WORKERS"
    set +e
    python carhybrid/evolve.py advance "carhybrid/results/$BATCH" "gcp_${RUN_ID}" 2>&1 | tee "$W/evo_adv_${BATCH}.log"
    ARC=${PIPESTATUS[0]}
    set -e
    say "L4 advance($BATCH) rc=$ARC"
    save_state_snapshot
    if [ "$ARC" -eq 3 ]; then
      break
    elif [ "$ARC" -ne 0 ]; then
      say "ERROR: L4 advance returned $ARC"
      finish "failed: L4 advance($BATCH) rc=$ARC"
    fi
  done
  python carhybrid/evolve.py status L4 2>&1 | tee "$W/evo_status_L4.log" || true
  stage_set L4 done
fi

# ================================================================== PHASE 4: INTEGRITY CHECK & PACKAGING
say "================ PHASE 4: GENOME INTEGRITY CHECK & PACKAGING ================"
python3 - "$REPO" <<'PY' || finish "failed: genome integrity check"
import json, sys
from pathlib import Path

repo = Path(sys.argv[1])
missing = []
for camp in ("L3", "L4"):
    st = json.loads((repo / f"carhybrid/evolve/{camp}/state.json").read_text())
    for gid, d in st["designs"].items():
        for key in ("genome", "genome_given"):
            gp = d.get(key)
            if gp and not (repo / gp).exists():
                missing.append((camp, gid, key, gp))
    pend = st.get("pending") or {}
    for c in pend.get("cases") or []:
        gp = c.get("genome")
        if gp and not (repo / gp).exists():
            missing.append((camp, c.get("name"), "pending", gp))
assert not missing, f"MISSING GENOMES: {missing[:10]} (total {len(missing)})"
print(f"OK: 0 missing genomes across L3 and L4 state.json + pending batches")
PY

mkdir -p "$W/bundle"
cp "$W"/evo_*.log "$W/test_l_progress.json" "$W/status.json" "$W/bundle/" 2>/dev/null || true
(
  cd "$REPO" && tar -czf "$W/test_l_results.tgz" \
    --exclude='*.stl' --exclude='*.vtu' --exclude='*.vtk' --exclude='*_case_input.json' \
    carhybrid/evolve/L3 carhybrid/evolve/L4 carhybrid/evolve/batches carhybrid/results \
    -C "$W" bundle
)
store_cp "$W/test_l_results.tgz" "$PREFIX/test_l_results.tgz"
say "uploaded test_l_results.tgz ($(du -h "$W/test_l_results.tgz" | cut -f1))"

finish "done: Stage 2 Test L GCP work complete (g0 + L3 g1..g6 + L4 g1..g${L4_MAX_GEN})"
