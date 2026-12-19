#!/usr/bin/env python3
"""Actions-only bounded repair experiment; never changes the production evaluator."""
import argparse
import copy
import inspect
import json
from pathlib import Path
import sys
import traceback

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHORT = np.array([0.0, 0.0, 0.5, 0.1304, 0.5, 1.0,
                  0.6562, 0.5172, 0.0, 0.0, 0.175, 0.0])
MAX_FLIP_ITERATIONS = 16
MAX_FLIP_CELLS_PER_ITERATION = 64
LOCAL_RADIUS_MM = 1.5


class BaselineCaptured(Exception):
    pass


def evaluate(nsp, ctx, abs_mask, foam):
    return nsp.evaluate_assignment(
        ctx["drawn"], abs_mask, foam, ctx["required"], ctx["seed"], ctx["att_mask"],
        ctx["block_ok"], ctx["xs"], ctx["ys"], ctx["zs"], ctx["ref"],
        ctx["block_front"], ctx["load"],
        foam_radius_mm=ctx.get("foam_radius", nsp.PATH_RADIUS_MM),
        path_radius_mm=ctx.get("path_radius", nsp.PATH_RADIUS_MM))


def summary(metrics, checks):
    return {
        "failed": [k for k, ok in checks.items() if not ok],
        "abs_volume_mm3": metrics["abs_volume_mm3"],
        "foam_volume_mm3": metrics["foam_volume_mm3"],
        "foam_thin_volume_mm3": metrics["foam_thin_volume_mm3"],
        "foam_thin_max_section_area_mm2": metrics["foam_thin_max_section_area_mm2"],
        "foam_thin_area_by_x_mm2": metrics["foam_thin_area_by_x_mm2"],
        "abs_components": metrics["abs_components"]["component_count"],
        "abs_root_components": metrics["abs_components"]["root_component_count"],
        "abs_disconnected_mm3": metrics["abs_components"]["disconnected_volume_mm3"],
        "foam_components": metrics["foam_components"]["component_count"],
        "foam_root_components": metrics["foam_components"]["root_component_count"],
        "foam_disconnected_mm3": metrics["foam_components"]["disconnected_volume_mm3"],
        "foam_run_length_mm": metrics["foam_run_length_mm"],
        "abs_stress_max_mpa": metrics["abs_stress_max_mpa"],
        "foam_root_stress_mpa": metrics["foam_root_stress_mpa"],
        "abs_ref_a_face_contact_mm3": metrics.get("abs_ref_a_face_contact_mm3"),
        "foam_ref_a_face_contact_mm3": metrics.get("foam_ref_a_face_contact_mm3"),
    }


def capture_baseline(ns, nsp, ff, d):
    """Capture repair iteration zero, then stop before the divergent repair loop."""
    captured = {}
    original_opening = nsp.opening
    planner_error = None

    def capturing_opening(S, radius_mm=nsp.PATH_RADIUS_MM):
        frame = inspect.currentframe().f_back
        if frame is not None and frame.f_code.co_name == "plan":
            local = frame.f_locals
            if local.get("repair_iteration") == 0 and "baseline" not in captured:
                keys = ("drawn", "abs_full", "required", "seed", "att_mask",
                        "block_ok", "xs", "ys", "zs", "root", "ahead", "fixed")
                baseline = {k: np.array(local[k], copy=True) for k in keys if k in local}
                # S includes fixed rear context in the current planner.  The
                # editable foam is the actual local keep mask, not that input.
                baseline["keep"] = np.array(local["keep"], copy=True)
                for k in ("ref", "block_front", "load", "foam_radius", "path_radius", "skin_mm"):
                    if k in local:
                        baseline[k] = copy.deepcopy(local[k])
                if "fixed" not in baseline:
                    baseline["fixed"] = (baseline["drawn"] & baseline["block_ok"]
                                         & (baseline["xs"] >= baseline["ref"])[:, None, None])
                captured["baseline"] = baseline
                raise BaselineCaptured()
        return original_opening(S, radius_mm=radius_mm)

    nsp.opening = capturing_opening
    try:
        ns.plan(ff, d["x_front"], d["W"], d["rear"], d["fwing"], d["nose"],
                d["skin_mm"], verbose=True, version=2)
    except BaselineCaptured:
        pass
    except Exception as exc:
        planner_error = {"type": type(exc).__name__, "message": str(exc),
                         "metrics": getattr(exc, "metrics", None),
                         "checks": getattr(exc, "checks", None)}
    finally:
        nsp.opening = original_opening
    if "baseline" not in captured:
        raise RuntimeError("did not capture spatial repair iteration zero", planner_error)
    return captured["baseline"], planner_error


