#!/usr/bin/env python3
"""Measure real spatial-mask motion caused by evolvable material genes.

Only fully feasible production plans participate in comparisons.  A gene change
without a mask change, an infeasible fallback, or a changed outer shape fails
the acceptance test rather than being reported as useful material motion.
"""
import argparse
import copy
import json
from pathlib import Path
import sys
import time
import traceback

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHORT = np.array([0.0, 0.0, 0.5, 0.1304, 0.5, 1.0,
                  0.6562, 0.5172, 0.0, 0.0, 0.175, 0.0])


def mask_metrics(plan):
    import nose_spatial as nsp
    xs, ys, zs, drawn, foam, abs_mask = nsp.decode_material_mask(plan)
    ahead = (xs < float(plan["ref_a_mm"]))[:, None, None]
    origin = np.array([xs[0], ys[0], zs[0]])
    result = {"drawn": drawn, "foam": foam, "abs": abs_mask, "ahead": ahead}
    for name, mask in (("foam", foam), ("abs", abs_mask)):
        cells = np.argwhere(mask & ahead)
        if not len(cells):
            raise ValueError(f"feasible plan has no editable {name} cells")
        points = origin + cells * nsp.H_MM
        result[name + "_centroid_mm"] = points.mean(axis=0)
        result[name + "_volume_mm3"] = float(len(cells) * nsp.H_MM ** 3)
        result[name + "_cells"] = cells
    return result


