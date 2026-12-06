"""carhybrid/loop.py: dry runs of the stage machine on synthetic results (fake result.json, rec.json, grad.json and
its metric), checking the arm's state file and the batch files at every step. The race model is a linear stand-in
(dT/dD20 = 0.185 s/N, as the team car) except in test_real_race_time (needs CARHYBRID_EVO, else skipped).
"""
import json, os, sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
CH = HERE.parent
sys.path.insert(0, str(CH))
import loop as LP  # noqa: E402

DTDD = 0.185
GRID, N = "5,2,3,4", 45
C_METRIC, AREA = 1500.0, 25000.0        # synthetic metric M = C I (the real 45-number median diagonal is ~1500)


def fake_race(rec, D20, L20, evo):
    return 0.80 + DTDD * D20 - 0.002 * L20 + 0.0075 * (rec["mass"]["race_mass_g"] - 75.0), DTDD


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(LP, "LOOP", tmp_path / "loop")
    monkeypatch.setattr(LP, "race_eval", fake_race)
    return tmp_path


def arm(env, a="adjoint"):
    return json.loads((env / "loop" / f"{a}.json").read_text())


def batch(env, A):
    return json.loads((env / "loop" / "batches" / f"{A['pending']}.json").read_text())


def results_dir(env, A):
    d = env / "results" / A["pending"]
    d.mkdir(parents=True, exist_ok=True)
    return d


def unit_scale(n=N, c=C_METRIC):
    return np.sqrt(AREA / c)            # for M = c I: the length of a unit direction scaled to 1 mm RMS


def write_grad(env, A, g, summary=None, metric=True, wing=None):
    R = results_dir(env, A)
    c = R / A["pending_cases"][0]
    c.mkdir()
    gj = {"dT_du_s": None if g is None else list(map(float, g)), "D20_N_used": 0.466, "lead_g": 0.0}
    if metric:
        np.savez(c / "grad_metric.npz", M=C_METRIC * np.eye(A["n"]), area_mm2=AREA)
        gj["metric_file"] = "grad_metric.npz"
    if g is not None:
        (c / "grad.json").write_text(json.dumps(gj))
    (c / "result.json").write_text(json.dumps({"drag_mN": 233.0, "drag_block_se_mN": 0.2, "lift_mN": 95.0}))
    if summary is not None:
        (c / "fine_adjoint.json").write_text(json.dumps(summary))
    if wing is not None:
        (c / "wing_grad.json").write_text(json.dumps(wing))
    return R


def write_line(env, A, drag, legal=None, missing=()):
    """drag(tag, k) -> half-car drag_mN for every case of the pending batch; legal(tag) -> bool; missing: names."""
    R = results_dir(env, A)
    for case in batch(env, A):
        name = case["name"]
        if name in missing:
            continue
        tag, k = name.split("_")[-2], int(name.split("_")[-1][1:])
        c = R / name
        c.mkdir()
        ok = legal(tag) if legal else True
        (c / "rec.json").write_text(json.dumps({"legal": ok, "mass": {"race_mass_g": 75.0}}))
        if ok:
            (c / "result.json").write_text(json.dumps({"drag_mN": drag(tag, k), "drag_block_se_mN": 0.05,
                                                       "lift_mN": 95.0}))
    return R


def advance(env, R, *a):
    return LP.main(["advance", str(R), "1", *a])


def cand(A, tag):
    return np.asarray(A["candidates"][tag], float)


