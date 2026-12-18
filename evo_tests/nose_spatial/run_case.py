#!/usr/bin/env python3
"""Run one SHORT spatial-nose case on CI and write auditable metrics.

This is an experiment harness, not production builder code.  It deliberately
reports infeasible cases instead of turning them into an all-ABS nose.
"""
import argparse
import contextlib
import json
import math
import os
from pathlib import Path
import sys
import traceback

import numpy as np
from scipy import ndimage

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def component_metrics(mask, xs, ys, zs, ref, h, contact=None):
    """Component volumes, root connectivity, bounds, and grid-speck counts."""
    structure = np.ones((3, 3, 3), dtype=bool)
    lab, n = ndimage.label(mask, structure=structure)
    sizes = np.bincount(lab.ravel(), minlength=n + 1)[1:].astype(float) * h ** 3
    root = ((xs >= ref - h) & (xs <= ref + h))[:, None, None]
    root = np.broadcast_to(root, mask.shape)
    root_ids = np.unique(lab[root & (lab > 0)])
    root_ids = root_ids[root_ids > 0]
    connected = np.isin(lab, root_ids) if len(root_ids) else np.zeros(mask.shape, bool)
    objects = ndimage.find_objects(lab)
    rows = []
    for i, sl in enumerate(objects, 1):
        if sl is None:
            continue
        volume = float(sizes[i - 1])
        row = {
            "id": int(i),
            "volume_mm3": volume,
            "root_connected": bool(i in root_ids),
            "speck": bool(volume < 0.25),
            "x_min_mm": float(xs[sl[0].start]),
            "x_max_mm": float(xs[sl[0].stop - 1] + h),
            "y_min_mm": float(ys[sl[1].start]),
            "y_max_mm": float(ys[sl[1].stop - 1] + h),
            "z_min_mm": float(zs[sl[2].start]),
            "z_max_mm": float(zs[sl[2].stop - 1] + h),
        }
        if contact is not None:
            row["contact_cells"] = int(np.count_nonzero((lab == i) & contact))
        rows.append(row)
    disconnected = mask & ~connected
    disconnected_ids = [r for r in rows if not r["root_connected"]]
    specks = [r for r in rows if r["speck"]]
    return {
        "label": lab,
        "connected": connected,
        "components": rows,
        "component_count": int(n),
        "root_component_count": int(len(root_ids)),
        "disconnected_volume_mm3": float(disconnected.sum() * h ** 3),
        "significant_disconnected_count": int(sum(not r["root_connected"] and not r["speck"] for r in rows)),
        "significant_disconnected_volume_mm3": float(sum(r["volume_mm3"] for r in disconnected_ids if not r["speck"])),
        "speck_count": int(len(specks)),
        "speck_volume_mm3": float(sum(r["volume_mm3"] for r in specks)),
        "largest_component_mm3": float(max(sizes)) if len(sizes) else 0.0,
    }


def public_component_metrics(metrics):
    return {k: v for k, v in metrics.items() if k not in ("label", "connected")}


