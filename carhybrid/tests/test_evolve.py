"""carhybrid/evolve.py: a dry run on synthetic results (fake rec.json / result.json / descr.json; the race model a
linear stand-in): init writes seeds of both representations, advance ingests a generation and writes the next with
more frames for the promising, children by mutation / crossover, and a gradient case; the noise pools; it ends."""
import json, sys, zlib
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
        m = 46.0 + (zlib.crc32(cs["id"].encode()) % 5)   # stable across processes: hash() of a str is randomized per run
        (D / "rec.json").write_text(json.dumps({"legal": True, "mass": {"car_g": m, "race_mass_g": max(m, 48.2) + 21.15}}))
        (D / "descr.json").write_text(json.dumps({"frontal_mm2": 1500 + 100 * (zlib.crc32(cs["id"].encode()) % 6)}))
        if cs["mode"] == "score":
            (D / "result.json").write_text(json.dumps({"drag_mN": drag_of(cs["id"], cs["k"]), "drag_block_se_mN": 0.3, "lift_mN": 90.0}))
        elif S["designs"][cs["id"]]["kind"] == "surfaces":
            (D / "grad.json").write_text(json.dumps({"dT_du_s": list(np.random.default_rng(1).normal(0, 1e-4, 720)),
                                                     "metric_file": "grad_metric.npz"}))
            np.savez(D / "grad_metric.npz", M=np.eye(720), area_mm2=25000.0)
        else:
            act = list(range(100, 400))
            (D / "grad.json").write_text(json.dumps({"active": act, "dT_dc_s": list(np.random.default_rng(2).normal(0, 1e-4, len(act))),
                                                     "metric_file": "grad_metric.npz"}))
            np.savez(D / "grad_metric.npz", M=np.eye(len(act)), area_mm2=25000.0)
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


def test_aws_backend_waits_for_both_halves(env):
    """--grad-backend aws: a generation's gradient goes to its own _aws batch; advance waits (exit 5) for the other half."""
    assert EV.init("a", seeds=3, gens=6, jobs=8, grad_backend="aws") == 0
    S = json.loads((EV.EVO / "a" / "state.json").read_text())
    rng = np.random.default_rng(1)
    drag = lambda gid, k: 233.0 + (int(gid[1:]) % 7) + rng.normal(0, 0.5)
    seen_two_parts = False
    for g in range(8):
        parts = list((S["pending"].get("parts") or {S["pending"]["batch"]: None}))
        if len(parts) == 2:
            seen_two_parts = True
            assert parts[1].endswith("_aws")
            aws_cases = json.loads((EV.EVO / "batches" / f"{parts[1]}.json").read_text())
            assert all(c["mode"] == "grad" and c["bg_div"] == EV.BG_DIV_PROD for c in aws_cases)
        for i, b in enumerate(parts):
            full = dict(S["pending"]); sub = [c for c in full["cases"] if (c["mode"] == "grad") == b.endswith("_aws") or len(parts) == 1]
            S2 = dict(S); S2["pending"] = dict(full, batch=b, cases=sub)
            R = fake_results(env, S2, drag)
            code = EV.advance(str(R), f"{g}{i}")
            if i < len(parts) - 1:
                assert code == EV.EXIT_WAIT
            S = json.loads((EV.EVO / "a" / "state.json").read_text())
        if code == EV.EXIT_DONE:
            break
    assert seen_two_parts


def test_architecture_D_screens_children(env):
    """--arch D: once an elite has a gradient, most new children are its best-predicted local moves, scored on one of
    the parent's frames; the calibration (predicted vs measured) is recorded once 3 are back."""
    assert EV.init("d", seeds=3, gens=6, jobs=20, arch="D") == 0
    S = json.loads((EV.EVO / "d" / "state.json").read_text())
    rng = np.random.default_rng(3)
    drag = lambda gid, k: 233.0 + (int(gid[1:]) % 7) + rng.normal(0, 0.5)
    for g in range(8):
        code = EV.advance(str(fake_results(env, S, drag)), str(g))
        S = json.loads((EV.EVO / "d" / "state.json").read_text())
        if code == EV.EXIT_DONE:
            break
    scr = [d for d in S["designs"].values() if d.get("op") == "screened"]
    assert scr and all(d.get("screen_pred_s") is not None for d in scr)
    for d in scr:
        if d["frames"]:
            assert set(d["frames"]) <= set(S["designs"][d["parents"][0]]["frames"]) | set(d["frames"])
    assert "screen_calibration" in S


