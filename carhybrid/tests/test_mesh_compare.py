"""mesh_compare.py: the pre-registered coarse-mesh rule (DECISIONS Z4)."""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mesh_compare as MC  # noqa: E402


def _case(d, g, gates=True, fd=True, cells=1):
    d.mkdir()
    (d / "grad.json").write_text(json.dumps({"dT_du_s": list(g)}))
    (d / "fine_adjoint.json").write_text(json.dumps({"cells": cells, "F1_pass": gates, "F2_pass": True, "F3_pass": True}))
    (d / "fd_check.json").write_text(json.dumps({"pass": fd}))
    return d


def test_rule(tmp_path):
    rng = np.random.default_rng(0)
    g = rng.normal(size=720)
    f = _case(tmp_path / "f", g)
    assert MC.compare(f, _case(tmp_path / "c1", 1.3 * g + 0.1 * rng.normal(size=720)))[1] == 0   # same direction
    assert MC.compare(f, _case(tmp_path / "c2", rng.normal(size=720)))[1] == 1                  # unrelated
    assert MC.compare(f, _case(tmp_path / "c3", g, fd=False))[1] == 1                            # fd_check failed
    assert MC.compare(f, _case(tmp_path / "c4", g, gates=False))[1] == 1                         # a gate missed
    assert MC.compare(f, _case(tmp_path / "c5", g[:100]))[1] == 2                                # not comparable
