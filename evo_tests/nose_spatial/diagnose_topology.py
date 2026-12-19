#!/usr/bin/env python3
"""Read-only Actions diagnostic for mask versus extracted-mesh topology."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import traceback
import numpy as np
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHORT = np.array([0.0, 0.0, 0.5, 0.1304, 0.5, 1.0, 0.6562, 0.5172, 0.0, 0.0, 0.175, 0.0])
def mesh_report(mesh):
    pieces = sorted((q for q in mesh.split(only_watertight=False) if abs(q.volume) > 0), key=lambda q: abs(q.volume), reverse=True)
    return {"watertight": bool(mesh.is_watertight), "volume_mm3": float(mesh.volume), "component_count": int(len(pieces)), "component_volumes_mm3": [float(abs(q.volume)) for q in pieces]}
def manifold_report(M):
    pieces = sorted((q for q in M.decompose() if q.volume() > 0), key=lambda q: q.volume(), reverse=True)
    return {"status": str(M.status()), "volume_mm3": float(M.volume()), "component_count": int(len(pieces)), "component_volumes_mm3": [float(q.volume()) for q in pieces]}
def connectivity(mask, xs, ref, h, ndimage):
    root = ((xs >= ref - h) & (xs <= ref + h))[:, None, None]
    root = np.broadcast_to(root, mask.shape)
    out = {}
    for name, structure in (("face6", ndimage.generate_binary_structure(3, 1)), ("edge26", np.ones((3, 3, 3), dtype=bool))):
        lab, n = ndimage.label(mask, structure=structure)
        ids = np.unique(lab[root & (lab > 0)])
        ids = ids[ids > 0]
        connected = np.isin(lab, ids) if len(ids) else np.zeros(mask.shape, bool)
        sizes = np.bincount(lab.ravel(), minlength=n + 1)[1:] * h ** 3
        out[name] = {"component_count": int(n), "root_component_count": int(len(ids)), "disconnected_volume_mm3": float((mask & ~connected).sum() * h ** 3), "component_volumes_mm3": [float(v) for v in sorted(sizes, reverse=True)]}
    return out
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
        from scipy import ndimage
        d = LG.decode(SHORT)
        ff = fr.Freeform.from_dict(d["freeform"])
        p = ns.plan(ff, d["x_front"], d["W"], d["rear"], d["fwing"], d["nose"], d["skin_mm"])
        xs, ys, zs, drawn, foam, abs_mask = nsp.decode_material_mask(p)
        report.update(status="ok", contact_points_per_half=p["contact_points_per_half"], material_mask_digest=nsp.material_mask_digest(p), grid_shape=list(drawn.shape), abs_connectivity=connectivity(abs_mask, xs, p["ref_a_mm"], nsp.H_MM, ndimage), foam_connectivity=connectivity(foam, xs, p["ref_a_mm"], nsp.H_MM, ndimage))
        att = ns.attachment(ff, d["x_front"], d["fwing"], d["nose"], _with_points=True)
        contacts = att.pop("_contacts")
        report["contact_sha256"] = {key: hashlib.sha256(np.ascontiguousarray(value, dtype=np.float64).tobytes()).hexdigest() for key, value in sorted(contacts.items())}
        direct = nsp._mesh_from_field(nsp._signed_distance_mm(abs_mask), xs, ys, zs)
        report["direct_abs_marching_cubes"] = mesh_report(direct)
        direct_m = nsp._manifold_mm(direct)
        report["direct_abs_manifold"] = manifold_report(direct_m)
        drawn_m = nsp.drawn_manifold(ff, p)
        report["drawn_manifold"] = manifold_report(drawn_m)
        clip_m = nsp.material_clip_manifold(p, printed=False)
        report["base_clip_manifold"] = manifold_report(clip_m)
        base_m = drawn_m ^ clip_m
        report["base_intersection_manifold"] = manifold_report(base_m)
        abs_only_intersection = drawn_m ^ direct_m
        report["abs_only_intersection_diagnostic"] = manifold_report(abs_only_intersection)
    except Exception as exc:
        report.update(status="error", error=str(exc), traceback=traceback.format_exc())
    args.output.write_text(json.dumps(report, indent=2, default=float, allow_nan=False))
    print(json.dumps(report, indent=2, default=float, allow_nan=False))
if __name__ == "__main__":
    main()