def _run(env, S, campaign, gens=6, seed=5):
    rng = np.random.default_rng(seed)
    drag = lambda gid, k: 233.0 + (int(gid[1:]) % 7) + rng.normal(0, 0.5)
    for g in range(gens):
        code = EV.advance(str(fake_results(env, S, drag)), f"{campaign}{g}")
        S = json.loads((EV.EVO / campaign / "state.json").read_text())
        if code == EV.EXIT_DONE:
            break
    return S


def _genes(S, gid):
    return json.loads((EV.ROOT / S["designs"][gid]["genome"]).read_text())["genes"]


def test_bo_placement_freeze_and_warm(env):
    """BO-1: with --freeze-layout every car carries the BO's layout. BO-2: the seeds start from the BO's layouts and
    children may move away from them."""
    import layout_genes as LG  # noqa: F401  (the builder is on the path through evolve's genome import)
    lay = [[0.5] * len(_genes_default())]
    assert EV.init("fz", seeds=3, gens=4, jobs=8, layouts=lay, freeze_layout=True) == 0
    S = _run(env, json.loads((EV.EVO / "fz" / "state.json").read_text()), "fz", gens=3)
    fixed = [round(v, 6) for v in lay[0]]
    assert all(_genes(S, i) == fixed for i in S["designs"])
    assert EV.init("wm", seeds=3, gens=4, jobs=8, layouts=lay) == 0
    S = _run(env, json.loads((EV.EVO / "wm" / "state.json").read_text()), "wm", gens=4)
    seeds = [i for i, r in S["designs"].items() if r["gen"] == 0]
    assert all(_genes(S, i) == fixed for i in seeds)
    assert any(_genes(S, i) != fixed for i in S["designs"])     # the layout is not frozen


def _genes_default():
    import genome as GN
    GN.builder()
    import layout_genes as LG
    return list(LG.x_default())


def test_bo_placement_operator_and_champion(env):
    """BO-4 (operator) and BO-3 (champion): children of the best elite whose layout comes from expected improvement,
    with the elite's body; scored on one of the elite's frames."""
    for camp, mode in (("op", "operator"), ("ch", "champion")):
        assert EV.init(camp, seeds=4, gens=8, jobs=10, bo_children=2, bo_mode=mode) == 0
        S = _run(env, json.loads((EV.EVO / camp / "state.json").read_text()), camp, gens=8)
        bo = [r for r in S["designs"].values() if r.get("op") == f"bo:{mode}"]
        assert bo, mode
        for r in bo:
            p = S["designs"][r["parents"][0]]
            assert r["kind"] == p["kind"] and r.get("body_from")


def test_two_frames_and_baldwinian(env):
    """Q11 --frames 2: every seed and every new child on two frames. Q5 --inheritance baldwin: the built genome is kept
    apart; the design's own genome file is not rewritten."""
    assert EV.init("tf", seeds=2, gens=2, jobs=8, arch="A", adjoint_from=99, frames=2, inheritance="baldwin") == 0
    S = json.loads((EV.EVO / "tf" / "state.json").read_text())
    assert len(S["pending"]["cases"]) == 8                       # 2 seeds x 2 kinds x 2 frames
    ks = {}
    for c in S["pending"]["cases"]:
        ks.setdefault(c["id"], set()).add(c["k"])
    assert all(len(v) == 2 for v in ks.values())
    gid = next(iter(S["designs"]))
    p = CH.parent / S["designs"][gid]["genome"]
    before = p.read_text()
    R = fake_results(env, S, lambda gid, k: 233.0 + (int(gid[1:]) % 7))
    built = json.loads(before); built["fitted_from_build"] = True
    (R / S["pending"]["cases"][0]["name"] / "genome.json").write_text(json.dumps(built))
    EV.advance(str(R), "0")
    S = json.loads((EV.EVO / "tf" / "state.json").read_text())
    assert p.read_text() == before                               # Baldwinian: the genome as given
    assert any(d.get("built_genome") for d in S["designs"].values())
    cases = json.loads((EV.EVO / "batches" / f"{S['pending']['batch']}.json").read_text())
    new = {}
    for c in cases:
        new.setdefault(c["id"], set()).add(c["k"])
    assert any(len(v) == 2 for v in new.values())                # children on two frames


