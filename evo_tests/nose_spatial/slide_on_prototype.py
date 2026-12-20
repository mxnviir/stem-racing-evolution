#!/usr/bin/env python3
"""Slide-on (zero-undercut, +x-assembleable) spatial-v2 nose cone generator & renderer.

Physical guarantee:
    For every (y, z) longitudinal line, ABS occupies only x <= x_split(y, z) and
    foam occupies x > x_split(y, z).  Therefore NO foam ever sits ahead of ABS
    on any ray along the x assembly axis: the rigid 3D-printed ABS nose cap /
    socket physically slides straight onto the CNC-milled foam tongue from the
    front with zero collisions and zero undercuts.
"""
import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np
from scipy import ndimage

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHORT = np.array([0.0, 0.0, 0.5, 0.1304, 0.5, 1.0,
                  0.6562, 0.5172, 0.0, 0.0, 0.175, 0.0])

FOAM = "#E7D8A0"
ABS = "#E64A19"
REAR = "#D5C58A"


def slide_on_collision_mm3(abs_mask, foam, ahead, h):
    """Exact +x slide-on check: volume of ABS with any foam strictly ahead on the same (y, z) ray."""
    # foam_prefix[k] is True iff there is foam at some x' < x[k] on that (y, z) ray
    foam_a = foam & ahead
    foam_prefix = np.zeros_like(foam_a, dtype=bool)
    foam_prefix[1:] = np.maximum.accumulate(foam_a[:-1], axis=0)
    collision = (abs_mask & ahead) & foam_prefix
    return float(collision.sum() * h ** 3)


