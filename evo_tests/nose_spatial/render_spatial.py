#!/usr/bin/env python3
"""Render verified spatial-v2 nose cones produced by material_motion.py.

Every pixel comes directly from the feasible packed material_mask and the
manifold3d meshes built from nose_spatial.material_meshes().  Foam is pale
yellow (#E7D8A0) and printed ABS is orange (#E64A19).
"""
import argparse
import json
from pathlib import Path
import sys
import traceback

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHORT = np.array([0.0, 0.0, 0.5, 0.1304, 0.5, 1.0,
                  0.6562, 0.5172, 0.0, 0.0, 0.175, 0.0])
FOAM = "#E7D8A0"
ABS = "#E64A19"


def _manifold_to_trimesh(M, trimesh):
    m = M.to_mesh()
    verts = np.asarray(m.vert_properties[:, :3], dtype=float)
    faces = np.asarray(m.tri_verts, dtype=np.int64)
    return trimesh.Trimesh(verts, faces, process=False)


def _shade_meshes(meshes, rotation, lr, n_per_mm2=14, clip=None):
    return lr.shaded(meshes, rotation, n_per_mm2=n_per_mm2, clip=clip)


def _draw_centre_slice(ax, plan, nsp, title):
    from matplotlib.colors import ListedColormap
    xs, ys, zs, drawn, foam, abs_mask = nsp.decode_material_mask(plan)
    j0 = int(np.argmin(np.abs(ys)))
    ref = float(plan["ref_a_mm"])
    # 0 = air (white), 1 = foam (#E7D8A0), 2 = ABS (#E64A19), 3 = rear fixed body (muted foam)
    img = np.zeros((len(zs), len(xs)), dtype=int)
    ahead = xs < ref
    img[:, ~ahead] = np.where(drawn[:, j0, :].T[:, ~ahead], 3, 0)
    img[:, ahead] = np.where(foam[:, j0, :].T[:, ahead], 1, 0)
    img[:, ahead] = np.where(abs_mask[:, j0, :].T[:, ahead], 2, img[:, ahead])
    cmap = ListedColormap(["#FFFFFF", FOAM, ABS, "#D5C58A"])
    extent = [float(xs[0] - nsp.H_MM / 2), float(xs[-1] + nsp.H_MM / 2),
              float(zs[0] - nsp.H_MM / 2), float(zs[-1] + nsp.H_MM / 2)]
    ax.imshow(img, origin="lower", extent=extent, cmap=cmap, vmin=0, vmax=3,
              interpolation="nearest", aspect="equal")
    ax.axvline(ref, color="black", lw=1.1, ls=":", label="Ref A")
    ax.set_xlim(float(xs[0]), ref + 3.5)
    ax.set_ylim(float(zs[0]) - 0.5, float(zs[-1]) + 0.5)
    ax.set_xlabel("x (mm)")
    ax.set_ylabel("z (mm)")
    ax.set_title(title, fontsize=10)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plans-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report_path = args.output / "spatial_render_metrics.json"
    report = {"status": "running", "representation": "spatial-v2"}
    try:
        sys.path.insert(0, str(ROOT))
        import repo_paths
        repo_paths.add()
        import freeform as fr
        import layout_genes as LG
        import layout_render as LR
        import nose_spatial as nsp
        import trimesh

        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Patch

        plan_files = sorted(args.plans_dir.glob("*_plan.json"))
        if not plan_files:
            raise ValueError(f"no feasible *_plan.json files found in {args.plans_dir}")

        ordered = []
        by_name = {}
        for path in plan_files:
            name = path.name[:-len("_plan.json")]
            plan = json.loads(path.read_text())
            if not nsp.is_spatial(plan) or not plan.get("feasible"):
                continue
            by_name[name] = plan
            ordered.append(name)
        if not ordered:
            raise ValueError("no feasible spatial-v2 plans to render")
        if "baseline" in ordered:
            ordered.remove("baseline")
            ordered.insert(0, "baseline")

        decoded = LG.decode(SHORT)
        ff = fr.Freeform.from_dict(decoded["freeform"])
        LR.COLOURS.update({"body": FOAM, "nose": ABS})

        legend = [
            Patch(facecolor=FOAM, edgecolor="#888888", lw=0.4, label="Foam (ahead of Ref A)"),
            Patch(facecolor=ABS, edgecolor="#888888", lw=0.4, label="Printed ABS (spatial load path / contacts)"),
            Patch(facecolor="#D5C58A", edgecolor="#888888", lw=0.4, label="Fixed body foam (behind Ref A)"),
        ]

        # 1. Primary spatial-v2 nose cone hero figure (baseline, or first feasible)
        hero_name = ordered[0]
        hero_plan = by_name[hero_name]
        base_m, _print_m, mesh_report = nsp.material_meshes(ff, hero_plan)
        drawn_m = nsp.drawn_manifold(ff, hero_plan)
        foam_m = drawn_m - base_m
        abs_tm = _manifold_to_trimesh(base_m, trimesh)
        foam_tm = _manifold_to_trimesh(foam_m, trimesh)
        meshes = {"body": foam_tm, "nose": abs_tm}

        ref = float(hero_plan["ref_a_mm"])
        X, Y, Z = np.eye(3)
        iso = np.array([[0.80, -0.60, 0.0], [0.26, 0.35, 0.90], [-0.54, -0.72, 0.44]])
        iso /= np.linalg.norm(iso, axis=1)[:, None]
        side = np.array([X, Z, -Y])
        top = np.array([X, -Y, Z])

        LR.PX = 0.12
        clip_ext = lambda p: p[:, 0] <= ref + 3.5
        clip_cut = lambda p: (p[:, 0] <= ref + 3.5) & (p[:, 1] <= 0.05)

        fig = plt.figure(figsize=(18, 10))
        ax1 = fig.add_subplot(2, 2, 1)
        im, ext = _shade_meshes(meshes, iso, LR, n_per_mm2=14, clip=clip_ext)
        ax1.imshow(im, extent=ext); ax1.set_title(f"Isometric external ({hero_name})"); ax1.axis("off")

        ax2 = fig.add_subplot(2, 2, 2)
        im, ext = _shade_meshes(meshes, top, LR, n_per_mm2=14, clip=clip_ext)
        ax2.imshow(im, extent=ext); ax2.set_title(f"Top external ({hero_name})"); ax2.axis("off")

        ax3 = fig.add_subplot(2, 2, 3)
        im, ext = _shade_meshes(meshes, side, LR, n_per_mm2=16, clip=clip_cut)
        ax3.imshow(im, extent=ext); ax3.set_title("Side cutaway (y <= 0, real mesh)"); ax3.axis("off")

        ax4 = fig.add_subplot(2, 2, 4)
        hm = hero_plan["metrics"]
        _draw_centre_slice(
            ax4, hero_plan, nsp,
            f"Centre-plane (y=0) | ABS {hm['abs_volume_mm3']:.0f} mm3 | "
            f"foam {hm['foam_volume_mm3']:.0f} mm3")

        fig.suptitle(
            f"Spatial-v2 Nose Cone ({hero_name}) — SHORT body, face-connected foam & ABS",
            fontsize=15)
        fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
        fig.tight_layout(rect=(0, 0.05, 1, 0.94))
        views_png = args.output / "spatial_nose_views.png"
        fig.savefig(views_png, dpi=160, facecolor="white")
        plt.close(fig)

        # 2. Evolution comparison grid across all feasible material-gene variants
        ref_abs = float(by_name[hero_name]["metrics"]["abs_volume_mm3"])
        n = len(ordered)
        cols = 2
        rows = (n + cols - 1) // cols
        fig, axes = plt.subplots(rows, cols, figsize=(14, 4.2 * rows), squeeze=False)
        for idx, name in enumerate(ordered):
            ax = axes[idx // cols][idx % cols]
            plan = by_name[name]
            m = plan["metrics"]
            d_abs = float(m["abs_volume_mm3"]) - ref_abs
            sign = "+" if d_abs >= 0 else ""
            title = (f"{name}\n"
                     f"ABS {m['abs_volume_mm3']:.0f} mm3 ({sign}{d_abs:.0f}) | "
                     f"foam {m['foam_volume_mm3']:.0f} mm3 | "
                     f"foam_run {m['foam_run_length_mm']:.2f} mm")
            _draw_centre_slice(ax, plan, nsp, title)
        for idx in range(n, rows * cols):
            axes[idx // cols][idx % cols].axis("off")
        fig.suptitle(
            "Spatial-v2 Evolution Material-Gene Comparison (identical outer shape)",
            fontsize=15)
        fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
        fig.tight_layout(rect=(0, 0.04, 1, 0.94))
        evo_png = args.output / "spatial_nose_evolution.png"
        fig.savefig(evo_png, dpi=160, facecolor="white")
        plt.close(fig)

        report.update(
            status="ok",
            hero=hero_name,
            rendered_plans=ordered,
            hero_mesh=mesh_report,
            hero_volumes_mm3={
                "abs": float(hero_plan["metrics"]["abs_volume_mm3"]),
                "foam": float(hero_plan["metrics"]["foam_volume_mm3"]),
                "abs_mesh": float(abs_tm.volume),
                "foam_mesh": float(foam_tm.volume),
            },
            images=[views_png.name, evo_png.name],
        )
    except Exception as exc:
        report.update(status="error", error=f"{type(exc).__name__}: {exc}",
                      traceback=traceback.format_exc())
        report_path.write_text(json.dumps(report, indent=2, default=float))
        raise
    report_path.write_text(json.dumps(report, indent=2, default=float, allow_nan=False))
    print("SPATIAL_RENDER_SUMMARY " + json.dumps(report, default=float))


if __name__ == "__main__":
    main()