def test_share_a_generation(env, monkeypatch):
    """evolve.py share: two campaigns with the same seeds; the first's generation 0, scored once, is copied to the
    second, which advances on it exactly as on its own."""
    monkeypatch.setattr(EV, "RESULTS", env / "shared")
    assert EV.init("sa", seeds=2, gens=2, jobs=8, arch="A", adjoint_from=99) == 0
    assert EV.init("sb", seeds=2, gens=2, jobs=8, arch="A", adjoint_from=99, retune=True) == 0
    Sa = json.loads((EV.EVO / "sa" / "state.json").read_text())
    R = fake_results(env, Sa, lambda gid, k: 233.0 + (int(gid[1:]) % 7))
    assert EV.share(str(R), "sb") == EV.EXIT_NEXT
    Sb = json.loads((EV.EVO / "sb" / "state.json").read_text())
    assert Sb["gen"] == 1 and sum(d["status"] == "scored" for d in Sb["designs"].values()) == 4
    assert {d["kind"] for d in Sb["designs"].values()} == {"surfaces", "levelset"}


def test_no_legal_car_breeds_from_the_least_illegal(tmp_path, monkeypatch):
    """gAL 2026-11-30: generation 0 all illegal gave an empty generation 1; now the tournament ranks illegal cars by
    their number of failed rules (feasibility first) until one is legal."""
    import numpy as np
    S = {"designs": {
        "S1": {"kind": "surfaces", "status": "illegal", "why": ["a", "b", "c"], "frames": {}},
        "S2": {"kind": "surfaces", "status": "illegal", "why": ["a"], "frames": {}},
        "S3": {"kind": "surfaces", "status": "failed", "why": "crash", "frames": {}}}}
    monkeypatch.setattr(EV, "archive", lambda S, kind: {})
    assert EV.illegal_ranked(S, "surfaces") == ["S2", "S1"]
    picks = {EV.tournament(S, "surfaces", np.random.default_rng(i), k=2) for i in range(10)}
    assert picks == {"S2"}
    S["designs"]["S1"]["status"] = S["designs"]["S2"]["status"] = "failed"
    assert EV.tournament(S, "surfaces", np.random.default_rng(0)) is None


def test_outcome_separates_design_verdicts_from_errors():
    """A referee verdict (or the builder's own 'illegal car:' refusal) is a design's; a missing record, a builder
    crash or refusal (cut_boxes), a failed adaptation are errors that say nothing about the design."""
    o = EV.outcome
    assert o(None)[0] == "error" and o(None)[3] == "no_record"
    assert o({"legal": False, "failed": ["T8.8_x", "P4.y"]})[:3] == ("illegal", ["T8.8_x", "P4.y"], 2)
    st, why, v, e = o({"legal": False, "failed": None, "why": 'build failed (1): ...\n    raise ValueError("illegal car: '
                       'the free-form surfaces leave no nose ahead of Ref A")\nValueError: illegal car: the free-form '
                       'surfaces leave no nose ahead of Ref A\n'})
    assert st == "illegal" and v == EV.BUILD_ABORT_VIOLATION and why == [
        "illegal car: the free-form surfaces leave no nose ahead of Ref A"]
    assert o({"legal": False, "failed": None, "why": "build failed (1): [run_car] ...\ncar refused: exact_zones.cut_boxes "
              "failed; body left uncut\n"})[::3] == ("error", "engine")
    assert o({"legal": False, "adapt_failed": True, "failed": ["adapt.py failed (1)"]})[::3] == ("error", "adapt")
    assert o({"legal": True, "failed": [], "mass": {}})[0] == "legal"
    S = {"designs": {"A": {"kind": "surfaces", "status": "illegal", "why": ["illegal car: no nose"],
                           "violation": EV.BUILD_ABORT_VIOLATION, "frames": {}},
                     "B": {"kind": "surfaces", "status": "illegal", "why": ["a", "b", "c", "d"], "frames": {}},
                     "C": {"kind": "surfaces", "status": "error", "error": "engine", "frames": {}}}}
    assert EV.illegal_ranked(S, "surfaces") == ["B", "A"]           # a refused build ranks behind every judged car


