"""carhybrid/evolve.py: a dry run on synthetic results (fake rec.json / result.json / descr.json; the race model a
linear stand-in): init writes seeds of both representations, advance ingests a generation and writes the next with
more frames for the promising, children by mutation / crossover, and a gradient case; the noise pools; it ends."""
import json, sys
from pathlib import Path

import numpy as np
import pytest

CH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CH))
import evolve as EV  # noqa: E402
import loop as LP  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(EV, "EVO", CH / "evolve" / "_pytest")
    monkeypatch.setattr(LP, "race_eval", lambda rec, D, L, evo: (0.75 + 0.185 * D + 0.0075 * max(0, rec["mass"]["car_g"] - 48.2), 0.185))
    yield tmp_path
    import shutil
    shutil.rmtree(CH / "evolve" / "_pytest", ignore_errors=True)


def fake_results(tmp, S, drag_of):
    R = tmp / S["pending"]["batch"]
    for cs in S["pending"]["cases"]:
        D = R / cs["name"]; D.mkdir(parents=True)
        m = 46.0 + (hash(cs["id"]) % 5)
        (D / "rec.json").write_text(json.dumps({"legal": True, "mass": {"car_g": m, "race_mass_g": max(m, 48.2) + 21.15}}))
        (D / "descr.json").write_text(json.dumps({"frontal_mm2": 1500 + 100 * (hash(cs["id"]) % 6)}))
        if cs["mode"] == "score":
            (D / "result.json").write_text(json.dumps({"drag_mN": drag_of(cs["id"], cs["k"]), "drag_block_se_mN": 0.3, "lift_mN": 90.0}))
        else:
            (D / "grad.json").write_text(json.dumps({"dT_du_s": [0.0] * 720, "metric_file": "grad_metric.npz"}))
            np.savez(D / "grad_metric.npz", M=np.eye(720), area_mm2=25000.0)
    return R


def test_campaign(env):
    assert EV.init("t", seeds=3, gens=3, jobs=8) == 0
    S = json.loads((EV.EVO / "t" / "state.json").read_text())
    assert len(S["pending"]["cases"]) == 6 and {d["kind"] for d in S["designs"].values()} == {"surfaces", "levelset"}
    rng = np.random.default_rng(0)
    drag = lambda gid, k: 233.0 + (int(gid[1:]) % 7) + rng.normal(0, 1.0)
    for g in range(5):
        R = fake_results(env, S, drag)
        code = EV.advance(str(R), str(g))
        S = json.loads((EV.EVO / "t" / "state.json").read_text())
        if code == EV.EXIT_DONE:
            break
        cases = json.loads((EV.EVO / "batches" / f"{S['pending']['batch']}.json").read_text())
        modes = [c["mode"] for c in cases]
        assert len(cases) <= 8 and "score" in modes
        assert any(len(d["frames"]) >= 1 for d in S["designs"].values())
    assert code == EV.EXIT_DONE and S["gen"] == 3
    assert S["noise"]["dof"] > 0                                   # repeats pooled
    assert any(d.get("op", "").startswith(("mutate", "cross")) for d in S["designs"].values())