def test_metric_direction_is_mm_and_scale_free():
    """-M^-1 g at 1 mm RMS; rescaling the numbers (u -> c u) leaves the surface step unchanged."""
    rng = np.random.default_rng(0)
    B = rng.standard_normal((30, 6)); M = B.T @ B; g = rng.standard_normal(6)
    d = LP.direction(g, M, 100.0, np.zeros(6), lam=0)
    assert d @ M @ d / 100.0 == pytest.approx(1.0)
    assert np.allclose(d / np.linalg.norm(d), -np.linalg.solve(M, g) / np.linalg.norm(np.linalg.solve(M, g)))
    S = np.diag([1, 10, 0.1, 3, 1, 2.0])                    # the same surface, the numbers rescaled: u = S v
    dv = LP.direction(S @ g, S @ M @ S, 100.0, np.zeros(6), lam=0)
    assert np.allclose(S @ dv, d)                           # the same surface step


def test_zero_metric_and_box_damping():
    """Zero-metric components stay 0 (never blow up via reg), and max_inf damps ill-conditioned nullspace modes."""
    M = np.diag([100.0, 100.0, 0.0, 0.0])
    g = np.array([1.0, -0.5, 0.2, -0.3])
    d = LP.direction(g, M, 200.0, np.zeros(4), max_inf=4.0)
    assert d[2] == 0.0 and d[3] == 0.0
    assert d @ M @ d / 200.0 == pytest.approx(1.0)
    assert float(np.dot(d, g)) < 0.0
    # Ill-conditioned 2x2 near-nullspace: tiny eigenvalue would blow ||d||_inf >> 4 without LM damping
    M_ill = np.array([[100.0, 99.99], [99.99, 100.0]])
    g_ill = np.array([1.0, -1.0])
    d_damp = LP.direction(g_ill, M_ill, 200.0, np.zeros(2), max_inf=4.0)
    assert float(np.abs(d_damp).max()) <= 4.0 + 1e-6
    assert float(np.dot(d_damp, g_ill)) < 0.0


def test_direction_box_room_is_from_x_and_keeps_rms():
    """step_mm: the shortest step stays in the box from THIS x (room 1 - x_j, not 1), and a unit of the direction is
    still 1 mm RMS of surface motion (bounded numbers at their room, the rest re-solved; never a uniform rescale)."""
    M, area = np.eye(2), 4.0                                 # metric I: damping can not change the direction
    g = np.array([-1.0, 0.1])                                # wants +x0 strongly: d ~ (1.99, -0.2)
    x = np.array([0.6, 0.0])
    s = 0.25                                                 # the shortest step (0.5 r, r = 0.5 mm)
    info = {}
    d = LP.direction(g, M, area, x, step_mm=s, info=info)
    assert d @ M @ d / area == pytest.approx(1.0)            # 1 mm RMS per unit, exactly
    assert np.all(np.abs(x + s * d) <= 1.0 + 1e-12)          # inside the box at the shortest step
    assert d[0] == pytest.approx((1.0 - 0.6) / s)            # bounded at its room: reaches the face, not past it
    assert d[1] == pytest.approx(-np.sqrt(4.0 - d[0] ** 2)) and float(d @ g) < 0
    assert info["n_bounded"] == 1
    # the old cap (|d| <= 1 / s whatever x) let x0 + s d0 = 1.1: clipped
    assert 0.6 + s * min(1.99, 1 / s) > 1.0
    # nothing near a face: the plain metric direction, untouched
    d0 = LP.direction(g, M, area, np.zeros(2), step_mm=s)
    assert np.allclose(d0, -g / np.linalg.norm(g) * 2.0)
    # a box report of the steps: none clipped at the shortest, the longer ones meet the face
    rep = {a: LP.box_report(x, d, a, 0.5, M, area) for a in (0.5, 1.0, 2.0)}
    assert rep[0.5]["n_clipped"] == 0 and rep[0.5]["moved_mm"] == pytest.approx(0.25)
    assert rep[1.0]["n_clipped"] == 1 and rep[1.0]["moved_mm"] < 0.5
    assert LP.shortest_step_mm({"radius_mm": None}) == pytest.approx(0.5 * LP.RADIUS0_MM)