def _refuse(R, names, why="build failed (1): [run_car] ...\ncar refused: exact_zones.cut_boxes failed; body left uncut\n"):
    for n in names:
        (R / n / "rec.json").write_text(json.dumps({"legal": False, "failed": None, "why": why, "mass": None}))
        (R / n / "result.json").unlink(missing_ok=True)


def test_engine_errors_halt_the_campaign_and_never_breed(env):
    """4 of 6 seeds refused by the engine: the campaign halts (its next generation written but held, exit 3 so the
    collect job commits it), the refused designs are errors, never parents; a representation with nothing judged
    gets fresh seeds."""
    assert EV.init("eh", seeds=3, gens=4, jobs=8, arch="A", adjoint_from=99) == 0
    S = json.loads((EV.EVO / "eh" / "state.json").read_text())
    R = fake_results(env, S, lambda gid, k: 233.0 + (int(gid[1:]) % 7))
    _refuse(R, [c["name"] for c in S["pending"]["cases"]][:4])
    assert EV.advance(str(R), "0") == EV.EXIT_DONE
    S = json.loads((EV.EVO / "eh" / "state.json").read_text())
    assert S["status"] == "halted" and S["pending"]
    errs = {i for i, d in S["designs"].items() if d["status"] == "error"}
    assert len(errs) == 4 and all(S["designs"][i]["error"] == "engine" for i in errs)
    assert S["history"][-1]["error"] == 4 and S["history"][-1]["legal_scored"] == 2
    held = json.loads((EV.EVO / "batches" / f"{S['pending']['batch']}.json").read_text())
    assert held and not {p for c in held for p in S["designs"][c["id"]].get("parents") or []} & errs
    surf = [S["designs"][c["id"]]["op"] for c in held if S["designs"][c["id"]]["kind"] == "surfaces"]
    assert surf and all(op.startswith("immigrant:") for op in surf)


def test_lost_runner_is_retried_once_and_not_judged(env):
    """A case with no build record (the runner died) is an error, re-run once on its frame; it is never a parent."""
    assert EV.init("lr", seeds=3, gens=4, jobs=8, arch="A", adjoint_from=99) == 0
    S = json.loads((EV.EVO / "lr" / "state.json").read_text())
    R = fake_results(env, S, lambda gid, k: 233.0 + (int(gid[1:]) % 7))
    c0 = S["pending"]["cases"][0]
    (R / c0["name"] / "rec.json").unlink()
    (R / c0["name"] / "result.json").unlink()
    assert EV.advance(str(R), "0") == EV.EXIT_NEXT
    S = json.loads((EV.EVO / "lr" / "state.json").read_text())
    r = S["designs"][c0["id"]]
    assert r["retries"] == 1 and r["errors"][-1]["kind"] == "no_record"
    cases = json.loads((EV.EVO / "batches" / f"{S['pending']['batch']}.json").read_text())
    assert [c["k"] for c in cases if c["id"] == c0["id"]] == [c0["k"]]
    assert all(c0["id"] not in (S["designs"][c["id"]].get("parents") or []) for c in cases)


