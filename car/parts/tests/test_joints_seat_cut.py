"""The exact seat re-cut on the machined body (joints.seat_cut_exact, Phase B 2026-12-06): when the
joints' cut_full has already opened the halo seat, the re-cut must never reach the sharp rectangular
box that cut through the halo's tapered wall (team_halo_walled 43.8 % air, machined_min_wall 0.008 mm
on team_finalist)."""
import sys
from pathlib import Path

import numpy as np
import pytest
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "build"))
import joints  # noqa: E402

X_FRONT_MM, D_HALO_MM = 60.0, 23.2
MM3 = 1e-9                                                # m3


def _manifold_m(t):
    import manifold3d as m3
    return m3.Manifold(m3.Mesh(vert_properties=np.asarray(t.vertices, np.float32),
                               tri_verts=np.asarray(t.faces, np.uint32)))


def _seat(grow_mm=0.0):
    import halo_seat as hs
    return hs.seat_manifold_m(X_FRONT_MM, grow_mm=grow_mm)


def _ballast_tm():
    from halo_pocket import ballast_capsule_mesh_m
    return ballast_capsule_mesh_m(X_FRONT_MM / 1e3, D_HALO_MM)


def _pk():
    from halo_pocket import compute_halo_pocket_box_m
    return compute_halo_pocket_box_m(X_FRONT_MM / 1e3, D_HALO_MM)


def _block_m():
    """A solid block (both halves, metres) enclosing the seat, the ballast capsule and the pocket box."""
    import manifold3d as mf
    seat_bb = _seat().bounding_box()
    pk = _pk()
    x0 = min(seat_bb[0], pk["x_min_m"]) - 5e-3
    x1 = max(seat_bb[3], pk["x_max_m"]) + 5e-3
    y0, y1 = min(seat_bb[1], pk["y_min_m"]) - 5e-3, max(seat_bb[4], pk["y_max_m"]) + 5e-3
    z0, z1 = min(seat_bb[2], pk["z_min_m"]) - 5e-3, max(seat_bb[5], pk["z_max_m"], 0.1) + 5e-3
    return mf.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def _to_trimesh_m(M):
    g = M.to_mesh()
    return trimesh.Trimesh(np.asarray(g.vert_properties)[:, :3].astype(np.float64),
                           np.asarray(g.tri_verts))


def test_solid_body_cuts_the_seat_and_ballast_exactly():
    body = _to_trimesh_m(_block_m())
    report = {}
    out = joints.seat_cut_exact(body, X_FRONT_MM, _ballast_tm(), _pk(), report)
    assert out.is_volume
    assert not report.get("seat_cut_fallback")
    assert "seat_cut_retry_grow_mm" not in report
    assert "seat_cut_already_open_mm3" not in report
    left = _manifold_m(out) ^ _seat()
    assert left.volume() < 1.0 * MM3                       # the seat is air now
    ballast = _manifold_m(_ballast_tm())
    assert (_manifold_m(out) ^ ballast).volume() < 1.0 * MM3


def test_seat_already_open_never_reaches_the_box_fallback():
    """The Phase B team_finalist case: the seat already open (here pre-cut exactly), the re-cut meets
    coincident faces. Whatever the exact attempts return, the sharp box must not be used and nothing
    beyond the seat (plus the ballast capsule) may be removed from the tapered wall."""
    import manifold3d as mf
    block = _block_m()
    pre = _to_trimesh_m(block - _seat())                   # what the joints' cut_full left
    report = {}
    out = joints.seat_cut_exact(pre, X_FRONT_MM, _ballast_tm(), _pk(), report)
    assert out.is_volume
    assert not report.get("seat_cut_fallback")
    # at most the widest retry's seat and the ballast capsule were removed on top of the pre-cut
    ref = block - _seat(2 * joints.SEAT_RETRY_GROW_MM + 0.02) - _manifold_m(_ballast_tm())
    assert _manifold_m(out).volume() >= ref.volume() - 1.0 * MM3
