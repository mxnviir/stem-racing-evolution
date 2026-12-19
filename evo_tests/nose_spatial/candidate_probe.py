#!/usr/bin/env python3
"""Probe named recorded cars with the unchanged production spatial planner."""
import argparse
import contextlib
import json
from pathlib import Path
import sys
import traceback

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CANDIDATES = (
    ("bo_B015", ROOT / "carhybrid/results/bo_1/bo_B015_k3/rec.json"),
    ("sweep5_L02", ROOT / "carhybrid/results/sweep5/sw_L02/rec.json"),
    ("ms_OL1", ROOT / "carhybrid/results/ms_score/ms_OL1_k0/rec.json"),
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    import repo_paths
    repo_paths.add()
    import freeform as fr
    import nose_split as ns
    import nose_spatial as nsp

    report = []
    for name, path in CANDIDATES:
        row = {"name": name, "source": str(path.relative_to(ROOT)), "status": "running"}
        report.append(row)
        try:
            rec = json.loads(path.read_text())
            row["recorded_legal"] = bool(rec.get("legal"))
            if not rec.get("legal"):
                row["status"] = "skipped_recorded_infeasible"
                continue
            d = rec["decoded"]
            layout = rec["layout"]
            ff = fr.Freeform.from_dict(d["freeform"])
            log_path = args.output / f"{name}.log"
            with log_path.open("w") as log, contextlib.redirect_stdout(log):
                try:
                    plan = ns.plan(ff, float(layout["x_front"]), float(layout["W"]),
                                   float(layout["rear"]), d["fwing"], d["nose"],
                                   float(d.get("skin_mm", 0.0)), version=2, verbose=True)
                except Exception as exc:
                    row.update(status="infeasible", error_type=type(exc).__name__,
                               error=str(exc), metrics=getattr(exc, "metrics", None),
                               checks=getattr(exc, "checks", None))
                else:
                    xs, ys, zs, drawn, foam, abs_mask = nsp.decode_material_mask(plan)
                    np.savez_compressed(args.output / f"{name}_mask.npz",
                                        xs=xs, ys=ys, zs=zs, drawn=drawn, foam=foam, abs=abs_mask)
                    (args.output / f"{name}_plan.json").write_text(
                        json.dumps(plan, indent=2, default=float, allow_nan=False))
                    row.update(status="feasible", checks=plan["checks"],
                               abs_volume_mm3=plan["metrics"]["abs_volume_mm3"],
                               foam_volume_mm3=plan["metrics"]["foam_volume_mm3"],
                               foam_run_length_mm=plan["metrics"]["foam_run_length_mm"])
        except Exception as exc:
            row.update(status="error", error_type=type(exc).__name__, error=str(exc),
                       traceback=traceback.format_exc())
        (args.output / "candidates.json").write_text(json.dumps(report, indent=2, default=float))
        print("CANDIDATE " + json.dumps(row, default=float))
    print("CANDIDATE_PROBE " + json.dumps({
        "feasible": [r["name"] for r in report if r["status"] == "feasible"],
        "infeasible": [r["name"] for r in report if r["status"] == "infeasible"],
        "errors": [r["name"] for r in report if r["status"] == "error"],
    }))


if __name__ == "__main__":
    main()
