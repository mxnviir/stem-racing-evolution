#!/usr/bin/env python3
"""Render verified spatial-v2 nose cones produced by material_motion.py.

Uses clean voxel-surface ray/height rendering (no point-cloud speckling) plus
centre-plane and transverse y-z cross-sections so the real solid thickness of
both printed ABS (#E64A19) and milled foam (#E7D8A0) is immediately legible.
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
REAR = "#D5C58A"


def _hex_rgb(h):
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], dtype=float) / 255.0


def _material_labels(plan, nsp):
    """0=air, 1=foam (ahead of Ref A), 2=ABS (ahead of Ref A), 3=fixed rear body."""
    xs, ys, zs, drawn, foam, abs_mask = nsp.decode_material_mask(plan)
    ref = float(plan["ref_a_mm"])
    ahead = (xs < ref)[:, None, None]
    lab = np.zeros(drawn.shape, dtype=np.uint8)
    lab[(~ahead) & drawn] = 3
    lab[ahead & foam] = 1
    lab[ahead & abs_mask] = 2
    return xs, ys, zs, lab, ref


def _shade_grid_view(lab, xs, ys, zs, direction, up, clip_mask=None, step_mm=0.22):
    """Crisp orthographic surface render of the 3D material label grid (zero speckling)."""
    from scipy import ndimage
    vol = lab if clip_mask is None else np.where(clip_mask, lab, 0).astype(np.uint8)
    solid = vol > 0
    if not solid.any():
        return np.ones((20, 20, 3)), [0, 1, 0, 1]

    # Build orthonormal camera basis: u (right), v (up), w (towards viewer)
    w = np.asarray(direction, dtype=float)
    w /= np.linalg.norm(w)
    u = np.cross(np.asarray(up, dtype=float), w)
    u /= np.linalg.norm(u)
    v = np.cross(w, u)

    h = float(xs[1] - xs[0])
    origin = np.array([xs[0], ys[0], zs[0]])
    # Bounding box corners in camera space
    corners = np.array([[x, y, z]
                        for x in (xs[0], xs[-1])
                        for y in (ys[0], ys[-1])
                        for z in (zs[0], zs[-1])])
    cu, cv, cw = corners @ u, corners @ v, corners @ w
    u_grid = np.arange(cu.min() - 1.0, cu.max() + 1.0, step_mm)
    v_grid = np.arange(cv.min() - 1.0, cv.max() + 1.0, step_mm)
    w_grid = np.arange(cw.max() + 1.0, cw.min() - 1.0, -h * 0.6)

    # First-hit march from front (max w) to back (min w)
    nu, nv = len(u_grid), len(v_grid)
    U, V = np.meshgrid(u_grid, v_grid, indexing="xy")  # (nv, nu)
    hit_lab = np.zeros((nv, nu), dtype=np.uint8)
    hit_pt = np.zeros((nv, nu, 3), dtype=float)
    hit_done = np.zeros((nv, nu), dtype=bool)
    base_xy = U[..., None] * u + V[..., None] * v
    shape = np.array(vol.shape)
    for w_val in w_grid:
        if hit_done.all():
            break
        pts = base_xy + w_val * w
        ijk = np.rint((pts - origin) / h).astype(int)
        inside = np.all((ijk >= 0) & (ijk < shape), axis=-1) & ~hit_done
        if not inside.any():
            continue
        ii, jj, kk = ijk[inside].T
        vals = vol[ii, jj, kk]
        got = vals > 0
        if not got.any():
            continue
        rows, cols = np.nonzero(inside)
        rows, cols = rows[got], cols[got]
        hit_lab[rows, cols] = vals[got]
        hit_pt[rows, cols] = pts[rows, cols]
        hit_done[rows, cols] = True

    # Smooth outward surface normals from Gaussian-filtered binary occupancy
    occ = ndimage.gaussian_filter(solid.astype(float), sigma=0.9)
    gx, gy, gz = np.gradient(occ, h)
    # Flip sign so normal points outward (towards air)
    nfield = np.stack([-gx, -gy, -gz], axis=-1)
    nrm = np.linalg.norm(nfield, axis=-1, keepdims=True)
    nfield /= np.maximum(nrm, 1e-6)

    img = np.ones((nv, nu, 3), dtype=float)
    palette = {1: _hex_rgb(FOAM), 2: _hex_rgb(ABS), 3: _hex_rgb(REAR)}
    light = (w * 0.72 + v * 0.55 + u * 0.42)
    light /= np.linalg.norm(light)
    if hit_done.any():
        hijk = np.clip(np.rint((hit_pt[hit_done] - origin) / h).astype(int), 0, shape - 1)
        normals = nfield[hijk[:, 0], hijk[:, 1], hijk[:, 2]]
        ndotl = np.clip(normals @ light, 0.0, 1.0)
        shade = 0.40 + 0.60 * ndotl
        # Subtle edge outline on cut plane where normal is mostly flat
        for code, colour in palette.items():
            sel = hit_lab[hit_done] == code
            if sel.any():
                rows, cols = np.nonzero(hit_done)
                img[rows[sel], cols[sel]] = np.clip(colour[None, :] * shade[sel, None], 0.0, 1.0)
    extent = [float(u_grid[0]), float(u_grid[-1]), float(v_grid[0]), float(v_grid[-1])]
    return img, extent


def _draw_centre_slice(ax, xs, zs, lab, j0, ref, h, title):
    from matplotlib.colors import ListedColormap
    img = lab[:, j0, :].T
    cmap = ListedColormap(["#FFFFFF", FOAM, ABS, REAR])
    extent = [float(xs[0] - h / 2), float(xs[-1] + h / 2),
              float(zs[0] - h / 2), float(zs[-1] + h / 2)]
    ax.imshow(img, origin="lower", extent=extent, cmap=cmap, vmin=0, vmax=3,
              interpolation="nearest", aspect="equal")
    ax.axvline(ref, color="black", lw=1.1, ls=":")
    ax.set_xlim(float(xs[0]), ref + 3.5)
    ax.set_ylim(float(zs[0]) - 0.5, float(zs[-1]) + 0.5)
    ax.set_xlabel("x (mm)")
    ax.set_ylabel("z (mm)")
    ax.set_title(title, fontsize=10)


def _draw_yz_section(ax, ys, zs, lab, k, x_mm, h):
    from matplotlib.colors import ListedColormap
    img = lab[k, :, :].T
    cmap = ListedColormap(["#FFFFFF", FOAM, ABS, REAR])
    extent = [float(ys[0] - h / 2), float(ys[-1] + h / 2),
              float(zs[0] - h / 2), float(zs[-1] + h / 2)]
    ax.imshow(img, origin="lower", extent=extent, cmap=cmap, vmin=0, vmax=3,
              interpolation="nearest", aspect="equal")
    ax.set_xlim(-14.5, 14.5)
    ax.set_ylim(3.0, 25.0)
    ax.set_xlabel("y (mm)", fontsize=8)
    ax.set_ylabel("z (mm)", fontsize=8)
    abs_a = float((lab[k] == 2).sum() * h * h)
    foam_a = float((lab[k] == 1).sum() * h * h)
    ax.set_title(f"x = {x_mm:.1f} mm\nABS {abs_a:.0f} | foam {foam_a:.0f} mm²", fontsize=9)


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
        import nose_spatial as nsp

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

        legend = [
            Patch(facecolor=FOAM, edgecolor="#888888", lw=0.4, label="Milled foam (ahead of Ref A)"),
            Patch(facecolor=ABS, edgecolor="#888888", lw=0.4, label="Printed ABS (solid printable insert)"),
            Patch(facecolor=REAR, edgecolor="#888888", lw=0.4, label="Fixed body foam (behind Ref A)"),
        ]

        # 1. Hero spatial-v2 nose cone views (crisp orthographic + cutaway + centre slice)
        hero_name = ordered[0]
        hero_plan = by_name[hero_name]
        base_m, _print_m, mesh_report = nsp.material_meshes(ff, hero_plan)
        del base_m, _print_m

        xs, ys, zs, lab, ref = _material_labels(hero_plan, nsp)
        j0 = int(np.argmin(np.abs(ys)))
        h = float(nsp.H_MM)
        cut_mask = (ys <= 0.05)[None, :, None]
        hm = hero_plan["metrics"]

        fig = plt.figure(figsize=(18, 10))
        ax1 = fig.add_subplot(2, 2, 1)
        im, ext = _shade_grid_view(lab, xs, ys, zs, [-0.55, -0.72, 0.42], [0, 0, 1])
        ax1.imshow(im, origin="lower", extent=ext); ax1.set_title(f"Isometric external ({hero_name})"); ax1.axis("off")

        ax2 = fig.add_subplot(2, 2, 2)
        im, ext = _shade_grid_view(lab, xs, ys, zs, [0.0, 0.0, 1.0], [0, 1, 0])
        ax2.imshow(im, origin="lower", extent=ext); ax2.set_title(f"Top external ({hero_name})"); ax2.axis("off")

        ax3 = fig.add_subplot(2, 2, 3)
        im, ext = _shade_grid_view(lab, xs, ys, zs, [0.0, 1.0, 0.0], [0, 0, 1], clip_mask=cut_mask)
        ax3.imshow(im, origin="lower", extent=ext); ax3.set_title("Side cutaway at y = 0 (solid surface)"); ax3.axis("off")

        ax4 = fig.add_subplot(2, 2, 4)
        _draw_centre_slice(
            ax4, xs, zs, lab, j0, ref, h,
            f"Centre-plane (y=0) | ABS {hm['abs_volume_mm3']:.0f} mm3 | "
            f"foam {hm['foam_volume_mm3']:.0f} mm3 | "
            f"min ABS wall {hm.get('abs_wall_min_mm', 0):.1f} mm")

        fig.suptitle(
            f"Spatial-v2 Nose Cone ({hero_name}) — Printable Solid ABS & Continuous Foam",
            fontsize=15)
        fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
        fig.tight_layout(rect=(0, 0.05, 1, 0.94))
        views_png = args.output / "spatial_nose_views.png"
        fig.savefig(views_png, dpi=160, facecolor="white")
        plt.close(fig)

        # 2. Transverse y-z cross-sections from tip to Ref A (shows actual ABS wall thickness!)
        stations = [8.0, 12.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0]
        fig, axes = plt.subplots(2, 4, figsize=(16, 7.2))
        for ax, x_req in zip(axes.ravel(), stations):
            k = int(np.argmin(np.abs(xs - x_req)))
            _draw_yz_section(ax, ys, zs, lab, k, float(xs[k]), h)
        fig.suptitle(
            f"Spatial-v2 Cross-Sections ({hero_name}) — Solid ABS & Foam Thickness Along Nose",
            fontsize=14)
        fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
        fig.tight_layout(rect=(0, 0.05, 1, 0.93))
        sec_png = args.output / "spatial_nose_sections.png"
        fig.savefig(sec_png, dpi=160, facecolor="white")
        plt.close(fig)

        # 3. Evolution comparison grid across all feasible material-gene variants
        ref_abs = float(by_name[hero_name]["metrics"]["abs_volume_mm3"])
        n = len(ordered)
        cols = 2
        rows = (n + cols - 1) // cols
        fig, axes = plt.subplots(rows, cols, figsize=(14, 4.2 * rows), squeeze=False)
        for idx, name in enumerate(ordered):
            ax = axes[idx // cols][idx % cols]
            plan = by_name[name]
            pxs, pys, pzs, plab, pref = _material_labels(plan, nsp)
            pj0 = int(np.argmin(np.abs(pys)))
            m = plan["metrics"]
            d_abs = float(m["abs_volume_mm3"]) - ref_abs
            sign = "+" if d_abs >= 0 else ""
            title = (f"{name}\n"
                     f"ABS {m['abs_volume_mm3']:.0f} mm3 ({sign}{d_abs:.0f}) | "
                     f"foam {m['foam_volume_mm3']:.0f} mm3 | "
                     f"thin ABS {m.get('abs_thin_max_section_area_mm2', 0):.2f} mm2")
            _draw_centre_slice(ax, pxs, pzs, plab, pj0, pref, h, title)
        for idx in range(n, rows * cols):
            axes[idx // cols][idx % cols].axis("off")
        fig.suptitle(
            "Spatial-v2 Evolution Material-Gene Comparison (identical outer shape, >= 2 mm ABS wall)",
            fontsize=14)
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
            hero_abs_wall_min_mm=float(hm.get("abs_wall_min_mm", 0.0)),
            hero_abs_thin_max_section_area_mm2=float(hm.get("abs_thin_max_section_area_mm2", 0.0)),
            hero_volumes_mm3={
                "abs": float(hm["abs_volume_mm3"]),
                "foam": float(hm["foam_volume_mm3"]),
            },
            images=[views_png.name, sec_png.name, evo_png.name],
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
