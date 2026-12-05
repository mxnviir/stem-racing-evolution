"""carhybrid/genome.py: the write-back of a built car into its genome (fitback) and the seeds' viability.

F07 / verify 2026-12-05: the level-set fitback mirrored the closed right half with apply_scale([1, -1, 1]) (trimesh
re-winds the faces itself) and then invert()ed it, so the mirror was inside out, manifold refused the union and
fitback fell back, silently, to the capped half: 52-56 % of the centre plane inside OL1 / OL4 read air. Here a closed
half solid (a box on y >= 0, capped on y = 0, with a nose lapping into it) must come back solid on y = 0."""
import json, sys
from pathlib import Path

import numpy as np
import pytest

CH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CH))
import genome as GN  # noqa: E402

GN.builder()


def _half_car(tmp_path):
    """A closed right half (mm): a body box x 40..230, y 0..18, z 6..34 and a nose box x 10..41 (1 mm into the body),
    y 0..8, z 8..20, as the builder writes them (body_half.stl, parts/nose_bare.stl)."""
    import trimesh

    def box(lo, hi):
        lo, hi = np.asarray(lo, float), np.asarray(hi, float)
        return trimesh.creation.box(extents=hi - lo, transform=trimesh.transformations.translation_matrix((lo + hi) / 2))
    car = tmp_path / "evo"
    (car / "parts").mkdir(parents=True)
    box((40, 0, 6), (230, 18, 34)).export(car / "body_half.stl")
    box((10, 0, 8), (41, 8, 20)).export(car / "parts" / "nose_bare.stl")
    return car


def _levelset_genome():
    import levelset_body as lsb
    L = lsb.LevelSetBody.from_coef(GN.LS_ORIGIN, GN.LS_H, np.full(GN.LS_SHAPE, 5.0), 0.0, 260.0)
    return {"id": "T", "kind": "levelset", "genes": [], "body": L.as_dict()}


def _centre_phi(g, xs=np.arange(45.0, 226.0, 2.0), zs=np.arange(8.0, 32.5, 1.0)):
    import freeform as fr
    X, Z = np.meshgrid(xs, zs, indexing="ij")
    ff = fr.Freeform.from_dict(g["body"])
    return np.asarray(ff.phi(X, np.zeros_like(X), Z))       # >= 2 mm inside the body box on y = 0


def test_levelset_fitback_is_solid_on_the_centre_plane(tmp_path):
    car = _half_car(tmp_path)
    g = GN.fitback(_levelset_genome(), car)
    fb = g["fitback"]
    assert g["fitted_from_build"] and fb["mirror"] == "union", fb
    assert abs(fb["whole_over_half"] - 2.0) < 0.02, fb
    p = _centre_phi(g)
    assert (p < 0).all(), f"{np.mean(p >= 0):.1%} of the centre plane inside the car reads air; max {p.max():.3f}"
    assert np.median(p) < -1.0
    cp = fb["centre_plane"]
    assert cp["n"] > 50 and cp["frac_air"] == 0.0, cp
    assert fb["fit"]["median_mm"] < 0.5, fb["fit"]


def test_levelset_fitback_fallback_is_loud_and_still_solid(tmp_path, monkeypatch, capsys):
    """If the mirrored union fails, the write-back says so (stderr and genome["fitback"]) and the field is still
    measured from the whole car (the half's inside, distance to its cap-free surface): never the capped half."""
    car = _half_car(tmp_path)

    def broken(m, info):
        info["mirror_error"] = "test: union refused"
        return None
    monkeypatch.setattr(GN, "_mirror_whole", broken)
    g = GN.fitback(_levelset_genome(), car)
    assert g["fitback"]["mirror"].startswith("fallback"), g["fitback"]
    assert g["fitback"]["mirror_error"] == "test: union refused"
    assert "WARNING fitback" in capsys.readouterr().err
    p = _centre_phi(g)
    assert (p < 0).all() and np.median(p) < -1.0


def test_the_old_inverted_mirror_is_not_a_volume(tmp_path):
    """The defect itself, kept as a guard: trimesh's mirror is outward already; inverted it is not a volume."""
    import trimesh
    car = _half_car(tmp_path)
    m = trimesh.load(car / "body_half.stl", force="mesh")
    ml = m.copy()
    ml.apply_scale([1.0, -1.0, 1.0])
    assert ml.volume > 0
    info = {}
    u = GN._mirror_whole(m, info)
    assert u is not None and abs(u.volume / m.volume - 2.0) < 1e-3, info


def test_surfaces_fitback_records_its_fit(tmp_path):
    import freeform as fr
    car = _half_car(tmp_path)
    nu, nv, nw = GN.SURF_GRID
    ff = fr.Freeform(nu=nu, nv=nv, nw=nw, top=tuple([30.0] * nu * nv), bottom=tuple([8.0] * nu * nv),
                     side=tuple([15.0] * nu * nw), x_tip_mm=0.0, x_rear_mm=260.0, bspline=True)
    g = GN.fitback({"id": "S", "kind": "surfaces", "genes": [], "body": ff.as_dict()}, car)
    fit = g["fitback"]["fit"]
    assert g["fitted_from_build"] and fit["n"] > 1000 and np.isfinite(fit["median_mm"]), fit


@pytest.mark.parametrize("kind", ["surfaces", "levelset"])
def test_seeds_are_viable(kind):
    """Every generator's seed passes viability (a nose on the body's face at Ref A that carries the front wing), drawn
    again or given the team's nose if not; the record says which."""
    rng = np.random.default_rng(20261128)
    for gen in GN.GENERATORS:
        g = GN.seed(kind, gen, rng)
        sc = g["seed_check"]
        ok, info = GN.viability(g)
        assert ok, (gen, sc, info)
        assert sc["draws"] >= 1 and json.dumps(sc)


def test_viability_refuses_a_body_without_a_nose():
    """A body cut off behind Ref A (S0003 of evo_v1: 'the free-form surfaces leave no nose ahead of Ref A')."""
    import component_contract as cc
    rng = np.random.default_rng(1)
    g = GN.seed("levelset", "team", rng)
    import levelset_body as lsb
    L = lsb.LevelSetBody.from_dict(g["body"])
    d = GN.decode(g["genes"])
    ra = cc.ref_plane_A(d["x_front"])
    xs = L.origin[0] + L.h * np.arange(L.shape[0])
    C = L.c()
    C[xs < ra + 6.0] = 6.0                                     # air ahead of Ref A (and a little behind it)
    g["body"] = L.with_coef(C).as_dict()
    ok, info = GN.viability(g)
    assert not ok and info["nose_on_face_mm3"] < GN.NOSE_MIN_MM3, info
