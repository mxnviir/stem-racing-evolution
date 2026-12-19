#!/usr/bin/env python3
"""Actions-only experiment: bounded local paths for significant thin foam."""
import argparse
import copy
import inspect
import json
from pathlib import Path
import sys
import traceback

import numpy as np

import repair_experiment as base

ROOT = base.ROOT
SHORT = base.SHORT


class BaselineCaptured(Exception):
    pass


def capture_baseline(ns, nsp, ff, d):
    """Capture repair iteration zero, then stop before the divergent repair loop."""
    captured = {}
    original_opening = nsp.opening

    def capturing_opening(S, radius_mm=nsp.PATH_RADIUS_MM):
        frame = inspect.currentframe().f_back
        if frame is not None and frame.f_code.co_name == "plan":
            local = frame.f_locals
            if local.get("repair_iteration") == 0 and "baseline" not in captured:
                keys = ("drawn", "abs_full", "required", "seed", "att_mask",
                        "block_ok", "xs", "ys", "zs", "root", "ahead")
                baseline = {k: np.array(local[k], copy=True) for k in keys}
                baseline["keep"] = np.array(S, copy=True)
                for k in ("ref", "block_front", "load"):
                    baseline[k] = copy.deepcopy(local[k])
                captured["baseline"] = baseline
                raise BaselineCaptured()
        return original_opening(S, radius_mm)

    nsp.opening = capturing_opening
    try:
        ns.plan(ff, d["x_front"], d["W"], d["rear"], d["fwing"], d["nose"],
                d["skin_mm"], verbose=True)
    except BaselineCaptured:
        pass
    finally:
        nsp.opening = original_opening
    if "baseline" not in captured:
        raise RuntimeError("did not capture spatial repair iteration zero")
    return captured["baseline"]


def concise(metrics, checks, nsp):
    row = base.summary(metrics, checks)
    areas = row.pop("foam_thin_area_by_x_mm2")
    row["over_limit_area_by_x_mm2"] = {
        k: v for k, v in areas.items() if v > nsp.NS.THIN_TOL_MM2 + 1e-9}
    return row


def root_connection(nsp, mask, root):
    lab, _n = nsp.components(mask)
    ids = np.unique(lab[root & (lab > 0)])
    ids = ids[ids > 0]
    return np.isin(lab, ids) if len(ids) else np.zeros(mask.shape, bool)


def bounded_wall_paths(nsp, ctx, abs_mask, foam, max_iterations=16):
    """Connect one nearest worst-slice thin region at a time; never relax a check."""
    abs_mask = abs_mask.copy()
    foam = foam.copy()
    shape = abs_mask.shape
    ahead = np.broadcast_to(ctx["ahead"], shape)
    allowed = ctx["drawn"] & ahead
    protected = ctx["required"] | ctx["seed"] | ctx["att_mask"]
    face2 = nsp.ndimage.generate_binary_structure(2, 1)
    history = []
    outcome = "iteration_limit"

    for iteration in range(max_iterations):
        metrics, checks = base.evaluate(nsp, ctx, abs_mask, foam)
        row = {"iteration": iteration, **concise(metrics, checks, nsp)}
        history.append(row)
        if all(checks.values()):
            outcome = "feasible"
            break
        failed = [k for k, ok in checks.items() if not ok]
        if failed != ["foam_wall"]:
            outcome = "stopped_new_failure"
            break

        opened = nsp.opening(foam)
        thin = foam & ~opened
        areas = thin.sum(axis=(1, 2)) * nsp.H_MM ** 2
        significant = thin & (areas > nsp.NS.THIN_TOL_MM2)[:, None, None]
        worst = int(np.argmax(areas))
        plane = significant[worst] & ahead[worst]
        row["worst_x_mm"] = float(ctx["xs"][worst])
        row["worst_thin_cells"] = int(thin[worst].sum())
        row["significant_plane_cells"] = int(plane.sum())
        if np.any(plane & protected[worst]):
            outcome = "protected_thin_foam"
            break
        lab, count = nsp.ndimage.label(plane, structure=face2)
        if not count:
            outcome = "no_significant_ahead_component"
            break

        connected_a = root_connection(nsp, abs_mask, ctx["root"])
        if not connected_a.any():
            outcome = "no_root_abs"
            break
        distance = nsp.ndimage.distance_transform_edt(~connected_a) * nsp.H_MM
        choices = []
        for index in range(1, count + 1):
            q2 = lab == index
            coords = np.argwhere(q2)
            choices.append((float(distance[worst][q2].min()), int(q2.sum()),
                            tuple(int(v) for v in coords[0]), index, q2))
        choices.sort(key=lambda item: item[:4])
        distance_mm, cells, _first, index, q2 = choices[0]
        q = np.zeros(shape, bool)
        q[worst] = q2
        row["target"] = {"component": int(index), "components_in_slice": int(count),
                         "cells": cells, "volume_mm3": float(cells * nsp.H_MM ** 3),
                         "distance_to_root_abs_mm": distance_mm}

        before = abs_mask.copy()
        started = abs_mask.copy()
        path_ok = nsp._path_add(started, allowed, np.argwhere(q),
                                np.argwhere(connected_a & allowed))
        if not path_ok:
            outcome = "no_local_structural_path"
            break
        started |= q
        added = started & ~before
        if np.any(added & foam & protected):
            outcome = "path_would_remove_protected_foam"
            break
        if np.any(added & ~ctx["drawn"]):
            outcome = "path_outside_drawn"
            break
        abs_mask = started
        foam &= ~added
        row["added_abs_cells"] = int(added.sum())
        row["added_abs_mm3"] = float(added.sum() * nsp.H_MM ** 3)

    return abs_mask, foam, history, outcome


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
        ctx = capture_baseline(ns, nsp, ff, d)
        report["baseline"] = {
            "abs_volume_mm3": float(ctx["abs_full"].sum() * nsp.H_MM ** 3),
            "foam_volume_mm3": float(ctx["keep"].sum() * nsp.H_MM ** 3),
        }
        candidate_abs, candidate_foam, adoption = base.adopt_disconnected_to_foam(nsp, ctx)
        report["adoption"] = adoption
        metrics, checks = base.evaluate(nsp, ctx, candidate_abs, candidate_foam)
        report["candidate"] = concise(metrics, checks, nsp)
        repaired_abs, repaired_foam, history, outcome = bounded_wall_paths(
            nsp, ctx, candidate_abs, candidate_foam)
        report["bounded_wall_paths"] = history
        report["outcome"] = outcome
        report["status"] = "ok"
        np.savez_compressed(args.output.with_name("wall_path_experiment_masks.npz"),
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
    print("WALL_PATH_EXPERIMENT " + json.dumps({
        "status": report["status"], "outcome": report.get("outcome"),
        "candidate": report.get("candidate"),
        "last": (report.get("bounded_wall_paths") or [None])[-1],
        "error": report.get("error")}, default=float))


if __name__ == "__main__":
    main()