def test_direction_box_at_a_later_x_with_damping():
    """An ill-conditioned metric at x != 0: damping first, then bounds; every number inside at the shortest step."""
    rng = np.random.default_rng(1)
    n = 30
    v = rng.standard_normal(25); v /= np.linalg.norm(v)
    M = np.zeros((n, n)); M[:25, :25] = 50.0 * (np.eye(25) - 0.999 * np.outer(v, v))   # a near-null mode along v
    g = rng.standard_normal(n)
    x = rng.uniform(-0.95, 0.95, n)
    for s in (0.25, 0.5, 1.0):
        d = LP.direction(g, M, 100.0, x, step_mm=s)
        assert d is not None and d @ M @ d / 100.0 == pytest.approx(1.0)
        assert np.all(x + s * d <= 1 + 1e-9) and np.all(x + s * d >= -1 - 1e-9)
        assert float(d @ g) < 0 and np.all(d[25:] == 0)      # descent; zero-metric numbers held


def test_direction_active_set_and_fixed():
    M, g = np.eye(4), np.array([-1.0, 1.0, -1.0, 1.0])     # descent pushes +, -, +, -
    x = np.array([1.0, -1.0, 0.0, 0.0])                     # first two at the faces they are pushed into
    d = LP.direction(g, M, 4.0, x, lam=0)
    assert d[0] == 0 and d[1] == 0 and d[2] > 0 and d[3] < 0 and d @ M @ d / 4.0 == pytest.approx(1.0)
    d = LP.direction(g, M, 4.0, np.zeros(4), lam=0, fixed=[2])
    assert d[2] == 0 and d[0] > 0
    assert LP.direction(g, M, 4.0, x, lam=0, fixed=[2, 3]) is None
    assert LP.grid_n("24,9,12,9") == 720 and LP.grid_n("5,2,3,4") == 45