def root_connection(nsp, mask, root):
    lab, _n = nsp.components(mask)
    ids = np.unique(lab[root & (lab > 0)])
    ids = ids[ids > 0]
    return np.isin(lab, ids) if len(ids) else np.zeros(mask.shape, bool)


def require_symmetric(mask, name):
    if not np.array_equal(mask, mask[:, ::-1, :]):
        raise ValueError(f"{name} broke the packed-mask y symmetry")


def adopt_disconnected_to_foam(nsp, ctx):
    """Reproduce the former minimum-ABS candidate with face-6 connectivity."""
    abs_mask = ctx["abs_full"].copy()
    foam = ctx["keep"].copy()
    ahead = np.broadcast_to(ctx["ahead"], abs_mask.shape)
    abs_mask &= ahead
    foam &= ahead
    protected = (ctx["required"] | ctx["seed"] | ctx["att_mask"]) & ahead
    root = ctx["root"]
    face = nsp.ndimage.generate_binary_structure(3, 1)
    history = []
    for iteration in range(20):
        lab_a, n_a = nsp.components(abs_mask)
        root_ids = np.unique(lab_a[root & (lab_a > 0)])
        root_ids = root_ids[root_ids > 0]
        protected_ids = np.unique(lab_a[protected & (lab_a > 0)])
        primary_ids = np.intersect1d(root_ids, protected_ids)
        if len(primary_ids) != 1:
            raise RuntimeError(
                "expected exactly one root component containing protected load paths; got "
                + str(primary_ids.tolist()))
        primary_id = int(primary_ids[0])
        # Other root-touching fragments are candidates for explicit foam
        # reassignment only when they contain no protected load-path cell.
        connected_a = lab_a == primary_id
        disconnected = abs_mask & ~connected_a
        lab_d, n_d = nsp.components(disconnected)
        connected_f = root_connection(nsp, foam, root)
        changed = 0
        for di in range(1, n_d + 1):
            q = lab_d == di
            if np.any(q & protected) or not np.all(ctx["block_ok"][q]):
                continue
            if not np.any(nsp.ndimage.binary_dilation(q, structure=face) & connected_f):
                continue
            changed += int(q.sum())
            abs_mask &= ~q
            foam |= q
            connected_f |= q
        history.append({"iteration": iteration, "adopted_cells": changed,
                        "disconnected_components": int(n_d),
                        "abs_components": int(n_a), "root_components": int(len(root_ids)),
                        "protected_root_component": primary_id})
        if not changed:
            break
    else:
        raise RuntimeError("candidate adoption did not converge")
    require_symmetric(abs_mask, "candidate ABS")
    require_symmetric(foam, "candidate foam")
    return abs_mask, foam, history


