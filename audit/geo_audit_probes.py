"""Independent audit verification probes for commit 9f32a1c5 (run on GitHub Actions only).

Proves key findings with direct measurements on the actual code, meshes, and genomes.
"""
from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for p in (
    ROOT / "carhybrid",
    ROOT / "car/body",
    ROOT / "car/parts",
    ROOT / "car/build",
    ROOT / "car/race",
    ROOT / "search/layout",
    ROOT / "search/shape",
):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))


results: dict = {}


def run_probe(name: str, fn):
    print(f"\n==================== PROBE: {name} ====================", flush=True)
    try:
        out = fn()
        results[name] = {"ok": True, "data": out}
        print(json.dumps(out, indent=2, default=str), flush=True)
    except Exception as e:
        tb = traceback.format_exc()
        results[name] = {"ok": False, "error": repr(e), "traceback": tb}
        print(f"PROBE ERROR: {e}\n{tb}", flush=True)


def probe_1_fitback_bugs():
    import freeform as fr
    import levelset_body as lsb
    import genome as G
    import constraints as CN

    # 1a. Level-set fitback y=0 air sheet on committed integ4 OL0..OL5 genomes
    ls_out = {}
    for cid in ("ig4_OL0", "ig4_OL1", "ig4_OL2", "ig4_OL3", "ig4_OL4", "ig4_OL5"):
        gp = ROOT / "carhybrid/results/integ4" / cid / "genome.json"
        if not gp.exists():
            continue
        g = G.load(gp)
        L = lsb.LevelSetBody.from_dict(g["body"])
        xs = np.arange(80.0, 180.0, 4.0)
        zs = np.arange(16.0, 24.0, 4.0)
        X, Y, Z = np.meshgrid(xs, np.array([0.0, 4.0, 8.0]), zs, indexing="ij")
        phi = L.phi(X, Y, Z)
        # Where y=4 is clearly solid (phi <= -3.0), check phi at y=0
        solid_interior = phi[:, 1, :] <= -3.0
        y0_vals = phi[:, 0, :][solid_interior]
        ls_out[cid] = {
            "n_interior_pts": int(solid_interior.sum()),
            "n_air_at_y0": int((y0_vals > 0.0).sum()),
            "frac_air_at_y0": round(float((y0_vals > 0.0).mean()), 4) if len(y0_vals) else 0.0,
            "max_phi_y0_mm": round(float(y0_vals.max()), 4) if len(y0_vals) else None,
            "mean_phi_y0_mm": round(float(y0_vals.mean()), 4) if len(y0_vals) else None,
            "sample_C_j012": [round(float(v), 4) for v in L.c()[len(L.c()) // 2, :3, L.shape[2] // 2]],
        }

    # 1b. Surfaces fitback negative side B-spline coefficients clamped by from_unit / grad.py
    sf_out = {}
    for cid in ("ig4_OS0", "ig4_OS1", "ig4_OS2", "ig4_OS5"):
        gp = ROOT / "carhybrid/results/integ4" / cid / "genome.json"
        if not gp.exists():
            continue
        g = G.load(gp)
        ff = fr.Freeform.from_dict(g["body"])
        T, B, S = ff.grids()
        # What grad.py:161 and genome._body_move actually evaluate at u = 0:
        n_u = T.size + B.size + S.size
        ff_clamped = fr.from_unit(ff, np.zeros(n_u), gu=ff.nu, gv=ff.nv, gw=ff.nw)
        xs = np.linspace(ff.x_tip_mm + 2.0, ff.x_rear_mm - 2.0, 60)
        ys = np.linspace(0.5, 32.0, 20)
        zs = np.linspace(4.0, 48.0, 20)
        X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
        f_raw = fr.field(ff, X, Y, Z, ff.x_tip_mm, ff.x_rear_mm)
        f_clp = fr.field(ff_clamped, X, Y, Z, ff.x_tip_mm, ff.x_rear_mm)
        near = np.abs(f_raw) <= 2.0
        diff = np.abs(f_clp[near] - f_raw[near]) if near.any() else np.array([0.0])
        sf_out[cid] = {
            "n_neg_S_coef": int((S < 0).sum()),
            "min_S_coef_mm": round(float(S.min()), 3),
            "max_S_coef_mm": round(float(S.max()), 3),
            "min_B_coef_mm": round(float(B.min()), 3),
            "u0_from_unit_max_shift_mm": round(float(diff.max()), 3),
            "u0_from_unit_p95_shift_mm": round(float(np.percentile(diff, 95)), 3),
            "u0_from_unit_median_shift_mm": round(float(np.median(diff)), 3),
        }
    return {"levelset_y0_air_sheet": ls_out, "surfaces_neg_S_clamp": sf_out}


def probe_2_forced_cuboids_and_t851_bug():
    import unified_phi as up
    import param_body as pb
    import exact_zones as ez
    import freeform as fr
    import layout_genes as LG
    from coarse import use_spacing

    # Measure forced non-regulation solids on team layout at 1 mm grid
    d = LG.decode(LG.x_default())
    with use_spacing(0.001):
        geom = up.build_unified_geometry(
            W_mm=d["W"], x_front_mm=d["x_front"], d_halo_mm=d["d_halo"],
            rear_len_mm=d["rear"], with_cargo=True, cargo_placement=d["cargo"],
        )
        reg = geom.region
        dx_mm = up.GRID_SPACING_M * 1e3
        cell_mm3 = dx_mm ** 3
        xs = (reg.origin_m[0] + np.arange(reg.shape[0]) * up.GRID_SPACING_M) * 1e3
        ys = (reg.origin_m[1] + np.arange(reg.shape[1]) * up.GRID_SPACING_M) * 1e3
        zs = (reg.origin_m[2] + np.arange(reg.shape[2]) * up.GRID_SPACING_M) * 1e3

        def box_of(mask):
            idx = np.nonzero(mask)
            if not len(idx[0]):
                return None
            return {
                "vol_mm3": round(float(mask.sum() * cell_mm3), 1),
                "x": [round(float(xs[idx[0]].min()), 2), round(float(xs[idx[0]].max()), 2)],
                "y": [round(float(ys[idx[1]].min()), 2), round(float(ys[idx[1]].max()), 2)],
                "z": [round(float(zs[idx[2]].min()), 2), round(float(zs[idx[2]].max()), 2)],
            }

        ref_a = geom.landmarks["ref_plane_A_m"] * 1e3
        cargo_m = geom.cargo_placement.solid_mask(reg)
        mark_m = up._marking_room_mask(reg, cargo_m, ref_a, d["d_halo"])
        axle_m = up._axle_support_mask(reg, d["x_front"], d["W"])
        br_air, br_solid = up.build_rule_masks(geom)
        w_keep = up.wheel_keepclear_mask(reg, d["W"], d["x_front"])

        # Measure front wheel keepclear outboard extent vs actual front wheel outer face
        # Actual front wheel: inner_y = 23.25, width = 13.25 -> outer_y = 36.50 (+2 clearance = 38.50)
        # Buggy wheel_keepclear_mask uses WHEEL_WIDTH_M = 17.25 -> outer_y = 40.50 (+2 = 42.50!)
        X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
        fw_keep = w_keep & (X < d["x_front"] + 30.0) & (Y > 0)
        fw_y_range = [round(float(Y[fw_keep].min()), 2), round(float(Y[fw_keep].max()), 2)] if fw_keep.any() else None

        # Test T851_CAP_AFT_MM global restoration bug with nose_split
        # Create a wide body (|y| = 20 mm, z = 28 mm) right behind Ref A (x = ref_a + 0.5 mm)
        ff = fr.Freeform.from_dict(
            json.loads((ROOT / "carhybrid/results/integ4/ig4_team/genome.json").read_text())["body"]
        )
        # Build with nose_split enabled (sets T851_CAP_AFT_MM = 0.0 inside param_body.build, then restores 1.0!)
        t851_before = up.T851_CAP_AFT_MM
        # Test project_out directly on a vertex at (ref_a + 0.5, 20.0, 28.0) after param_body restores T851_CAP_AFT_MM
        test_pt = np.array([[ref_a + 0.5, 20.0, 28.0]])
        air_val_at_1 = float(ez.air_at_points(geom, test_pt)[0])
        up.T851_CAP_AFT_MM = 0.0
        air_val_at_0 = float(ez.air_at_points(geom, test_pt)[0])
        up.T851_CAP_AFT_MM = t851_before

        return {
            "ref_a_mm": round(ref_a, 2),
            "marking_room_T46_T47_forced_solid": box_of(mark_m),
            "axle_support_forced_solid": box_of(axle_m),
            "build_rule_masks_forced_solid": box_of(br_solid),
            "cargo_solid": box_of(cargo_m),
            "front_wheel_keepclear_y_mm": fw_y_range,
            "expected_front_wheel_outer_plus_2mm": round(23.25 + 13.25 + 2.0, 2),
            "t851_aft_bug_point_mm": test_pt[0].tolist(),
            "ez_air_at_pt_when_T851_restored_1mm": round(air_val_at_1, 3),
            "ez_air_at_pt_when_T851_is_0mm": round(air_val_at_0, 3),
        }


def probe_3_engine_support_joint_finalist():
    """Build team car WITH joints (finalist mode) + --support engine to prove Q3 export/mass/legality bugs."""
    import layout_genes as LG
    import legality

    d = LG.decode(LG.x_default())
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "finalist_team"
        bp = LG.body_params(d)
        cmd = [
            sys.executable, "-W", "ignore", str(ROOT / "car/build/run_car.py"),
            "--out", str(out),
            "--W", str(d["W"]), "--x-front", str(d["x_front"]), "--d-halo", str(d["d_halo"]),
            "--rear-mm", str(d["rear"]), "--skin-mm", str(d["skin_mm"]),
            "--cargo-json", json.dumps(d["cargo"]), "--tether-json", json.dumps(list(d["tethers"])),
            "--body-json", json.dumps(bp), "--nose-json", json.dumps(d["nose"]),
            "--fwing-json", json.dumps(d["fwing"]), "--rwing-json", json.dumps(d["rwing"]),
            "--support", "engine", "--support-json", json.dumps(d["support"]),
        ]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / "car/parts"), os.environ.get("PYTHONPATH", "")]))
        p = subprocess.run(cmd, cwd=str(ROOT / "car/build"), env=env, capture_output=True, text=True, timeout=900)
        summary = json.loads((out / "summary.json").read_text()) if (out / "summary.json").exists() else None
        asm = json.loads((out / "parts/assembly.json").read_text()) if (out / "parts/assembly.json").exists() else None
        mrep = json.loads((out / "parts/mass_report.json").read_text()) if (out / "parts/mass_report.json").exists() else None
        mfg_dir = out / "parts/manufacture"
        mfg_stls = sorted(f.name for f in mfg_dir.glob("*.stl")) if mfg_dir.exists() else []
        joints_mfg = (asm.get("joints") or {}).get("manufactured", {}) if asm else {}
        joints_parts = (asm.get("joints") or {}).get("parts", {}) if asm else {}
        mass_delta = (asm.get("joints") or {}).get("mass_delta_kg", {}) if asm else {}
        se_info = (asm.get("info") or {}).get("support_engine", {}) if asm else {}

        # Sum of STL masses in mass_report vs joints.manufactured_g
        mrep_total_g = None
        if mrep:
            # inspect keys
            mrep_parts = {k: v for k, v in mrep.items() if isinstance(v, dict) and "mass_g" in v}
            mrep_total_g = mrep.get("total_manufactured_g") or mrep.get("total_g") or sum(v["mass_g"] for v in mrep_parts.values())

        return {
            "returncode": p.returncode,
            "log_tail": (p.stdout + "\n" + p.stderr)[-800:],
            "manufacture_stls": mfg_stls,
            "has_printed_support_front_stl": "printed_support_front.stl" in mfg_stls,
            "has_printed_support_rear_stl": "printed_support_rear.stl" in mfg_stls,
            "joints_manufactured_keys": {k: {"has_file": "file" in v, "g": round(v.get("g", 0.0), 3)} for k, v in joints_mfg.items()},
            "joints_manufactured_g": round((asm.get("joints") or {}).get("manufactured_g", 0.0), 3) if asm else None,
            "mass_report_keys": list(mrep.keys()) if mrep else None,
            "mass_report_summary": {k: mrep[k] for k in ("manufactured_g", "total_g", "competition_mass_g") if mrep and k in mrep},
            "mass_report_parts": {p_["name"]: round(p_["mass_g"], 3) for p_ in (mrep.get("parts") or [])} if mrep and isinstance(mrep.get("parts"), list) else None,
            "joints_supports_part": joints_parts.get("supports"),
            "joints_mass_delta_supports_g": round(mass_delta.get("supports", 0.0) * 1e3, 4) if "supports" in mass_delta else None,
            "se_foam_subtracted_already_g": {
                tag: round(se_info[tag].get("foam_g_each", 0.0) * 2.0, 4) for tag in ("front", "rear") if tag in se_info
            },
            "legality_failed": summary["legality"]["summary"]["failed"] if summary else None,
        }


