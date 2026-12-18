#!/usr/bin/env python3
"""Actions-only smoke test for the production SHORT spatial-nose planner."""
import argparse
import copy
import json
from pathlib import Path
import py_compile
import sys
import traceback

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHORT = np.array([0.0, 0.0, 0.5, 0.1304, 0.5, 1.0,
                  0.6562, 0.5172, 0.0, 0.0, 0.175, 0.0])
EXPECTED_CHECKS = {
    "layout_reserve", "contact_coverage", "required_coverage",
    "attachments_root_connected", "drawn_partition", "abs_root_connected",
    "no_significant_disconnected_abs", "no_abs_grid_specks", "abs_stress",
    "foam_root_connected", "foam_continuous_run", "foam_inside_block",
    "foam_wall", "foam_root_stress", "abs_inside_drawn",
}


def canonical(value):
    return json.dumps(value, sort_keys=True, default=float, allow_nan=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    report = {"status": "running", "genome": SHORT.tolist()}
    try:
        import repo_paths
        repo_paths.add()
        import freeform as fr
        import layout_genes as LG
        import nose_split as ns
        import nose_spatial as nsp

        for source in (ROOT / "car/body/nose_split.py",
                       ROOT / "car/body/nose_spatial.py", Path(__file__)):
            py_compile.compile(str(source), doraise=True)

        # A zero-reserve layout must fail before geometry or any ABS fallback.
        try:
            nsp.plan(None, 55.4, 120.0, 87.0, {}, {})
        except nsp.InfeasibleNoseError as exc:
            assert exc.checks.get("layout_reserve") is False
            report["zero_reserve_rejection"] = str(exc)
        else:
            raise AssertionError("zero-reserve layout was not rejected")

        # Version 1 remains explicitly available without invoking its geometry here.
        original_planar = ns.plan_planar
        try:
            ns.plan_planar = lambda *a, **kw: {"version": 1, "legacy_sentinel": True}
            legacy = ns.plan(None, 0, 0, 0, None, None, version=1)
            assert legacy == {"version": 1, "legacy_sentinel": True}
            report["legacy_dispatch"] = True
        finally:
            ns.plan_planar = original_planar

        d = LG.decode(SHORT)
        assert d["legal_layout"] is True
        ff = fr.Freeform.from_dict(d["freeform"])
        args_for_plan = (ff, d["x_front"], d["W"], d["rear"],
                         d["fwing"], d["nose"], d["skin_mm"])
        p1 = ns.plan(*args_for_plan, verbose=True)
        p2 = ns.plan(*args_for_plan, verbose=False)
        assert nsp.is_spatial(p1) and p1["version"] == 2
        assert p1["x_cut_mm"] is None and p1.get("tenon") is None
        assert canonical(p1) == canonical(p2), "spatial plan is not deterministic"
        report["deterministic"] = True

        assert set(p1["checks"]) == EXPECTED_CHECKS
        assert p1["feasible"] is True and all(p1["checks"].values()), p1["checks"]
        m = p1["metrics"]
        assert m["abs_stress_max_mpa"] <= ns.ABS_ALLOW_MPA
        assert m["foam_root_stress_mpa"] <= ns.FOAM_BOND_MPA
        assert m["foam_run_length_mm"] >= nsp.MIN_FOAM_RUN_MM
        assert m["layout_reserve_available_mm"] >= nsp.LAYOUT_RESERVE_MM
        assert m["abs_components"]["component_count"] == 1
        assert m["abs_components"]["root_component_count"] == 1
        assert m["abs_components"]["speck_count"] == 0
        assert m["abs_components"]["disconnected_volume_mm3"] == 0
        assert m["foam_components"]["component_count"] == 1
        assert m["foam_components"]["root_component_count"] == 1
        assert m["foam_components"]["disconnected_volume_mm3"] == 0

        contacts = p1["contact_points_per_half"]
        assert contacts.get("supports", 0) > 0, contacts
        assert sum(contacts.values()) > 0
        report["contact_points_per_half"] = contacts

        decoded1 = nsp.decode_material_mask(p1)
        decoded2 = nsp.decode_material_mask(p2)
        xs, ys, zs, drawn, foam, abs_mask = decoded1
        for a, b in zip(decoded1, decoded2):
            assert np.array_equal(a, b)
        assert nsp.pack_material_mask(xs, ys, zs, drawn, foam, abs_mask) == p1["material_mask"]
        assert np.all(~foam | drawn) and np.all(~abs_mask | drawn)
        assert not np.any(foam & abs_mask)
        ahead = (xs < p1["ref_a_mm"])[:, None, None]
        assert np.array_equal(drawn & ahead, (foam | abs_mask) & ahead)
        report["mask_roundtrip"] = {
            "shape": list(drawn.shape),
            "drawn_cells": int(drawn.sum()),
            "foam_cells": int(foam.sum()),
            "abs_cells": int(abs_mask.sum()),
            "packed_json_bytes": len(canonical(p1["material_mask"])),
        }

        # Sampling at cell centres must reproduce the very same base assignment.
        foam_cells = np.argwhere(foam & ahead)
        abs_cells = np.argwhere(abs_mask & ahead)
        assert len(foam_cells) and len(abs_cells)
        fi = foam_cells[np.linspace(0, len(foam_cells) - 1, min(128, len(foam_cells)), dtype=int)]
        ai = abs_cells[np.linspace(0, len(abs_cells) - 1, min(128, len(abs_cells)), dtype=int)]
        origin = np.array([xs[0], ys[0], zs[0]])
        fp = origin + fi * nsp.H_MM
        ap = origin + ai * nsp.H_MM
        assert np.allclose(nsp.foam_weight_at_points(p1, fp), 1.0)
        assert np.allclose(nsp.foam_weight_at_points(p1, ap), 0.0)
        report["mask_sampling"] = True

        tampered = copy.deepcopy(p1)
        tampered["material_mask"]["drawn_sha256"] = "0" * 64
        try:
            nsp.decode_material_mask(tampered)
        except ValueError as exc:
            assert "checksum" in str(exc)
            report["checksum_rejection"] = True
        else:
            raise AssertionError("tampered mask checksum was accepted")

        (args.output / "production_plan.json").write_text(
            json.dumps(p1, indent=2, default=float, allow_nan=False))
        np.savez_compressed(args.output / "production_mask.npz",
                            xs=xs, ys=ys, zs=zs, drawn=drawn, foam=foam, abs=abs_mask)
        report.update(status="ok", feasible=True, checks=p1["checks"], metrics=m,
                      plan_version=p1["version"], mask_version=p1["material_mask"]["version"],
                      prototype_reference={
                          "run_id": 50359807709, "radius_mm": 1.5, "core_mm": 1.5,
                          "abs_volume_mm3": 1140.515625, "foam_volume_mm3": 6248.875,
                          "abs_stress_max_mpa": 12.549697,
                          "foam_root_stress_mpa": 0.365842987,
                          "note": "Reference only; production contact sampling and stricter checks may differ.",
                      })
    except Exception as exc:
        report.update(status="error", error=f"{type(exc).__name__}: {exc}",
                      traceback=traceback.format_exc())
        (args.output / "production_metrics.json").write_text(
            json.dumps(report, indent=2, default=float))
        raise
    (args.output / "production_metrics.json").write_text(
        json.dumps(report, indent=2, default=float, allow_nan=False))
    print("PRODUCTION_SMOKE " + json.dumps({
        "status": report["status"], "feasible": report.get("feasible"),
        "contacts": report.get("contact_points_per_half"),
        "abs_volume_mm3": report.get("metrics", {}).get("abs_volume_mm3"),
        "foam_volume_mm3": report.get("metrics", {}).get("foam_volume_mm3"),
        "abs_stress_max_mpa": report.get("metrics", {}).get("abs_stress_max_mpa"),
        "foam_root_stress_mpa": report.get("metrics", {}).get("foam_root_stress_mpa"),
        "checks": report.get("checks"),
    }, default=float))


if __name__ == "__main__":
    main()
