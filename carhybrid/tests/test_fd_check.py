"""fd_check.py (the geometry-free gradient check): on a synthetic half car (a box on y >= 0 and a wheel), the move is a
descent direction, keeps the symmetry plane and the wheel, keeps the surface closed, and judge() compares the measured
central differences with the predicted ones."""
import json
import sys
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fd_check as FD  # noqa: E402


def _cfd(tmp):
    d = tmp / "cfd"; d.mkdir()
    car = trimesh.creation.box(extents=(0.20, 0.03, 0.04)); car.apply_translation((0.12, 0.015, 0.03))
    car = car.subdivide().subdivide().subdivide()
    (d / "car_half.stl").write_text(FD._ascii(car, "car"))
    w = trimesh.creation.cylinder(radius=0.013, height=0.01, sections=48)
    w.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0))); w.apply_translation((0.05, 0.04, 0.013))
    (d / "wheelF.stl").write_text(FD._ascii(w, "wheelF"))
    (d / "assembly.json").write_text("{}")
    P = np.vstack([car.sample(3000, seed=1), w.sample(400, seed=2)])
    g = np.zeros_like(P)
    g[:3000, 0] = 2.0 * np.exp(-((P[:3000, 0] - 0.2) / 0.03) ** 2)       # drag falls if the rear moves forward
    g[:3000, 2] = 0.5
    g[3000:, 0] = 5.0                                                     # wheel points: must carry no move
    np.savez(tmp / "sens.npz", Xs=P, dD_dXs=g, D_N=0.25, dL_dXs=0.1 * g)
    return d, car


def test_make_descends_and_keeps_plane_and_wheel(tmp_path):
    d, car = _cfd(tmp_path)
    plan = FD.make(d, tmp_path / "sens.npz", tmp_path / "fd", target=0.01, sigma_mm=4)
    p1, m1 = plan["steps"]["p1"], plan["steps"]["m1"]
    assert p1["pred_dD_mN"] < 0 and abs(p1["pred_dD_mN"] + m1["pred_dD_mN"]) < 1e-12
    assert abs(p1["pred_dD_mN"] - (-0.01 * 250.0)) < 1e-6 or p1["peak_move_mm"] <= FD.MAX_MM + 1e-9
    assert p1["watertight"] and FD.MIN_MM - 1e-9 <= p1["peak_move_mm"] <= FD.MAX_MM + 1e-9
    moved = trimesh.load(tmp_path / "fd" / "p1" / "car_half.stl", force="mesh", process=True)
    car = trimesh.load(d / "car_half.stl", force="mesh", process=True)
    assert np.allclose(moved.vertices[:, 1], car.vertices[:, 1])                   # no y move: the plane stays
    w = trimesh.load(d / "wheelF.stl", force="mesh")
    near = np.abs(trimesh.proximity.signed_distance(w, car.vertices)) < FD.WHEEL_CLEAR_MM * 1e-3
    if near.any():
        assert np.allclose(moved.vertices[near], car.vertices[near])
    assert (tmp_path / "fd" / "p05" / "wheelF.stl").exists()


def test_judge(tmp_path):
    d, _ = _cfd(tmp_path)
    plan = FD.make(d, tmp_path / "sens.npz", tmp_path / "fd", target=0.01)
    base = {"drag_mN": 250.0, "lift_mN": 25.0}
    (tmp_path / "base.json").write_text(json.dumps(base))
    for n, st in plan["steps"].items():                                  # a measured change 0.9 x the predicted
        (tmp_path / "fd" / n).mkdir(exist_ok=True)
        (tmp_path / "fd" / n / "result.json").write_text(json.dumps(
            {"drag_mN": 250.0 + 0.9 * st["pred_dD_mN"] + 0.05, "drag_block_se_mN": 0.1, "lift_mN": 25.0}))
    assert FD.judge(tmp_path / "fd", tmp_path / "base.json") == 0
    r = json.loads((tmp_path / "fd" / "fd_check.json").read_text())
    assert abs(r["pairs"]["p1"]["ratio"] - 0.9) < 1e-9 and r["pass"]
    for n, st in plan["steps"].items():                                  # the wrong sign fails
        (tmp_path / "fd" / n / "result.json").write_text(json.dumps({"drag_mN": 250.0 - st["pred_dD_mN"]}))
    assert FD.judge(tmp_path / "fd", tmp_path / "base.json") == 1
