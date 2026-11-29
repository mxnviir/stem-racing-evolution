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
UNIT_TESTS = [
    "carhybrid/tests/test_com_grad.py", "carhybrid/tests/test_bo_model.py", "carhybrid/tests/test_loop.py",
    "carhybrid/tests/test_evolve.py", "carhybrid/tests/test_grad.py",
    "car/build/tests/test_wing_span.py", "car/build/tests/test_wing_joint.py", "car/build/tests/test_independence.py",
    "car/build/tests/test_ballast_rules.py", "car/parts/tests/test_support_field.py",
    "car/parts/tests/test_ballast_com.py", "car/parts/tests/test_mass_report.py", "car/race/tests",
]
AWS_BATCHES = ["aws_smoke", "aws_scaling", "f0", "org_adj", "p1f"]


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


STAGES = [
    dict(id="S0", name="preflight", where="local", needs=[], cmd="python carhybrid/aws/plan.py preflight",
         proves="the unit tests pass and every AWS batch packages (no AWS call)", check=None),
    dict(id="S1", name="org_cand", where="github", needs=["S0"],
         cmd="python carhybrid/org_gates.py prepare --candidates 6; set \"launch\": \"org_cand\" in carhybrid/request.json, commit, push; then python carhybrid/org_gates.py select carhybrid/results/org_cand",
         proves="12 candidate seeds built; the first 3 LEGAL per representation become the G3 seeds (org_gates select): "
                "no AWS money on a car that can not be built", check=check_selected, cost="free (GitHub)"),
    dict(id="S2", name="aws_smoke", where="aws", needs=["S0"], gate="G1",
         cmd="bash carhybrid/aws/launch.sh aws_smoke",
         proves="the whole chain on AWS at 129 k cells: setup, score, DAFoam D and L, F1-F3, the gradient map, S3",
         check=lambda: check_aws("aws_smoke"), cost="< 1 USD, 1-2 h"),
    dict(id="S3", name="aws_scaling", where="aws", needs=["S2"], gate="G2",
         cmd="TYPE=m7a.32xlarge STOP_ON_FAIL=0 bash carhybrid/aws/launch.sh aws_scaling",
         proves="DAFoam's time against cores (128 / 64 / 32 ranks, 1.24 M cells): the instance size, from data",
         check=lambda: check_aws("aws_scaling", min_ok=1), cost="5-10 USD, 3-5 h"),
    dict(id="S4", name="f0", where="aws", needs=["S2"], gate="G2",
         cmd="bash carhybrid/aws/launch.sh f0",
         proves="peak memory at 0.74 / 1.24 / 2.12 M cells (< 450 GB at 2.1 M) and the first production gradient",
         check=lambda: check_aws("f0"), cost="5-15 USD, 3-6 h"),
    dict(id="S5", name="org_adj", where="aws", needs=["S1", "S4"], gate="G3 (part 1)",
         cmd="bash carhybrid/aws/launch.sh org_adj",
         proves="the production adjoint converges on organic seeds (>= 5 of 6)",
         check=lambda: check_aws("org_adj", min_ok=5), cost="10-30 USD, 6-18 h"),
    dict(id="S6", name="org_p1", where="github", needs=["S5"], gate="G3 (part 2)",
         cmd="python carhybrid/org_gates.py steps carhybrid/results/org_adj; then launch org_p1 on GitHub",
         proves="steps along the gradient beat steps against it (paired, frames 0-1)",
         check=lambda: check_build("org_p1", need_all=False), cost="free (GitHub)"),
    dict(id="S7", name="G3 judged", where="local", needs=["S6"], gate="G3",
         cmd="python carhybrid/org_gates.py judge carhybrid/results/org_adj carhybrid/results/org_noise "
             "carhybrid/results/org_p1",
         proves="G3: >= 5 of 6 converge AND along beats against by >= 3 SE on >= 4 of 6", check=check_g3),
    dict(id="S8", name="p1f", where="aws", needs=["S4"], gate="(the team car's loop)",
         cmd="bash carhybrid/aws/launch.sh p1f",
         proves="the team car's production gradient on frames 1-3 (the loop's first step on the team car)",
         check=lambda: check_aws("p1f"), cost="6-20 USD, 4-8 h"),
    dict(id="S9", name="R", where="github+aws", needs=["S7"], gate="Q2 (representation)",
         cmd="python carhybrid/evolve.py init R --kinds surfaces,levelset --seeds 8 --gens 6 --grad-backend aws; "
             "each generation: the GitHub part, and <batch>_aws by launch.sh (or carhybrid_cloud.yml)",
         proves="surfaces against level set inside architecture B, equal shares",
         check=lambda: check_campaign("R"), cost="~30 USD, ~1 day"),
    dict(id="S10", name="bake-off", where="github+aws", needs=["S9"], gate="Q1 (architecture)",
         cmd="evolve.py init bA --arch A / bB --arch B / bD --arch D, bilevel.py init bC: same seeds, equal budgets "
             "(ARCHITECTURES section 5)",
         proves="the architecture, by the fixed decision rule (best car by >= 3 SE paired on 4 frames, else cheaper)",
         check=lambda: ("done", "") if all(check_campaign(c)[0] == "done" for c in ("bA", "bB", "bD")) else
         ("pending", "not all four done"), cost="300-450 USD, ~3 days"),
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