def stress_metrics(mask, xs, ys, zs, ref, load, h, ns, labels=None):
    sections = ns._sections(mask, ys, zs, h)
    values = []
    for k, sec in enumerate(sections):
        if sec and load[0] <= float(xs[k]) < ref and sec["A"] > ns.THIN_TOL_MM2:
            b = ns.joint_stress(sec, float(xs[k]), load)
            row = {
                "util_mpa": float(b["util_mpa"]),
                "sigma_mpa": float(b["sigma_mpa"]),
                "tau_mpa": float(b["tau_mpa"]),
                "x_mm": float(xs[k]),
                "area_mm2": float(b["area_mm2"]),
            }
            if labels is not None:
                ids, counts = np.unique(labels[k][mask[k] & (labels[k] > 0)], return_counts=True)
                if len(ids):
                    row["dominant_component_id"] = int(ids[np.argmax(counts)])
            values.append(row)
    worst = max(values, key=lambda row: row["util_mpa"]) if values else None
    return {"worst": worst, "section_count": len(values), "sections": values}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--radius", type=float, required=True)
    parser.add_argument("--core", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ["NOSE_FIXTURES"] = str(HERE / "fixtures")
    os.environ["NOSE_OUTPUT"] = str(args.output)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(HERE))

    case = {"radius_mm": args.radius, "core_mm": args.core, "status": "running"}
    try:
        import repo_paths
        repo_paths.add()
        import nose_split as ns
        import spatial_proto3 as proto

        log_path = args.output / "run.log"
        with log_path.open("w") as log, contextlib.redirect_stdout(log):
            proto.run(args.radius, args.core)
        print(log_path.read_text())

        data = np.load(args.output / "spatial_proto_mask.npz")
        xs, ys, zs = (data[k] for k in ("xs", "ys", "zs"))
        h = float(xs[1] - xs[0])
        drawn = data["S"]
        abs_mask = data["abs"]
        foam = data["foam"]
        required = data["required"]
        seed = data["seed"]
        att = data["att"]
        meta = json.loads((HERE / "fixtures" / "short_contact.json").read_text())
        ref = float(meta["ref_a"])
        layout = meta["layout"]
        info = meta["info"]
        load = [float(info["x_le_root_mm"] + 0.5 * meta["fwing"]["chord_mm"]), float(info["z_mm"])]
        ahead = (xs < ref)[:, None, None]
        root = ((xs >= ref - h) & (xs <= ref + h))[:, None, None]
        kref = int(np.searchsorted(xs, ref)) - 1

        # The saved contacts are on the +y half.  Mirror them for coverage checks.
        contact = (seed | seed[:, ::-1, :]) & drawn & ahead
        required_full = (required | required[:, ::-1, :]) & drawn & ahead
        attachment_full = (att | att[:, ::-1, :]) & drawn & ahead
        abs_components = component_metrics(abs_mask, xs, ys, zs, ref, h, contact)
        foam_components = component_metrics(foam & (ahead | root), xs, ys, zs, ref, h)
        connected_abs = abs_components["connected"]
        connected_foam = foam_components["connected"]

        block = float(layout["x_front"] + layout["W"] + layout["rear"] - 223.0)
        Y, Z = np.meshgrid(ys, zs, indexing="ij")
        section_ok = ns._foam_ok(Y, Z) < 0
        block_ok = data["block_ok"]
        foam_outside_block = foam & ~block_ok
        opened_foam = proto.opening(foam)
        thin_foam = foam & ~opened_foam
        thin_area = thin_foam.sum(axis=(1, 2)) * h * h

        areas = connected_foam.sum(axis=(1, 2)) * h * h
        good = areas >= math.pi * 1.5 ** 2
        k = kref
        while k >= 0 and good[k]:
            k -= 1
        start = k + 1
        continuous = start <= kref and kref >= 0 and bool(good[kref])
        run_length = float(xs[kref] - xs[start] + h) if continuous else 0.0
        min_run_area = float(areas[start:kref + 1].min()) if continuous else 0.0

        abs_stress = stress_metrics(abs_mask, xs, ys, zs, ref, load, h, ns, abs_components["label"])
        connected_abs_stress = stress_metrics(connected_abs, xs, ys, zs, ref, load, h, ns, abs_components["label"])
        foam_sections = ns._sections(connected_foam, ys, zs, h)
        foam_root_section = foam_sections[kref] if 0 <= kref < len(foam_sections) else None
        foam_root_stress = (ns.joint_stress(foam_root_section, float(xs[kref]), load)
                            if foam_root_section else None)

        contact_volume = float(contact.sum() * h ** 3)
        contact_uncovered = contact & ~abs_mask
        required_uncovered = required_full & ~abs_mask
        contact_disconnected = contact & ~connected_abs
        required_disconnected = required_full & ~connected_abs
        attachment_disconnected = attachment_full & ~connected_abs
        abs_outside_drawn = abs_mask & ~drawn
        unassigned_drawn = drawn & ahead & ~abs_mask & ~foam
        overlapping_materials = drawn & ahead & abs_mask & foam
        foam_root_area = float(connected_foam[kref].sum() * h * h) if 0 <= kref < len(xs) else 0.0
        foam_root_util = float(foam_root_stress["util_mpa"]) if foam_root_stress else None
        abs_worst = connected_abs_stress["worst"]
        abs_util = float(abs_worst["util_mpa"]) if abs_worst else None

        metrics = {
            "drawn_volume_mm3": float(drawn.sum() * h ** 3),
            "abs_volume_mm3": float(abs_mask.sum() * h ** 3),
            "foam_volume_mm3": float(foam.sum() * h ** 3),
            "required_volume_mm3": float(required_full.sum() * h ** 3),
            "contact_volume_mm3": contact_volume,
            "contact_uncovered_mm3": float(contact_uncovered.sum() * h ** 3),
            "contact_coverage": float(1.0 - contact_uncovered.sum() / max(1, contact.sum())),
            "required_uncovered_mm3": float(required_uncovered.sum() * h ** 3),
            "contact_disconnected_mm3": float(contact_disconnected.sum() * h ** 3),
            "required_disconnected_mm3": float(required_disconnected.sum() * h ** 3),
            "attachment_disconnected_mm3": float(attachment_disconnected.sum() * h ** 3),
            "unassigned_drawn_mm3": float(unassigned_drawn.sum() * h ** 3),
            "overlapping_materials_mm3": float(overlapping_materials.sum() * h ** 3),
            "abs_outside_drawn_mm3": float(abs_outside_drawn.sum() * h ** 3),
            "abs_stress_max_mpa": abs_util,
            "abs_stress_all_max_mpa": float(abs_stress["worst"]["util_mpa"]) if abs_stress["worst"] else None,
            "abs_stress_worst": abs_worst,
            "foam_root_area_mm2": foam_root_area,
            "foam_root_stress_mpa": foam_root_util,
            "foam_root_stress_detail": foam_root_stress,
            "foam_run_start_mm": float(xs[start]) if continuous else None,
            "foam_run_end_mm": float(xs[kref]) if continuous else None,
            "foam_run_length_mm": run_length,
            "foam_run_min_area_mm2": min_run_area,
            "foam_outside_block_mm3": float(foam_outside_block.sum() * h ** 3),
            "foam_thin_volume_mm3": float(thin_foam.sum() * h ** 3),
            "foam_thin_max_section_area_mm2": float(thin_area.max()) if thin_area.size else 0.0,
            "block_front_mm": block,
            "ref_a_mm": ref,
            "load_at_mm": load,
            "abs_components": public_component_metrics(abs_components),
            "foam_components": public_component_metrics(foam_components),
        }
        checks = {
            "contact_coverage": metrics["contact_uncovered_mm3"] <= 1e-9,
            "required_coverage": metrics["required_uncovered_mm3"] <= 1e-9,
            "attachments_root_connected": metrics["contact_disconnected_mm3"] <= 1e-9 and metrics["attachment_disconnected_mm3"] <= 1e-9,
            "drawn_partition": metrics["unassigned_drawn_mm3"] <= 1e-9 and metrics["overlapping_materials_mm3"] <= 1e-9,
            "no_significant_disconnected_abs": abs_components["significant_disconnected_count"] == 0,
            "no_abs_grid_specks": abs_components["speck_count"] == 0,
            "abs_stress": abs_util is not None and abs_util <= ns.ABS_ALLOW_MPA,
            "foam_root_connected": foam_root_area > 0 and foam_components["disconnected_volume_mm3"] <= 1e-9,
            "foam_continuous_run": run_length >= 3.25,
            "foam_inside_block": metrics["foam_outside_block_mm3"] <= 1e-9,
            "foam_wall": metrics["foam_thin_max_section_area_mm2"] <= ns.THIN_TOL_MM2,
            "foam_root_stress": foam_root_util is not None and foam_root_util <= ns.FOAM_BOND_MPA,
            "abs_inside_drawn": metrics["abs_outside_drawn_mm3"] <= 1e-9,
        }
        case.update(status="ok", metrics=metrics, checks=checks, feasible=all(checks.values()))
    except Exception as exc:
        case.update(status="error", error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
        (args.output / "metrics.json").write_text(json.dumps(case, indent=2, default=float))
        raise
    (args.output / "metrics.json").write_text(json.dumps(case, indent=2, default=float))
    print("CASE_SUMMARY " + json.dumps({
        "radius_mm": args.radius,
        "core_mm": args.core,
        "feasible": case.get("feasible"),
        "abs_volume_mm3": case.get("metrics", {}).get("abs_volume_mm3"),
        "abs_stress_max_mpa": case.get("metrics", {}).get("abs_stress_max_mpa"),
        "foam_root_stress_mpa": case.get("metrics", {}).get("foam_root_stress_mpa"),
        "foam_run_length_mm": case.get("metrics", {}).get("foam_run_length_mm"),
        "abs_speck_count": case.get("metrics", {}).get("abs_components", {}).get("speck_count"),
        "checks": case.get("checks"),
    }, default=float))


if __name__ == "__main__":
    main()
