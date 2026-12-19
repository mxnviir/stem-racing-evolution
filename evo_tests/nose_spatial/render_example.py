#!/usr/bin/env python3
"""Rebuild and render a recorded legacy car with distinct foam/ABS materials.

This is deliberately a version-1 example, not evidence that the spatial-v2
planner is feasible.  Every displayed surface comes from the rebuilt STL files.
"""
import argparse
import json
from pathlib import Path
import sys
import traceback

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = ROOT / "carhybrid/results/bo_1/bo_B015_k3/rec.json"
FOAM = "#E7D8A0"
ABS = "#E64A19"


def full_mesh_metrics(mesh):
    return {
        "vertices": int(len(mesh.vertices)),
        "faces": int(len(mesh.faces)),
        "volume_mm3": float(abs(mesh.volume)),
        "bounds_mm": np.asarray(mesh.bounds, dtype=float).tolist(),
    }


def colour_pixel_count(image, hex_colour):
    """Count lit pixels with the material's hue; shading changes brightness, not hue."""
    from matplotlib.colors import to_rgb
    rgb = np.asarray(image.convert("RGB"), dtype=float) / 255.0
    total = rgb.sum(axis=-1)
    unit = rgb / np.maximum(total[..., None], 1e-9)
    target = np.asarray(to_rgb(hex_colour), dtype=float)
    target = target / target.sum()
    distance = np.linalg.norm(unit - target, axis=-1)
    return int(np.count_nonzero((distance < 0.055) & (total > 0.30) & (rgb.max(axis=-1) > 0.20)))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    metrics_path = args.output / "render_metrics.json"
    report = {"status": "running", "source": str(SOURCE.relative_to(ROOT)),
              "representation": "legacy planar version 1; not a spatial-v2 feasibility pass"}
    try:
        sys.path.insert(0, str(ROOT))
        import repo_paths
        repo_paths.add()
        import layout_car as LC
        import layout_render as LR
        import trimesh

        recorded = json.loads(SOURCE.read_text())
        if not recorded.get("legal"):
            raise ValueError("the selected recorded example is not marked legal")
        decoded = recorded["decoded"]
        car_dir = args.output / "rebuilt_car"
        rebuilt = LC.build(
            np.asarray(recorded["genes"], dtype=float), car_dir,
            freeform=decoded["freeform"], fwing=decoded["fwing"],
            rwing=decoded["rwing"], support=decoded.get("support"),
            shape=recorded.get("shape") or None,
            nose_material=None, nose_version=1,
        )
        report.update(
            recorded_legal=True,
            current_rebuild_legal=bool(rebuilt.get("legal")),
            current_rebuild_failed=rebuilt.get("failed", []),
            current_rebuild_why=rebuilt.get("why"),
            build_seconds=rebuilt.get("build_s"),
        )
        for key in ("W", "rear", "x_front"):
            if abs(float(rebuilt["layout"][key]) - float(recorded["layout"][key])) > 1e-6:
                raise ValueError(f"rebuild changed recorded layout field {key}")

        plan_path = car_dir / "nose_split.json"
        plan = json.loads(plan_path.read_text())
        if plan.get("version") != 1:
            raise ValueError("the legacy example renderer requires an explicit version-1 plan")
        report["nose_plan"] = {k: plan.get(k) for k in (
            "version", "ref_a_mm", "x_cut_mm", "foam_len_mm", "decided_by", "foam_nose_drawn_cm3")}

        LR.COLOURS.update({
            "body": FOAM, "nose": ABS, "wheelF": "#25292D", "wheelR": "#25292D",
            "fwing": "#2B6CB0", "rwing": "#2B6CB0", "supports": "#7A8691",
            "halo": "#A33A32", "tethers": "#6B8E23",
        })
        meshes = LR.load(car_dir)
        for name in ("body", "nose"):
            if name not in meshes or not len(meshes[name].faces):
                raise ValueError(f"rebuilt car has no {name} mesh")
        report["meshes"] = {name: full_mesh_metrics(meshes[name]) for name in ("body", "nose")}
        report["colours"] = {"foam_body": FOAM, "abs_nose": ABS}

        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.patches import Patch
        X, Y, Z = np.eye(3)
        iso = np.array([[0.80, -0.60, 0.0], [0.26, 0.35, 0.90], [-0.54, -0.72, 0.44]])
        iso /= np.linalg.norm(iso, axis=1)[:, None]
        legend = [Patch(facecolor=FOAM, label="Foam body / foam nose"),
                  Patch(facecolor=ABS, label="Printed ABS nose")]
        status = "recorded legal; current rebuild " + ("legal" if rebuilt.get("legal") else "has failed checks")

        LR.PX = 0.25
        fig = plt.figure(figsize=(19, 6.5))
        for i, (name, rotation) in enumerate((
                ("Isometric", iso), ("Side", np.array([X, Z, -Y])),
                ("Top", np.array([X, -Y, Z])))):
            image, extent = LR.shaded(meshes, rotation, n_per_mm2=12)
            ax = fig.add_subplot(1, 3, i + 1)
            ax.imshow(image, extent=extent)
            ax.set_title(name)
            ax.axis("off")
        fig.suptitle("Example car: distinct foam and ABS nose materials\n"
                     "LEGACY v1 recorded design — " + status, fontsize=15)
        fig.legend(handles=legend, loc="lower center", ncol=2, frameon=False)
        fig.tight_layout(rect=(0, 0.07, 1, 0.90))
        car_png = args.output / "example_car.png"
        fig.savefig(car_png, dpi=150, facecolor="white")
        plt.close(fig)

        ref = float(plan["ref_a_mm"])
        x_cut = float(plan["x_cut_mm"])
        tip = min(float(meshes["body"].bounds[0, 0]), float(meshes["nose"].bounds[0, 0]))
        LR.PX = 0.12
        fig = plt.figure(figsize=(18, 6.2))
        clip_nose = lambda p: p[:, 0] <= ref + 7.0
        image, extent = LR.shaded(meshes, iso, n_per_mm2=16, clip=clip_nose)
        ax = fig.add_subplot(1, 3, 1)
        ax.imshow(image, extent=extent); ax.set_title("Nose and front wing: external"); ax.axis("off")

        clip_cutaway = lambda p: (p[:, 0] <= ref + 7.0) & (p[:, 1] <= 0.05)
        image, extent = LR.shaded(meshes, np.array([X, Z, -Y]), n_per_mm2=16, clip=clip_cutaway)
        ax = fig.add_subplot(1, 3, 2)
        ax.imshow(image, extent=extent); ax.set_title("Side with near half removed"); ax.axis("off")

        ax = fig.add_subplot(1, 3, 3)
        LR.section(ax, meshes, [0, 0.05, 0], [0, 1, 0], X, Z,
                   "Centre-plane material cut")
        ax.set_xlim(tip - 2.0, ref + 7.0)
        ax.set_ylim(0.0, 30.0)
        ax.axvline(x_cut, color=ABS, lw=1.4, ls="--", label="ABS / foam boundary")
        ax.axvline(ref, color="black", lw=1.0, ls=":", label="Ref A")
        ax.legend(fontsize=8, loc="upper right")
        fig.suptitle("Nose material cutaway — LEGACY v1 planar split, not spatial v2", fontsize=15)
        fig.legend(handles=legend, loc="lower center", ncol=2, frameon=False)
        fig.tight_layout(rect=(0, 0.07, 1, 0.90))
        nose_png = args.output / "nose_materials.png"
        fig.savefig(nose_png, dpi=170, facecolor="white")
        plt.close(fig)

        from PIL import Image
        images = [Image.open(car_png), Image.open(nose_png)]
        foam_pixels = sum(colour_pixel_count(im, FOAM) for im in images)
        abs_pixels = sum(colour_pixel_count(im, ABS) for im in images)
        report.update(
            images=[car_png.name, nose_png.name],
            foam_colour_pixels=foam_pixels,
            abs_colour_pixels=abs_pixels,
        )
        report["render_checks"] = {
            "actual_body_mesh": len(meshes["body"].faces) > 0,
            "actual_abs_mesh": len(meshes["nose"].faces) > 0,
            "both_colours_visible": foam_pixels > 200 and abs_pixels > 200,
            "legacy_label_present": True,
        }
        if not all(report["render_checks"].values()):
            raise ValueError("render verification failed: " + json.dumps(report["render_checks"]))
        report["status"] = "ok"
    except Exception as exc:
        report.update(status="error", error=f"{type(exc).__name__}: {exc}",
                      traceback=traceback.format_exc())
        metrics_path.write_text(json.dumps(report, indent=2, default=float))
        raise
    metrics_path.write_text(json.dumps(report, indent=2, default=float, allow_nan=False))
    print("RENDER_SUMMARY " + json.dumps(report, default=float))


if __name__ == "__main__":
    main()
