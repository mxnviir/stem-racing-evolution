"""carhybrid/bilevel.py (architecture C) dry run: init starts one loop arm per individual; when every arm of the
generation has stopped, arm_done values them at their refined numbers, writes the refined bodies back and starts the
next generation's arms (projection stubbed: it needs the builder's masks)."""
import json, sys
from pathlib import Path

import numpy as np
import pytest

CH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CH))
import bilevel as BL  # noqa: E402
import loop as LP  # noqa: E402
import evolve as EV  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    for mod in (BL, EV):
        monkeypatch.setattr(mod, "EVO", tmp_path / "evolve")
    monkeypatch.setattr(LP, "LOOP", tmp_path / "loop")
    monkeypatch.setattr(BL.GN, "project", lambda g, evo=None, masks=None: (g, {}))
    return tmp_path


def finish_arm(arm, T):
    A = json.loads(LP.arm_path(arm).read_text())
    A["u"] = [0.01] * A["n"]
    A["meas"][LP.xkey(A, LP.xvec(A))] = {"0": {"T": T}, "1": {"T": T + 1e-4}}
    A.update(status="stopped", stop_reason="test", pending=None)
    LP.arm_path(arm).write_text(json.dumps(A))


def test_bilevel_generation(env, capsys):
    assert BL.init("c", pop=2, inner=2, gens=2, grad_backend="github") == BL.EXIT_NEXT
    out = capsys.readouterr().out
    assert out.count("NEXT_BATCH=") == 2
    S = json.loads(BL.state_path("c").read_text())
    arms = [r["arm"] for r in S["ind"].values()]
    finish_arm(arms[0], 0.770)
    assert BL.arm_done(arms[0]) == BL.EXIT_WAIT
    finish_arm(arms[1], 0.765)
    assert BL.arm_done(arms[1]) == BL.EXIT_NEXT
    S = json.loads(BL.state_path("c").read_text())
    assert S["gen"] == 1 and len(S["ind"]) == 3 and S["elite_history"][-1] == {"B0002": 0.76505}
    g = json.loads((CH.parent / S["ind"]["B0002"]["genome"]).read_text()) if not Path(S["ind"]["B0002"]["genome"]).is_absolute() \
        else json.loads(Path(S["ind"]["B0002"]["genome"]).read_text())
    assert g["body"]["bspline"] is True                      # the refined body was written back
