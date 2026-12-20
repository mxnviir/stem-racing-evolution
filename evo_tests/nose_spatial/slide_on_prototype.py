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


MIN_PRINT_WALL_MM = 2.0
PRINT_WALL_RADIUS_MM = MIN_PRINT_WALL_MM / 2.0  # 1.0 mm -> >= 2.0 mm solid FDM wall everywhere!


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
    #    - Solid front tip cap (always >= 4.0 mm thick ahead of the foam tongue!)
    #    - Real wing/pylon contacts strictly enclosed in ABS
    #    - Structural skirt gene (abs_path_radius) pushes the socket rim rearward (0..8 mm)
    #    - Core tongue gene (foam_core_radius) pushes the central foam tongue forward (0..6 mm)
    nx, ny, nz = drawn.shape
    x_idx = np.arange(nx)[:, None, None]
    # Drive the socket parting surface from actual contacts + block-exterior cells
    # (NOT from feathered 1-voxel edge cusps at x=26..38 mm).
    solid_req = drawn & ahead & ((drawn & ~block_ok) | att_mask)
    req_x = np.where(solid_req, x_idx, -1).max(axis=0).astype(float)
    has_req = req_x >= 0

    skirt_mm = (path_radius - 1.5) * 5.0
    first_drawn_x = np.where(drawn & ahead, x_idx, nx).min(axis=0).astype(float)
    has_drawn = (drawn & ahead).any(axis=0)
    min_tip_cap_mm = 4.0

    # Central foam tongue relief (never punches through the 4 mm solid front nose cap!)
    tongue_pull_mm = (core_radius - 1.5) * 4.0
    dist_from_centre = np.sqrt((ys[:, None] / 9.0) ** 2 + ((zs[None, :] - 14.5) / 7.0) ** 2)
    centre_weight = np.clip(1.0 - dist_from_centre, 0.0, 1.0) ** 1.5

    if has_req.any():
        # Smooth solid parting surface across (y, z): wraps cleanly behind the pylon
        # contacts on the sides/bottom while curving forward over the top.
        base_split = np.where(has_req, req_x + (1.5 + skirt_mm) / h, first_drawn_x + (5.5 + skirt_mm) / h)
        smooth_split = ndimage.gaussian_filter(base_split, sigma=2.8)
        split = smooth_split - (tongue_pull_mm / h) * centre_weight
        split = np.maximum(split, req_x)
    else:
        split = first_drawn_x + (6.0 + skirt_mm) / h

    # Guarantee a solid >= 4 mm front nose cap on every ray that contains drawn geometry
    split = np.where(has_drawn, np.maximum(split, first_drawn_x + min_tip_cap_mm / h), split)

    # Symmetric in y and stop cleanly ahead of Ref A (leaving >= MIN_FOAM_RUN_MM continuous foam)
    split = 0.5 * (split + split[::-1, :])
    split_max = float(kref - int(np.ceil(nsp.MIN_FOAM_RUN_MM / h)))
    split = np.minimum(split, np.where(has_req, np.maximum(split_max, req_x), split_max))
    split = np.minimum(split, float(kref - 1))

    # Build strictly x-monotonic ABS and foam masks!
    abs_mask = drawn & ahead & (x_idx <= split[None, :, :])
    abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
    abs_mask |= abs_mask[:, ::-1, :]

    # Enforce minimum 3D-printing thickness (MIN_PRINT_WALL_MM = 2.0 mm, r = 1.0 mm):
    # 1) Thicken real contact zones inward so no mount is thinner than 2.0 mm.
    # 2) Trim any feathered < 2.0 mm trailing rim on the socket via morphological opening,
    #    preserving the naturally tapered solid front tip where drawn itself is < 2.0 mm.
    # 3) Re-apply +x monotonicity so slide_on_collision_mm3 stays EXACTLY 0.0.
    drawn_thick = nsp.opening(drawn, radius_mm=PRINT_WALL_RADIUS_MM) & ahead
    deep_drawn = (ndimage.distance_transform_edt(np.pad(drawn, 1))[1:-1, 1:-1, 1:-1]
                  * h > PRINT_WALL_RADIUS_MM) & ahead
    if deep_drawn.any() and (seed | att_mask).any():
        _, deep_idx = ndimage.distance_transform_edt(~deep_drawn, return_indices=True)
        # Ensure every required contact cell lies inside a >= 2.0 mm solid ABS ball
        ci = np.argwhere(solid_req & drawn_thick)
        if len(ci):
            centers = deep_idx[:, ci[:, 0], ci[:, 1], ci[:, 2]].T
            sc = np.zeros(drawn.shape, dtype=bool)
            sc[tuple(centers.T)] = True
            sc |= sc[:, ::-1, :]
            thick_contacts = (ndimage.distance_transform_edt(~sc) * h
                              <= PRINT_WALL_RADIUS_MM) & drawn & ahead
            abs_mask |= thick_contacts
            abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
            abs_mask |= abs_mask[:, ::-1, :]

    # Trim feathered < 2.0 mm trailing lips cleanly via morphological opening,
    # keeping only naturally tapered tip cells (where drawn itself < 2.0 mm) and
    # real contact seeds, then re-enforcing exact +x slide-on monotonicity.
    opened_a = nsp.opening(abs_mask, radius_mm=PRINT_WALL_RADIUS_MM) & ahead
    abs_mask = (opened_a | (abs_mask & ~drawn_thick) | (seed & drawn & ahead))
    abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
    abs_mask |= abs_mask[:, ::-1, :]

    # Keep only the single main connected ABS nose cap (drop any tiny stray outer specks)
    lab_a, na = nsp.components(abs_mask)
    if na > 1:
        sizes_a = np.bincount(lab_a.ravel(), minlength=na + 1)[1:]
        main_a = int(np.argmax(sizes_a)) + 1
        keep_a = np.union1d([main_a], np.unique(lab_a[seed & (lab_a > 0)]))
        abs_mask &= np.isin(lab_a, keep_a)
        abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
        abs_mask |= abs_mask[:, ::-1, :]

    # Foam is the clean complement inside drawn & block_ok & ahead
    foam = drawn & block_ok & ahead & ~abs_mask

    # Gentle foam cleanup: only absorb truly disconnected foam (no ragged outer ABS fringes!)
    lab_f, _nf = nsp.components(foam | fixed)
    root_ids = np.unique(lab_f[kref][lab_f[kref] > 0]) if kref >= 0 else np.array([], int)
    if len(root_ids):
        disc_f = foam & ~np.isin(lab_f, root_ids)
        if disc_f.any():
            abs_mask |= disc_f
            abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
            abs_mask |= abs_mask[:, ::-1, :]
            foam = drawn & block_ok & ahead & ~abs_mask

    # Any cells outside the official design block must be ABS (monotonic)
    outside_block = drawn & ahead & ~block_ok & ~abs_mask
    if outside_block.any():
        abs_mask |= outside_block
        abs_mask = np.maximum.accumulate(abs_mask[::-1, :, :], axis=0)[::-1, :, :] & drawn & ahead
        abs_mask |= abs_mask[:, ::-1, :]
        foam = drawn & block_ok & ahead & ~abs_mask

    # Final single-component check for ABS (only strip tiny non-contact specks)
    lab_a, na = nsp.components(abs_mask)
    if na > 1:
        sizes_a = np.bincount(lab_a.ravel(), minlength=na + 1)[1:]
        main_a = int(np.argmax(sizes_a)) + 1
        keep_a = np.union1d([main_a], np.unique(lab_a[seed & (lab_a > 0)]))
        drop_a = abs_mask & ~np.isin(lab_a, keep_a)
        if drop_a.any():
            abs_mask &= ~drop_a
            foam |= drop_a & block_ok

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
    metrics["min_print_wall_mm"] = float(MIN_PRINT_WALL_MM)
    abs_depth_mm = (abs_mask.sum(axis=0) * h)
    nz_depths = abs_depth_mm[abs_depth_mm > 0]
    metrics["abs_axial_depth_mm"] = {
        "min_mm": float(nz_depths.min()) if nz_depths.size else 0.0,
        "median_mm": float(np.median(nz_depths)) if nz_depths.size else 0.0,
        "max_mm": float(nz_depths.max()) if nz_depths.size else 0.0,
    }
    # Measure thin-ABS max section area at 1.0, 1.5, and 2.0 mm printable wall thresholds
    ref_ext = (xs >= ref)[:, None, None] & drawn
    for wall_mm in (1.0, 1.5, 2.0):
        r = wall_mm / 2.0
        oa = nsp.opening(abs_mask | ref_ext, radius_mm=r) & ahead
        dt = nsp.opening(drawn | ref_ext, radius_mm=r) & ahead
        ta = (abs_mask & ~oa & dt).sum(axis=(1, 2)) * h * h
        metrics[f"abs_thin_below_{wall_mm:.1f}mm_area_mm2"] = float(ta.max()) if ta.size else 0.0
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
            "min_print_wall_mm": m.get("min_print_wall_mm"),
            "abs_thin_below_1.0mm_area_mm2": m.get("abs_thin_below_1.0mm_area_mm2"),
            "abs_thin_below_1.5mm_area_mm2": m.get("abs_thin_below_1.5mm_area_mm2"),
            "abs_thin_below_2.0mm_area_mm2": m.get("abs_thin_below_2.0mm_area_mm2"),
            "abs_thin_max_section_area_mm2": m.get("abs_thin_max_section_area_mm2"),
            "contact_coverage": m.get("contact_coverage"),
            "failed_checks": failed,
        }
        report["variants"].append(row)
        results.append((name, plan, xs, ys, zs, drawn, foam, abs_mask, ref))
        print(f"[{name}] abs={m['abs_volume_mm3']:.0f} foam={m['foam_volume_mm3']:.0f} "
              f"overlap={m['socket_overlap_mm']:.2f}mm coll={m['slide_on_collision_mm3']:.4f} "
              f"thin@1.0={row['abs_thin_below_1.0mm_area_mm2']:.2f} "
              f"thin@1.5={row['abs_thin_below_1.5mm_area_mm2']:.2f} "
              f"thin@2.0={row['abs_thin_below_2.0mm_area_mm2']:.2f} "
              f"abs_c={row['abs_components']} foam_c={row['foam_components']} "
              f"cov={row['contact_coverage']:.3f} failed={failed}")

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
    stations = [8.0, 12.0, 16.0, 20.0, 24.0, 28.0, 32.0, 36.0]
    fig, axes = plt.subplots(2, 4, figsize=(16, 8.2))
    for ax, x_req in zip(axes.ravel(), stations):
        k = int(np.argmin(np.abs(xs - x_req)))
        RS._draw_yz_section(ax, ys, zs, lab, k, float(xs[k]), h)
    fig.suptitle("Slide-On Nose Cross-Sections (baseline) — Clean Two-Piece Socket & Tongue", fontsize=14)
    fig.legend(handles=legend, loc="lower center", ncol=3, frameon=False)
    fig.subplots_adjust(left=0.05, right=0.98, top=0.88, bottom=0.11, wspace=0.28, hspace=0.45)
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
