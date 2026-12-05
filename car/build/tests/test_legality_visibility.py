"""The sight-line rules, on boxes standing in for the car's parts (mm)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _p in ("body", "race", "parts"):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / _p))

import trimesh

import legality


def _stl(tmp, name, lo, hi):
    """Parts' half meshes are stored in metres, right half."""
    m = trimesh.creation.box(bounds=[[v / 1e3 for v in lo], [v / 1e3 for v in hi]])
    p = tmp / f"{name}.stl"
    m.export(str(p))
    return {"name": name, "stl": str(p), "rotating": None}


def _assembly(tmp):
    return {"x_front_mm": 50.0, "extra_surfaces": [
        _stl(tmp, "halo", (100, 0, 24), (150, 12.5, 39)),
        _stl(tmp, "wheelF", (35, 20, 0), (65, 36, 30)),
        _stl(tmp, "wheelR", (165, 20, 0), (195, 36, 30)),
        _stl(tmp, "fwing", (20, 16, 6), (28, 38, 9)),
        _stl(tmp, "nose", (0, 0, 8), (40, 10, 20)),
    ]}


def _box(lo, hi):
    return trimesh.creation.box(bounds=[lo, hi])


def test_a_clear_car_passes_every_sight_line(tmp_path):
    r = legality._visibility_checks(_assembly(tmp_path), {"machined_body": _box((40, -18, 5), (200, 18, 23))})
    assert all(v["pass"] for v in r.values()), r
    assert len(r) == 10 and "T8.7_front_wing_clear_air_all_parts" in r and "T4.7_team_number_room" in r


def test_decal_and_team_number_need_room(tmp_path):
    # 10 mm tall: no 15 mm of side for the logo decal. Halo 5 mm behind Ref A: no 8 mm number.
    a = _assembly(tmp_path)
    a["x_front_mm"] = 111.0
    r = legality._visibility_checks(a, {"machined_body": _box((40, -18, 5), (200, 18, 15))})
    assert not r["T4.6_logo_decal_room"]["pass"] and not r["T4.7_team_number_room"]["pass"], r


def test_a_part_within_5_mm_of_the_front_wing_fails_clear_air(tmp_path):
    # The body reaching to 2 mm behind the wing's trailing edge, beside it.
    r = legality._visibility_checks(_assembly(tmp_path), {"machined_body": _box((30, -18, 5), (200, 18, 23))})
    c = r["T8.7_front_wing_clear_air_all_parts"]
    assert not c["pass"] and "machined_body" in c["note"], c


def test_each_sight_line_catches_what_blocks_it(tmp_path):
    a = _assembly(tmp_path)
    cases = {
        "T4.4.2_halo_seen_from_front": _box((80, -5, 30), (95, 5, 36)),
        "T4.4.2_halo_seen_from_side": _box((110, 40, 30), (120, 50, 36)),
        "T4.4.3_halo_seen_from_top": _box((110, -5, 45), (120, 5, 50)),
        "T7.10_wheelF_seen_from_side": _box((45, 40, 5), (55, 50, 25)),
        "T7.11_front_wheel_seen_from_front": _box((10, 25, 22), (20, 32, 28)),
        "T8.8_front_wing_seen_from_front": _box((5, 16, 5), (15, 38, 10)),
    }
    for rule, blocker in cases.items():
        assert not legality._visibility_checks(a, {"thing": blocker})[rule]["pass"], rule


def test_a_hub_behind_the_tread_does_not_hide_the_wheel(tmp_path):
    # Above 20 mm but behind the curve of the wheel; and a support may cover it from the side.
    hub = _box((45, 22, 21), (55, 34, 25))
    r = legality._visibility_checks(_assembly(tmp_path), {"printed_hubcaps_front": hub})
    assert r["T7.11_front_wheel_seen_from_front"]["pass"]
    side = _box((45, 40, 5), (55, 50, 25))
    assert legality._visibility_checks(_assembly(tmp_path), {"printed_hubcaps_front": side})["T7.10_wheelF_seen_from_side"]["pass"]


def test_batched_contains_and_gap_match_the_plain_answers():
    import numpy as np
    box = _box((0, 0, 0), (10, 10, 10))
    pts = np.random.default_rng(0).uniform(-5, 15, (1000, 3))
    assert (legality._contains(box, pts, chunk=70) == box.contains(pts)).all()
    outside = pts[~box.contains(pts)]
    assert abs(legality._nearest_gap_m(box, outside, chunk=70) - box.nearest.on_surface(outside)[1].min()) < 1e-12


def test_the_chamber_wall_is_measured_by_its_volume():
    import trimesh as tm
    # Metres: a body 60 mm long around a 52 mm bore at z = 31, as the machined half is.
    body = tm.creation.box(bounds=[[0.0, 0.0, 0.002], [0.06, 0.03, 0.052]])
    assert legality.t55_wall_fraction(body, rear_face_mm=60.0) > 0.999
    # A flat cut through the outer part of the wall, thin enough to slip between probe points.
    gouge = tm.creation.box(bounds=[[0.02, 0.0, 0.0425], [0.025, 0.03, 0.052]])
    cut = tm.boolean.difference([body, gouge], engine="manifold")
    assert legality.t55_wall_fraction(cut, rear_face_mm=60.0) < 0.999