def probe_4_referee_and_engine_disagreements():
    import trimesh
    import legality
    import layout_genes as LG
    import layout_car as LC
    import com_thrust_offset as cto
    import front_wing_engine as fwe
    import rear_wing_engine as rwe
    import support_field as sf

    out = {}

    # 4a. com_thrust_offset sign bug
    out["com_thrust_offset_sign_bug"] = {
        "dz_plus_7.7_ref": cto.factor(7.7),
        "dz_plus_2.5_min": cto.factor(2.5),
        "dz_minus_5.0_COM_above_thrust": cto.factor(-5.0),
    }

    # 4b. ballast.add_to_state crash in run_car.py:511
    d = LG.decode(LG.x_default())
    with tempfile.TemporaryDirectory() as td:
        o = Path(td) / "ballast_crash"
        cmd = LC.run_car_args(d, o) + ["--ballast-g", "1.0"]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / "car/parts"), os.environ.get("PYTHONPATH", "")]))
        p = subprocess.run(cmd, cwd=str(ROOT / "car/build"), env=env, capture_output=True, text=True, timeout=600)
        out["ballast_add_to_state_crash"] = {
            "returncode": p.returncode,
            "stderr_tail": (p.stdout + "\n" + p.stderr)[-500:],
        }

    # Build one team car (--no-joints) for referee / engine / determinism tests
    with tempfile.TemporaryDirectory() as td:
        car_dir = Path(td) / "team"
        rec = LC.build(LG.x_default(), car_dir)
        asm = json.loads((car_dir / "parts/assembly.json").read_text())
        body_stl = str(car_dir / "body_half.stl")

        # 4c. T6.1_tether_line_clear: printed_tether vs printed_tethers + +-1.5 mm plug bypass
        solids = legality.as_drawn_solids(asm, body_stl)
        guides = asm["info"]["tethers"]
        x0 = guides[0]["x_mm"]
        zg = guides[0]["bottom_mm"] + guides[0]["od_mm"] / 2.0
        # Insert a solid 2.0 mm wide foam plug directly blocking the front tether guide hole!
        plug = trimesh.creation.box(bounds=[[x0 - 1.0, -3.0, zg - 3.0], [x0 + 1.0, 3.0, zg + 3.0]])
        solids_plugged = dict(solids)
        solids_plugged["machined_body"] = trimesh.boolean.union([solids["machined_body"], plug], engine="manifold")
        chk_plugged = legality.manufactured_checks(asm, solids=solids_plugged)
        out["T6_1_plug_bypass"] = {
            "as_drawn_solids_tether_key": [k for k in solids if "tether" in k],
            "plug_bounds_mm": np.round(plug.bounds, 2).tolist(),
            "T6_1_tether_line_clear_with_plug": chk_plugged.get("T6.1_tether_line_clear"),
        }

        # 4d. T4.1_single_body passes a 2-piece severed STL when field_bodies=1
        bm = trimesh.load(body_stl, force="mesh")
        # Slice a 4 mm gap cleanly across x = 130 mm (0.130 m)
        gap_box = trimesh.creation.box(bounds=[[0.128, -0.1, -0.1], [0.132, 0.1, 0.1]])
        severed = trimesh.boolean.difference([bm, gap_box], engine="manifold")
        sev_path = str(Path(td) / "severed_body_half.stl")
        severed.export(sev_path)
        sev_reload = trimesh.load(sev_path, force="mesh")
        chk_sev = legality.check(sev_path, asm, field_bodies=1)
        out["T4_1_severed_body_bypass"] = {
            "severed_is_volume": bool(sev_reload.is_volume),
            "severed_n_pieces": len(sev_reload.split(only_watertight=False)),
            "T4_1_with_field_bodies_1": chk_sev.get("T4.1_single_body"),
        }

        # 4e. T5.6_cartridge_seen_all_round silently skipped when body extends behind cartridge tip
        bm_mm = bm.copy(); bm_mm.apply_scale(1e3)
        ch = legality.chamber_measures(bm_mm)
        x_cart_tip = ch["rim_x_mm"] + legality.CARTRIDGE_LENGTH_MIN_MM - ch["depth_mm"]
        # Add a solid fin at y=15..18 extending 5 mm PAST the cartridge tip (completely violating T5.6 protrusion/radial)
        fin = trimesh.creation.box(bounds=[[ch["rim_x_mm"] - 5.0, 14.0, 20.0], [x_cart_tip + 5.0, 17.0, 40.0]])
        fin.apply_scale(1e-3)
        body_fin = trimesh.boolean.union([bm, fin], engine="manifold")
        fin_path = str(Path(td) / "fin_body_half.stl")
        body_fin.export(fin_path)
        chk_fin = legality.check(fin_path, asm)
        out["T5_6_silent_skip"] = {
            "ch_rim_x_mm": round(ch["rim_x_mm"], 2),
            "ch_depth_mm": round(ch["depth_mm"], 2),
            "cartridge_tip_x_mm": round(x_cart_tip, 2),
            "fin_back_x_mm": round(x_cart_tip + 5.0, 2),
            "T5_6_protrusion": chk_fin.get("T5.6_protrusion"),
            "T5_6_cartridge_seen_all_round_present": "T5.6_cartridge_seen_all_round" in chk_fin,
        }

        # 4f. Rear wing engine non-determinism (5 identical calls)
        body_m = trimesh.load(body_stl, force="mesh")
        rw_d = rwe.design_from_dict(d["rwing"])
        wd = asm["wheel_design"]["rear"]
        w_rear = (d["x_front"] + d["W"], 16.25, wd["R_mm"], wd["width_mm"])
        clear_of = [trimesh.load(s["stl"], force="mesh") for s in asm["extra_surfaces"] if s["name"] in ("wheelF", "wheelR", "supports", "halo")]
        fwd = [body_m] + clear_of
        rw_runs = []
        for k in range(5):
            r = rwe.build(rw_d, body_m, d["x_front"], d["W"], w_rear, clear_of=clear_of, forward_parts=fwd)
            rw_runs.append({
                "wing_z_min_mm": round(float(r["wing"].bounds[0, 2] * 1e3), 4),
                "rw_support_wheel_clear": round(float(r["gates"].get("rw_support_wheel_clear", np.nan)), 4),
                "T9_6_rw_clear_air": round(float(r["gates"].get("T9.6_rw_clear_air", np.nan)), 4),
            })
        out["rear_wing_nondeterminism_5_runs"] = {
            "runs": rw_runs,
            "z_spread_mm": round(max(r["wing_z_min_mm"] for r in rw_runs) - min(r["wing_z_min_mm"] for r in rw_runs), 4),
            "wheel_clear_spread_mm": round(max(r["rw_support_wheel_clear"] for r in rw_runs) - min(r["rw_support_wheel_clear"] for r in rw_runs), 4),
        }

        # 4g. support_field.build_front y_touch bug when root_y > nose_y + 0.5
        nose_narrow = trimesh.creation.box(bounds=[[0.0, 0.0, 0.008], [0.0394, 0.005, 0.022]])
        fw_split = trimesh.creation.box(bounds=[[0.010, 0.008, 0.008], [0.028, 0.0365, 0.011]])
        pyl = trimesh.creation.box(bounds=[[0.015, 0.004, 0.008], [0.025, 0.009, 0.011]])
        u_tiny = np.zeros(sf.N_FRONT); u_tiny[0] = 1e-3
        sf_mesh, sf_gates, sf_info = sf.build_front(
            {"wing": fw_split, "pylons": pyl}, nose_narrow, body_m, d["x_front"],
            u_tiny,
        )
        out["support_field_front_y_touch_bug"] = {
            "nose_half_w_mm": 5.0,
            "wing_root_y_mm": 8.0,
            "wing_tip_y_mm": 36.5,
            "mesh_is_none": sf_mesh is None,
            "gates": sf_gates,
            "info_keys": {k: sf_info[k] for k in ("mode", "cells", "support_mm3") if k in sf_info},
        }

        # 4h. front_wing_engine 1-piece underside pylon off-centre break (engine PASS, referee FAIL T8.6.1)
        # Nose sits outboard y in [4.5, 11.0] (catamaran/twin-prong nose under 1-piece wing) so pylon lands off-centre!
        nose_low = trimesh.creation.box(bounds=[[0.0, 0.0045, 0.006], [0.0394, 0.011, 0.0095]])
        fw_d1 = fwe.FrontWingDesign(pieces=1, chord_mm=18.0, z_mm=15.0, te_gap_mm=10.0, tip_y_mm=36.0)
        w_front = (d["x_front"], 23.25, wd["R_mm"])
        r_fw = fwe.build(fw_d1, nose_low, d["x_front"], w_front, body_half_m=body_m)
        if r_fw["pylons"] is not None:
            pyl_mm = r_fw["pylons"].copy(); pyl_mm.apply_scale(1e3)
            w_mm = r_fw["wing"].copy(); w_mm.apply_scale(1e3)
            nose_mm = nose_low.copy(); nose_mm.apply_scale(1e3)
            ref_span = legality._front_span([w_mm], [nose_mm, pyl_mm])
            out["fwe_1piece_offcentre_pylon"] = {
                "pylon_y_bounds_mm": np.round(pyl_mm.bounds[:, 1], 2).tolist(),
                "engine_T8_6_1_fw_segment": round(float(r_fw["gates"].get("T8.6.1_fw_segment", np.nan)), 3),
                "referee_T8_6_1_front_span": ref_span,
            }
        else:
            out["fwe_1piece_offcentre_pylon"] = {"note": "no pylons built", "gates": r_fw["gates"]}

    return out


