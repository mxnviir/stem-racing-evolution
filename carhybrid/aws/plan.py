"""The test campaign, in order, with what each stage proves, where it runs, what it needs first, and whether it is done
(read from the committed results). carhybrid/aws/README.md section 2 and carhybrid/ARCHITECTURES.md sections 1, 5, 6.

    python carhybrid/aws/plan.py status          every stage: done / ready / waiting (on what) / failed, and the next
                                                 command to run
    python carhybrid/aws/plan.py preflight       before any AWS money: the fast unit tests, then every AWS batch
                                                 packaged by launch.sh with DRY_RUN=1 (manifest, code, user data)

Where: "github" = the carhybrid workflow (set "launch" in carhybrid/request.json to the batch, commit, push; results
land in carhybrid/results/<batch>/); "aws" = carhybrid/aws/launch.sh on your computer (results with fetch.sh into
carhybrid/results/<batch>/); "local" = this checkout.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "carhybrid" / "results"

# the fast unit tests that guard what the AWS stages use (each file well under a minute; the slow builder suites run on
# GitHub in evo_tests.yml)
UNIT_TESTS = [   # what the AWS tests use (owner 2026-11-30: not the geometry engine; the fixtures are frozen)
    "carhybrid/tests/test_com_grad.py", "carhybrid/tests/test_bo_model.py", "carhybrid/tests/test_loop.py",
    "carhybrid/tests/test_evolve.py", "carhybrid/tests/test_grad.py", "carhybrid/tests/test_fd_check.py",
    "carhybrid/tests/test_gcp_costguard.py",
    "car/race/tests",
]
AWS_BATCHES = ["fz_smoke", "fz_f0", "fz_p1f", "fz_org_adj", "fz_gmres"]


def _cases(batch):
    d = RES / batch
    return sorted(p for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def _fa(batch):
    """fine_adjoint.json of each case of an AWS batch: (n cases, n with F1-F3 passed, n failed a gate)."""
    cs = _cases(batch)
    ok = bad = 0
    for c in cs:
        try:
            f = json.loads((c / "fine_adjoint.json").read_text())
        except (OSError, ValueError):
            bad += 1
            continue
        g = [f.get("F1_pass"), f.get("F2_pass"), f.get("F3_pass")]
        ok += all(v is True for v in g)
        bad += any(v is False for v in g)
    return len(cs), ok, bad


def _legal(batch):
    cs = _cases(batch)
    n = sum(1 for c in cs if (c / "rec.json").exists())
    legal = 0
    for c in cs:
        try:
            legal += bool(json.loads((c / "rec.json").read_text()).get("legal"))
        except (OSError, ValueError):
            pass
    return n, legal


def check_build(batch, need_all=True, need=None, prefix=""):
    """need: at least this many legal among the cases whose folder starts with prefix (org_build: 5 of the 6 G3 seeds,
    or G3's 'converged on >= 5 of 6' can not be met whatever the adjoint does)."""
    cs = [c for c in _cases(batch) if c.name.startswith(prefix)] if prefix else _cases(batch)
    if not cs:
        return "pending", "no results yet"
    legal = 0
    for c in cs:
        try:
            legal += bool(json.loads((c / "rec.json").read_text()).get("legal"))
        except (OSError, ValueError):
            pass
    n = len(cs)
    ok = legal >= need if need is not None else (legal == n if need_all else legal > 0)
    return ("done" if ok else "failed"), f"{legal} of {n} legal" + (f" (need {need})" if need is not None else "")


def check_aws(batch, min_ok=None):
    n, ok, bad = _fa(batch)
    if not n:
        return "pending", "no results yet"
    need = n if min_ok is None else min_ok
    return ("done" if ok >= need else "failed"), f"{ok} of {n} cases passed F1-F3 ({bad} missed a gate)"


def check_fixtures():
    p = ROOT / "carhybrid/fixtures/manifest.json"
    if not p.exists():
        return "pending", "not built (push carhybrid/fixtures/request.json: carhybrid_fixtures.yml)"
    m = json.loads(p.read_text())
    want = json.loads((ROOT / "carhybrid/fixtures/request.json").read_text())["cars"]
    have = [c for c in want if (m.get("cars") or {}).get(c, {}).get("legal")]
    return ("done" if "team" in have else "failed"), f"{len(have)} of {len(want)} legal fixtures: {', '.join(have)}"


def check_fd(batch, min_ok=1):
    cs = _cases(batch)
    ok = sum(1 for c in cs if (c / "fd_check.json").exists() and json.loads((c / "fd_check.json").read_text()).get("pass"))
    n = sum(1 for c in cs if (c / "fd_check.json").exists())
    return ok >= min_ok, f"fd_check {ok} of {n} passed"


def check_selected():
    """S1: org_cand built and 6 legal seeds selected into org_adj (org_gates.py select)."""
    st = ROOT / "carhybrid/evolve/org/state.json"
    n, legal = [a + b for a, b in zip(_legal("org_cand"), _legal("org_cand_more"))]
    if not n:
        return "pending", "no results yet"
    s = json.loads(st.read_text()) if st.exists() else {}
    if not s.get("selected_from"):
        return "pending", f"{legal} of {n} candidates legal; run org_gates.py select carhybrid/results/org_cand"
    k = len(s.get("ids") or [])
    return ("done" if k >= 6 else "failed"), f"{legal} of {n} candidates legal; {k} selected"


def check_g3():
    p = ROOT / "carhybrid/evolve/org/gates.json"
    if not p.exists():
        return "pending", "not judged (org_gates.py judge)"
    g = json.loads(p.read_text())
    ok = bool((g.get("G3") or {}).get("pass"))
    return ("done" if ok else "failed"), f"G3 {'passed' if ok else 'failed'}: {json.dumps(g.get('G3'))[:160]}"


def check_campaign(name):
    p = ROOT / "carhybrid/evolve" / name / "state.json"
    if not p.exists():
        return "pending", "not started"
    s = json.loads(p.read_text())
    return ("done" if s.get("status") == "done" else "running"), f"generation {s.get('gen')} of {s.get('gens')}"


STAGES = [   # the frozen-geometry AWS tests (docs/AWS_TESTS.md)
    dict(id="T0", name="fixtures", where="github", needs=[],
         cmd="push carhybrid/fixtures/request.json (carhybrid_fixtures.yml builds them at the frozen commit)",
         proves="the test cars exist as frozen, legal geometry: no test builds anything", check=check_fixtures,
         cost="free (GitHub)"),
    dict(id="T1", name="preflight", where="local", needs=["T0"], cmd="python carhybrid/aws/plan.py preflight",
         proves="the unit tests pass and every AWS batch packages (frozen code + harness)", check=None),
    dict(id="T2", name="fz_smoke", where="aws", needs=["T1"], gate="G1",
         cmd="STOP_ON_FAIL=0 sudo -E bash carhybrid/aws/run_here.sh fz_smoke",
         proves="the chain runs on the machine: setup, score with kept state, DAFoam D and L, gradient map",
         check=lambda: check_aws("fz_smoke", min_ok=0), cost="~0.5 h"),
    dict(id="T3", name="fz_f0", where="aws", needs=["T2"], gate="G2 + gradient check",
         cmd="STOP_ON_FAIL=0 sudo -E bash carhybrid/aws/run_here.sh fz_f0",
         proves="F0 memory law; F1-F3 at 0.74 / 1.24 / 2.12 M cells; fd_check on the team car at 2.12 M",
         check=lambda: check_aws("fz_f0"), cost="~4.5 h"),
    dict(id="T4", name="fz_p1f", where="aws", needs=["T3"], gate="frame consistency",
         cmd="STOP_ON_FAIL=0 sudo -E bash carhybrid/aws/run_here.sh fz_p1f",
         proves="the team car's gradient on frames 1-3 (with frame 0: is the gradient's direction above mesh noise)",
         check=lambda: check_aws("fz_p1f"), cost="~5.5 h"),
    dict(id="T5", name="fz_org_adj", where="aws", needs=["T3"], gate="G3 (without the builder)",
         cmd="STOP_ON_FAIL=0 sudo -E bash carhybrid/aws/run_here.sh fz_org_adj",
         proves="the adjoint converges (F3) on >= 4 of 5 organic seeds and fd_check passes on >= 4 of 5",
         check=lambda: check_aws("fz_org_adj", min_ok=4), cost="~14 h"),
]


def status():
    by = {s["id"]: s for s in STAGES}
    state = {}
    for s in STAGES:
        st, why = (s["check"]() if s["check"] else ("ready", "run it before each AWS launch"))
        state[s["id"]] = st
        s["_st"], s["_why"] = st, why
    nxt = None
    for s in STAGES:
        wait = [n for n in s["needs"] if state.get(n) not in ("done", "ready") or (n == "S0" and False)]
        if s["_st"] in ("pending",) and wait:
            s["_st"], s["_why"] = "waiting", "on " + ", ".join(f"{n} {by[n]['name']}" for n in wait)
        if nxt is None and s["_st"] in ("pending", "ready") and s["id"] != "S0":
            nxt = s
        print(f"{s['id']:>3}  {s['name']:<12} {s['where']:<10} {s['_st']:<8} {s['_why']}")
        print(f"      proves: {s['proves']}" + (f"   [{s.get('gate')}]" if s.get("gate") else "")
              + (f"   cost {s['cost']}" if s.get("cost") else ""))
    if nxt:
        print(f"\nnext: {nxt['id']} {nxt['name']} ({nxt['where']}):\n  {nxt['cmd']}")
    return 0


def preflight():
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    print("== unit tests")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *UNIT_TESTS], cwd=ROOT,
                       env=env)
    if r.returncode != 0:
        print("preflight: unit tests FAILED"); return r.returncode
    print("== the gradient helpers on the real batch files (python, no AWS)")
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'carhybrid'); import com_grad, loop, grad, "
                        "genome_grad, wing_grad, evolve, org_gates; print('imports ok')"], cwd=ROOT, env=env)
    if r.returncode != 0:
        print("preflight: imports FAILED"); return r.returncode
    for b in AWS_BATCHES:
        print(f"== DRY_RUN launch.sh {b}")
        r = subprocess.run(["bash", "carhybrid/aws/launch.sh", b], cwd=ROOT, env=dict(env, DRY_RUN="1"),
                           capture_output=True, text=True)
        tail = (r.stdout + r.stderr).strip().splitlines()
        print("   " + (next((l for l in tail if "cases:" in l), tail[-1] if tail else "")))
        if r.returncode != 0:
            print(f"preflight: launch.sh {b} FAILED:\n" + "\n".join(tail[-15:])); return r.returncode
    print("preflight: all passed")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    sys.exit({"status": status, "preflight": preflight}[cmd]())
