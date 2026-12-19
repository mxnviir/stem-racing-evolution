#!/usr/bin/env python3
"""Actions-only smoke tests for the production SHORT spatial-nose planner and meshes."""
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
                       ROOT / "car/body/nose_spatial.py",
                       ROOT / "car/build/run_car.py",
                       ROOT / "car/build/legality.py",
                       ROOT / "car/parts/assembly.py",
                       ROOT / "car/parts/joints.py",
                       ROOT / "search/layout/layout_genes.py",
                       ROOT / "search/layout/layout_car.py",
                       ROOT / "carhybrid/genome.py", Path(__file__)):
            py_compile.compile(str(source), doraise=True)
        report["compiled_integration_modules"] = True

        # Layout decoding keeps its legacy mm mapping, but new builds must reject
        # a full-block tail before subprocess or body geometry is reached.
        assert LG.NOSE_LAYOUT_RESERVE_MM == nsp.LAYOUT_RESERVE_MM
        assert LG.rear_range(120.0) == (36.0, 87.0)
        assert LG.legal_rear_range(120.0) == (36.0, 82.25)
        full_block_x = LG.x_of(W=120.0, rear=87.0)
        full_block = LG.decode(full_block_x)
        assert full_block["rear"] == 87.0
        assert full_block["legacy_layout_legal"] is True
        assert full_block["legal_layout"] is False
        assert full_block["nose_layout_reserve_available_mm"] == 0.0
        assert LG.layout_reserve_available_mm(138.0, 63.75) == 5.25
        team = LG.decode(LG.x_default())
        assert team["W"] == 138.0 and team["rear"] == 63.8
        assert team["legal_layout"] is True
        assert abs(team["nose_layout_reserve_available_mm"] - 5.2) <= 1e-9
        grid_layouts = LG.legal_layouts(5.0)
        assert grid_layouts and all(LG.layout_legal(*q) for q in grid_layouts)
        assert all(LG.layout_reserve_available_mm(W, rear) >= nsp.LAYOUT_RESERVE_MM - 1e-9
                   for W, rear, _halo in grid_layouts)

        import layout_car as LC
        original_run = LC.subprocess.run
        def no_subprocess(*_args, **_kwargs):
            raise AssertionError("illegal layout reached subprocess.run")
        LC.subprocess.run = no_subprocess
        try:
            rejected = LC.build(full_block_x, args.output / "rejected-layout")
        finally:
            LC.subprocess.run = original_run
        assert rejected["legal"] is False
        assert rejected["failed"] == ["spatial_nose_layout_reserve"]
        assert rejected["build_s"] == 0.0
        assert "no build started" in rejected["why"]
        assert not (args.output / "rejected-layout" / "run_car.log").exists()

        sys.path.insert(0, str(ROOT / "carhybrid"))
        import genome as hybrid_genome
        original_body_of = hybrid_genome.body_of
        def no_body_geometry(*_args, **_kwargs):
            raise AssertionError("illegal layout reached body_of")
        hybrid_genome.body_of = no_body_geometry
        try:
            viable, viability_info = hybrid_genome.viability(
                {"genes": full_block_x.tolist(), "shape": {}, "body": {}})
        finally:
            hybrid_genome.body_of = original_body_of
        assert viable is False and viability_info["legal_layout"] is False
        assert viability_info["legacy_layout_legal"] is True
        assert viability_info["nose_layout_reserve_available_mm"] == 0.0
        report["layout_integration"] = {
            "reserve_mm": nsp.LAYOUT_RESERVE_MM,
            "full_block_decoded_rear_mm": full_block["rear"],
            "full_block_legacy_legal": full_block["legacy_layout_legal"],
            "full_block_spatial_legal": full_block["legal_layout"],
            "team_decoded_rear_mm": team["rear"],
            "team_reserve_available_mm": team["nose_layout_reserve_available_mm"],
            "legal_grid_layouts": len(grid_layouts),
            "subprocess_rejection": True,
            "viability_rejection_before_body": True,
        }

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
        del tampered["material_mask"]["assignment_sha256"]  # early experimental-plan compatibility path
        tampered["material_mask"]["drawn_sha256"] = "0" * 64
        try:
            nsp.decode_material_mask(tampered)
        except ValueError as exc:
            assert "checksum" in str(exc)
            report["checksum_rejection"] = True
        else:
            raise AssertionError("tampered mask checksum was accepted")

        # Swap two complete payload/checksum pairs: each individual checksum is
        # valid, the drawn hash is unchanged, and only the composite identity catches it.
        swapped = copy.deepcopy(p1)
        sm = swapped["material_mask"]
        sm["foam"], sm["abs"] = sm["abs"], sm["foam"]
        sm["foam_sha256"], sm["abs_sha256"] = sm["abs_sha256"], sm["foam_sha256"]
        assert sm["drawn_sha256"] == p1["material_mask"]["drawn_sha256"]
        try:
            nsp.decode_material_mask(swapped)
        except ValueError as exc:
            assert "composite checksum" in str(exc)
            report["composite_checksum_rejection"] = True
        else:
            raise AssertionError("material swap with valid individual checksums was accepted")
        report["material_mask_digest"] = nsp.material_mask_digest(p1)

        # Execute the real mesh integration. Memoization only avoids rebuilding the
        # same immutable manifolds in several functions; every production code path runs.
        import trimesh
        cache = {}
        original_drawn = nsp.drawn_manifold
        original_clip = nsp.material_clip_manifold
        original_material = nsp.material_manifold

        def cached(key, fn, *args, **kwargs):
            if key not in cache:
                cache[key] = fn(*args, **kwargs)
            return cache[key]

        def drawn_cached(ff_, p_):
            return cached(("drawn",), original_drawn, ff_, p_)

        def clip_cached(p_, printed=False):
            return cached(("clip", bool(printed)), original_clip, p_, printed=printed)

        def material_cached(ff_, p_, printed=False):
            return cached(("material", bool(printed)), original_material, ff_, p_, printed=printed)

        nsp.drawn_manifold = drawn_cached
        nsp.material_clip_manifold = clip_cached
        nsp.material_manifold = material_cached
        try:
            base, base_report = nsp.material_manifold(ff, p1, printed=False)
            printed, print_report = nsp.material_manifold(ff, p1, printed=True)
            mesh_base, mesh_print, mesh_report = nsp.material_meshes(ff, p1)
            assert abs(float(mesh_base.volume()) - float(base.volume())) <= 1e-6
            assert abs(float(mesh_print.volume()) - float(printed.volume())) <= 1e-6
            assert base_report["significant_component_count"] == 1
            assert print_report["significant_component_count"] == 1
            drawn_M = nsp.drawn_manifold(ff, p1)
            assert mesh_report["base"]["significant_component_count"] == 1, mesh_report
            assert mesh_report["print"]["significant_component_count"] == 1, mesh_report
            assert mesh_report["boolean_overlap_only_mm3"] > 1e-6, mesh_report
            packed_abs_volume = float(m["abs_volume_mm3"])
            mesh_volume_error = abs(float(base.volume()) - packed_abs_volume)
            assert mesh_volume_error <= max(5.0, 0.03 * packed_abs_volume), (
                float(base.volume()), packed_abs_volume)

            # Vertices away from the mask interface must lie on smooth drawn_phi,
            # not on a stair-stepped exterior introduced by the Boolean clip.
            base_tm = ns._tm(base, scale=1.0)
            pts = np.asarray(base_tm.vertices, dtype=float)
            if len(pts) > 12000:
                pts = pts[np.linspace(0, len(pts) - 1, 12000, dtype=int)]
            phi = ns.drawn_phi(ff, float(p1["ref_a_mm"]), pts[:, 0], pts[:, 1], pts[:, 2],
                               p1.get("skin_mm", 0.0))
            boundary_distance = nsp.material_boundary_distance_at_points(p1, pts)
            exterior = boundary_distance > 0.75
            assert int(exterior.sum()) >= 20, int(exterior.sum())
            exterior_error = np.abs(phi[exterior])
            max_exterior_error = float(exterior_error.max())
            assert max_exterior_error <= 0.06, max_exterior_error

            # A mock milled half-body: the real drawn nose fused to a root block.
            ref = float(p1["ref_a_mm"])
            root = ns._cube(ref - 1.0, ref + 5.0, -20.0, 20.0, -5.0, 30.0)
            mock_full = drawn_M + root
            half_box = ns._cube(-500.0, 500.0, 0.0, 500.0, -500.0, 500.0)
            mock_half_M = mock_full ^ half_box
            mock_half = ns._closed(mock_half_M)
            foam_half, tenon = nsp.cut_body(mock_half, p1, ff)
            assert tenon is None
            print_parts = nsp.printed_nose(ff, p1)
            mock_check = ns._man(mock_half)
            union = ns._man(foam_half) + ns._man(print_parts["nose"])
            missing = float((mock_check - union).volume())
            extra = float((union - mock_check).volume())
            assert -1e-6 <= missing <= 5.0, missing
            assert -1e-6 <= extra <= 5.0, extra
            union_significant = [q for q in union.decompose() if q.volume() > 5.0]
            assert len(union_significant) == 1, [q.volume() for q in union.decompose()]
            assert ns._tm(union, scale=1.0).is_volume

            # This is joints.py's surface-bonded operation: print minus clean foam.
            # The result must be base ABS only; the 0.3 mm construction overlap is gone.
            base_half = base ^ half_box
            final_abs = ns._man(print_parts["nose"]) - ns._man(foam_half)
            abs_missing = float((base_half - final_abs).volume())
            abs_extra = float((final_abs - base_half).volume())
            assert -1e-6 <= abs_missing <= 5.0, abs_missing
            assert -1e-6 <= abs_extra <= 5.0, abs_extra
            final_pieces = [q for q in final_abs.decompose() if q.volume() > nsp.MESH_SPECK_MM3]
            assert len(final_pieces) == 1, [q.volume() for q in final_abs.decompose()]

            rho = 1.04
            base_half_m = ns._closed(base_half)
            mass_print, com_print = nsp.printed_mass_com(print_parts["nose"], p1, rho)
            mass_base, com_base = nsp.printed_mass_com(base_half_m, p1, rho)
            expected_mass = 2.0 * float(base_half.volume()) * rho * 1e-6
            mass_tol = 5.0 * rho * 1e-6 + 1e-12
            assert abs(mass_print - expected_mass) <= mass_tol, (mass_print, expected_mass)
            assert abs(mass_print - mass_base) <= mass_tol, (mass_print, mass_base)
            assert com_print[1] == 0.0 and com_base[1] == 0.0
            try:
                nsp.printed_mass_com(print_parts["nose"], p1, rho, shell_wall_mm=1.0)
            except ValueError as exc:
                assert "legacy-v1" in str(exc)
            else:
                raise AssertionError("spatial ABS accepted legacy shell weighting")
            try:
                nsp.printed_nose(ff, p1, tenon_half_m=print_parts["nose"])
            except ValueError as exc:
                assert "planar tenon" in str(exc)
            else:
                raise AssertionError("spatial print accepted a planar tenon")

            ns._tm(base, scale=1.0).export(args.output / "production_base_abs_mm.stl")
            ns._tm(printed, scale=1.0).export(args.output / "production_print_mm.stl")
            ns._tm(mock_full, scale=1.0).export(args.output / "production_mock_body_mm.stl")
            report["geometry"] = {
                "mesh_report": mesh_report,
                "base_mesh_volume_mm3": float(base.volume()),
                "packed_abs_volume_mm3": packed_abs_volume,
                "mesh_volume_error_mm3": mesh_volume_error,
                "sampled_exterior_vertices": int(exterior.sum()),
                "max_exterior_level_abs_mm": max_exterior_error,
                "mock_union_missing_mm3": missing,
                "mock_union_extra_mm3": extra,
                "final_abs_missing_mm3": abs_missing,
                "final_abs_extra_mm3": abs_extra,
                "mass_print_kg": mass_print,
                "mass_base_kg": mass_base,
                "expected_base_mass_kg": expected_mass,
                "overlap_mass_double_count_kg": abs(mass_print - mass_base),
            }
        finally:
            nsp.drawn_manifold = original_drawn
            nsp.material_clip_manifold = original_clip
            nsp.material_manifold = original_material

        # Referee fitting verifies the measured block and never remaps the mask.
        from geometry_contract import CHAMBER_AXIS_Z_MM
        before_fit = canonical(p1)
        measurement = {"front_mm": float(p1["block_front_mm"]),
                       "axis_z_mm": float(CHAMBER_AXIS_Z_MM)}
        fitted = nsp.verify_referee_block(p1, measurement)
        assert fitted["checks"]["referee_block"] is True
        assert all(v >= -1e-6 for v in nsp.gates(fitted).values())
        rejections = 0
        for bad in (None,
                    {"front_mm": float(p1["ref_a_mm"]), "axis_z_mm": float(CHAMBER_AXIS_Z_MM)},
                    {"front_mm": float(p1["block_front_mm"]),
                     "axis_z_mm": float(CHAMBER_AXIS_Z_MM + 100.0)}):
            try:
                nsp.verify_referee_block(p1, bad)
            except nsp.InfeasibleNoseError:
                rejections += 1
            else:
                raise AssertionError(f"invalid referee measurement accepted: {bad}")
        assert rejections == 3
        assert canonical(p1) == before_fit, "referee verification mutated the base plan"
        report["referee_block"] = {"pass": fitted["referee_block"], "rejections": rejections}

        # Analytic pylon overlap test: 500 mm3 remains after subtracting the bare
        # insert, then 250 mm3 after subtracting foam; only that 250 mm3 half is added.
        import assembly as part_assembly
        def box_between(lo, hi):
            lo, hi = np.asarray(lo, float), np.asarray(hi, float)
            mesh = trimesh.creation.box(extents=hi - lo)
            mesh.apply_translation((lo + hi) / 2.0)
            return mesh

        bare_box = box_between([0.0, 0.0, 0.0], [0.01, 0.01, 0.01])
        pylon_box = box_between([0.005, 0.0, 0.0], [0.015, 0.01, 0.01])
        foam_box = box_between([0.0125, 0.0, 0.0], [0.0175, 0.01, 0.01])
        nose_with_box = part_assembly._union_closed([bare_box, pylon_box])
        pylon_mass, pylon_com = part_assembly._spatial_pylon_mass_com(
            nose_with_box, bare_box, foam_box, 1.04)
        expected_pylon_mass = 2.0 * 250.0 * 1.04 * 1e-6
        assert abs(pylon_mass - expected_pylon_mass) <= 1e-12, (pylon_mass, expected_pylon_mass)
        assert abs(pylon_com[0] - 0.01125) <= 1e-9 and abs(pylon_com[2] - 0.005) <= 1e-9
        report["pylon_overlap_mass"] = {"mass_kg": pylon_mass, "expected_kg": expected_pylon_mass,
                                        "com_m": pylon_com}

        # File-level legality accepts both construction overlap and final touching
        # contact, and rejects a plan whose own feasibility checks were tampered.
        import legality
        plan_path = args.output / "production_plan.json"
        plan_path.write_text(json.dumps(p1, indent=2, default=float, allow_nan=False))
        asm = {"info": {"nose_split": {
            "version": 2, "ref_a_mm": p1["ref_a_mm"],
            "material_mask_sha256": nsp.material_mask_digest(p1),
            "material_mask_drawn_sha256": p1["material_mask"]["drawn_sha256"]}}}
        foam_full = mock_full - base
        touching_print = printed - foam_full
        legality_report = {}
        for label, nose_M in (("overlap", printed), ("touching", touching_print)):
            checks = legality.spatial_nose_checks(
                asm, ns._tm(foam_full, scale=1.0), ns._tm(nose_M, scale=1.0),
                plan_path, prefix="test_" + label)
            assert all(v["pass"] for v in checks.values()), checks
            legality_report[label] = checks
        bad_plan = copy.deepcopy(p1)
        bad_plan["checks"]["foam_wall"] = False
        bad_path = args.output / "tampered_plan.json"
        bad_path.write_text(json.dumps(bad_plan, indent=2, default=float, allow_nan=False))
        bad_checks = legality.spatial_nose_checks(
            asm, ns._tm(foam_full, scale=1.0), ns._tm(printed, scale=1.0),
            bad_path, prefix="tampered")
        assert not bad_checks["tampered_plan"]["pass"], bad_checks
        legality_report["tampered_rejection"] = bad_checks
        bad_asm = copy.deepcopy(asm)
        bad_asm["info"]["nose_split"]["material_mask_sha256"] = p1["material_mask"]["drawn_sha256"]
        identity_checks = legality.spatial_nose_checks(
            bad_asm, ns._tm(foam_full, scale=1.0), ns._tm(printed, scale=1.0),
            plan_path, prefix="identity")
        assert not identity_checks["identity_plan"]["pass"], identity_checks
        assert "complete material assignment" in identity_checks["identity_plan"]["note"]
        legality_report["identity_rejection"] = identity_checks
        report["legality"] = legality_report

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
        if getattr(exc, "metrics", None):
            report["error_metrics"] = exc.metrics
        if getattr(exc, "checks", None):
            report["error_checks"] = exc.checks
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
