"""carhybrid/aws/t4_verdict.py: early stopping gives the same verdict as all five seeds, for every outcome."""
import itertools
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "aws"))
import t4_verdict as T  # noqa: E402


def _case(d, name, f3, fd):
    p = d / f"fz_org_adj_{name}_g"
    p.mkdir()
    (p / "fine_adjoint.json").write_text(json.dumps({"F3_pass": f3}))
    (p / "fd_check.json").write_text(json.dumps({"pass": fd}))
    return p


def test_early_stop_equals_all_five(tmp_path):
    outcomes = list(itertools.product([True, False], repeat=2))     # (F3, fd_check) per seed
    for combo in itertools.product(outcomes, repeat=5):
        d = tmp_path / f"r{abs(hash(combo))}"
        d.mkdir()
        cases = [_case(d, s, *combo[i]) for i, s in enumerate(T.SEEDS)]
        full_ok = sum(c[0] for c in combo) >= 4 and sum(c[1] for c in combo) >= 4
        _, code4 = T.judge(cases[:4])
        if code4 == 3:                                   # open: OL4 decides
            _, code5 = T.judge(cases)
            assert code5 == (0 if full_ok else 1)
        else:
            assert code4 == (0 if full_ok else 1), combo
        _, code_all = T.judge(cases)
        assert code_all == (0 if full_ok else 1)


def test_missing_result_cannot_judge(tmp_path):
    cases = [_case(tmp_path, s, True, True) for s in T.SEEDS[:3]]
    p = tmp_path / "fz_org_adj_OL1_g"
    p.mkdir()
    (p / "fine_adjoint.json").write_text(json.dumps({"F3_pass": True}))   # no fd_check.json
    o, code = T.judge(cases + [p])
    assert code == 2 and o["missing"] == ["OL1"]


def test_team_frame_ignored(tmp_path):
    cases = [_case(tmp_path, s, True, True) for s in T.SEEDS[:4]]
    t = tmp_path / "fz_p1f_team_k1"
    t.mkdir()
    _, code = T.judge(cases + [t])
    assert code == 0
