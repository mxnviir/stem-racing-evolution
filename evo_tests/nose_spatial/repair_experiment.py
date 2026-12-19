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


def evaluate(nsp, ctx, abs_mask, foam):
    return nsp.evaluate_assignment(
        ctx["drawn"], abs_mask, foam, ctx["required"], ctx["seed"], ctx["att_mask"],
        ctx["block_ok"], ctx["xs"], ctx["ys"], ctx["zs"], ctx["ref"],
        ctx["block_front"], ctx["load"])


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
    }


def capture_baseline(ns, nsp, ff, d):
    """Capture iteration zero without changing any planning operation."""
    captured = {}
    original_opening = nsp.opening
    planner_error = None

    def capturing_opening(S, radius_mm=nsp.PATH_RADIUS_MM):
        frame = inspect.currentframe().f_back
        if frame is not None and frame.f_code.co_name == "plan":
            local = frame.f_locals
            if local.get("repair_iteration") == 0 and "baseline" not in captured:
                keys = ("abs_full", "mask", "drawn", "required", "seed", "att_mask",
                        "block_ok", "xs", "ys", "zs", "root", "ahead")
                baseline = {k: np.array(local[k], copy=True) for k in keys}
                baseline["keep"] = np.array(S, copy=True)
                for k in ("ref", "block_front", "load"):
                    baseline[k] = copy.deepcopy(local[k])
                captured["baseline"] = baseline
        return original_opening(S, radius_mm)

    nsp.opening = capturing_opening
    try:
        ns.plan(ff, d["x_front"], d["W"], d["rear"], d["fwing"], d["nose"],
                d["skin_mm"], verbose=True)
    except Exception as exc:  # the experiment measures the failed production state
        planner_error = {"type": type(exc).__name__, "message": str(exc),
                         "metrics": getattr(exc, "metrics", None),
                         "checks": getattr(exc, "checks", None)}
    finally:
        nsp.opening = original_opening
    if "baseline" not in captured:
        raise RuntimeError("did not capture spatial repair iteration zero", planner_error)
    return captured["baseline"], planner_error


def adopt_disconnected_to_foam(nsp, ctx):
    """Reproduce the former minimum-ABS candidate with face-6 connectivity."""
    abs_mask = ctx["abs_full"].copy()
    foam = ctx["keep"].copy()
    protected = ctx["required"] | ctx["seed"] | ctx["att_mask"]
    root = ctx["root"]
    face = nsp.ndimage.generate_binary_structure(3, 1)
    history = []
    for iteration in range(20):
        lab_a, _n_a = nsp.components(abs_mask)
        ids_a = np.unique(lab_a[root & (lab_a > 0)])
        ids_a = ids_a[ids_a > 0]
        connected_a = (np.isin(lab_a, ids_a) if len(ids_a)
                       else np.zeros(abs_mask.shape, bool))
        disconnected = abs_mask & ~connected_a
        lab_d, n_d = nsp.components(disconnected)
        lab_f, _n_f = nsp.components(foam)
        ids_f = np.unique(lab_f[root & (lab_f > 0)])
        ids_f = ids_f[ids_f > 0]
        connected_f = (np.isin(lab_f, ids_f) if len(ids_f)
                       else np.zeros(foam.shape, bool))
        changed = 0
        for di in range(1, n_d + 1):
            q = lab_d == di
            if np.any(q & protected):
                continue
            if not np.any(nsp.ndimage.binary_dilation(q, structure=face) & connected_f):
                continue
            changed += int(q.sum())
            abs_mask &= ~q
            foam |= q
        history.append({"iteration": iteration, "adopted_cells": changed,
                        "disconnected_components": int(n_d)})
        if not changed:
            break
    else:
        raise RuntimeError("candidate adoption did not converge")
    return abs_mask, foam, history


def local_wall_flips(nsp, ctx, abs_mask, foam, max_iterations=16):
    """Flip only worst-slice thin foam already face-adjacent to root ABS."""
    abs_mask = abs_mask.copy()
    foam = foam.copy()
    face = nsp.ndimage.generate_binary_structure(3, 1)
    ahead = ctx["ahead"]
    history = []
    for iteration in range(max_iterations):
        metrics, checks = evaluate(nsp, ctx, abs_mask, foam)
        row = {"iteration": iteration, **summary(metrics, checks)}
        history.append(row)
        if all(checks.values()):
            return abs_mask, foam, history, "feasible"
        failed = [k for k, ok in checks.items() if not ok]
        if failed != ["foam_wall"]:
            return abs_mask, foam, history, "stopped_new_failure"
        opened = nsp.opening(foam)
        thin = foam & ~opened
        areas = thin.sum(axis=(1, 2)) * nsp.H_MM ** 2
        worst = int(np.argmax(areas))
        adjacent = nsp.ndimage.binary_dilation(abs_mask, structure=face) & foam
        x_worst = (np.arange(len(ctx["xs"])) == worst)[:, None, None]
        flip = thin & adjacent & x_worst & ahead
        row["worst_x_mm"] = float(ctx["xs"][worst])
        row["candidate_cells"] = int(flip.sum())
        if not flip.any():
            return abs_mask, foam, history, "no_local_face_connected_flip"
        # Every flipped cell touches the old, single root-connected ABS component.
        abs_mask |= flip
        foam &= ~flip
    return abs_mask, foam, history, "iteration_limit"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    report = {"status": "running"}
    try:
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
        report["outcome"] = outcome
        report["status"] = "ok"
        np.savez_compressed(args.output.with_name("repair_experiment_masks.npz"),
                            xs=ctx["xs"], ys=ctx["ys"], zs=ctx["zs"],
                            drawn=ctx["drawn"], required=ctx["required"], seed=ctx["seed"],
                            att_mask=ctx["att_mask"], block_ok=ctx["block_ok"],
                            baseline_abs=ctx["abs_full"], baseline_foam=ctx["keep"],
                            candidate_abs=candidate_abs, candidate_foam=candidate_foam,
                            repaired_abs=repaired_abs, repaired_foam=repaired_foam)
    except Exception as exc:
        report.update(status="error", error=f"{type(exc).__name__}: {exc}",
                      traceback=traceback.format_exc())
    args.output.write_text(json.dumps(report, indent=2, default=float, allow_nan=False))
    print("REPAIR_EXPERIMENT " + json.dumps({
        "status": report["status"], "outcome": report.get("outcome"),
        "candidate": report.get("candidate"),
        "last": (report.get("local_wall_flips") or [None])[-1],
        "error": report.get("error")}, default=float))


if __name__ == "__main__":
    main()