def local_wall_flips(nsp, ctx, abs_mask, foam,
                     max_iterations=MAX_FLIP_ITERATIONS):
    """Flip bounded worst-slice thin foam already face-adjacent to root ABS."""
    abs_mask = abs_mask.copy()
    foam = foam.copy()
    face = nsp.ndimage.generate_binary_structure(3, 1)
    ahead = np.broadcast_to(ctx["ahead"], abs_mask.shape)
    protected = ctx["required"] | ctx["seed"] | ctx["att_mask"]
    history = []
    total_flipped = 0
    for iteration in range(max_iterations):
        metrics, checks = evaluate(nsp, ctx, abs_mask, foam)
        row = {"iteration": iteration, **summary(metrics, checks)}
        history.append(row)
        if all(checks.values()):
            return abs_mask, foam, history, "voxel_feasible"
        failed = [k for k, ok in checks.items() if not ok]
        if failed != ["foam_wall"]:
            return abs_mask, foam, history, "stopped_new_failure"
        opened = nsp.opening(foam | ctx["fixed"],
                             radius_mm=ctx.get("foam_radius", nsp.PATH_RADIUS_MM)) & ahead
        thin = foam & ~opened
        areas = thin.sum(axis=(1, 2)) * nsp.H_MM ** 2
        worst = int(np.argmax(areas))
        adjacent = nsp.ndimage.binary_dilation(abs_mask, structure=face) & foam
        x_worst = (np.arange(len(ctx["xs"])) == worst)[:, None, None]
        eligible = thin & adjacent & x_worst & ahead & ctx["block_ok"] & ~protected
        flip = eligible | eligible[:, ::-1, :]
        flip &= eligible
        row["worst_x_mm"] = float(ctx["xs"][worst])
        row["candidate_cells"] = int(flip.sum())
        if not flip.any():
            return abs_mask, foam, history, "no_local_face_connected_flip"
        if not np.array_equal(flip, flip[:, ::-1, :]):
            return abs_mask, foam, history, "asymmetric_local_flip"
        if flip.sum() > MAX_FLIP_CELLS_PER_ITERATION:
            row["max_cells_per_iteration"] = MAX_FLIP_CELLS_PER_ITERATION
            return abs_mask, foam, history, "local_flip_too_large"
        new_abs = abs_mask | flip
        new_foam = foam & ~flip
        try:
            require_symmetric(new_abs, "repaired ABS")
            require_symmetric(new_foam, "repaired foam")
        except ValueError:
            return abs_mask, foam, history, "asymmetric_repair"
        abs_mask, foam = new_abs, new_foam
        total_flipped += int(flip.sum())
        row["added_abs_cells"] = int(flip.sum())
        row["added_abs_mm3"] = float(flip.sum() * nsp.H_MM ** 3)
        row["total_added_abs_mm3"] = float(total_flipped * nsp.H_MM ** 3)
    return abs_mask, foam, history, "iteration_limit"


def local_foam_growth(nsp, ctx, abs_mask, foam,
                     max_iterations=MAX_FLIP_ITERATIONS):
    """Grow connected foam into the nearest unprotected ABS, never add ABS."""
    abs_mask = abs_mask.copy()
    foam = foam.copy()
    face = nsp.ndimage.generate_binary_structure(3, 1)
    ahead = np.broadcast_to(ctx["ahead"], abs_mask.shape)
    protected = ctx["required"] | ctx["seed"] | ctx["att_mask"]
    history = []
    total_flipped = 0
    radius_mm = LOCAL_RADIUS_MM
    for iteration in range(max_iterations):
        metrics, checks = evaluate(nsp, ctx, abs_mask, foam)
        row = {"iteration": iteration, **summary(metrics, checks)}
        history.append(row)
        if all(checks.values()):
            return abs_mask, foam, history, "voxel_feasible"
        failed = [k for k, ok in checks.items() if not ok]
        if failed != ["foam_wall"]:
            return abs_mask, foam, history, "stopped_new_failure"
        opened = nsp.opening(foam | ctx["fixed"],
                             radius_mm=ctx.get("foam_radius", nsp.PATH_RADIUS_MM)) & ahead
        thin = foam & ~opened
        areas = thin.sum(axis=(1, 2)) * nsp.H_MM ** 2
        worst = int(np.argmax(areas))
        x_worst = (np.arange(len(ctx["xs"])) == worst)[:, None, None]
        thin_worst = thin & x_worst & ahead
        distance = nsp.ndimage.distance_transform_edt(~thin_worst) * nsp.H_MM
        adjacent = nsp.ndimage.binary_dilation(foam, structure=face) & abs_mask
        x_window = (np.abs(ctx["xs"] - ctx["xs"][worst]) <= radius_mm)[:, None, None]
        eligible = (adjacent & ahead & ctx["block_ok"] & ~protected & x_window
                    & (distance <= radius_mm + 1e-9))
        row["worst_x_mm"] = float(ctx["xs"][worst])
        row["eligible_cells"] = int(eligible.sum())
        row["local_radius_mm"] = float(radius_mm)
        if not eligible.any():
            return abs_mask, foam, history, "no_local_foam_growth"
        nearest = float(distance[eligible].min())
        nearest_mask = eligible & (distance <= nearest + 1e-9)
        flip = nearest_mask | nearest_mask[:, ::-1, :]
        flip &= nearest_mask
        row["nearest_abs_mm"] = nearest
        row["candidate_cells"] = int(flip.sum())
        if not np.array_equal(flip, flip[:, ::-1, :]):
            return abs_mask, foam, history, "asymmetric_local_foam_growth"
        if flip.sum() > MAX_FLIP_CELLS_PER_ITERATION:
            row["max_cells_per_iteration"] = MAX_FLIP_CELLS_PER_ITERATION
            return abs_mask, foam, history, "local_foam_growth_too_large"
        new_abs = abs_mask & ~flip
        new_foam = foam | flip
        try:
            require_symmetric(new_abs, "foam-growth ABS")
            require_symmetric(new_foam, "foam-growth foam")
        except ValueError:
            return abs_mask, foam, history, "asymmetric_foam_growth"
        abs_mask, foam = new_abs, new_foam
        total_flipped += int(flip.sum())
        row["removed_abs_cells"] = int(flip.sum())
        row["removed_abs_mm3"] = float(flip.sum() * nsp.H_MM ** 3)
        row["total_removed_abs_mm3"] = float(total_flipped * nsp.H_MM ** 3)
    return abs_mask, foam, history, "iteration_limit"