def public_metrics(data):
    return {k: (v.tolist() if isinstance(v, np.ndarray) and k.endswith("centroid_mm") else v)
            for k, v in data.items() if k.endswith("centroid_mm") or k.endswith("volume_mm3")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report_path = args.output / "material_motion.json"
    report = {"status": "running", "case": "SHORT", "acceptance": {
        "minimum_changed_abs_mm3": 0.25,
        "minimum_changed_foam_mm3": 0.25,
        "minimum_centroid_shift_mm": 0.05,
        "minimum_independent_moving_controls": 2,
        "require_real_mutation_motion": True,
    }}
    try:
        sys.path.insert(0, str(ROOT))
        sys.path.insert(0, str(ROOT / "carhybrid"))
        import repo_paths
        repo_paths.add()
        import freeform as fr
        import layout_genes as LG
        import nose_material_genes as NMG
        import nose_split as ns
        import nose_spatial as nsp
        import genome as G

        decoded = LG.decode(SHORT)
        ff = fr.Freeform.from_dict(decoded["freeform"])
        parent = {"id": "material-parent", "kind": "surfaces", "genes": SHORT.tolist(),
                  "wing": {}, "shape": {}, "body": copy.deepcopy(decoded["freeform"]),
                  "nose_material": list(NMG.DEFAULT_VALUES), "nose_version": 2}
        mutant = G.mutate(parent, np.random.default_rng(23), p_layout=0.0, p_wing=0.0,
                          p_support=0.0, body_moves=0, p_nose_material=1.0)
        assert mutant["genes"] == parent["genes"] and mutant["body"] == parent["body"]
        variants = [("baseline", list(NMG.DEFAULT_VALUES), "default")]
        for i, name in enumerate(NMG.NAMES):
            values = [0.0] * len(NMG.NAMES)
            values[i] = 0.65
            variants.append((name, values, "single_gene"))
        variants.append(("real_mutation_child", mutant["nose_material"], mutant["op"]))
        report["real_mutation"] = {
            "op": mutant["op"], "genes": mutant["nose_material"],
            "body_and_layout_unchanged": True,
        }

        feasible = {}
        rows = []
        for name, values, source in variants:
            row = {"name": name, "genes": list(map(float, values)), "source": source, "status": "running"}
            rows.append(row)
            nose_kw = dict(decoded["nose"], **NMG.decode(values))
            started = time.perf_counter()
            try:
                plan = ns.plan(ff, float(decoded["x_front"]), float(decoded["W"]),
                               float(decoded["rear"]), decoded["fwing"], nose_kw,
                               float(decoded["skin_mm"]), version=2, verbose=False)
                base_mesh, print_mesh, mesh_report = nsp.material_meshes(ff, plan)
                data = mask_metrics(plan)
            except Exception as exc:
                row.update(status="infeasible", error_type=type(exc).__name__, error=str(exc),
                           checks=getattr(exc, "checks", None), metrics=getattr(exc, "metrics", None))
            else:
                elapsed = time.perf_counter() - started
                feasible[name] = (plan, data)
                row.update(status="feasible", seconds=elapsed, checks=plan["checks"],
                           mesh=mesh_report, **public_metrics(data))
                (args.output / f"{name}_plan.json").write_text(
                    json.dumps(plan, indent=2, default=float, allow_nan=False))
                del base_mesh, print_mesh
            row["seconds"] = time.perf_counter() - started
            report["plans"] = rows
            report_path.write_text(json.dumps(report, indent=2, default=float))

        if len(feasible) < 2:
            raise ValueError(f"only {len(feasible)} feasible plans; at least two are required to measure motion")
        names = list(feasible)
        reference_name = "baseline" if "baseline" in feasible else names[0]
        reference = feasible[reference_name][1]
        drawn_reference = reference["drawn"]
        comparisons = []
        moving_controls = set()
        for name in names:
            plan, data = feasible[name]
            if not np.array_equal(data["drawn"], drawn_reference):
                raise ValueError(f"outer drawn mask changed for {name}")
            if name == reference_name:
                continue
            changed_abs = data["abs"] != reference["abs"]
            changed_foam = data["foam"] != reference["foam"]
            changed_abs_mm3 = float(changed_abs.sum() * nsp.H_MM ** 3)
            abs_shift = float(np.linalg.norm(data["abs_centroid_mm"] - reference["abs_centroid_mm"]))
            foam_shift = float(np.linalg.norm(data["foam_centroid_mm"] - reference["foam_centroid_mm"]))
            row = {
                "name": name,
                "source": next(v[2] for v in variants if v[0] == name),
                "reference": reference_name,
                "changed_abs_mm3": changed_abs_mm3,
                "changed_foam_mm3": float(changed_foam.sum() * nsp.H_MM ** 3),
                "abs_volume_delta_mm3": data["abs_volume_mm3"] - reference["abs_volume_mm3"],
                "foam_volume_delta_mm3": data["foam_volume_mm3"] - reference["foam_volume_mm3"],
                "abs_centroid_shift_mm": abs_shift,
                "foam_centroid_shift_mm": foam_shift,
                "abs_centroid_mm": data["abs_centroid_mm"].tolist(),
                "foam_centroid_mm": data["foam_centroid_mm"].tolist(),
            }
            row["moves_material"] = bool(
                changed_abs_mm3 >= report["acceptance"]["minimum_changed_abs_mm3"]
                and row["changed_foam_mm3"] >= report["acceptance"]["minimum_changed_foam_mm3"]
                and abs_shift >= report["acceptance"]["minimum_centroid_shift_mm"]
                and foam_shift >= report["acceptance"]["minimum_centroid_shift_mm"])
            if row["moves_material"] and row["source"] == "single_gene":
                moving_controls.add(name)
            comparisons.append(row)
        report["comparisons"] = comparisons
        report["outer_drawn_mask_unchanged"] = True
        report["moving_single_gene_controls"] = sorted(moving_controls)
        enough = len(moving_controls) >= report["acceptance"]["minimum_independent_moving_controls"]
        mutation_row = next((row for row in comparisons if row["name"] == "real_mutation_child"), None)
        mutation_moves = bool(mutation_row and mutation_row["moves_material"])
        feasible_rows = [row for row in rows if row["status"] == "feasible"]
        report["efficiency"] = {
            "feasible_plans": len(feasible_rows),
            "tested_plans": len(rows),
            "feasible_fraction": len(feasible_rows) / len(rows),
            "mean_feasible_seconds": (sum(row["seconds"] for row in feasible_rows) / len(feasible_rows)),
            "real_mutation_feasible": mutation_row is not None,
            "real_mutation_moves_material": mutation_moves,
        }
        report["acceptance_pass"] = bool(enough and mutation_moves)
        if not report["acceptance_pass"]:
            raise ValueError("material evolution did not move enough independent feasible geometry: "
                             + json.dumps({"moving_single_gene_controls": report["moving_single_gene_controls"],
                                           "efficiency": report["efficiency"]}))
        report["status"] = "ok"
    except Exception as exc:
        report.update(status="error", error=f"{type(exc).__name__}: {exc}",
                      traceback=traceback.format_exc())
        report_path.write_text(json.dumps(report, indent=2, default=float))
        raise
    report_path.write_text(json.dumps(report, indent=2, default=float, allow_nan=False))
    print("MATERIAL_MOTION_SUMMARY " + json.dumps({
        "status": report["status"], "acceptance_pass": report.get("acceptance_pass"),
        "moving_single_gene_controls": report.get("moving_single_gene_controls"),
        "efficiency": report.get("efficiency"),
        "feasible": [row["name"] for row in report.get("plans", []) if row["status"] == "feasible"],
        "comparisons": report.get("comparisons"),
    }, default=float))


if __name__ == "__main__":
    main()