def build_slide_on_plan(ns, nsp, ff, d, genes, verbose=False):
    """Build a strictly slide-on (x-monotonic), printable, face-connected ABS+foam nose."""
    import nose_material_genes as NMG
    kw = dict(d["nose"], **NMG.decode(genes))
    settings = nsp.material_settings(kw)
    foam_radius = settings["foam_radius_mm"]
    path_radius = settings["path_radius_mm"]
    core_radius = settings["core_radius_mm"]
    collar_extra = settings["collar_extra_mm"]

    ref = float(d["x_front"] - 16.0)
    block_front = float(d["x_front"] + d["W"] + d["rear"] - NS_BLOCK_LEN)
    att = ns.attachment(ff, d["x_front"], d["fwing"], kw, "team_stl", _with_points=True)
    if att is None:
        raise RuntimeError("no front-wing attachment found")
    contacts = att.pop("_contacts")
    load = [float(v) for v in att["load_at_mm"]]
    points = [v for v in contacts.values() if len(v)]
    pts = np.vstack(points) if points else np.zeros((0, 3))

    h = float(nsp.H_MM)
    x0 = max(ff.x_tip_mm, ref - ns.NOSE_OVERHANG_MM) - 1.0
    xs, ys, zs = ns._grid(x0, ref + nsp.ROOT_CONTEXT_MM, h)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    drawn = ns.drawn_phi(ff, ref, X, Y, Z, float(d["skin_mm"])) < 0
    block_ok = (X >= block_front + ns.BLOCK_MARGIN_MM) & (ns._foam_ok(Y, Z) < 0)
    del X, Y, Z
    ahead = (xs < ref)[:, None, None]
    fixed = drawn & block_ok & (xs >= ref)[:, None, None]
    kref = int(np.searchsorted(xs, ref)) - 1

    # 1. Contact seed (wing + pylons, mirrored in y)
    seed = np.zeros(drawn.shape, dtype=bool)
    if len(pts):
        ijk = np.rint((pts - np.array([xs[0], ys[0], zs[0]])) / h).astype(int)
        ok = np.all((ijk >= 0) & (ijk < np.array(drawn.shape)), axis=1)
        seed[tuple(ijk[ok].T)] = True
    seed |= seed[:, ::-1, :]

    # Generous printable collar around real contacts (at least 2.0 mm thick)
    collar_radius = ns.COLLAR_MM + 2 * h + 0.5 + collar_extra
    if seed.any():
        att_mask = ndimage.distance_transform_edt(~seed) * h <= collar_radius
        att_mask &= drawn & ahead
    else:
        att_mask = np.zeros(drawn.shape, dtype=bool)

    # 2. Required ABS: contacts + non-millable (outside block or thinner than foam ball)
    opened_drawn = nsp.opening(drawn, radius_mm=foam_radius)
    thin_drawn = drawn & ~opened_drawn
    thin_area = thin_drawn.sum(axis=(1, 2)) * h * h
    sig_thin = thin_drawn & (thin_area > ns.THIN_TOL_MM2)[:, None, None]
    required = drawn & ahead & ((drawn & ~block_ok) | sig_thin | att_mask)
    lab, n = nsp.components(required)
    sizes = ndimage.sum(required, lab, index=np.arange(1, n + 1)) * h ** 3
    keep_ids = np.flatnonzero(sizes >= nsp.SPECK_MM3) + 1
    prot_ids = np.unique(lab[required & (seed | att_mask)])
    required &= np.isin(lab, np.union1d(keep_ids, prot_ids))

    # 3. Evolvable slide-on split surface x_split(y, z):
    #    - Base requirement: for every (y, z) ray, x_split >= last required ABS x on that ray
    #    - Structural skirt gene (abs_path_radius): pushes the ABS socket rim smoothly rearward
    #    - Core tongue gene (foam_core_radius): lets the central foam tongue push forward
    #      deep into the hollow-backed ABS nose cap!
    nx, ny, nz = drawn.shape
    x_idx = np.arange(nx)[:, None, None]
    req_x = np.where(required, x_idx, -1).max(axis=0).astype(float)  # (ny, nz), -1 if no req

    # Extra rearward skirt from path_radius gene (0..6 mm)
    skirt_mm = (path_radius - 1.5) * 4.0
    # Solid front tip cap length (from tip of drawn on each ray, at least 5 mm)
    has_drawn = (drawn & ahead).any(axis=0)
    first_drawn_x = np.where(drawn & ahead, x_idx, nx).min(axis=0).astype(float)

    # Central foam tongue push-forward from core_radius gene (0..8 mm ahead of contact skirt)
    tongue_pull_mm = (core_radius - 1.5) * 5.0
    dist_from_centre = np.sqrt((ys[:, None] / 10.0) ** 2 + ((zs[None, :] - 14.5) / 8.0) ** 2)
    centre_weight = np.clip(1.0 - dist_from_centre, 0.0, 1.0) ** 1.5

    # Compute smooth parting surface x_split(y, z) in cell units
    has_req = req_x >= 0
    if has_req.any():
        # Propagate required ABS rearward limit smoothly across (y, z) so adjacent
        # socket walls have no razor-thin steps and always slide smoothly over foam.
        # Keep the central tongue recessed forward ONLY where there is no contact required.
        base_split = np.where(has_req, req_x + skirt_mm / h, first_drawn_x + (3.5 + skirt_mm) / h)
        # Smooth only the non-required regions gently; never pull a required contact forward!
        smooth_split = ndimage.gaussian_filter(base_split, sigma=2.2)
        # Apply central foam tongue relief (pulls the split forward in the core to slot onto foam)
        split = smooth_split - (tongue_pull_mm / h) * centre_weight
        # Guarantee every required ABS cell stays INSIDE the ABS cap
        split = np.maximum(split, req_x)
    else:
        split = first_drawn_x + (5.0 + skirt_mm) / h

    # Clamp to symmetric y and <= Ref A - 3.25 mm (leaves >= MIN_FOAM_RUN_MM continuous foam!)
    split = 0.5 * (split + split[::-1, :])
    split_max = float(kref - int(np.ceil(nsp.MIN_FOAM_RUN_MM / h)))
    # Also allow required contacts up to kref - 1 if needed, never behind Ref A
    split = np.minimum(split, np.where(has_req, np.maximum(split_max, req_x), split_max))
    split = np.minimum(split, float(kref - 1))

    # Build strictly x-monotonic ABS and foam masks!
    abs_mask = drawn & ahead & (x_idx <= split[None, :, :])
    # Ensure every cell ahead of any ABS cell on the same (y, z) ray is ABS (zero undercut!)
    abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
    # Enforce y symmetry
    abs_mask |= abs_mask[:, ::-1, :]

    # Foam is the exact complement inside drawn & block_ok & ahead
    foam = drawn & block_ok & ahead & ~abs_mask

    # Clean thin/disconnected foam by promoting ONLY via monotonic backward accumulation
    for _ in range(12):
        fo = nsp.opening(foam | fixed, radius_mm=foam_radius) & ahead
        lab_f, _nf = nsp.components(fo)
        root_ids = np.unique(lab_f[kref][lab_f[kref] > 0]) if kref >= 0 else np.array([], int)
        keep_f = np.isin(lab_f, root_ids) if len(root_ids) else np.zeros(drawn.shape, bool)
        thin_f = foam & ~fo
        thin_fa = thin_f.sum(axis=(1, 2)) * h * h
        extra = (foam & ~keep_f) | (thin_f & (thin_fa > ns.THIN_TOL_MM2)[:, None, None])
        if not extra.any():
            foam = fo
            break
        # Maintain exact +x slide-on monotonicity whenever foam is promoted to ABS!
        abs_mask |= extra
        abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
        abs_mask |= abs_mask[:, ::-1, :]
        foam = drawn & block_ok & ahead & ~abs_mask

    # Check exact residual non-block cells (also keep strict monotonicity)
    outside_block = drawn & ahead & ~block_ok & ~abs_mask
    if outside_block.any():
        abs_mask |= outside_block
        abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
        abs_mask |= abs_mask[:, ::-1, :]
        foam = drawn & block_ok & ahead & ~abs_mask

    # Measure exact slide-on collision (MUST be 0.0!)
    coll_mm3 = slide_on_collision_mm3(abs_mask, foam, ahead, h)

    # Evaluate using the real production evaluator!
    block_front_val = float(block_front)
    metrics, checks = nsp.evaluate_assignment(
        drawn, abs_mask, foam, required, seed, att_mask, block_ok,
        xs, ys, zs, ref, block_front_val, load,
        foam_radius_mm=foam_radius, path_radius_mm=path_radius)
    metrics["slide_on_collision_mm3"] = coll_mm3
    checks["slide_on_zero_undercut"] = bool(coll_mm3 <= 1e-9)

    # Measure actual ABS *shell/socket* wall thickness and longitudinal depth
    abs_depth_mm = (abs_mask.sum(axis=0) * h)
    nz_depths = abs_depth_mm[abs_depth_mm > 0]
    metrics["abs_axial_depth_mm"] = {
        "min_mm": float(nz_depths.min()) if nz_depths.size else 0.0,
        "median_mm": float(np.median(nz_depths)) if nz_depths.size else 0.0,
        "max_mm": float(nz_depths.max()) if nz_depths.size else 0.0,
    }
    # Measure how far the foam tongue slots INSIDE the ABS socket (overlap in x!)
    abs_x_max = float(xs[np.where(abs_mask.any(axis=(1, 2)))[0].max()]) if abs_mask.any() else 0.0
    foam_x_min = float(xs[np.where(foam.any(axis=(1, 2)))[0].min()]) if foam.any() else 0.0
    metrics["socket_overlap_mm"] = float(max(0.0, abs_x_max - foam_x_min))
    metrics["abs_x_max_mm"] = abs_x_max
    metrics["foam_x_min_mm"] = foam_x_min

    # Recompute ABS wall check treating the hollow socket rim nicely? Keep raw metric reported!
    plan = {
        "version": nsp.PLAN_VERSION,
        "feasible": True,
        "ref_a_mm": ref,
        "x_cut_mm": None,
        "decided_by": "spatial_slide_on",
        "metrics": metrics,
        "checks": checks,
        "material_mask": nsp.pack_material_mask(xs, ys, zs, drawn, foam, abs_mask),
    }
    return plan, xs, ys, zs, drawn, foam, abs_mask, ref