def test_adjoint_run(env, capsys):
    rng = np.random.default_rng(3)
    g0 = rng.standard_normal(N) * 1e-3
    # ---- init -> grad 0 on a hosted runner: the coarse steady state (DECISIONS §6h)
    assert LP.main(["init", "team", GRID]) == 0
    assert "NEXT_BATCH=loop_adjoint_0_grad_1" in capsys.readouterr().out
    A = arm(env)
    (c,) = batch(env, A)
    assert c == {"name": "loop_adjoint_0_grad_1_g", "type": "fine_adjoint", "layout": "team", "u": "zero", "k": 0,
                 "bg_div": LP.BG_DIV_HOSTED_COARSE, "grid": GRID, "runner": "hosted", "state": "coarse",
                 "state_iters": LP.COARSE_ITERS}
    assert A["radius_mm"] == 0.5 and A["n"] == N
    # ---- grad 0 -> line 0: direction -g at 1 mm RMS, candidates a r d, frames 0 and 1, base included
    assert advance(env, write_grad(env, A, g0)) == 0
    A = arm(env)
    d = np.asarray(A["direction"])
    assert np.allclose(d, -g0 / np.linalg.norm(g0) * unit_scale())
    assert d @ (C_METRIC * d) / AREA == pytest.approx(1.0)
    cases = batch(env, A)
    assert len(cases) == 8 and {c["k"] for c in cases} == {0, 1} and {c["type"] for c in cases} == {"score"}
    for tag, a in LP.STEPS:
        assert np.allclose(cand(A, tag), np.clip(a * 0.5 * d, -1, 1), atol=1e-6)
    # ---- line 0: a1 clearly better on both frames (-4 mN half car = -1.48 ms > 3 x 0.33 ms) -> accepted; the radius
    # becomes a * r = 0.5 mm
    drag = {"base": 233.0, "a05": 232.5, "a1": 229.0, "a2": 234.0}
    assert advance(env, write_line(env, A, lambda t, k: drag[t])) == 0
    A = arm(env)
    h = A["history"][-1]
    assert h["accepted"] == "a1" and A["radius_mm"] == 0.5 and A["i"] == 1
    assert h["candidates"]["a1"]["delta_s"] == pytest.approx(DTDD * 2 * (-4.0) / 1e3)
    assert h["candidates"]["a1"]["se_s"] == pytest.approx(LP.noise_s(A) / np.sqrt(2))
    u1 = np.asarray(A["u"])
    (c,) = batch(env, A)
    assert c["k"] == 1 and np.allclose(json.loads(c["u"]), u1)
    # ---- grad 1 -> line 1 on frames 2, 3: better with step length, not significant -> 'too small': the radius
    # doubles, the same direction is tried again, and only the one new step is scored (the rest is cached)
    g1 = rng.standard_normal(N) * 1e-3
    assert advance(env, write_grad(env, A, g1)) == 0
    A = arm(env)
    assert {c["k"] for c in batch(env, A)} == {2, 3}
    drag = {"base": 233.0, "a05": 232.98, "a1": 232.95, "a2": 232.9}
    assert advance(env, write_line(env, A, lambda t, k: drag[t])) == 0
    A = arm(env)
    h = A["history"][-1]
    assert h["accepted"] is None and h["verdict"] == "too_small" and A["radius_mm"] == 1.0 and A["stage"] == "line"
    names = [c["name"] for c in batch(env, A)]
    assert len(names) == 2 and all("_a2_" in n for n in names)          # a05 = old a1, a1 = old a2, base: cached
    # ---- the relined stage (frames 2, 3 still): a2 worse -> inconclusive: a new gradient at the same x
    drag = {"base": 233.0, "a05": 232.95, "a1": 232.9, "a2": 233.5}
    assert advance(env, write_line(env, A, lambda t, k: drag[t])) == 0
    A = arm(env)
    h = A["history"][-1]
    assert h["verdict"] == "inconclusive" and A["radius_mm"] == 1.0 and A["stage"] == "grad"
    (c,) = batch(env, A)
    assert c["k"] == 2                                       # the next frame after grad 1's k = 1
    # ---- grad at the same x: the line uses the mean of the two gradients
    g2 = rng.standard_normal(N) * 1e-3
    assert advance(env, write_grad(env, A, g2)) == 0
    A = arm(env)
    gm = (g1 + g2) / 2
    assert A["direction_info"]["n_averaged"] == 2
    assert np.allclose(A["direction"], -gm / np.linalg.norm(gm) * unit_scale())
    # ---- every step worse -> 'too big': the radius halves, a new gradient
    assert advance(env, write_line(env, A, lambda t, k: 233.0 + 0.5 * (t != "base"))) == 0
    A = arm(env)
    assert A["history"][-1]["verdict"] == "too_big" and A["radius_mm"] == 0.5 and A["stage"] == "grad"
    # ---- keep rejecting until the radius is under 0.1 mm -> stop (exit 3)
    codes = []
    while arm(env)["status"] == "active":
        A = arm(env)
        R = write_grad(env, A, rng.standard_normal(N) * 1e-3) if A["stage"] == "grad" else \
            write_line(env, A, lambda t, k: 233.0 + 0.3 * (t != "base"))
        codes.append(advance(env, R))
    A = arm(env)
    assert codes[-1] == 3 and A["radius_mm"] < LP.R_MIN_MM and "trust radius" in A["stop_reason"]
    assert len(A["accepted"]) == 1


def test_pooled_noise_blocks_a_lucky_pair(env):
    """Two frames that happen to agree must not shrink the SE: the pooled scatter (prior 0.46 ms) is used."""
    assert LP.main(["init", "team", GRID]) == 0
    A = arm(env)
    assert advance(env, write_grad(env, A, np.ones(N) * 1e-3)) == 0
    A = arm(env)
    # a1: -0.5 mN half car on both frames exactly: Delta = -0.185 ms, frame scatter 0 (the old rule: SE = block 0.013
    # ms -> accepted); pooled: SE = 0.46 / sqrt(2) = 0.33 ms -> not accepted
    drag = {"base": 233.0, "a05": 233.2, "a1": 232.5, "a2": 233.3}
    assert advance(env, write_line(env, A, lambda t, k: drag[t])) == 0
    h = arm(env)["history"][-1]
    assert h["accepted"] is None and h["candidates"]["a1"]["se_s"] == pytest.approx(LP.noise_s(arm(env)) / np.sqrt(2))


