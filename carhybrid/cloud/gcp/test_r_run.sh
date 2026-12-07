#!/bin/bash
# On-VM autonomous orchestrator for Stage 1 — Test R continuation (g2 -> g6 -> 4-frame paired confirm)
# on a single GCP Toronto n2-highmem-64 spot instance (64 vCPU / 32 physical cores / 512 GB RAM).
#
# - Picks up directly from GitHub's completed g0 + g1 state (carhybrid/evolve/R/state.json).
# - Runs WORKERS=10 parallel workers (np=4, mesh_np=1: exact DECISIONS Z24 parity with GitHub).
# - Uploads every finished case + .case_done immediately to GCS, and snapshots state after every
#   advance(), so any spot preemption resumes cleanly without redoing finished cases.
# - After g6 finishes, automatically runs the pre-registered 4-frame paired confirm batch
#   (top 3 surfaces + top 3 levelset + REF_team x 4 frames = 28 cases) and computes the >= 3 SE
#   winner decision + Q18 seed survival + Q20 operator summary.
# - Deletes its own Managed Instance Group (end_group) when DONE, when MAX_HOURS deadline passes,
#   or after MAX_LAUNCHES preemptions.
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
MAX_LAUNCHES=${MAX_LAUNCHES:-8}
DEADLINE_EPOCH=${DEADLINE_EPOCH:-$(( $(date +%s) + 16 * 3600 ))}
GCE_MD="http://metadata.google.internal/computeMetadata/v1"

. "$REPO/carhybrid/cloud/store.sh"
export PATH=$PATH:/snap/bin:/usr/local/bin

say() { echo "[test_r $(date -u +%FT%TZ)] $*"; }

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
  [ -f "$W/test_r_progress.json" ] && store_cp "$W/test_r_progress.json" "$PREFIX/test_r_progress.json" 2>/dev/null || true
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
      carhybrid/evolve/R carhybrid/evolve/batches carhybrid/request.json \
      -C "$W" test_r_progress.json status.json 2>/dev/null
  ) && mv "$W/state_snapshot.tgz.tmp" "$W/state_snapshot.tgz" \
    && store_cp "$W/state_snapshot.tgz" "$PREFIX/state_snapshot.tgz" 2>/dev/null || true
}

# Restore prior status if resuming after spot preemption
store_cp "$PREFIX/status.json" "$W/status.json" 2>/dev/null || true
store_cp "$PREFIX/test_r_progress.json" "$W/test_r_progress.json" 2>/dev/null || true

# Launch counter guard
LAUNCH_TAG="$(hostname)_$(date -u +%Y%m%dT%H%M%SZ)"
echo "$LAUNCH_TAG" | store_cp - "$PREFIX/launches/$LAUNCH_TAG" 2>/dev/null || true
NLAUNCH=$(store_ls "$PREFIX/launches/" | wc -l)
say "launch #$NLAUNCH (max $MAX_LAUNCHES); deadline epoch $DEADLINE_EPOCH (now $(date +%s))"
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
  [ -f "$REPO/test_r_progress.json" ] && mv "$REPO/test_r_progress.json" "$W/test_r_progress.json"
  [ -f "$REPO/status.json" ] && mv "$REPO/status.json" "$W/status.json"
fi
[ -f "$W/test_r_progress.json" ] || echo '{}' > "$W/test_r_progress.json"

