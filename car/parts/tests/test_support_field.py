"""The wings' supports as a field (support_field.py) on a synthetic car: a foam block with its cartridge chamber, and a
flat rear wing 6 mm above it with no supports of its own.
- u = 0 returns the engine's supports untouched (today's car);
- a leg grown by evolution's move (grow_path from the wing's TIP to the body) joins the wing to the body, stays in the
  rule zone (behind Ref B, off the centre line, under T9.4.3's height), keeps the chamber's 3 mm foam wall, and has a
  finite FE stress;
- a leg grown to the wing inboard of its tip does not join it (owner 2026-11-29: supports only at the tips' ends);
- the moves keep the numbers in [-1, 1] and a cut removes what a grow made.
"""
import numpy as np
import pytest
import trimesh

import appendage as AP
import component_contract as cc
import support_field as SF

X_FRONT, W = 40.0, 130.0
REF_B = cc.ref_plane_B(X_FRONT, W)


def _box_m(lo, hi):
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    b = trimesh.creation.box(extents=hi - lo)
    b.apply_translation((lo + hi) / 2.0)
    b.apply_scale(1e-3)
    return b


def _car():
    body = _box_m((0.0, -34.0, 0.0), (REF_B + 30.0, 34.0, 30.0))            # foam, back face 30 mm behind Ref B
    wing = _box_m((REF_B + 5.0, 2.5, 36.0), (REF_B + 20.0, 30.0, 38.0))      # 6 mm of air under it
    return body, {"wing": wing, "struts": []}


def _grown(seed=3, y=31.0):
    """A leg from the wing's tip end (the wing runs to y 30) straight down to the body; y < 30: an inboard one."""
    rng = np.random.default_rng(seed)
    u = np.zeros(SF.N_REAR)
    ctrl = SF.lattice(SF.REAR_LATTICE, REF_B)
    for a, b in (((REF_B + 12.0, y, 37.0), (REF_B + 12.0, y, 29.0)),):
        u = AP.grow_path(u, ctrl, np.array(a), np.array(b), rng, bend_mm=0.5)
    return u


def test_zero_is_the_engine():
    body, res = _car()
    struts, gates, info = SF.build_rear(res, body, X_FRONT, W, None, np.zeros(SF.N_REAR))
    assert struts is res["struts"] and gates == {} and info["mode"].startswith("engine")
    with pytest.raises(ValueError):
        SF.build_rear(res, body, X_FRONT, W, None, np.zeros(SF.N_REAR - 1))


def test_grown_leg_joins_in_zone_and_keeps_chamber():
    body, res = _car()
    u = _grown()
    assert np.count_nonzero(u) > 0
    struts, gates, info = SF.build_rear(res, body, X_FRONT, W, None, u)
    assert info["mode"] == "field" and len(struts) == 1, info
    assert gates["field_support_joined"] == 0.0
    assert gates["field_chamber_keep"] == 0.0
    assert np.isfinite(info["stress_mpa"]) and info["stress_mpa"] > 0.0
    lo, hi = struts[0].bounds * 1e3
    assert lo[0] >= REF_B - 0.01 and lo[1] >= SF.CENTRE_CLEAR_MM - 0.5 and hi[2] <= cc.REAR_Z_MAX
    # it reaches from the body's top (30 mm) to the wing (36-38 mm), only at the tip's end
    assert lo[2] <= 30.5 and hi[2] >= 35.5
    m = struts[0].copy(); m.apply_scale(1e3)
    w = res["wing"].copy(); w.apply_scale(1e3)
    P = m.sample(20000, seed=1)
    touch = P[trimesh.proximity.closest_point(w, P)[1] < 0.6]
    assert len(touch) and touch[:, 1].min() >= 30.0 - SF.TIP_BAND_MM - 0.75     # the voxels' half cell


def test_an_inboard_leg_does_not_join_the_wing():
    body, res = _car()
    struts, gates, info = SF.build_rear(res, body, X_FRONT, W, None, _grown(y=14.0))
    assert gates.get("field_support_joined", -1.0) < 0 or not struts


def test_moves_bounded_and_cut_undoes_grow():
    rng = np.random.default_rng(0)
    box = ((REF_B + 5.0, 2.5, 36.0), (REF_B + 20.0, 30.0, 38.0))
    land = lambda r: (REF_B + r.uniform(5, 20), r.uniform(3, 20), 29.5)      # noqa: E731
    u = np.zeros(SF.N_REAR)
    for _ in range(40):
        u = SF.mutate(u, rng, SF.REAR_LATTICE, REF_B, box, land)
        assert u.shape == (SF.N_REAR,) and u.min() >= -1.0 and u.max() <= 1.0
    u0 = np.zeros(SF.N_REAR)
    grown = SF.mutate(u0, np.random.default_rng(5), SF.REAR_LATTICE, REF_B, box, land, p_grow=1.0, p_cut=0.0)
    cut = SF.mutate(grown, np.random.default_rng(5), SF.REAR_LATTICE, REF_B, box, land, p_grow=0.0, p_cut=1.0)
    assert grown.max() > 0 and cut[grown > 0].max() <= 0.0
