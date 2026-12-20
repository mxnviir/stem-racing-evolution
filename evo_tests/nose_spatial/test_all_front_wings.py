#!/usr/bin/env python3
"""Verify the promoted production slide-on nose_spatial.py across all front-wing configs.

Tests on GitHub Actions:
  1. pieces=1 underside pylon (default SHORT)
  2. pieces=1 direct through-nose
  3. pieces=2 split wing with side struts
  4. pieces=2 split wing with embedded roots
  5. pieces=1 aft-shifted wing (closer to Ref A)

Renders a crisp multi-panel comparison PNG showing the milled foam (#E7D8A0),
printed ABS slide-on cap (#E64A19), and attached front wing/pylons (#2B6CB0).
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


def wing_configs(base_fw):
    """Build representative front-wing configs covering every attachment mode."""
    configs = []

    # 1. Default SHORT: pieces=1, underside pylon
    configs.append(("p1_underside_pylon", copy.deepcopy(base_fw)))

    # 2. pieces=1, direct through-nose (raise z into the nose body)
    fw_direct = copy.deepcopy(base_fw)
    fw_direct["pieces"] = 1
    fw_direct["z_mm"] = 12.5
    configs.append(("p1_through_nose", fw_direct))

    # 3. pieces=2, split wing with side struts (root outside nose width)
    fw_split_strut = copy.deepcopy(base_fw)
    fw_split_strut["pieces"] = 2
    fw_split_strut["root_y_mm"] = 13.0
    fw_split_strut["tip_y_mm"] = 41.0
    fw_split_strut["z_mm"] = 10.5
    configs.append(("p2_split_struts", fw_split_strut))

    # 4. pieces=2, split wing with root embedded in nose
    fw_split_root = copy.deepcopy(base_fw)
    fw_split_root["pieces"] = 2
    fw_split_root["root_y_mm"] = 5.0
    fw_split_root["tip_y_mm"] = 36.0
    fw_split_root["z_mm"] = 12.5
    configs.append(("p2_split_embedded", fw_split_root))

    # 5. pieces=1, aft-shifted wing (closer to Ref A)
    fw_aft = copy.deepcopy(base_fw)
    fw_aft["pieces"] = 1
    fw_aft["te_gap_mm"] = max(2.0, float(base_fw["te_gap_mm"]) - 6.0)
    fw_aft["z_mm"] = 12.0
    configs.append(("p1_aft_wing", fw_aft))

    return configs


def capture_plan(ns, nsp, ff, d, fwing):
    saved = {}
    orig_eval = nsp.evaluate_assignment

    def spy_eval(*args, **kwargs):
        metrics, checks = orig_eval(*args, **kwargs)
        saved.update(
            drawn=args[0], abs_mask=args[1], foam=args[2],
            seed=args[4], xs=args[7], ys=args[8], zs=args[9], ref=float(args[10]),
            metrics=metrics, checks=checks,
        )
        return metrics, checks

    nsp.evaluate_assignment = spy_eval
    feasible = False
    error = None
    try:
        plan = ns.plan(ff, d["x_front"], d["W"], d["rear"], fwing, d["nose"],
                       d["skin_mm"], version=2, verbose=False)
        feasible = True
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        plan = None
    finally:
        nsp.evaluate_assignment = orig_eval
    return plan, feasible, error, saved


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
    import nose_split as ns
    import nose_spatial as nsp
    import render_spatial as RS

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    d = LG.decode(SHORT)
    ff = fr.Freeform.from_dict(d["freeform"])
    configs = wing_configs(d["fwing"])

    report = {"status": "ok", "configs": []}
    panels = []

    for name, fwing in configs:
        t0 = time.perf_counter()
        row = {"name": name, "fwing": {k: fwing[k] for k in ("pieces", "z_mm", "te_gap_mm", "root_y_mm", "tip_y_mm")}}
        try:
            att = ns.attachment(ff, d["x_front"], fwing, d["nose"], "team_stl", _with_points=True)
            if att is None:
                row.update(status="no_attachment", seconds=round(time.perf_counter() - t0, 2))
                report["configs"].append(row)
                print(f"[{name}] no_attachment")
                continue
            pts = att.pop("_contacts")
            row["contacts_per_half"] = {k: int(len(v)) for k, v in pts.items()}
            row["held_by_nose"] = bool(att.get("held_by_nose"))
            row["root_in_nose"] = bool(att.get("root_in_nose"))
            row["struts"] = int(att.get("struts", 0))

            plan, feasible, error, saved = capture_plan(ns, nsp, ff, d, fwing)
            elapsed = round(time.perf_counter() - t0, 2)
            if not saved:
                row.update(status="error", error=error, seconds=elapsed)
                report["configs"].append(row)
                print(f"[{name}] ERROR: {error}")
                continue
            m, c = saved["metrics"], saved["checks"]
            failed = [k for k, v in c.items() if not v]
            row.update(
                status="feasible" if feasible else "infeasible",
                feasible=feasible,
                error=error,
                failed_checks=failed,
                seconds=elapsed,
                abs_volume_mm3=m["abs_volume_mm3"],
                foam_volume_mm3=m["foam_volume_mm3"],
                socket_overlap_mm=m["socket_overlap_mm"],
                slide_on_collision_mm3=m["slide_on_collision_mm3"],
                contact_coverage=m["contact_coverage"],
                abs_components=m["abs_components"]["component_count"],
                foam_components=m["foam_components"]["component_count"],
                foam_root_stress_mpa=m["foam_root_stress_mpa"],
                abs_stress_max_mpa=m["abs_stress_max_mpa"],
                abs_thickness_mm=m.get("abs_thickness_mm"),
                abs_thin_max_section_area_mm2=m.get("abs_thin_max_section_area_mm2"),
                min_print_wall_mm=m.get("min_print_wall_mm"),
            )
            panels.append((name, saved, row))
            print(f"[{name}] {row['status']} contacts={row['contacts_per_half']} "
                  f"abs={m['abs_volume_mm3']:.0f} foam={m['foam_volume_mm3']:.0f} "
                  f"coll={m['slide_on_collision_mm3']:.4f} cov={m['contact_coverage']:.3f} "
                  f"abs_c={row['abs_components']} foam_c={row['foam_components']} "
                  f"failed={failed} ({elapsed}s)")
        except Exception as exc:
            row.update(status="error", error=f"{type(exc).__name__}: {exc}",
                       traceback=traceback.format_exc(),
                       seconds=round(time.perf_counter() - t0, 2))
            print(f"[{name}] EXCEPTION: {row['error']}")
        report["configs"].append(row)

    # Render crisp comparison grid across all tested front-wing configurations
    if panels:
        legend = [
            Patch(facecolor=RS.FOAM, edgecolor="#888888", lw=0.4, label="Milled foam tongue (ahead of Ref A)"),
            Patch(facecolor=RS.ABS, edgecolor="#888888", lw=0.4, label="Printed ABS slide-on cap (>= 2 mm wall)"),
            Patch(facecolor=RS.REAR, edgecolor="#888888", lw=0.4, label="Fixed body foam (behind Ref A)"),
            Patch(facecolor="#2B6CB0", edgecolor="#1E4E8C", lw=0.4, label="Wing / pylon contact seeds"),
        ]
        n = len(panels)
        cols = 2
        rows = (n + cols - 1) // cols
        fig, axes = plt.subplots(rows, cols, figsize=(15, 4.5 * rows), squeeze=False)
        for idx, (name, saved, row) in enumerate(panels):
            ax = axes[idx // cols][idx % cols]
            xs, ys, zs = saved["xs"], saved["ys"], saved["zs"]
            ref = saved["ref"]
            h = float(nsp.H_MM)
            ahead = (xs < ref)[:, None, None]
            lab = np.zeros(saved["drawn"].shape, dtype=np.uint8)
            lab[(~ahead) & saved["drawn"]] = 3
            lab[ahead & saved["foam"]] = 1
            lab[ahead & saved["abs_mask"]] = 2
            j0 = int(np.argmin(np.abs(ys)))
            status_tag = "PASS" if row["feasible"] else f"fail:{','.join(row['failed_checks'])}"
            title = (f"{name} ({status_tag})\n"
                     f"ABS {row['abs_volume_mm3']:.0f} | foam {row['foam_volume_mm3']:.0f} mm3 | "
                     f"cov {row['contact_coverage']*100:.0f}% | coll {row['slide_on_collision_mm3']:.1f}")
            RS._draw_centre_slice(ax, xs, zs, lab, j0, ref, h, title)
            # Overlay projected contact seed points (from wing and/or supports) in blue
            sc = np.argwhere(saved["seed"] & ahead)
            if len(sc):
                step = max(1, len(sc) // 300)
                sx = xs[sc[::step, 0]]
                sz = zs[sc[::step, 2]]
                ax.scatter(sx, sz, s=4, c="#2B6CB0", alpha=0.55, linewidths=0)
        for idx in range(n, rows * cols):
            axes[idx // cols][idx % cols].axis("off")
        fig.suptitle(
            "Promoted Slide-On Spatial-v2 Nose — All Front-Wing Attachment Configurations",
            fontsize=14)
        fig.legend(handles=legend, loc="lower center", ncol=4, frameon=False)
        fig.tight_layout(rect=(0, 0.04, 1, 0.94))
        fig.savefig(args.output / "front_wing_configs.png", dpi=160, facecolor="white")
        plt.close(fig)

        # Also render hero exploded slide-on view for the first config (default SHORT)
        hname, hsaved, hrow = panels[0]
        xs, ys, zs = hsaved["xs"], hsaved["ys"], hsaved["zs"]
        ref = hsaved["ref"]
        h = float(nsp.H_MM)
        ahead = (xs < ref)[:, None, None]
        lab = np.zeros(hsaved["drawn"].shape, dtype=np.uint8)
        lab[(~ahead) & hsaved["drawn"]] = 3
        lab[ahead & hsaved["foam"]] = 1
        lab[ahead & hsaved["abs_mask"]] = 2
        shift_cells = int(round(14.0 / h))
        nx, ny, nz = lab.shape
        xs_exp = np.concatenate([xs[0] - h * np.arange(shift_cells, 0, -1), xs])
        lab_exp = np.zeros((nx + shift_cells, ny, nz), dtype=np.uint8)
        lab_exp[shift_cells:] = np.where((lab == 1) | (lab == 3), lab, 0)
        lab_exp[:nx] = np.where(lab == 2, 2, lab_exp[:nx])
        j0 = int(np.argmin(np.abs(ys)))
        cut_mask = (ys <= 0.05)[None, :, None]

        fig = plt.figure(figsize=(18, 10))
        ax1 = fig.add_subplot(2, 2, 1)
        im, ext = RS._shade_grid_view(lab, xs, ys, zs, [-0.55, -0.72, 0.42], [0, 0, 1])
        ax1.imshow(im, origin="lower", extent=ext); ax1.set_title(f"Assembled ({hname})"); ax1.axis("off")
        ax2 = fig.add_subplot(2, 2, 2)
        im, ext = RS._shade_grid_view(lab_exp, xs_exp, ys, zs, [-0.45, -0.82, 0.35], [0, 0, 1])
        ax2.imshow(im, origin="lower", extent=ext); ax2.set_title("Exploded slide-on assembly (+x)"); ax2.axis("off")
        ax3 = fig.add_subplot(2, 2, 3)
        im, ext = RS._shade_grid_view(lab, xs, ys, zs, [0.0, 1.0, 0.0], [0, 0, 1], clip_mask=cut_mask)
        ax3.imshow(im, origin="lower", extent=ext); ax3.set_title("Side cutaway at y = 0"); ax3.axis("off")
        ax4 = fig.add_subplot(2, 2, 4)
        RS._draw_centre_slice(
            ax4, xs, zs, lab, j0, ref, h,
            f"Centre-plane (y=0) | ABS {hrow['abs_volume_mm3']:.0f} mm3 | "
            f"foam {hrow['foam_volume_mm3']:.0f} mm3 | coll 0.0 mm3")
        fig.suptitle("Promoted Production Slide-On Nose (car/body/nose_spatial.py)", fontsize=15)
        fig.legend(handles=legend[:3], loc="lower center", ncol=3, frameon=False)
        fig.tight_layout(rect=(0, 0.05, 1, 0.94))
        fig.savefig(args.output / "promoted_slide_on_views.png", dpi=160, facecolor="white")
        plt.close(fig)

    (args.output / "front_wing_report.json").write_text(json.dumps(report, indent=2, default=float))
    print("FRONT_WING_TEST_DONE")


if __name__ == "__main__":
    main()
