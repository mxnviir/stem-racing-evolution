#!/usr/bin/env python3
"""Fast (~3 min) thickness check + crisp renders of thick spatial-v2 nose cones."""
import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHORT = np.array([0.0, 0.0, 0.5, 0.1304, 0.5, 1.0,
                  0.6562, 0.5172, 0.0, 0.0, 0.175, 0.0])


def capture_plan(ns, nsp, ff, d, nose_kw):
    """Run ns.plan; if InfeasibleNoseError is raised, still return the final mask for inspection."""
    saved = {}
    orig_eval = nsp.evaluate_assignment

    def spy_eval(*args, **kwargs):
        metrics, checks = orig_eval(*args, **kwargs)
        saved.update(
            drawn=args[0], abs_mask=args[1], foam=args[2],
            xs=args[7], ys=args[8], zs=args[9], ref=float(args[10]),
            metrics=metrics, checks=checks,
        )
        return metrics, checks

    nsp.evaluate_assignment = spy_eval
    feasible = False
    error = None
    try:
        plan = ns.plan(ff, d["x_front"], d["W"], d["rear"], d["fwing"], nose_kw,
                       d["skin_mm"], version=2, verbose=False)
        feasible = True
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        if "drawn" not in saved:
            raise
        plan = {
            "version": nsp.PLAN_VERSION,
            "feasible": True,   # visual inspection only; real feasibility recorded in report
            "ref_a_mm": saved["ref"],
            "x_cut_mm": None,
            "checks": saved["checks"],
            "metrics": saved["metrics"],
            "material_mask": nsp.pack_material_mask(
                saved["xs"], saved["ys"], saved["zs"],
                saved["drawn"], saved["foam"], saved["abs_mask"]),
        }
    finally:
        nsp.evaluate_assignment = orig_eval
    return plan, feasible, error, saved


