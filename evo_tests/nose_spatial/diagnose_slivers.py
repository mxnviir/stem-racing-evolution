#!/usr/bin/env python3
"""Fast diagnostic for base-ABS mesh slivers on the SHORT spatial-v2 plan."""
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


def piece_summary(M, limit=12):
    pieces = sorted((q for q in M.decompose() if q.volume() > 0),
                    key=lambda q: q.volume(), reverse=True)
    rows = []
    for q in pieces[:limit]:
        bb = q.bounding_box()
        rows.append({
            "vol_mm3": float(q.volume()),
            "min": [round(float(v), 3) for v in bb[:3]],
            "max": [round(float(v), 3) for v in bb[3:]],
        })
    return {
        "count": len(pieces),
        "gt_1e-6": sum(1 for q in pieces if q.volume() > 1e-6),
        "gt_1e-3": sum(1 for q in pieces if q.volume() > 1e-3),
        "gt_0.05": sum(1 for q in pieces if q.volume() > 0.05),
        "gt_0.25": sum(1 for q in pieces if q.volume() > 0.25),
        "top": rows,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    import repo_paths
    repo_paths.add()
    import freeform as fr
    import layout_genes as LG
    import nose_split as ns
    import nose_spatial as nsp
    from scipy import ndimage

    t0 = time.perf_counter()
    d = LG.decode(SHORT)
    ff = fr.Freeform.from_dict(d["freeform"])
    plan = ns.plan(ff, d["x_front"], d["W"], d["rear"], d["fwing"], d["nose"],
                   d["skin_mm"], version=2, verbose=False)
    xs, ys, zs, drawn, foam, abs_mask = nsp.decode_material_mask(plan)
    drawn_m = nsp.drawn_manifold(ff, plan)
    phi, _ = nsp.drawn_field(ff, plan)

    out = {
        "plan_seconds": round(time.perf_counter() - t0, 2),
        "voxel_abs_mm3": float(abs_mask.sum() * nsp.H_MM ** 3),
        "voxel_foam_mm3": float(foam.sum() * nsp.H_MM ** 3),
        "checks": plan["checks"],
        "abs_components_voxel": plan["metrics"]["abs_components"]["component_count"],
        "foam_components_voxel": plan["metrics"]["foam_components"]["component_count"],
        "ref_a_mm": float(plan["ref_a_mm"]),
    }

    # 1. Direct ABS SDF mesh (no drawn intersection)
    direct_abs = nsp._manifold_mm(nsp._mesh_from_field(nsp._signed_distance_mm(abs_mask), xs, ys, zs))
    out["direct_abs"] = piece_summary(direct_abs)

    # 2. Current clip = abs_mask | ~drawn
    clip_cur = nsp.material_clip_manifold(plan, printed=False)
    out["clip_cur"] = piece_summary(clip_cur)
    base_cur = drawn_m ^ clip_cur
    out["base_cur"] = piece_summary(base_cur)

    # 3. Printed overlap
    clip_pr = nsp.material_clip_manifold(plan, printed=True)
    pr_m = drawn_m ^ clip_pr
    out["print_cur"] = piece_summary(pr_m)

    # 4. Subtract foam clip from drawn instead of intersecting abs clip
    ahead = (xs < float(plan["ref_a_mm"]))[:, None, None]
    foam_clip_mask = foam & ahead
    foam_clip_m = nsp._manifold_mm(nsp._mesh_from_field(nsp._signed_distance_mm(foam_clip_mask), xs, ys, zs))
    base_sub = drawn_m - foam_clip_m
    out["foam_clip_direct"] = piece_summary(foam_clip_m)
    out["base_minus_foam"] = piece_summary(base_sub)

    # 5. Binary-field clip (no EDT rounding)
    bin_field = np.where(abs_mask | ~drawn, -0.5 * nsp.H_MM, 0.5 * nsp.H_MM)
    clip_bin = nsp._manifold_mm(nsp._mesh_from_field(bin_field, xs, ys, zs))
    out["base_binary_field"] = piece_summary(drawn_m ^ clip_bin)

    # 6. Check distance of base_cur slivers to phi=0
    sliver_phi = []
    origin = np.array([xs[0], ys[0], zs[0]])
    pieces = sorted((q for q in base_cur.decompose() if q.volume() > 0),
                    key=lambda q: q.volume(), reverse=True)
    for q in pieces[1:11]:
        bb = q.bounding_box()
        c = 0.5 * np.array([bb[0] + bb[3], bb[1] + bb[4], bb[2] + bb[5]])
        ijk = np.clip(np.rint((c - origin) / nsp.H_MM).astype(int),
                      [0, 0, 0], np.array(phi.shape) - 1)
        sliver_phi.append({
            "vol": round(float(q.volume()), 5),
            "center": [round(float(v), 2) for v in c],
            "phi_at_c": round(float(phi[tuple(ijk)]), 4),
            "abs_at_c": bool(abs_mask[tuple(ijk)]),
            "foam_at_c": bool(foam[tuple(ijk)]),
            "drawn_at_c": bool(drawn[tuple(ijk)]),
        })
    out["sliver_probes"] = sliver_phi

    (args.output / "sliver_diag.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