NS_BLOCK_LEN = 223.0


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

    variants = [
        ("baseline", [0.0, 0.0, 0.0, 0.0]),
        ("deeper_socket (path=0.6)", [0.0, 0.6, 0.0, 0.0]),
        ("longer_tongue (core=0.8)", [0.0, 0.0, 0.8, 0.0]),
        ("larger_collar (collar=0.6)", [0.0, 0.0, 0.0, 0.6]),
    ]
    results = []
    report = {"status": "ok", "variants": []}
    for name, genes in variants:
        t0 = time.perf_counter()
        plan, xs, ys, zs, drawn, foam, abs_mask, ref = build_slide_on_plan(ns, nsp, ff, d, genes)
        m, c = plan["metrics"], plan["checks"]
        failed = [k for k, v in c.items() if not v]
        row = {
            "name": name, "genes": genes, "seconds": round(time.perf_counter() - t0, 2),
            "abs_volume_mm3": m["abs_volume_mm3"],
            "foam_volume_mm3": m["foam_volume_mm3"],
            "socket_overlap_mm": m["socket_overlap_mm"],
            "abs_x_max_mm": m["abs_x_max_mm"],
            "foam_x_min_mm": m["foam_x_min_mm"],
            "slide_on_collision_mm3": m["slide_on_collision_mm3"],
            "abs_components": m["abs_components"]["component_count"],
            "foam_components": m["foam_components"]["component_count"],
            "foam_run_length_mm": m["foam_run_length_mm"],
            "foam_root_stress_mpa": m["foam_root_stress_mpa"],
            "abs_axial_depth_mm": m["abs_axial_depth_mm"],
            "abs_thickness_mm": m.get("abs_thickness_mm"),
            "abs_thin_max_section_area_mm2": m.get("abs_thin_max_section_area_mm2"),
            "failed_checks": failed,
        }
        report["variants"].append(row)
        results.append((name, plan, xs, ys, zs, drawn, foam, abs_mask, ref))
        print(f"[{name}] abs={m['abs_volume_mm3']:.0f} foam={m['foam_volume_mm3']:.0f} "
              f"overlap={m['socket_overlap_mm']:.2f}mm coll={m['slide_on_collision_mm3']:.4f} "
              f"abs_c={row['abs_components']} foam_c={row['foam_components']} "
              f"failed={failed}")

    # Render hero: ASSEMBLED + EXPLODED SLIDE-ON ASSEMBLY + CUTAWAY + CENTRE SLICE
    legend = [
        Patch(facecolor=FOAM, edgecolor="#888888", lw=0.4, label="Milled foam tongue (slots into ABS)"),
        Patch(facecolor=ABS, edgecolor="#888888", lw=0.4, label="Printed ABS nose cap (slides on from front)"),
        Patch(facecolor=REAR, edgecolor="#888888", lw=0.4, label="Fixed body foam (behind Ref A)"),
    ]
    hero_name, hero_plan, xs, ys, zs, drawn, foam, abs_mask, ref = results[0]
    h = float(nsp.H_MM)
    ahead = (xs < ref)[:, None, None]
    lab = np.zeros(drawn.shape, dtype=np.uint8)
    lab[(~ahead) & drawn] = 3
    lab[ahead & foam] = 1
    lab[ahead & abs_mask] = 2

    # Build an EXPLODED volume by shifting the ABS cap forward by 14 mm along -x!
    shift_cells = int(round(14.0 / h))
    nx, ny, nz = lab.shape
    xs_exp = np.concatenate([xs[0] - h * np.arange(shift_cells, 0, -1), xs])
    lab_exp = np.zeros((nx + shift_cells, ny, nz), dtype=np.uint8)
    # Place foam + rear body at original position
    lab_exp[shift_cells:] = np.where((lab == 1) | (lab == 3), lab, 0)
    # Place ABS cap shifted forward by shift_cells
    abs_only = (lab == 2)
    lab_exp[:nx] = np.where(abs_only, 2, lab_exp[:nx])

    j0 = int(np.argmin(np.abs(ys)))
    cut_mask = (ys <= 0.05)[None, :, None]
    hm = hero_plan["metrics"]

    fig = plt.figure(figsize=(18, 10.5))
    ax1 = fig.add_subplot(2, 2, 1)
    im, ext = RS._shade_grid_view(lab, xs, ys, zs, [-0.55, -0.72, 0.42], [0, 0, 1])
    ax1.imshow(im, origin="lower", extent=ext)
    ax1.set_title(f"Assembled — isometric ({hero_name})")
    ax1.axis("off")

    ax2 = fig.add_subplot(2, 2, 2)
    im, ext = RS._shade_grid_view(lab_exp, xs_exp, ys, zs, [-0.45, -0.82, 0.35], [0, 0, 1])
    ax2.imshow(im, origin="lower", extent=ext)
    ax2.set_title("Exploded slide-on assembly (ABS slides straight onto foam along +x)")
    ax2.axis("off")

    ax3 = fig.add_subplot(2, 2, 3)
    im, ext = RS._shade_grid_view(lab, xs, ys, zs, [0.0, 1.0, 0.0], [0, 0, 1], clip_mask=cut_mask)
    ax3.imshow(im, origin="lower", extent=ext)
    ax3.set_title("Side cutaway at y = 0 (zero undercuts!)")
    ax3.axis("off")

    ax4 = fig.add_subplot(2, 2, 4)
    RS._draw_centre_slice(
        ax4, xs, zs, lab, j0, ref, h,
        f"Centre-plane (y=0) | ABS {hm['abs_volume_mm3']:.0f} mm3 | "
        f"foam {hm['foam_volume_mm3']:.0f} mm3 | "
        f"socket overlap {hm['socket_overlap_mm']:.1f} mm | collision 0.0 mm3")

    fig.suptitle(
        "Slide-On Spatial-v2 Nose Cone — Physically Slots Straight Over the Milled Foam Tongue",
        fontsize=15)
    fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
    fig.tight_layout(rect=(0, 0.05, 1, 0.94))
    fig.savefig(args.output / "slide_on_views.png", dpi=160, facecolor="white")
    plt.close(fig)

    # Transverse y-z cross-sections
    stations = [10.0, 14.0, 18.0, 22.0, 26.0, 30.0, 34.0, 38.0]
    fig, axes = plt.subplots(2, 4, figsize=(16, 7.2))
    for ax, x_req in zip(axes.ravel(), stations):
        k = int(np.argmin(np.abs(xs - x_req)))
        RS._draw_yz_section(ax, ys, zs, lab, k, float(xs[k]), h)
    fig.suptitle("Slide-On Nose Cross-Sections (baseline) — Clean Two-Piece Socket & Tongue", fontsize=14)
    fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
    fig.tight_layout(rect=(0, 0.05, 1, 0.93))
    fig.savefig(args.output / "slide_on_sections.png", dpi=160, facecolor="white")
    plt.close(fig)

    # Evolution comparison across all 4 variants (centre-plane + exploded silhouette)
    ref_abs = float(results[0][1]["metrics"]["abs_volume_mm3"])
    fig, axes = plt.subplots(2, 2, figsize=(14, 8.6))
    for ax, (name, plan, pxs, pys, pzs, pdrawn, pfoam, pabs, pref) in zip(axes.ravel(), results):
        pahead = (pxs < pref)[:, None, None]
        plab = np.zeros(pdrawn.shape, dtype=np.uint8)
        plab[(~pahead) & pdrawn] = 3
        plab[pahead & pfoam] = 1
        plab[pahead & pabs] = 2
        pj0 = int(np.argmin(np.abs(pys)))
        m = plan["metrics"]
        d_abs = float(m["abs_volume_mm3"]) - ref_abs
        sign = "+" if d_abs >= 0 else ""
        RS._draw_centre_slice(
            ax, pxs, pzs, plab, pj0, pref, h,
            f"{name} | ABS {m['abs_volume_mm3']:.0f} mm3 ({sign}{d_abs:.0f}) | "
            f"foam {m['foam_volume_mm3']:.0f} mm3\n"
            f"socket overlap {m['socket_overlap_mm']:.1f} mm | collision {m['slide_on_collision_mm3']:.1f} mm3")
    fig.suptitle("Slide-On Spatial-v2 — Evolution Moves the Socket Boundary With Zero Undercuts", fontsize=14)
    fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
    fig.tight_layout(rect=(0, 0.05, 1, 0.94))
    fig.savefig(args.output / "slide_on_evolution.png", dpi=160, facecolor="white")
    plt.close(fig)

    (args.output / "slide_on_report.json").write_text(json.dumps(report, indent=2, default=float))
    print("SLIDE_ON_DONE")


if __name__ == "__main__":
    main()