def candidate_plan(nsp, ctx, abs_mask, foam, checks, metrics):
    require_symmetric(ctx["drawn"], "drawn")
    require_symmetric(abs_mask, "ABS")
    require_symmetric(foam, "foam")
    plan = {
        "version": nsp.PLAN_VERSION,
        "feasible": True,
        "ref_a_mm": float(ctx["ref"]),
        "x_cut_mm": None,
        "skin_mm": float(ctx.get("skin_mm", 0.0)),
        "boolean_overlap_mm": float(nsp.NS.OVERLAP_MM),
        "checks": checks,
        "metrics": metrics,
        "material_mask": nsp.pack_material_mask(
            ctx["xs"], ctx["ys"], ctx["zs"], ctx["drawn"], foam, abs_mask),
    }
    xs, ys, zs, drawn, decoded_foam, decoded_abs = nsp.decode_material_mask(plan)
    for actual, expected, name in ((xs, ctx["xs"], "xs"), (ys, ctx["ys"], "ys"),
                                   (zs, ctx["zs"], "zs"), (drawn, ctx["drawn"], "drawn"),
                                   (decoded_foam, foam, "foam"), (decoded_abs, abs_mask, "ABS")):
        if not np.array_equal(actual, expected):
            raise ValueError(f"packed candidate changed {name}")
    return plan


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {"status": "running", "bounds": {
        "max_iterations": MAX_FLIP_ITERATIONS,
        "max_cells_per_iteration": MAX_FLIP_CELLS_PER_ITERATION,
        "max_added_abs_mm3": MAX_FLIP_ITERATIONS * MAX_FLIP_CELLS_PER_ITERATION * 0.25 ** 3,
        "max_removed_abs_mm3": MAX_FLIP_ITERATIONS * MAX_FLIP_CELLS_PER_ITERATION * 0.25 ** 3,
        "local_radius_mm": LOCAL_RADIUS_MM,
    }}
    try:
        sys.path.insert(0, str(ROOT))
        import repo_paths
        repo_paths.add()
        import freeform as fr
        import layout_genes as LG
        import nose_split as ns
        import nose_spatial as nsp
        d = LG.decode(SHORT)
        ff = fr.Freeform.from_dict(d["freeform"])
        ctx, planner_error = capture_baseline(ns, nsp, ff, d)
        report["planner_error"] = planner_error
        report["capture"] = "stopped_at_repair_iteration_zero"
        report["baseline"] = {
            "abs_volume_mm3": float(ctx["abs_full"].sum() * nsp.H_MM ** 3),
            "foam_volume_mm3": float(ctx["keep"].sum() * nsp.H_MM ** 3),
        }
        candidate_abs, candidate_foam, adoption = adopt_disconnected_to_foam(nsp, ctx)
        report["adoption"] = adoption
        metrics, checks = evaluate(nsp, ctx, candidate_abs, candidate_foam)
        report["candidate"] = summary(metrics, checks)
        repaired_abs, repaired_foam, history, outcome = local_wall_flips(
            nsp, ctx, candidate_abs, candidate_foam)
        report["local_wall_flips"] = history
        report["strategy"] = "local_wall_flips"
        if outcome == "no_local_face_connected_flip":
            repaired_abs, repaired_foam, growth_history, outcome = local_foam_growth(
                nsp, ctx, candidate_abs, candidate_foam)
            report["local_foam_growth"] = growth_history
            report["strategy"] = "local_foam_growth_after_no_abs_adjacent_flip"
        report["outcome"] = outcome
        np.savez_compressed(args.output.with_name("repair_experiment_masks.npz"),
                            xs=ctx["xs"], ys=ctx["ys"], zs=ctx["zs"],
                            drawn=ctx["drawn"], required=ctx["required"], seed=ctx["seed"],
                            att_mask=ctx["att_mask"], block_ok=ctx["block_ok"],
                            baseline_abs=ctx["abs_full"], baseline_foam=ctx["keep"],
                            candidate_abs=candidate_abs, candidate_foam=candidate_foam,
                            repaired_abs=repaired_abs, repaired_foam=repaired_foam)
        if outcome == "voxel_feasible":
            final_metrics, final_checks = evaluate(nsp, ctx, repaired_abs, repaired_foam)
            plan = candidate_plan(nsp, ctx, repaired_abs, repaired_foam,
                                  final_checks, final_metrics)
            direct = {}
            report["direct_meshes"] = direct
            try:
                for name, mask in (("ABS", repaired_abs), ("foam", repaired_foam)):
                    mesh = nsp._mesh_from_field(nsp._signed_distance_mm(mask),
                                                ctx["xs"], ctx["ys"], ctx["zs"])
                    checked, direct_report = nsp._checked_material(
                        nsp._manifold_mm(mesh), "direct packed " + name)
                    direct[name] = {"report": direct_report,
                                    "volume_mm3": float(checked.volume())}
                    del mesh, checked
            except Exception as exc:
                report["outcome"] = "direct_mesh_failed"
                report["direct_mesh_error"] = {
                    "type": type(exc).__name__, "message": str(exc),
                    "metrics": getattr(exc, "metrics", None),
                    "traceback": traceback.format_exc(),
                }
            else:
                try:
                    base_mesh, print_mesh, mesh_report = nsp.material_meshes(ff, plan)
                    del base_mesh, print_mesh
                except Exception as exc:
                    report["outcome"] = "smooth_mesh_failed"
                    report["mesh_error"] = {
                        "type": type(exc).__name__, "message": str(exc),
                        "metrics": getattr(exc, "metrics", None),
                        "traceback": traceback.format_exc(),
                    }
                else:
                    report["outcome"] = "feasible"
                    report["mesh"] = mesh_report
                    (args.output.with_name("repair_experiment_plan.json")).write_text(
                        json.dumps(plan, indent=2, default=float, allow_nan=False))
        report["status"] = "completed"
        report["feasible"] = report["outcome"] == "feasible"
    except Exception as exc:
        report.update(status="error", error=f"{type(exc).__name__}: {exc}",
                      traceback=traceback.format_exc())
        args.output.write_text(json.dumps(report, indent=2, default=float, allow_nan=False))
        print("REPAIR_EXPERIMENT " + json.dumps({
            "status": report["status"], "outcome": report.get("outcome"),
            "error": report.get("error")}, default=float))
        raise
    args.output.write_text(json.dumps(report, indent=2, default=float, allow_nan=False))
    print("REPAIR_EXPERIMENT " + json.dumps({
        "status": report["status"], "feasible": report.get("feasible"),
        "outcome": report.get("outcome"), "candidate": report.get("candidate"),
        "strategy": report.get("strategy"),
        "last": (report.get("local_wall_flips") or [None])[-1],
        "growth_last": (report.get("local_foam_growth") or [None])[-1],
        "direct_mesh_error": report.get("direct_mesh_error"),
        "mesh_error": report.get("mesh_error")}, default=float))


if __name__ == "__main__":
    main()