def probe_5_os4_t87_discrepancy():
    """Diagnose the exact 0.52 mm T8.7 discrepancy on ig4_OS4 (engine FAIL -0.0125 mm vs referee PASS +0.505 mm)."""
    import make_car as MC
    import legality
    import trimesh
    from scipy.spatial import cKDTree

    gp = ROOT / "carhybrid/evolve/org/genomes/OS4.json"
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "os4"
        # Run make_car via CLI with rule CSG just like integ4
        csg_g = Path(td) / "os4_csg.json"
        subprocess.run([sys.executable, str(ROOT / "carhybrid/genome.py"), "csg", str(gp), str(csg_g)], check=True)
        subprocess.run([sys.executable, str(ROOT / "carhybrid/make_car.py"), str(ROOT), "--genome", str(csg_g), str(out)], check=False)
        evo = out / "evo"
        summary = json.loads((evo / "summary.json").read_text())
        asm = json.loads((evo / "parts/assembly.json").read_text())
        fw_info = asm["info"].get("front_wing_engine", {})
        fw_nose_worst = fw_info.get("fw_nose_worst")

        # Measure signed_distance of the engine's worst point against half body vs full body & nose!
        body_half = trimesh.load(str(evo / "body_half.stl"), force="mesh"); body_half.apply_scale(1e3)
        nose_stl = trimesh.load(str(evo / "parts/nose.stl"), force="mesh"); nose_stl.apply_scale(1e3)
        solids = legality.as_drawn_solids(asm, str(evo / "body_half.stl"))
        body_full = solids["machined_body"]
        diag = {
            "engine_T8_7_fw_nose": summary["legality"]["checks"].get("P4.T8.7_fw_nose"),
            "referee_T8_7_all_parts": summary["legality"]["checks"].get("T8.7_front_wing_clear_air_all_parts"),
            "fw_nose_worst": fw_nose_worst,
        }
        if fw_nose_worst:
            pw = np.array([fw_nose_worst[1]])
            diag["worst_pt_mm"] = fw_nose_worst[1]
            diag["sd_in_half_body_mm"] = round(float(trimesh.proximity.signed_distance(body_half, pw)[0]), 4)
            diag["sd_in_full_body_mm"] = round(float(trimesh.proximity.signed_distance(body_full, pw)[0]), 4)
            diag["sd_in_nose_stl_mm"] = round(float(trimesh.proximity.signed_distance(nose_stl, pw)[0]), 4)
            fw_m = trimesh.load(str(evo / "parts/fwing.stl"), force="mesh"); fw_m.apply_scale(1e3)
            Cp_nose = legality.support_contact_points(fw_m, nose_stl)
            diag["dist_worst_pt_to_referee_nose_Cp_mm"] = round(float(cKDTree(Cp_nose).query(pw)[0][0]), 4) if len(Cp_nose) else None
        return diag


def main():
    run_probe("1_fitback_bugs", probe_1_fitback_bugs)
    run_probe("2_forced_cuboids_and_t851_bug", probe_2_forced_cuboids_and_t851_bug)
    run_probe("3_engine_support_joint_finalist", probe_3_engine_support_joint_finalist)
    run_probe("4_referee_and_engine_disagreements", probe_4_referee_and_engine_disagreements)
    run_probe("5_os4_t87_discrepancy", probe_5_os4_t87_discrepancy)
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("audit_probes.json")
    out_path.write_text(json.dumps(results, indent=2, default=str))
    print(f"\nWrote {out_path}", flush=True)


if __name__ == "__main__":
    main()