def _assembly_with(tmp, fwing, nose):
    a = _assembly(tmp)
    a["extra_surfaces"] = [s for s in a["extra_surfaces"] if s["name"] not in ("fwing", "nose")]
    a["extra_surfaces"] += [_stl(tmp, "fwing", *fwing), _stl(tmp, "nose", *nose)]
    return a


def test_a_wing_root_run_into_the_nose_is_its_joint_not_clear_air(tmp_path):
    """T8.7 is measured from the wing's surface: the root buried in the nose meets no air. Measured, its points 4 mm
    over the nose's floor (inside it) failed a wing the nose holds (OS7 / OS5, geo_fix9-10)."""
    a = _assembly_with(tmp_path, ((20, 1, 12), (28, 38, 15)), ((0, 0, 8), (40, 10, 20)))
    c = legality._visibility_checks(a, {"machined_body": _box((40, -18, 5), (200, 18, 23))})["T8.7_front_wing_clear_air_all_parts"]
    assert c["pass"], c


def test_an_exposed_wing_3_mm_under_the_nose_still_fails(tmp_path):
    a = _assembly_with(tmp_path, ((20, 2, 5), (28, 38, 7)), ((0, 0, 10), (40, 10, 20)))
    c = legality._visibility_checks(a, {"machined_body": _box((40, -18, 5), (200, 18, 23))})["T8.7_front_wing_clear_air_all_parts"]
    assert not c["pass"] and "nose" in c["note"], c


def test_a_dihedral_rear_wing_is_the_wing_not_the_strut_past_its_tip():
    """Across the centre the piece reaching the centre plane is the wing, whatever its shape: a strongly dihedral wing
    failed the along-span test and its strut, sweeping out past the tip, was taken for the wing (OS4)."""
    import numpy as np
    wing = _box((0, 0, 40), (15, 26, 42.5))
    wing.apply_transform(trimesh.transformations.rotation_matrix(np.radians(40), [1, 0, 0], point=[0, 0, 40]))
    strut = _box((5, 22, 30), (8, 36, 32))
    el, rest = legality._wing_split(trimesh.util.concatenate([wing, strut]), across_centre=True)
    assert len(el) == 1 and el[0].bounds[0, 1] < 0.5, [p.bounds.tolist() for p in el]


def _stl_of(tmp, name, mesh_mm):
    m = mesh_mm.copy()
    m.apply_scale(1e-3)
    p = tmp / f"{name}.stl"
    m.export(str(p))
    return {"name": name, "stl": str(p), "rotating": None}


def _nose_over_wing(tmp, front_half_width):
    """A one-piece front wing (y 0-38, z 6-9) with a nose sitting on it (y 0-10, touching its top) whose front hangs
    down ahead of it to z 5, front_half_width wide: the nose hides the wing's middle from the front."""
    a = _assembly(tmp)
    a["extra_surfaces"] = [s for s in a["extra_surfaces"] if s["name"] not in ("fwing", "nose")]
    nose = trimesh.boolean.union([_box((0, 0, 5), (18, front_half_width, 20)), _box((17, 0, 9), (40, 10, 20))],
                                 engine="manifold")
    a["extra_surfaces"] += [_stl(tmp, "fwing", (20, 0, 6), (28, 38, 9)), _stl_of(tmp, "nose", nose)]
    return a


def test_the_wing_under_the_nose_that_splits_it_need_not_be_seen(tmp_path):
    """T8.8 with T8.6.1: where the nose intersects the span the wing is the two segments outboard of it (the rule's
    figures show the nose over the wing's middle), so only they must be seen from the front. db1ea4c5 left out only the
    wing buried in the nose, and its top and bottom under it read hidden (1.0-2.8 % on 5 of 8 bo_1 cars)."""
    r = legality._visibility_checks(_nose_over_wing(tmp_path, 10.0), {"machined_body": _box((40, -18, 5), (200, 18, 23))})
    c = r["T8.8_front_wing_seen_from_front"]
    assert c["pass"] and "outboard of the centre break (y > 10" in c["note"], c


def test_a_nose_wider_ahead_of_the_wing_than_where_it_splits_it_hides_the_wing(tmp_path):
    r = legality._visibility_checks(_nose_over_wing(tmp_path, 16.0), {"machined_body": _box((40, -18, 5), (200, 18, 23))})
    c = r["T8.8_front_wing_seen_from_front"]
    assert not c["pass"], c


def test_a_one_piece_wing_the_nose_does_not_touch_is_seen_whole(tmp_path):
    # F12: the nose passes 3 mm over the wing without breaking its span; its front hangs down ahead of the wing.
    a = _assembly(tmp_path)
    a["extra_surfaces"] = [s for s in a["extra_surfaces"] if s["name"] not in ("fwing", "nose")]
    nose = trimesh.boolean.union([_box((0, 0, 4), (18, 10, 20)), _box((17, 0, 10), (40, 10, 20))], engine="manifold")
    a["extra_surfaces"] += [_stl(tmp_path, "fwing", (20, 0, 5), (28, 38, 7)), _stl_of(tmp_path, "nose", nose)]
    c = legality._visibility_checks(a, {"machined_body": _box((40, -18, 5), (200, 18, 23))})["T8.8_front_wing_seen_from_front"]
    assert not c["pass"] and "centre break" not in c["note"], c