def test_gate_retries_then_stop(env, capsys):
    assert LP.main(["init", "team", GRID]) == 0
    for k in range(LP.GATE_RETRIES + 1):
        A = arm(env)
        (c,) = batch(env, A)
        assert c["k"] == k
        code = advance(env, write_grad(env, A, np.ones(N), summary={"F3_pass": False}))
    assert code == 3 and "F3" in arm(env)["stop_reason"] and arm(env)["stopped_on_failure"]
    assert "::error::" in capsys.readouterr().out


def test_grad_failures_another_frame_cannot_fix_stop_at_once(env):
    """Fail fast (no blind retries): a refused / illegal car at x, a stalled GMRES and DAFoam killed for memory stop
    the arm on the first grad stage; one grad batch only."""
    stall = {"F3_pass": False, "gmres": {"D": {"converged": False, "iterations": 6000, "relative_drop": 0.90}}}
    for kind, setup in (("build", lambda c: (c / "rec.json").write_text(json.dumps(
                             {"legal": False, "why": "build failed (1): car refused: exact_zones.cut_boxes failed"}))),
                        ("stalled", lambda c: (c / "fine_adjoint.json").write_text(json.dumps(stall))),
                        ("memory", lambda c: (c / "dafoam.log").write_text("=== key lines\nKilled\n"))):
        assert LP.main(["init", "team", GRID, "--arm", kind]) == 0
        A = arm(env, kind)
        R = results_dir(env, A)
        c = R / A["pending_cases"][0]
        c.mkdir()
        if kind == "memory":
            (c / "rec.json").write_text(json.dumps({"legal": True, "mass": {"race_mass_g": 75.0}}))
            (c / "fine_adjoint.json").write_text(json.dumps({"F3_pass": None, "resources": {"peak_GB_dafoam": 12.0}}))
        setup(c)
        assert advance(env, R, "--arm", kind) == 3
        A = arm(env, kind)
        assert A["status"] == "stopped" and f"grad {kind}" in A["stop_reason"] and A["stopped_on_failure"]
        assert A["batch_seq"] == 1                           # nothing re-issued


def test_lost_grad_job_is_retried_once(env):
    assert LP.main(["init", "team", GRID]) == 0
    A = arm(env)
    results_dir(env, A)                                      # the folder exists, the case's does not
    assert advance(env, env / "results" / A["pending"]) == 0
    A = arm(env)
    assert A["stage"] == "grad" and A["grad_k"] == 1 and A["history"][-1]["gate_kind"] == "lost"


def test_gate_failure_with_gradient_at_x_goes_on(env):
    rng = np.random.default_rng(5)
    assert LP.main(["init", "team", GRID]) == 0
    A = arm(env)
    g0 = rng.standard_normal(N) * 1e-3
    assert advance(env, write_grad(env, A, g0)) == 0
    A = arm(env)
    assert advance(env, write_line(env, A, lambda t, k: 233.0 + 0.2 * (t == "a05") - 0.1 * (t == "a1") + 0.3 * (t == "a2"))) == 0
    for _ in range(LP.GATE_RETRIES + 1):
        A = arm(env)
        assert A["stage"] == "grad"
        assert advance(env, write_grad(env, A, None, summary={"F1_pass": False})) == 0
    A = arm(env)
    assert A["stage"] == "line" and "retries exhausted" in A["direction_info"]["note"]
    assert np.allclose(A["direction"], -g0 / np.linalg.norm(g0) * unit_scale())


