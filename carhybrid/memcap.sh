# Memory cap and peak-memory record for one step of a GitHub-hosted case job (sourced by .github/workflows/carhybrid.yml).
#
#   source carhybrid/memcap.sh; memcap_enter <tag> <RAM GB> <swap GB> <out dir>
#
# Moves the step's shell (and so everything it starts) into its own cgroup with memory.max / memory.swap.max, and on
# exit writes <out dir>/resources_<tag>.json: wall time, peak memory (RAM, swap; page cache included), OOM kills.
# Why: a build that grows past the 16 GB runner (bo_1 2026-12-05: B002's pass 1 at 15.5 GB; B000's runner "lost
# communication" 47 min into its build, no log, no record) starves the runner's own agent and the job dies with nothing.
# Capped, the kernel kills the build inside its cgroup: the job goes on, writes its record ("build failed (-9)") and the
# driver sees an engine failure, not a lost job. Off (no-op) on self-hosted machines and without cgroup v2.
memcap_enter() {
  local tag=$1 ram=$2 swap=$3 out=$4
  MEMCAP_TAG=$tag; MEMCAP_OUT=$out; MEMCAP_T0=$(date +%s); MEMCAP_CG=
  mkdir -p "$out"
  trap memcap_report EXIT
  [ "${RUNNER_ENVIRONMENT:-}" = github-hosted ] || return 0
  [ -f /sys/fs/cgroup/cgroup.controllers ] || { echo "::warning::memcap: no cgroup v2, $tag not capped"; return 0; }
  grep -qw memory /sys/fs/cgroup/cgroup.subtree_control || echo +memory | sudo tee /sys/fs/cgroup/cgroup.subtree_control > /dev/null || true
  local cg=/sys/fs/cgroup/carhybrid_$tag
  if sudo mkdir -p "$cg" && echo $((ram * 1073741824)) | sudo tee "$cg/memory.max" > /dev/null \
     && echo $((swap * 1073741824)) | sudo tee "$cg/memory.swap.max" > /dev/null \
     && echo $$ | sudo tee "$cg/cgroup.procs" > /dev/null; then
    MEMCAP_CG=$cg; echo "memcap: $tag capped at ${ram} GB RAM + ${swap} GB swap ($cg)"
  else
    echo "::warning::memcap: could not cap $tag"
  fi
}

memcap_report() {
  local rc=$?
  [ -n "${MEMCAP_TAG:-}" ] || return $rc
  python3 - "$MEMCAP_OUT/resources_$MEMCAP_TAG.json" "${MEMCAP_CG:-}" "$MEMCAP_T0" "$rc" <<'PY' || true
import json, os, sys, time
out, cg, t0, rc = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
def rd(f):
    try:
        return open(os.path.join(cg, f)).read()
    except OSError:
        return None
gb = lambda v: round(int(v) / 1073741824, 2) if v and v.strip().isdigit() else None
ev = dict(l.split() for l in (rd("memory.events") or "").splitlines() if len(l.split()) == 2)
cap = (rd("memory.max") or "").strip()
d = {"wall_s": int(time.time()) - t0, "exit_code": rc, "capped": bool(cg), "cap_GB": gb(cap) if cap.isdigit() else None,
     "peak_GB": gb(rd("memory.peak")), "swap_peak_GB": gb(rd("memory.swap.peak")),
     "oom_kill": int(ev.get("oom_kill", 0)) if ev else None, "max_events": int(ev.get("max", 0)) if ev else None}
json.dump(d, open(out, "w"), indent=1)
print("memcap:", json.dumps(d))
if d["oom_kill"]:
    print(f"::warning::memcap: the step hit its {d['cap_GB']} GB cap and the kernel killed {d['oom_kill']} process(es)")
PY
  return $rc
}