def wall_stats(nsp, saved, radius_mm):
    xs = saved["xs"]
    ref = saved["ref"]
    ahead = (xs < ref)[:, None, None]
    drawn = saved["drawn"]
    abs_mask = saved["abs_mask"]
    ref_ext = (xs >= ref)[:, None, None] & drawn
    opened_abs = nsp.opening(abs_mask | ref_ext, radius_mm=radius_mm) & ahead
    drawn_thick = nsp.opening(drawn | ref_ext, radius_mm=radius_mm) & ahead
    thin = abs_mask & ~opened_abs & drawn_thick
    area = thin.sum(axis=(1, 2)) * nsp.H_MM ** 2
    return {
        "min_wall_mm": 2.0 * radius_mm,
        "thin_volume_mm3": float(thin.sum() * nsp.H_MM ** 3),
        "thin_max_section_area_mm2": float(area.max()) if area.size else 0.0,
        "pass_1mm2_tol": bool(area.max() <= nsp.NS.THIN_TOL_MM2) if area.size else True,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "carhybrid"))
    sys.path.insert(0, str(HERE))
    import repo_paths
    repo_paths.add()
    import freeform as fr
    import layout_genes as LG
    import nose_material_genes as NMG
    import nose_split as ns
    import nose_spatial as nsp
    import render_spatial as RS

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    d = LG.decode(SHORT)
    ff = fr.Freeform.from_dict(d["freeform"])
    variants = [
        ("baseline", [0.0, 0.0, 0.0, 0.0]),
        ("foam_opening_radius", [0.65, 0.0, 0.0, 0.0]),
        ("joint_collar_expansion", [0.0, 0.0, 0.0, 0.65]),
        ("abs_path_radius_0.4", [0.0, 0.4, 0.0, 0.0]),
    ]
    report = {"status": "ok", "variants": []}
    plans = []
    for name, genes in variants:
        t0 = time.perf_counter()
        nose_kw = dict(d["nose"], **NMG.decode(genes))
        plan, feasible, error, saved = capture_plan(ns, nsp, ff, d, nose_kw)
        m = plan["metrics"]
        row = {
            "name": name,
            "genes": genes,
            "feasible": feasible,
            "error": error,
            "failed_checks": [k for k, v in plan["checks"].items() if not v],
            "seconds": round(time.perf_counter() - t0, 2),
            "abs_volume_mm3": m["abs_volume_mm3"],
            "foam_volume_mm3": m["foam_volume_mm3"],
            "foam_run_length_mm": m["foam_run_length_mm"],
            "foam_root_stress_mpa": m["foam_root_stress_mpa"],
            "abs_thickness_mm": m.get("abs_thickness_mm"),
            "wall_check_1.0mm": wall_stats(nsp, saved, 0.5),
            "wall_check_1.5mm": wall_stats(nsp, saved, 0.75),
            "wall_check_2.0mm": wall_stats(nsp, saved, 1.0),
        }
        report["variants"].append(row)
        plans.append((name, plan, feasible))
        print(f"[{name}] feasible={feasible} abs={m['abs_volume_mm3']:.0f} "
              f"foam={m['foam_volume_mm3']:.0f} thin@1.5={row['wall_check_1.5mm']['thin_max_section_area_mm2']:.2f} "
              f"thin@2.0={row['wall_check_2.0mm']['thin_max_section_area_mm2']:.2f} "
              f"failed={row['failed_checks']}")

    # Render crisp views + 8 y-z cross-sections for baseline
    legend = [
        Patch(facecolor=RS.FOAM, edgecolor="#888888", lw=0.4, label="Milled foam (ahead of Ref A)"),
        Patch(facecolor=RS.ABS, edgecolor="#888888", lw=0.4, label="Printed ABS (thickened solid insert)"),
        Patch(facecolor=RS.REAR, edgecolor="#888888", lw=0.4, label="Fixed body foam (behind Ref A)"),
    ]
    hero_name, hero_plan, hero_ok = plans[0]
    xs, ys, zs, lab, ref = RS._material_labels(hero_plan, nsp)
    j0 = int(np.argmin(np.abs(ys)))
    h = float(nsp.H_MM)
    hm = hero_plan["metrics"]
    cut_mask = (ys <= 0.05)[None, :, None]

    fig = plt.figure(figsize=(18, 10))
    ax1 = fig.add_subplot(2, 2, 1)
    im, ext = RS._shade_grid_view(lab, xs, ys, zs, [-0.55, -0.72, 0.42], [0, 0, 1])
    ax1.imshow(im, origin="lower", extent=ext); ax1.set_title(f"Isometric external ({hero_name})"); ax1.axis("off")
    ax2 = fig.add_subplot(2, 2, 2)
    im, ext = RS._shade_grid_view(lab, xs, ys, zs, [0.0, 0.0, 1.0], [0, 1, 0])
    ax2.imshow(im, origin="lower", extent=ext); ax2.set_title(f"Top external ({hero_name})"); ax2.axis("off")
    ax3 = fig.add_subplot(2, 2, 3)
    im, ext = RS._shade_grid_view(lab, xs, ys, zs, [0.0, 1.0, 0.0], [0, 0, 1], clip_mask=cut_mask)
    ax3.imshow(im, origin="lower", extent=ext); ax3.set_title("Side cutaway at y = 0 (solid surface)"); ax3.axis("off")
    ax4 = fig.add_subplot(2, 2, 4)
    ts = hm.get("abs_thickness_mm") or {}
    RS._draw_centre_slice(
        ax4, xs, zs, lab, j0, ref, h,
        f"Centre-plane (y=0) | ABS {hm['abs_volume_mm3']:.0f} mm3 | "
        f"foam {hm['foam_volume_mm3']:.0f} mm3 | "
        f"ABS thick med {ts.get('median_mm', 0):.1f} mm")
    fig.suptitle(f"Spatial-v2 Thickened ABS Nose ({hero_name}) — Solid Printable Insert & Continuous Foam", fontsize=15)
    fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
    fig.tight_layout(rect=(0, 0.05, 1, 0.94))
    fig.savefig(args.output / "spatial_nose_views.png", dpi=160, facecolor="white")
    plt.close(fig)

    stations = [8.0, 12.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0]
    fig, axes = plt.subplots(2, 4, figsize=(16, 7.2))
    for ax, x_req in zip(axes.ravel(), stations):
        k = int(np.argmin(np.abs(xs - x_req)))
        RS._draw_yz_section(ax, ys, zs, lab, k, float(xs[k]), h)
    fig.suptitle(f"Spatial-v2 Cross-Sections ({hero_name}) — Actual ABS & Foam Thickness Along Nose", fontsize=14)
    fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(args.output / "spatial_nose_sections.png", dpi=160, facecolor="white")
    plt.close(fig)

    # Evolution comparison grid
    ref_abs = float(plans[0][1]["metrics"]["abs_volume_mm3"])
    fig, axes = plt.subplots(2, 2, figsize=(14, 8.4))
    for ax, (name, plan, ok) in zip(axes.ravel(), plans):
        pxs, pys, pzs, plab, pref = RS._material_labels(plan, nsp)
        pj0 = int(np.argmin(np.abs(pys)))
        m = plan["metrics"]
        d_abs = float(m["abs_volume_mm3"]) - ref_abs
        sign = "+" if d_abs >= 0 else ""
        pts = m.get("abs_thickness_mm") or {}
        RS._draw_centre_slice(
            ax, pxs, pzs, plab, pj0, pref, h,
            f"{name} | ABS {m['abs_volume_mm3']:.0f} mm3 ({sign}{d_abs:.0f}) | "
            f"foam {m['foam_volume_mm3']:.0f} mm3\n"
            f"ABS med {pts.get('median_mm', 0):.2f} mm | max {pts.get('max_mm', 0):.2f} mm")
    fig.suptitle("Spatial-v2 Thickened ABS — Evolution Material-Gene Comparison", fontsize=14)
    fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
    fig.tight_layout(rect=(0, 0.05, 1, 0.94))
    fig.savefig(args.output / "spatial_nose_evolution.png", dpi=160, facecolor="white")
    plt.close(fig)

    (args.output / "thick_report.json").write_text(json.dumps(report, indent=2, default=float))
    print("THICK_CHECK_DONE")


if __name__ == "__main__":
    main()