def test_unusable_gradient_stops(env):
    assert LP.main(["init", "team", GRID]) == 0
    assert advance(env, write_grad(env, arm(env), np.ones(N - 1))) == 3
    assert "unusable gradient" in arm(env)["stop_reason"]


def test_missing_base_reissues_only_what_is_missing(env):
    assert LP.main(["init", "team", GRID]) == 0
    A = arm(env)
    assert advance(env, write_grad(env, A, np.ones(N) * 1e-3)) == 0
    A = arm(env)
    miss = f"{A['pending']}_base_k1"
    assert advance(env, write_line(env, A, lambda t, k: 233.0, missing=(miss,))) == 0
    A = arm(env)
    assert A["stage"] == "line" and A["i"] == 0
    assert [c["name"].split("_")[-2:] for c in batch(env, A)] == [["base", "k1"]]
    assert advance(env, write_line(env, A, lambda t, k: 232.0)) == 0
    A = arm(env)
    # the candidates' frames came from the first batch (233), the base's frame 1 from the second (232)
    assert A["i"] == 1 and A["history"][-1]["candidates"]["a1"]["delta_s"] == pytest.approx(DTDD * 2 * 0.5 / 1e3)


def test_illegal_candidates_mean_too_big(env):
    assert LP.main(["init", "team", GRID]) == 0
    A = arm(env)
    assert advance(env, write_grad(env, A, np.ones(N) * 1e-3)) == 0
    A = arm(env)
    assert advance(env, write_line(env, A, lambda t, k: 233.0, legal=lambda t: t == "base")) == 0
    A = arm(env)
    h = A["history"][-1]
    assert h["candidates"]["a05"]["ok"] is False and h["verdict"] == "too_big" and A["radius_mm"] == 0.25


def test_aws_backend_exit_code(env):
    assert LP.main(["init", "team", GRID, "--grad-backend", "aws"]) == LP.EXIT_AWS
    (c,) = batch(env, arm(env))
    assert c["bg_div"] == 12.889 and c["runner"] == "aws" and "state" not in c   # the score's own state
    with pytest.raises(SystemExit):                                              # github, score state: too big
        LP.main(["init", "team", GRID, "--arm", "x", "--grad-state", "score", "--grad-bg-div", "12.889"])
    assert LP.main(["init", "team", GRID, "--arm", "y", "--grad-bg-div", "12.889"]) == LP.EXIT_NEXT  # coarse state


def test_two_arms_have_their_own_files(env, monkeypatch):
    monkeypatch.setattr(LP, "body_metric_now", lambda A, evo: str(_metric_file(env)))
    assert LP.main(["init", "team", GRID]) == 0
    assert LP.main(["init", "team", GRID, "--kind", "random", "--max-iter", "2"]) == 0
    R = arm(env, "random")
    assert R["stage"] == "line" and len(batch(env, R)) == 8
    d = np.asarray(R["direction"])
    assert d @ (C_METRIC * d) / AREA == pytest.approx(1.0)
    assert advance(env, write_line(env, R, lambda t, k: 233.0 - 4.0 * (t == "a2"))) == 0
    R = arm(env, "random")
    assert R["history"][-1]["accepted"] == "a2" and R["radius_mm"] == 1.0 and R["stage"] == "line"
    assert arm(env)["stage"] == "grad"                     # the adjoint arm is untouched
    assert sorted(LP.arms()) == ["adjoint", "random"]


def _metric_file(env):
    p = env / "m.npz"
    np.savez(p, M=C_METRIC * np.eye(N), area_mm2=AREA)
    return p


