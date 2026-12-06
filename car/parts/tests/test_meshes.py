"""Final meshes and the nose mass rollup."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for _p in ("body", "race"):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / _p))

import numpy as np
import trimesh


def test_remesh_gives_even_triangles_on_the_same_closed_solid(tmp_path):
    import mesh_fairing
    box = trimesh.creation.box(extents=(100.0, 20.0, 10.0))       # 12 very long triangles
    p = tmp_path / "part.stl"
    box.export(str(p))
    rep = mesh_fairing.remesh_file(p, 2.0)
    out = trimesh.load(str(p), force="mesh")
    assert rep["remeshed"] and rep["closed"] and rep["pieces"] == 1 and out.is_watertight
    assert rep["max_edge_mm"] < 8.0 and rep["faces"] > 1000
    assert abs(abs(out.volume) - abs(box.volume)) < 0.002 * abs(box.volume)
    assert np.allclose(out.bounds, box.bounds, atol=0.06)


def test_solid_nose_weighs_its_volume():
    import nose as ns
    cone = trimesh.creation.cone(radius=0.012, height=0.03)
    solid = ns.NoseCone(wall_mm=99.0, material="PA12")
    m, _ = ns.nose_mass_com(solid, cone)
    assert abs(m - abs(cone.volume) * 1010.0) < 1e-9              # PA12, 1.01 g/cm3
    shell, _ = ns.nose_mass_com(ns.NoseCone(wall_mm=0.8, material="PA12"), cone)
    assert shell < m


def test_a_solid_touching_itself_along_a_line_is_written_closed(tmp_path):
    import joints
    # 1 m units in, as the joints work: two cubes (mm size) sharing exactly one edge.
    a = trimesh.creation.box(bounds=[[0, 0, 0], [0.01, 0.01, 0.01]])
    b = trimesh.creation.box(bounds=[[0.01, 0.01, 0], [0.02, 0.02, 0.01]])
    two = trimesh.util.concatenate([a, b])
    rep = joints._export_mm(two, tmp_path / "pinch.stl")
    out = trimesh.load(str(tmp_path / "pinch.stl"), force="mesh")
    assert rep["closed"] and out.is_volume
    assert abs(rep["file_cm3"] - 2.0) < 0.01          # the bridge adds next to nothing


def test_a_sealed_void_is_not_a_part():
    import trimesh
    import joints
    box = lambda a, b: trimesh.creation.box(bounds=[[a, a, a], [b, b, b]])
    hollow = trimesh.boolean.difference([box(0.0, 10.0), box(4.0, 6.0)], engine="manifold")
    apart = box(20.0, 21.0)
    shells = joints._solid_shells(trimesh.util.concatenate([hollow, apart]))
    assert [round(float(s.volume)) for s in shells] == [1000, 1]


def test_the_remesh_leaves_no_edge_over_the_limit(tmp_path):
    import numpy as np
    import mesh_fairing
    # A long thin bar: a coarse target keeps edges of 30 mm along it.
    bar = trimesh.creation.box(bounds=[[0, 0, 0], [60, 4, 4]])
    bar.export(str(tmp_path / "bar.stl"))
    rep = mesh_fairing.remesh_file(tmp_path / "bar.stl", 30.0, max_edge_mm=8.0)
    out = trimesh.load(str(tmp_path / "bar.stl"), force="mesh")
    assert rep["remeshed"] and out.is_volume and abs(out.volume - 960.0) < 1.0
    assert out.edges_unique_length.max() <= 8.0 and rep["max_edge_mm"] <= 8.0


def test_a_sealed_void_is_filled_into_one_solid():
    import joints
    box = lambda a, b: trimesh.creation.box(bounds=[[a, a, a], [b, b, b]])
    hollow = trimesh.boolean.difference([box(0.0, 10.0), box(2.0, 8.0)], engine="manifold")
    assert abs(hollow.volume - 784.0) < 1e-6
    full = joints._fill_voids(hollow)
    assert full.is_volume and abs(full.volume - 1000.0) < 1e-6
    assert len(full.split(only_watertight=False)) == 1
    assert joints._fill_voids(box(0.0, 1.0)).volume == 1.0


def test_the_remesh_never_leaves_more_slivers_than_a_clean_input(tmp_path):
    import mesh_fairing
    # An even, closed, short-edged solid with a sharp crease (a cut body's case): the file
    # must come back with no more thin triangles than it went in with.
    body = trimesh.boolean.difference([trimesh.creation.icosphere(subdivisions=5, radius=10.0),
                                       trimesh.creation.box(bounds=[[-20, -20, 4], [20, 20, 20]])],
                                      engine="manifold")
    p = tmp_path / "cut.stl"
    body.export(str(p))
    before = mesh_fairing._sliver_pct(trimesh.load(str(p), force="mesh"))
    rep = mesh_fairing.remesh_file(p, 0.6)
    out = trimesh.load(str(p), force="mesh")
    assert out.is_volume and rep["faces_under_5deg_pct"] <= before + 1e-9
    assert abs(rep["faces_under_5deg_pct"] - mesh_fairing._sliver_pct(out)) < 1e-9
def test_export_mm_repairs_inverted_and_winding_inconsistent_closed_mesh(tmp_path):
    """Phase B residual (2026-12-06, team_finalist printed_support_front): a watertight 1-piece
    mesh can still fail is_volume when inverted or winding-inconsistent; _export_mm repairs
    orientation and _bridge_pinches also detects winding-inconsistent seams (directed count > 1)."""
    import joints
    # Inverted box (metres in, mm out): _export_mm must write a positive-volume solid.
    box_m = trimesh.creation.box(bounds=[[0, 0, 0], [0.02, 0.01, 0.01]])
    box_m.invert()
    assert box_m.is_watertight and box_m.volume < 0 and not box_m.is_volume
    p = tmp_path / "inv.stl"
    rep = joints._export_mm(box_m, p)
    out = trimesh.load(str(p), force="mesh")
    assert rep["closed"] and out.is_volume and abs(out.volume - 2000.0) < 1.0

    # Watertight mesh with a single flipped face (n == 2 on every undirected edge, dn == 2 on 3 directed edges):
    # _bridge_pinches must detect the inconsistent seam rather than returning None.
    mm = trimesh.creation.box(bounds=[[0, 0, 0], [20.0, 10.0, 10.0]])
    flipped = mm.copy()
    flipped.faces[0] = flipped.faces[0][::-1]
    assert flipped.is_watertight and not flipped.is_winding_consistent
    bridged = joints._bridge_pinches(mm, flipped)
    assert bridged is not None and abs(bridged.volume) >= mm.volume


def test_remesh_file_repairs_inverted_input_and_reports_is_volume(tmp_path):
    import mesh_fairing
    box = trimesh.creation.box(extents=(30.0, 10.0, 10.0))
    box.invert()
    p = tmp_path / "inv_remesh.stl"
    box.export(str(p))
    rep = mesh_fairing.remesh_file(p, 2.0)
    out = trimesh.load(str(p), force="mesh")
    assert rep["remeshed"] and rep["closed"] and out.is_volume and abs(out.volume - 3000.0) < 10.0
