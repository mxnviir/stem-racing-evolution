"""Actions tests for evolvable spatial-nose material controls."""
import copy
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "carhybrid"))
import repo_paths
repo_paths.add()

import genome as G
import layout_genes as LG
import nose_material_genes as NMG
import nose_spatial as nsp

SHORT = np.array([0.0, 0.0, 0.5, 0.1304, 0.5, 1.0,
                  0.6562, 0.5172, 0.0, 0.0, 0.175, 0.0])


def test_default_physical_controls_and_legacy_layout_are_unchanged():
    physical = NMG.decode(None)
    settings = nsp.material_settings(physical)
    assert settings == {
        "foam_radius_mm": nsp.PATH_RADIUS_MM,
        "path_radius_mm": nsp.PATH_RADIUS_MM,
        "core_radius_mm": nsp.CORE_RADIUS_MM,
        "collar_extra_mm": 0.0,
    }
    assert NMG.MAX_RADIUS_MM == nsp.MAX_MATERIAL_RADIUS_MM
    assert NMG.MAX_COLLAR_EXTRA_MM == nsp.MAX_COLLAR_EXTRA_MM
    decoded = LG.decode(SHORT)
    assert decoded["W"] == 120.0
    assert decoded["rear"] == 36.0
    assert decoded["x_front"] == 55.4
    assert decoded["nose_layout_reserve_available_mm"] == 51.0
    assert not any(k.startswith("spatial_") for k in decoded["nose"])


def test_gene_endpoints_are_monotonic_and_conservative():
    lo, hi = NMG.decode([0, 0, 0, 0]), NMG.decode([1, 1, 1, 1])
    for key in ("spatial_foam_radius_mm", "spatial_path_radius_mm", "spatial_core_radius_mm"):
        assert lo[key] == 1.5
        assert hi[key] == 3.0
    assert lo["spatial_collar_extra_mm"] == 0.0
    assert hi["spatial_collar_extra_mm"] == 2.0
    for key in ("spatial_foam_radius_mm", "spatial_path_radius_mm", "spatial_core_radius_mm"):
        with pytest.raises(ValueError, match="outside"):
            nsp.material_settings({key: 1.49})
        with pytest.raises(ValueError, match="outside"):
            nsp.material_settings({key: 3.01})
    with pytest.raises(ValueError, match="outside"):
        nsp.material_settings({"spatial_collar_extra_mm": -0.01})
    with pytest.raises(ValueError, match="outside"):
        nsp.material_settings({"spatial_collar_extra_mm": 2.01})


def _material_only_parent():
    return {"id": "parent", "kind": "surfaces", "genes": SHORT.tolist(),
            "body": {}, "nose_material": list(NMG.DEFAULT_VALUES), "nose_version": 2}


def test_real_mutation_operator_moves_material_genes_without_moving_body():
    parent = _material_only_parent()
    deltas = []
    for seed in range(64):
        child = G.mutate(parent, np.random.default_rng(seed), p_layout=0.0, p_wing=0.0,
                         p_support=0.0, body_moves=0, p_nose_material=1.0)
        values = NMG.vector(child["nose_material"])
        assert not np.array_equal(values, NMG.vector(parent["nose_material"]))
        assert np.all((values >= 0.0) & (values <= 1.0))
        assert child["genes"] == parent["genes"]
        assert child["body"] == parent["body"]
        assert "nose_material" in child["op"]
        deltas.append(float(np.abs(values - NMG.vector(parent["nose_material"])).sum()))
    assert float(np.mean(deltas)) > 0.12


def _surface_parent(identifier, material):
    body = LG.decode(SHORT)["freeform"]
    return {"id": identifier, "kind": "surfaces", "genes": SHORT.tolist(),
            "body": copy.deepcopy(body), "nose_material": material, "nose_version": 2}


def test_real_crossover_blends_material_and_preserves_legacy_missing_field():
    a = _surface_parent("a", [0, 0, 0, 0])
    b = _surface_parent("b", [1, 1, 1, 1])
    child = G.crossover(a, b, np.random.default_rng(19))
    values = NMG.vector(child["nose_material"])
    assert np.all((values >= 0.2) & (values <= 0.8))
    assert child["op"].endswith("+nose_material")
    assert child["parents"] == ["a", "b"]

    legacy_a, legacy_b = copy.deepcopy(a), copy.deepcopy(b)
    for parent in (legacy_a, legacy_b):
        parent.pop("nose_material")
        parent.pop("nose_version")
    legacy = G.crossover(legacy_a, legacy_b, np.random.default_rng(23))
    assert "nose_material" not in legacy
    assert "nose_version" not in legacy


def test_invalid_or_cross_version_material_genomes_are_rejected():
    with pytest.raises(ValueError, match="require plan version 2"):
        G.nose_material_of({"nose_version": 1, "nose_material": [0, 0, 0, 0]})
    assert G.nose_material_of({"nose_version": 1}) == (None, 1)
    with pytest.raises(ValueError, match="needs 4 genes"):
        NMG.vector([0.1, 0.2])
    with pytest.raises(ValueError, match="finite"):
        NMG.vector([0.0, np.nan, 0.0, 0.0])
    a = _surface_parent("a", [0, 0, 0, 0])
    b = _surface_parent("b", [1, 1, 1, 1])
    b["nose_version"] = 1
    with pytest.raises(ValueError, match="different nose plan versions"):
        G.crossover(a, b, np.random.default_rng(2))