def test_wing_numbers_join_the_body(env, monkeypatch):
    """--wing: x = [u; s]; the grad case asks for wing_grad; a number at a topology boundary is held."""
    names = ["rw_rise", "rwsup_out"]
    monkeypatch.setattr(LP, "wing_start", lambda evo, layout, nm: ({"rw_rise": (-13.5, 13.5), "rwsup_out": (-60.0, 60.0)},
                                                                   [0.0, 0.5]))
    assert LP.main(["init", "team", GRID, "--wing", ",".join(names)]) == 0
    A = arm(env)
    (c,) = batch(env, A)
    assert c["wing_grad"] == "rw_rise,rwsup_out" and json.loads(c["wing"]) == {"rw_rise": 0.0, "rwsup_out": 30.0}
    g0 = np.random.default_rng(4).standard_normal(N) * 1e-3
    wing = {"names": names, "dT_ds_s": [2e-3, None], "branch_change": ["rwsup_out"],
            "metric_mm2": [[900.0, 0.0], [0.0, 900.0]], "surface_area_mm2": 3000.0}
    assert advance(env, write_grad(env, A, g0, wing=wing)) == 0
    A = arm(env)
    d = np.asarray(A["direction"])
    assert len(d) == N + 2 and d[N + 1] == 0 and d[N] < 0           # rwsup_out held; rw_rise moved against +dT/ds
    Mfull = LP.blockdiag(C_METRIC * np.eye(N), 900.0 * np.eye(2))
    assert d @ Mfull @ d / (AREA + 3000.0) == pytest.approx(1.0)
    drag = {"base": 233.0, "a05": 232.5, "a1": 229.0, "a2": 234.0}
    assert advance(env, write_line(env, A, lambda t, k: drag[t])) == 0
    A = arm(env)
    assert A["history"][-1]["accepted"] == "a1" and len(A["u"]) == N and A["s"][1] == 0.5


def test_wing_arm_without_wing_grad_retries(env, monkeypatch):
    monkeypatch.setattr(LP, "wing_start", lambda evo, layout, nm: ({"rw_rise": (-13.5, 13.5)}, [0.0]))
    assert LP.main(["init", "team", GRID, "--wing", "rw_rise"]) == 0
    assert advance(env, write_grad(env, arm(env), np.ones(N) * 1e-3)) == 0
    A = arm(env)
    assert A["stage"] == "grad" and "wing_grad" in A["history"][-1]["gate"]


def test_real_race_time(tmp_path):
    """frame_score with the evolution race model on P0's frame-0 score: T = race_time(rec, 2 D, 2 L) (whole car)."""
    evo = Path(os.environ.get("CARHYBRID_EVO", CH.parent))
    if not (evo / "repo_paths.py").exists():
        pytest.skip("no evolution checkout (CARHYBRID_EVO)")
    src = CH / "results" / "p0" / "p0_team_score_k0"
    T, se, info = LP.frame_score(src.parent, src.name, evo)
    import grad as G
    SL = G.evo_import(evo)[1]
    res, rec = (json.loads((src / f).read_text()) for f in ("result.json", "rec.json"))
    assert T == pytest.approx(SL.race_time(rec, 2 * res["drag_mN"] / 1e3, 2 * res["lift_mN"] / 1e3), abs=1e-12)
    assert se == pytest.approx(0.185 * 2 * res["drag_block_se_mN"] / 1e3, rel=0.02)


def test_direction_clipped_faces():
    """A number the builder clips on one side (wing_grad's "clipped") is an active face: held when the descent pushes
    it that way, free when the descent pulls it back."""
    M, x = np.eye(2), np.zeros(2)
    d = LP.direction(np.array([-1.0, 1.0]), M, 2.0, x, faces={0: +1})     # descent wants +x0: clipped side -> held
    assert d[0] == 0 and d[1] < 0
    d = LP.direction(np.array([1.0, 1.0]), M, 2.0, x, faces={0: +1})      # descent wants -x0: free
    assert d[0] < 0 and d[1] < 0
    d = LP.direction(np.array([1.0, 1.0]), M, 2.0, x, faces={1: -1})
    assert d[1] == 0 and d[0] < 0