stage_get() { python3 -c "import json,sys; print(json.load(open('$W/test_r_progress.json')).get(sys.argv[1], ''))" "$1"; }
stage_set() {
  python3 - "$W/test_r_progress.json" "$1" "$2" <<'PY'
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
                ["bash", str(repo / "carhybrid/cloud/gcp/test_r_case.sh"), batch, str(cj), str(slot)],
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

# ================================================================== STAGE 1: EVOLUTION g2 -> g6
if [ "$(stage_get evolution)" != "done" ]; then
  say "================ STAGE 1 TEST R: EVOLUTION CONTINUATION ================"
  while :; do
    BATCH=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/R/state.json")); print((st.get("pending") or {}).get("batch") or "")')
    STATUS=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/R/state.json")); print(st.get("status") or "")')
    GEN=$(python3 -c 'import json; st=json.load(open("carhybrid/evolve/R/state.json")); print(st.get("gen"))')
    say "current state: status=$STATUS gen=$GEN pending=$BATCH"
    [ -n "$BATCH" ] || break
    run_batch "$BATCH" "$WORKERS"
    set +e
    python carhybrid/evolve.py advance "carhybrid/results/$BATCH" "gcp_${RUN_ID}" 2>&1 | tee "$W/evo_adv_${BATCH}.log"
    ARC=${PIPESTATUS[0]}
    set -e
    say "evolve advance($BATCH) rc=$ARC"
    save_state_snapshot
    if [ "$ARC" -eq 3 ]; then
      break
    elif [ "$ARC" -ne 0 ]; then
      say "ERROR: evolve advance returned $ARC"
      finish "failed: evolve advance($BATCH) rc=$ARC"
    fi
  done
  python carhybrid/evolve.py status R 2>&1 | tee "$W/evo_status_final.log" || true
  stage_set evolution done
fi

# ================================================================== STAGE 2: 4-FRAME PAIRED CONFIRM (TOP 3 S + TOP 3 L + TEAM)
if [ "$(stage_get confirm)" != "done" ]; then
  say "================ STAGE 1 TEST R: 4-FRAME PAIRED CONFIRM ================"
  if [ "$(stage_get confirm)" != "running" ]; then
    python - "$REPO" <<'PY'
import json, sys
from pathlib import Path
repo = Path(sys.argv[1])
sys.path.insert(0, str(repo / "carhybrid"))
import evolve as EV

S = json.loads((repo / "carhybrid/evolve/R/state.json").read_text())
picks = {}
cases = []
for kind in S["kinds"]:
    # Prefer >=2-frame elites first, top up with 1-frame posterior mean if fewer than 3
    r2 = EV.ranked(S, kind, 2)
    r1 = EV.ranked(S, kind, 1)
    top3 = list(dict.fromkeys(r2 + r1))[:3]
    picks[kind] = top3
    for gid in top3:
        r = S["designs"][gid]
        for k in (0, 1, 2, 3):
            cases.append({
                "name": f"evo_R_confirm_{gid}_k{k}",
                "type": "evo",
                "mode": "score",
                "kind": kind,
                "genome": r.get("genome_given") or r["genome"],
                "k": k,
                "id": gid,
            })
for k in (0, 1, 2, 3):
    cases.append({
        "name": f"evo_R_confirm_REF_team_k{k}",
        "type": "score",
        "layout": "team",
        "k": k,
        "id": "REF_team",
    })
(repo / "carhybrid/evolve/batches/evo_R_confirm.json").write_text(json.dumps(cases, indent=1) + "\n")
(repo / "carhybrid/evolve/R/confirm_picks.json").write_text(json.dumps({"picks": picks, "n_cases": len(cases)}, indent=1) + "\n")
print("confirm picks:", picks, "total cases:", len(cases))
PY
    stage_set confirm running
  fi
  run_batch "evo_R_confirm" "$WORKERS"
  stage_set confirm done
fi

# ================================================================== FINAL REPORT & PACKAGING
say "================ COMPUTING TEST R PRE-REGISTERED DECISION REPORT ================"
python - "$REPO" "$W" <<'PY'
import json, sys
from pathlib import Path
import numpy as np

repo, w = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(repo / "carhybrid"))
import loop as LP

S = json.loads((repo / "carhybrid/evolve/R/state.json").read_text())
picks = json.loads((repo / "carhybrid/evolve/R/confirm_picks.json").read_text())["picks"]

# 1. Confirm 4-frame race times via loop.frame_score (same race model as bo.py & evolve.py)
conf_dir = repo / "carhybrid/results/evo_R_confirm"
ids = picks.get("surfaces", []) + picks.get("levelset", []) + ["REF_team"]
conf = {}
for cid in ids:
    frames = {}
    for k in (0, 1, 2, 3):
        cname = f"evo_R_confirm_{cid}_k{k}"
        T, se, info = LP.frame_score(str(conf_dir), cname, str(repo))
        if T is not None:
            frames[str(k)] = {
                "T_s": float(T), "se_s": float(se),
                "drag_mN": info.get("drag_mN"), "lift_mN": info.get("lift_mN"),
                "mass_g": info.get("mass_g"),
            }
    ts = [v["T_s"] for v in frames.values()]
    conf[cid] = {
        "kind": "REF" if cid == "REF_team" else S["designs"][cid]["kind"],
        "op": None if cid == "REF_team" else S["designs"][cid].get("op"),
        "gen": None if cid == "REF_team" else S["designs"][cid].get("gen"),
        "frames": frames,
        "n_frames": len(ts),
        "T_mean_s": float(np.mean(ts)) if ts else None,
        "T_sd_ms": float(np.std(ts, ddof=1) * 1e3) if len(ts) >= 2 else None,
    }