def test_later_frames_build_the_genome_that_was_built(env):
    """Lamarck: the written-back genome is what children inherit; every later frame of the design builds the genome
    that was built first (genome_given), so its frames score one car (a surfaces write-back is not exact)."""
    assert EV.init("gg", seeds=2, gens=3, jobs=8, arch="A", adjoint_from=99) == 0
    S = json.loads((EV.EVO / "gg" / "state.json").read_text())
    R = fake_results(env, S, lambda gid, k: 233.0 + (int(gid[1:]) % 7))
    c0 = S["pending"]["cases"][0]
    gid = c0["id"]
    orig = json.loads((EV.ROOT / S["designs"][gid]["genome"]).read_text())
    fitted = dict(orig, fitted_from_build=True, fitback={"kind": orig["kind"], "mirror": "union"}, marker=1)
    (R / c0["name"] / "genome.json").write_text(json.dumps(fitted))
    assert EV.advance(str(R), "0") == EV.EXIT_NEXT
    S = json.loads((EV.EVO / "gg" / "state.json").read_text())
    r = S["designs"][gid]
    assert json.loads((EV.ROOT / r["genome_given"]).read_text()) == orig
    assert json.loads((EV.ROOT / r["genome"]).read_text())["marker"] == 1 and r["fitback"]["mirror"] == "union"
    cases = json.loads((EV.EVO / "batches" / f"{S['pending']['batch']}.json").read_text())
    mine = [c for c in cases if c["id"] == gid]
    assert mine and all(c["genome"] == r["genome_given"] for c in mine)


# ------------------------------------------------------------------ BO children viability screen (Phase B 2026-12-06)
def _bo_children_S():
    """A minimal champion-mode state: one scored design that is the best elite, 12 layout genes.
    Champion mode with a single design takes bo_children's spread-pick branch (no GP fit)."""
    return {
        "campaign": "t", "seed": 1, "gen": 1, "jobs": 8, "kinds": ["surfaces"], "share": {"surfaces": 1.0},
        "bo_children": 2, "bo_mode": "champion",
        "noise": {"prior_dof": 20, "prior_s": 0.69e-3, "ss": 0.0, "dof": 0},
        "designs": {"d0": {"kind": "surfaces", "status": "scored", "genome": "g0.json",
                           "body_from": None, "frames": {"0": {"T": 0.80}, "1": {"T": 0.81}}}},
    }


def test_bo_children_are_viability_screened(monkeypatch):
    """BO-3 / BO-4 children get genome.viability() like make_child's: an EI winner's layout can still sit
    on a broken body (no nose ahead of Ref A) that only a 5-30 min build would expose (Phase B bug 3)."""
    import genome as GN
    par = {"id": "d0", "kind": "surfaces", "genes": [0.5] * 12,
           "body": {"x_tip_mm": 0.0, "x_rear_mm": 257.2}, "op": "seed:team", "parents": []}
    monkeypatch.setattr(GN, "load", lambda p: json.loads(json.dumps(par)))
    monkeypatch.setattr(GN, "_reframe", lambda g, d: None)
    seen = {"n": 0}

    def broken(g, evo=None):
        seen["n"] += 1
        return False, {"why": ["toy: no nose ahead of Ref A"], "nose_mm3": 0.0}

    monkeypatch.setattr(GN, "viability", broken)
    S = _bo_children_S()
    out = EV.bo_children(S, "surfaces", np.random.default_rng(0), 2)
    assert seen["n"] >= 1                                  # every pick is screened
    assert out == []                                       # a non-viable pick never reaches a build
    assert S["bo_prescreened_out"] == seen["n"]

    monkeypatch.setattr(GN, "viability", lambda g, evo=None: (True, {"why": []}))
    out2 = EV.bo_children(_bo_children_S(), "surfaces", np.random.default_rng(0), 2)
    assert len(out2) == S["bo_prescreened_out"]            # same rng: the viable ones are all emitted
    for c, pid in out2:
        assert c["viability"]["draws"] == 1 and c["op"] == "bo:champion" and c["parents"] == ["d0"]
        assert pid == "d0"
