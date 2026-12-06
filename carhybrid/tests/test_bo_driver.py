"""carhybrid/bo.py's driver on synthetic batches: every car classified (timed / referee-illegal / engine / score / lost),
engine failures kept out of the model and off the budget, a batch with no timed car (bo_1 2026-12-05: 0 of 12) or
with engine failures in half its cars halting the campaign instead of asking the next batch, a stale record (R7)
caught by its genes, and resume after a halt."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bo as BO  # noqa: E402
import bo_model as BM  # noqa: E402

D = 12


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(BO, "ROOT", tmp_path / "bo")
    monkeypatch.setattr(BO, "REQ", tmp_path / "request.json")
    (tmp_path / "request.json").write_text(json.dumps({"batches": {}, "launch": "bo_1"}))
    return tmp_path


def genes(i):
    return [round(float(v), 6) for v in np.random.default_rng(i).random(D)]


def pending_state(env, n, batch=2, budget=6):
    cars = [{"id": f"B{i:03d}", "genes": genes(i), "k": i % 4} for i in range(n)]
    st = {"budget": budget, "batch": batch, "initial": 4, "seed": 1, "sobol_used": n, "n_cars": n, "n_batches": 1,
          "status": "search", "runs": [], "pending": {"batch": "bo_1", "kind": "search", "mode": "sobol", "cars": cars}}
    BO.save(BO.ROOT / "state.json", st)
    return cars


def write_car(R, car, rec=None, res=None):
    c = R / f"bo_{car['id']}_k{car['k']}"
    c.mkdir(parents=True)
    if rec is not None:
        (c / "rec.json").write_text(json.dumps({"genes": car["genes"], **rec}))
    if res is not None:
        (c / "result.json").write_text(json.dumps(res))


ILLEGAL = {"legal": False, "failed": ["T5.6_cartridge_seen_all_round", "T8.8_front_wing_seen_from_front"]}
CRASH = {"legal": False, "why": "build failed (1): car refused: exact_zones.cut_boxes failed; body left uncut"}
OOM = {"legal": False, "why": "build failed (-9): [run_car] pass 1 [peak 13.0 GB]"}


def test_classify():
    g = genes(0)
    assert BO.classify(None)[0] == "lost"
    assert BO.classify({**ILLEGAL, "genes": g}, None, g) == ("rule", "T5.6_cartridge_seen_all_round; "
                                                                     "T8.8_front_wing_seen_from_front")
    assert BO.classify({**CRASH, "genes": g}, None, g)[0] == "engine"
    assert BO.classify({**OOM, "genes": g}, None, g)[0] == "engine"
    assert BO.classify({"legal": False, "failed": ["adapt.py failed (1)"], "genes": g}, None, g)[0] == "engine"
    assert BO.classify({"legal": True, "cfd_error": "not one piece", "genes": g}, None, g)[0] == "engine"
    legal = {"legal": True, "cfd": {"one_piece": True}, "genes": g}
    assert BO.classify(legal, None, g)[0] == "score"
    assert BO.classify(legal, {"error": "solve: meshing"}, g)[0] == "score"
    assert BO.classify(legal, {"drag_mN": 230.0}, g)[0] == "timed"
    other = list(g); other[3] = round(other[3] + 0.1, 6)          # R7: an earlier run's record of another car
    assert BO.classify(legal, {"drag_mN": 230.0}, other) == ("lost", "stale build record: its genes are not this car's "
                                                                     "(DECISIONS R7)")
    # rows written before "outcome" existed
    assert BO.row_outcome({"legal": None, "why": "no build record (job failed before the build finished)"}) == "lost"
    assert BO.row_outcome({"legal": False, "why": "build failed (1): ... car refused"}) == "engine"
    assert BO.row_outcome({"legal": False, "why": "T5.6_cartridge_seen_all_round"}) == "rule"
    assert BO.row_outcome({"legal": True, "T": None, "why": "score failed: x"}) == "score"


def test_all_illegal_batch_halts(env, capsys):
    cars = pending_state(env, 4)
    R = env / "results" / "bo_1"
    for c in cars[:3]:
        write_car(R, c, ILLEGAL)
    write_car(R, cars[3], {"legal": False, "failed": ["T5.6_cartridge_seen_all_round"]})
    assert BO.advance(R, "77", evo=str(env)) == BO.EXIT_DONE
    st = BO.load(BO.ROOT / "state.json")
    assert st["status"] == "halted" and st["pending"] is None and st["n_batches"] == 1
    assert st["halted"]["common_rules"] == {"T5.6_cartridge_seen_all_round": 4, "T8.8_front_wing_seen_from_front": 3}
    assert json.loads(BO.REQ.read_text())["launch"] == "bo_1"      # nothing new to dispatch
    out = capsys.readouterr().out
    assert "::error::bo: HALTED after bo_1" in out and "T5.6_cartridge_seen_all_round (4)" in out
    assert [r["outcome"] for r in BO.rows()] == ["rule"] * 4
    assert BO.advance(R, "77", evo=str(env)) == BO.EXIT_REFUSED    # nothing pending any more


def test_engine_failures_halt_are_kept_from_the_model_and_resume_retries_them(env, capsys):
    cars = pending_state(env, 2, batch=2, budget=4)
    R = env / "results" / "bo_1"
    write_car(R, cars[0], CRASH)                                    # the builder refused it
    write_car(R, cars[1])                                           # the job died: no record at all
    assert BO.advance(R, "78", evo=str(env)) == BO.EXIT_DONE
    st = BO.load(BO.ROOT / "state.json")
    assert st["status"] == "halted" and st["engine_failures"] == 2 and BO.spent(st) == 0
    assert [r["outcome"] for r in BO.rows()] == ["engine", "lost"]
    # resume --retry-failed: the same two cars asked again (no model, no Sobol needed), the budget untouched
    assert BO.resume(evo=str(env), retry_failed=True) == BO.EXIT_OK
    st = BO.load(BO.ROOT / "state.json")
    req = json.loads(BO.REQ.read_text())
    assert st["status"] == "search" and req["launch"] == "bo_2" and st["pending"]["retried"] == 2
    assert [c["genes"] for c in st["pending"]["cars"]] == [cars[0]["genes"], cars[1]["genes"]]
    assert [c["id"] for c in st["pending"]["cars"]] == ["B002", "B003"]
    assert [json.loads(c["layout"]) for c in req["batches"]["bo_2"]] == [cars[0]["genes"], cars[1]["genes"]]
    assert BO.resume(evo=str(env)) == BO.EXIT_REFUSED               # not halted any more


def test_engine_failures_never_reach_the_usable_model():
    rng = np.random.default_rng(0)
    X = rng.random((10, D))
    P = {"T_ref": 0.77, "D_ref": 0.46, "L_ref": 0.19, "m_ref": 69.35, "aD": 0.185, "aL": -0.002, "am": 0.0075}
    rows = [{"genes": x.tolist(), "T": 0.77 + 0.01 * x[0], "D20_N": 0.46 + 0.01 * x[1], "L20_N": 0.19,
             "car_g": 45.0 + 3 * x[2], "lead_cap_g": 15.8, "legal": True} for x in X]
    eng = [{"genes": rng.random(D).tolist(), "legal": False, "engine_failure": True} for _ in range(5)]
    M = BM.Model(rows + eng, P)
    assert M.gF is None                                             # every design datum usable: nothing to learn
    rule = [{"genes": rng.random(D).tolist(), "legal": False} for _ in range(3)]
    M = BM.Model(rows + eng + rule, P)
    assert M.gF is not None and len(M.gF.X) == len(rows) + len(rule)


def test_batch_failures_rules():
    mk = lambda o, i: {"id": f"B{i:03d}", "outcome": o, "why": "T5.6_x" if o == "rule" else "x"}   # noqa: E731
    F = BO.batch_failures([mk("timed", 0), mk("rule", 1), mk("rule", 2), mk("engine", 3)])
    assert not F["halt"] and F["timed"] == 1 and F["engine_failures"] == 1
    F = BO.batch_failures([mk("timed", 0), mk("engine", 1), mk("lost", 2), mk("rule", 3)])
    assert F["halt"] == ["engine / score / lost failures in 2 of 4 cars"]
    F = BO.batch_failures([mk("rule", 0)])                         # one car: an illegal one alone does not halt
    assert not F["halt"]