def paired(a_id, b_id):
    fa, fb = conf[a_id]["frames"], conf[b_id]["frames"]
    ks = sorted(set(fa) & set(fb))
    if len(ks) < 2:
        return None
    d = np.array([fa[k]["T_s"] - fb[k]["T_s"] for k in ks])
    mean_ms = float(d.mean() * 1e3)
    se_ms = float(d.std(ddof=1) / np.sqrt(len(d)) * 1e3)
    t_stat = float(mean_ms / se_ms) if se_ms > 0 else None
    return {
        "a": a_id, "b": b_id, "frames": ks,
        "delta_k_ms": [round(float(x * 1e3), 3) for x in d],
        "mean_ms": round(mean_ms, 3), "se_ms": round(se_ms, 3),
        "t_stat": round(t_stat, 2) if t_stat is not None else None,
        "a_beats_b_by_3SE": bool(mean_ms <= -3.0 * se_ms),
        "b_beats_a_by_3SE": bool(mean_ms >= 3.0 * se_ms),
    }

best_s = min((cid for cid in picks.get("surfaces", []) if conf[cid]["T_mean_s"] is not None), key=lambda c: conf[c]["T_mean_s"], default=None)
best_l = min((cid for cid in picks.get("levelset", []) if conf[cid]["T_mean_s"] is not None), key=lambda c: conf[c]["T_mean_s"], default=None)
h2h = paired(best_s, best_l) if best_s and best_l else None
winner = "tie (keep both with adaptive share)"
if h2h:
    if h2h["a_beats_b_by_3SE"]:
        winner = f"surfaces ({best_s})"
    elif h2h["b_beats_a_by_3SE"]:
        winner = f"levelset ({best_l})"

# 2. Q18 seed-family ancestry of all scored designs & top elites
des = S["designs"]
def root_seed(gid):
    seen = set()
    cur = gid
    while cur in des and cur not in seen:
        seen.add(cur)
        ps = des[cur].get("parents") or []
        if not ps:
            return des[cur].get("op")
        cur = ps[0]
    return "unknown"

anc_scored, anc_top = {}, {}
for gid, d in des.items():
    if d.get("status") == "scored":
        fam = f"{d['kind']}:{root_seed(gid)}"
        anc_scored[fam] = anc_scored.get(fam, 0) + 1
for cid in picks.get("surfaces", []) + picks.get("levelset", []):
    anc_top[cid] = {"kind": des[cid]["kind"], "root_seed": root_seed(cid), "op": des[cid].get("op"), "gen": des[cid].get("gen")}

# 3. Fitback check across all levelset designs
fb_airs = []
fb_fails = 0
for gid, d in des.items():
    fb = d.get("fitback")
    if isinstance(fb, dict):
        if fb.get("failed"):
            fb_fails += 1
        cp = fb.get("centre_plane") or {}
        if cp.get("frac_air") is not None:
            fb_airs.append(cp["frac_air"])

summary = {
    "status": S.get("status"),
    "gen": S.get("gen"),
    "share_final": S.get("share"),
    "history": S.get("history"),
    "confirm_picks": picks,
    "confirm": conf,
    "best_surfaces": best_s,
    "best_levelset": best_l,
    "head_to_head_S_minus_L": h2h,
    "best_S_vs_team": paired(best_s, "REF_team") if best_s else None,
    "best_L_vs_team": paired(best_l, "REF_team") if best_l else None,
    "decision_winner": winner,
    "q18_ancestry_scored": anc_scored,
    "q18_top_elites_ancestry": anc_top,
    "fitback_levelset_checked": len(fb_airs),
    "fitback_fails": fb_fails,
    "fitback_max_centre_air": max(fb_airs) if fb_airs else None,
}
(w / "test_r_summary.json").write_text(json.dumps(summary, indent=1, default=str) + "\n")
print(json.dumps(summary, indent=1, default=str))
PY

mkdir -p "$W/bundle"
cp "$W"/evo_*.log "$W/test_r_summary.json" "$W/test_r_progress.json" "$W/status.json" "$W/bundle/" 2>/dev/null || true
(
  cd "$REPO" && tar -czf "$W/test_r_results.tgz" \
    --exclude='*.stl' --exclude='*.vtu' --exclude='*.vtk' --exclude='*_case_input.json' \
    carhybrid/evolve/R carhybrid/evolve/batches carhybrid/results \
    -C "$W" bundle
)
store_cp "$W/test_r_summary.json" "$PREFIX/test_r_summary.json"
store_cp "$W/test_r_results.tgz" "$PREFIX/test_r_results.tgz"
say "uploaded test_r_summary.json and test_r_results.tgz ($(du -h "$W/test_r_results.tgz" | cut -f1))"

finish "done: Stage 1 Test R complete"
