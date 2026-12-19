"""Continuous-foam / minimal-ABS spatial nose planning (version 2).

The drawn outer shape remains nose_split.drawn_phi.  This module assigns every
0.25 mm cell ahead of Ref A to face-root-connected foam or printed ABS, using actual
wing/support contacts, sized structural paths, and non-millable regions.  The
packed mask is the single base assignment for later cutting, printing and mass
weighting.  Boolean-only print overlap is deliberately not part of this mask.

New infeasible layouts raise InfeasibleNoseError; this module never silently
turns them into an all-ABS nose.  Version-1 planar plans remain in nose_split.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import zlib

import numpy as np
from scipy import ndimage
from skimage.graph import MCP_Geometric

if __package__:
    from . import nose_split as NS
else:
    import nose_split as NS

H_MM = NS.H_MM
PATH_RADIUS_MM = 1.5
CORE_RADIUS_MM = 1.5
ABS_WALL_RADIUS_MM = 1.0     # 2.0 mm minimum solid printable ABS thickness (5x 0.4 mm nozzle)
MIN_FOAM_RUN_MM = 3.25       # 3 mm wall + one 0.25 mm cell
LAYOUT_RESERVE_MM = 4.75     # run + 1.0 design-block + 0.5 referee-block margins
SPECK_MM3 = 0.25
PLAN_VERSION = 2
MASK_VERSION = 1
MAX_MATERIAL_RADIUS_MM = 3.0
MAX_COLLAR_EXTRA_MM = 2.0
ROOT_CONTEXT_MM = MAX_MATERIAL_RADIUS_MM + 2 * H_MM  # fixed body samples behind Ref A


def root_band(xs, ref, h=H_MM):
    """The last editable cell ahead of Ref A; fixed rear body is context, not editable mask."""
    kref = int(np.searchsorted(xs, ref)) - 1
    root = np.zeros(len(xs), dtype=bool)
    if 0 <= kref < len(xs):
        root[kref] = True
    return root[:, None, None]


class InfeasibleNoseError(ValueError):
    """A spatial assignment failed explicit feasibility checks."""

    def __init__(self, message, checks=None, metrics=None):
        super().__init__(message)
        self.checks = dict(checks or {})
        self.metrics = dict(metrics or {})


def material_settings(nose_kw):
    """Validated evolvable controls; defaults reproduce the original spatial plan."""
    kw = nose_kw or {}
    values = {
        "foam_radius_mm": float(kw.get("spatial_foam_radius_mm", PATH_RADIUS_MM)),
        "path_radius_mm": float(kw.get("spatial_path_radius_mm", PATH_RADIUS_MM)),
        "core_radius_mm": float(kw.get("spatial_core_radius_mm", CORE_RADIUS_MM)),
        "collar_extra_mm": float(kw.get("spatial_collar_extra_mm", 0.0)),
    }
    if not all(np.isfinite(v) for v in values.values()):
        raise ValueError("spatial nose material controls must be finite")
    for key in ("foam_radius_mm", "path_radius_mm", "core_radius_mm"):
        value = values[key]
        if not PATH_RADIUS_MM - 1e-9 <= value <= MAX_MATERIAL_RADIUS_MM + 1e-9:
            raise ValueError(
                f"{key}={value:.3f} mm outside the conservative "
                f"[{PATH_RADIUS_MM:.3f}, {MAX_MATERIAL_RADIUS_MM:.3f}] mm gene range")
    collar = values["collar_extra_mm"]
    if not -1e-9 <= collar <= MAX_COLLAR_EXTRA_MM + 1e-9:
        raise ValueError(
            f"collar_extra_mm={collar:.3f} outside [0, {MAX_COLLAR_EXTRA_MM:.3f}] mm")
    return values


def is_spatial(p):
    return bool(p and p.get("version") == PLAN_VERSION and p.get("material_mask"))


def opening(S, radius_mm=PATH_RADIUS_MM):
    r = radius_mm / H_MM
    core = ndimage.distance_transform_edt(np.pad(S, 1)) > r
    opened = ndimage.distance_transform_edt(~core) <= r
    return S & opened[1:-1, 1:-1, 1:-1]


def components(S):
    """Face-connected solid components; edge/corner contact is not a load path."""
    structure = ndimage.generate_binary_structure(S.ndim, 1)
    return ndimage.label(S, structure=structure)


def _pack_bits(a):
    raw = np.packbits(np.asarray(a, dtype=bool).ravel(order="C"), bitorder="little").tobytes()
    encoded = base64.b64encode(zlib.compress(raw, 9)).decode("ascii")
    return encoded, hashlib.sha256(raw).hexdigest()


def _unpack_bits(encoded, expected_sha, shape):
    raw = zlib.decompress(base64.b64decode(encoded.encode("ascii")))
    if hashlib.sha256(raw).hexdigest() != expected_sha:
        raise ValueError("nose material mask checksum mismatch")
    n = int(np.prod(shape))
    bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8), bitorder="little")[:n]
    if bits.size != n:
        raise ValueError("nose material mask is truncated")
    return bits.reshape(tuple(shape)).astype(bool)


MASK_IDENTITY_FIELDS = (
    "version", "h_mm", "origin_mm", "full_shape", "half_shape",
    "compression", "bitorder", "mirror",
    "drawn", "drawn_sha256", "foam", "foam_sha256", "abs", "abs_sha256",
)


def material_mask_digest(p):
    """SHA-256 identity of the complete grid and drawn/foam/ABS assignment."""
    m = p.get("material_mask", p)
    digest = hashlib.sha256()
    for key in MASK_IDENTITY_FIELDS:
        if key not in m:
            raise ValueError(f"nose material mask lacks identity field {key}")
        encoded = json.dumps(m[key], sort_keys=True, separators=(",", ":")).encode("utf-8")
        digest.update(key.encode("utf-8"))
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def pack_material_mask(xs, ys, zs, drawn, foam, abs_mask):
    """Bit-pack the deterministic full grid, storing only its +y half."""
    if not np.allclose(ys, -ys[::-1]):
        raise ValueError("nose grid is not symmetric about y=0")
    j0 = int(np.argmin(np.abs(ys)))
    half = (slice(None), slice(j0, None), slice(None))
    full_shape = list(drawn.shape)
    half_shape = list(drawn[half].shape)
    if full_shape[1] != 2 * half_shape[1] - 1:
        raise ValueError("nose grid does not have one centre plane")
    out = {
        "version": MASK_VERSION,
        "h_mm": float(H_MM),
        "origin_mm": [float(xs[0]), float(ys[0]), float(zs[0])],
        "full_shape": full_shape,
        "half_shape": half_shape,
        "compression": "zlib-9+base64",
        "bitorder": "little",
        "mirror": "concatenate(reverse(half excluding centre), half)",
    }
    for name, array in (("drawn", drawn), ("foam", foam), ("abs", abs_mask)):
        encoded, sha = _pack_bits(array[half])
        out[name] = encoded
        out[name + "_sha256"] = sha
    out["assignment_sha256"] = material_mask_digest(out)
    return out


def decode_material_mask(p):
    """Return xs, ys, zs, drawn, foam, ABS as full mirrored boolean arrays."""
    if not is_spatial(p):
        raise ValueError("not a version-2 spatial nose plan")
    m = p["material_mask"]
    if m.get("version") != MASK_VERSION or m.get("bitorder") != "little":
        raise ValueError("unsupported nose material mask")
    h = float(m["h_mm"])
    full_shape = tuple(int(v) for v in m["full_shape"])
    half_shape = tuple(int(v) for v in m["half_shape"])
    if full_shape[1] != 2 * half_shape[1] - 1:
        raise ValueError("invalid mirrored mask shape")
    # Early experimental plans had no composite field and remain readable;
    # newly packed plans verify it, and production legality requires it in assembly info.
    if "assignment_sha256" in m and material_mask_digest(m) != m["assignment_sha256"]:
        raise ValueError("nose material mask composite checksum mismatch")
    arrays = []
    for name in ("drawn", "foam", "abs"):
        half = _unpack_bits(m[name], m[name + "_sha256"], half_shape)
        arrays.append(np.concatenate([half[:, :0:-1], half], axis=1))
    drawn, foam, abs_mask = arrays
    if any(a.shape != full_shape for a in arrays):
        raise ValueError("decoded nose mask shape mismatch")
    origin = [float(v) for v in m["origin_mm"]]
    axes = tuple(origin[a] + h * np.arange(full_shape[a]) for a in range(3))
    if not np.allclose(axes[1], -axes[1][::-1]):
        raise ValueError("decoded nose mask is not symmetric")
    return axes[0], axes[1], axes[2], drawn, foam, abs_mask


def _foam_weight_decoded(p, points_mm, decoded):
    """Foam fraction normalized by the drawn fraction, so exterior cells are not attenuated twice."""
    pts = np.asarray(points_mm, dtype=float).reshape(-1, 3)
    xs, ys, zs, drawn, foam, _abs = decoded
    h = float(p["material_mask"]["h_mm"])
    origin = np.array([xs[0], ys[0], zs[0]])
    out = np.ones(len(pts), dtype=float)       # the body behind Ref A is foam
    ahead = pts[:, 0] < float(p["ref_a_mm"])
    if not ahead.any():
        return out
    coords = ((pts[ahead] - origin) / h).T
    kwargs = dict(order=1, mode="constant", cval=0.0, prefilter=False)
    drawn_fraction = ndimage.map_coordinates(drawn.astype(float), coords, **kwargs)
    foam_fraction = ndimage.map_coordinates(foam.astype(float), coords, **kwargs)
    weight = np.zeros(len(coords.T), dtype=float)
    valid = drawn_fraction > 1e-12
    weight[valid] = foam_fraction[valid] / drawn_fraction[valid]
    if (~valid).any():
        nearest = dict(order=0, mode="constant", cval=0.0, prefilter=False)
        weight[~valid] = ndimage.map_coordinates(
            foam.astype(float), coords[:, ~valid], **nearest)
    out[ahead] = weight
    return np.clip(out, 0.0, 1.0)


def foam_weight_at_points(p, points_mm):
    """Sample the same base assignment used for cutting, printing, and mass weighting."""
    return _foam_weight_decoded(p, points_mm, decode_material_mask(p))


def foam_weight_on_grid(p, xs, ys, zs):
    """Foam weights on a body grid, decoded once and sampled one x slab at a time."""
    decoded = decode_material_mask(p)
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    zs = np.asarray(zs, dtype=float)
    out = np.ones((len(xs), len(ys), len(zs)), dtype=float)
    for k in np.flatnonzero(xs < float(p["ref_a_mm"])):
        X, Y, Z = np.meshgrid(xs[k:k + 1], ys, zs, indexing="ij")
        points = np.column_stack([X.ravel(), Y.ravel(), Z.ravel()])
        out[k] = _foam_weight_decoded(p, points, decoded).reshape(1, len(ys), len(zs))[0]
    return out


def material_boundary_distance_at_points(p, points_mm):
    """Distance in mm to the internal foam/ABS interface; far behind Ref A it is infinite-like."""
    pts = np.asarray(points_mm, dtype=float).reshape(-1, 3)
    xs, ys, zs, _drawn, foam, abs_mask = decode_material_mask(p)
    ahead = (xs < float(p["ref_a_mm"]))[:, None, None]
    structure = np.ones((3, 3, 3), dtype=bool)
    interface = ((ndimage.binary_dilation(abs_mask, structure=structure) & foam)
                 | (ndimage.binary_dilation(foam, structure=structure) & abs_mask)) & ahead
    distance = ndimage.distance_transform_edt(~interface) * H_MM
    h = float(p["material_mask"]["h_mm"])
    origin = np.array([xs[0], ys[0], zs[0]])
    out = np.full(len(pts), 1e3, dtype=float)
    ahead_pts = pts[:, 0] < float(p["ref_a_mm"])
    if ahead_pts.any():
        coords = ((pts[ahead_pts] - origin) / h).T
        out[ahead_pts] = ndimage.map_coordinates(
            distance, coords, order=1, mode="constant", cval=1e3, prefilter=False)
    return out


def _public_components(metrics):
    return {k: v for k, v in metrics.items() if k not in ("label", "connected")}


def _component_metrics(mask, xs, ys, zs, ref, h, contact=None):
    structure = ndimage.generate_binary_structure(3, 1)
    lab, n = ndimage.label(mask, structure=structure)
    sizes = np.bincount(lab.ravel(), minlength=n + 1)[1:].astype(float) * h ** 3
    root = np.broadcast_to(root_band(xs, ref, h), mask.shape)
    root_ids = np.unique(lab[root & (lab > 0)])
    root_ids = root_ids[root_ids > 0]
    connected = np.isin(lab, root_ids) if len(root_ids) else np.zeros(mask.shape, bool)
    objects = ndimage.find_objects(lab)
    rows = []
    for i, sl in enumerate(objects, 1):
        if sl is None:
            continue
        volume = float(sizes[i - 1])
        row = {
            "id": int(i), "volume_mm3": volume,
            "root_connected": bool(i in root_ids), "speck": bool(volume < SPECK_MM3),
            "x_min_mm": float(xs[sl[0].start]), "x_max_mm": float(xs[sl[0].stop - 1] + h),
            "y_min_mm": float(ys[sl[1].start]), "y_max_mm": float(ys[sl[1].stop - 1] + h),
            "z_min_mm": float(zs[sl[2].start]), "z_max_mm": float(zs[sl[2].stop - 1] + h),
        }
        if contact is not None:
            row["contact_cells"] = int(np.count_nonzero((lab == i) & contact))
        rows.append(row)
    disconnected = mask & ~connected
    disconnected_ids = [r for r in rows if not r["root_connected"]]
    specks = [r for r in rows if r["speck"]]
    return {
        "label": lab, "connected": connected, "components": rows, "component_count": int(n),
        "root_component_count": int(len(root_ids)),
        "disconnected_volume_mm3": float(disconnected.sum() * h ** 3),
        "significant_disconnected_count": int(sum(not r["root_connected"] and not r["speck"] for r in rows)),
        "significant_disconnected_volume_mm3": float(sum(r["volume_mm3"] for r in disconnected_ids if not r["speck"])),
        "speck_count": int(len(specks)),
        "speck_volume_mm3": float(sum(r["volume_mm3"] for r in specks)),
        "largest_component_mm3": float(max(sizes)) if len(sizes) else 0.0,
    }


def _stress_metrics(mask, xs, ys, zs, ref, load, h):
    sections = NS._sections(mask, ys, zs, h)
    values = []
    for k, sec in enumerate(sections):
        if sec and load[0] <= float(xs[k]) < ref and sec["A"] > NS.THIN_TOL_MM2:
            b = NS.joint_stress(sec, float(xs[k]), load)
            values.append({
                "util_mpa": float(b["util_mpa"]), "sigma_mpa": float(b["sigma_mpa"]),
                "tau_mpa": float(b["tau_mpa"]), "x_mm": float(xs[k]), "area_mm2": float(b["area_mm2"]),
            })
    worst = max(values, key=lambda row: row["util_mpa"]) if values else None
    return {"worst": worst, "section_count": len(values), "sections": values}


def evaluate_assignment(drawn, abs_mask, foam, required, seed, att, block_ok,
                        xs, ys, zs, ref, block_front, load,
                        foam_radius_mm=PATH_RADIUS_MM, path_radius_mm=PATH_RADIUS_MM):
    """Measure one base assignment; no check is relaxed to obtain a pass."""
    h = H_MM
    ahead = (xs < ref)[:, None, None]
    root = root_band(xs, ref, h)
    kref = int(np.searchsorted(xs, ref)) - 1
    # Morphology sees the real, fixed body behind Ref A.  Only ahead cells are
    # assigned or measured as editable nose material; rear cells cannot be repaired.
    fixed = drawn & block_ok & (xs >= ref)[:, None, None]
    abs_mask = abs_mask & ahead
    foam = foam & ahead
    contact = seed & drawn & ahead
    required_full = required & drawn & ahead
    attachment_full = att & drawn & ahead
    abs_components = _component_metrics(abs_mask, xs, ys, zs, ref, h, contact)
    foam_components = _component_metrics(foam & (ahead | root), xs, ys, zs, ref, h)
    connected_abs = abs_components["connected"]
    connected_foam = foam_components["connected"]

    if foam_radius_mm < PATH_RADIUS_MM - 1e-9 or path_radius_mm < PATH_RADIUS_MM - 1e-9:
        raise ValueError("the evaluator cannot relax the established 1.5 mm minima")
    opened_foam = opening(foam | fixed, radius_mm=foam_radius_mm) & ahead
    thin_foam = foam & ~opened_foam
    thin_area = thin_foam.sum(axis=(1, 2)) * h * h
    # Printable ABS wall thickness check: measure against ABS_WALL_RADIUS_MM
    # (2.0 mm minimum solid thickness for reliable FDM printing & bonding).
    # Naturally tapered tips where drawn itself is thinner are exempt, and the
    # flat Ref A face abutting the fixed body is treated as solid context.
    ref_ext = (xs >= ref)[:, None, None] & drawn
    opened_abs = opening(abs_mask | ref_ext, radius_mm=ABS_WALL_RADIUS_MM) & ahead
    drawn_thick = opening(drawn | ref_ext, radius_mm=ABS_WALL_RADIUS_MM) & ahead
    thin_abs = abs_mask & ~opened_abs & drawn_thick
    thin_abs_area = thin_abs.sum(axis=(1, 2)) * h * h
    # Measure actual local thickness (2 * EDT to nearest foam/air boundary) of ABS.
    abs_edt = ndimage.distance_transform_edt(np.pad(abs_mask | ref_ext, 1))[1:-1, 1:-1, 1:-1] * h
    abs_core_vals = abs_edt[abs_mask & drawn_thick]
    abs_thick_stats = (
        {"p10_mm": float(np.percentile(2.0 * abs_core_vals, 10)),
         "median_mm": float(np.percentile(2.0 * abs_core_vals, 50)),
         "max_mm": float(2.0 * abs_core_vals.max())}
        if abs_core_vals.size else {"p10_mm": 0.0, "median_mm": 0.0, "max_mm": 0.0}
    )
    areas = connected_foam.sum(axis=(1, 2)) * h * h
    # The ABS path gene sizes load paths; it must not move the fixed foam-run acceptance threshold.
    good = areas >= math.pi * PATH_RADIUS_MM ** 2
    k = kref
    while k >= 0 and good[k]:
        k -= 1
    start = k + 1
    continuous = start <= kref and kref >= 0 and bool(good[kref])
    run_length = float(xs[kref] - xs[start] + h) if continuous else 0.0
    min_run_area = float(areas[start:kref + 1].min()) if continuous else 0.0

    abs_stress = _stress_metrics(abs_mask, xs, ys, zs, ref, load, h)
    foam_sections = NS._sections(connected_foam, ys, zs, h)
    foam_root_section = foam_sections[kref] if 0 <= kref < len(foam_sections) else None
    foam_root_stress = (NS.joint_stress(foam_root_section, float(xs[kref]), load)
                        if foam_root_section else None)

    contact_uncovered = contact & ~abs_mask
    required_uncovered = required_full & ~abs_mask
    contact_disconnected = contact & ~connected_abs
    required_disconnected = required_full & ~connected_abs
    attachment_disconnected = attachment_full & ~connected_abs
    abs_outside_drawn = abs_mask & ~drawn
    unassigned_drawn = drawn & ahead & ~abs_mask & ~foam
    overlapping_materials = drawn & ahead & abs_mask & foam
    foam_outside_block = foam & ~block_ok
    foam_root_area = float(connected_foam[kref].sum() * h * h) if 0 <= kref < len(xs) else 0.0
    face = ndimage.generate_binary_structure(3, 1)
    foam_root_contact = connected_foam & ndimage.binary_dilation(fixed, structure=face) & ahead
    abs_root_contact = connected_abs & ndimage.binary_dilation(fixed, structure=face) & ahead
    foam_root_contact_mm3 = float(foam_root_contact.sum() * h ** 3)
    abs_root_contact_mm3 = float(abs_root_contact.sum() * h ** 3)
    foam_root_util = float(foam_root_stress["util_mpa"]) if foam_root_stress else None
    abs_worst = abs_stress["worst"]
    abs_util = float(abs_worst["util_mpa"]) if abs_worst else None

    metrics = {
        "drawn_volume_mm3": float(drawn.sum() * h ** 3),
        "abs_volume_mm3": float(abs_mask.sum() * h ** 3),
        "foam_volume_mm3": float(foam.sum() * h ** 3),
        "required_volume_mm3": float(required_full.sum() * h ** 3),
        "contact_volume_mm3": float(contact.sum() * h ** 3),
        "contact_uncovered_mm3": float(contact_uncovered.sum() * h ** 3),
        "contact_coverage": float(1.0 - contact_uncovered.sum() / max(1, contact.sum())),
        "required_uncovered_mm3": float(required_uncovered.sum() * h ** 3),
        "contact_disconnected_mm3": float(contact_disconnected.sum() * h ** 3),
        "required_disconnected_mm3": float(required_disconnected.sum() * h ** 3),
        "attachment_disconnected_mm3": float(attachment_disconnected.sum() * h ** 3),
        "unassigned_drawn_mm3": float(unassigned_drawn.sum() * h ** 3),
        "overlapping_materials_mm3": float(overlapping_materials.sum() * h ** 3),
        "abs_outside_drawn_mm3": float(abs_outside_drawn.sum() * h ** 3),
        "abs_stress_max_mpa": abs_util,
        "abs_stress_worst": abs_worst,
        "foam_root_area_mm2": foam_root_area,
        "foam_ref_a_face_contact_mm3": foam_root_contact_mm3,
        "abs_ref_a_face_contact_mm3": abs_root_contact_mm3,
        "foam_root_stress_mpa": foam_root_util,
        "foam_root_stress_detail": foam_root_stress,
        "foam_run_start_mm": float(xs[start]) if continuous else None,
        "foam_run_end_mm": float(xs[kref]) if continuous else None,
        "foam_run_length_mm": run_length,
        "foam_run_min_area_mm2": min_run_area,
        "foam_outside_block_mm3": float(foam_outside_block.sum() * h ** 3),
        "foam_thin_volume_mm3": float(thin_foam.sum() * h ** 3),
        "foam_thin_max_section_area_mm2": float(thin_area.max()) if thin_area.size else 0.0,
        "foam_thin_area_by_x_mm2": {f"{float(xs[k]):.3f}": float(value)
                                    for k, value in enumerate(thin_area) if value > 0},
        "abs_wall_min_mm": float(2.0 * ABS_WALL_RADIUS_MM),
        "abs_thin_volume_mm3": float(thin_abs.sum() * h ** 3),
        "abs_thin_max_section_area_mm2": float(thin_abs_area.max()) if thin_abs_area.size else 0.0,
        "abs_thin_area_by_x_mm2": {f"{float(xs[k]):.3f}": float(value)
                                   for k, value in enumerate(thin_abs_area) if value > 0},
        "abs_thickness_mm": abs_thick_stats,
        "block_front_mm": float(block_front),
        "foam_radius_mm": float(foam_radius_mm),
        "path_radius_mm": float(path_radius_mm),
        "layout_reserve_available_mm": float(ref - block_front),
        "ref_a_mm": float(ref), "load_at_mm": list(load),
        "abs_components": _public_components(abs_components),
        "foam_components": _public_components(foam_components),
    }
    checks = {
        "layout_reserve": ref - block_front >= LAYOUT_RESERVE_MM - 1e-9,
        "contact_coverage": metrics["contact_uncovered_mm3"] <= 1e-9,
        "required_coverage": metrics["required_uncovered_mm3"] <= 1e-9,
        "attachments_root_connected": (metrics["contact_disconnected_mm3"] <= 1e-9
                                       and metrics["attachment_disconnected_mm3"] <= 1e-9),
        "drawn_partition": (metrics["unassigned_drawn_mm3"] <= 1e-9
                            and metrics["overlapping_materials_mm3"] <= 1e-9),
        "abs_root_connected": (abs_components["component_count"] == 1
                                       and abs_components["root_component_count"] == 1
                                       and abs_components["disconnected_volume_mm3"] <= 1e-9
                                       and abs_root_contact_mm3 > 0),
        "no_significant_disconnected_abs": abs_components["significant_disconnected_count"] == 0,
        "no_abs_grid_specks": abs_components["speck_count"] == 0,
        "abs_stress": abs_util is not None and abs_util <= NS.ABS_ALLOW_MPA,
        "foam_root_connected": (foam_root_area > 0
                                        and foam_components["component_count"] == 1
                                        and foam_components["root_component_count"] == 1
                                        and foam_components["disconnected_volume_mm3"] <= 1e-9
                                        and foam_root_contact_mm3 > 0),
        "foam_continuous_run": run_length >= MIN_FOAM_RUN_MM - 1e-9,
        "foam_inside_block": metrics["foam_outside_block_mm3"] <= 1e-9,
        "foam_wall": metrics["foam_thin_max_section_area_mm2"] <= NS.THIN_TOL_MM2,
        "abs_wall": metrics["abs_thin_max_section_area_mm2"] <= NS.THIN_TOL_MM2,
        "foam_root_stress": foam_root_util is not None and foam_root_util <= NS.FOAM_BOND_MPA,
        "abs_inside_drawn": metrics["abs_outside_drawn_mm3"] <= 1e-9,
    }
    return metrics, {k: bool(v) for k, v in checks.items()}


def _path_add(ABS, allowed, starts, ends, radius_mm=PATH_RADIUS_MM):
    """Add one minimum-cost geometric path, or return False if none exists."""
    if not len(starts) or not len(ends):
        return False
    cost = np.full(ABS.shape, np.inf, dtype=np.float32)
    cost[allowed] = 1.0
    cost[ABS & allowed] = 0.03
    mcp = MCP_Geometric(cost, fully_connected=False)
    cum, _trace = mcp.find_costs(starts, ends, find_all_ends=False)
    finite = np.isfinite(cum[tuple(ends.T)])
    if not finite.any():
        return False
    end = ends[np.flatnonzero(finite)[0]]
    path = mcp.traceback(end)
    pseed = np.zeros(ABS.shape, bool)
    pseed[tuple(np.asarray(path).T)] = True
    add = ndimage.distance_transform_edt(~pseed) * H_MM <= radius_mm
    add &= allowed
    ABS |= add
    return True


def plan(ff, x_front_mm, W_mm, rear_mm, fwing, nose_kw, skin_mm=0.0,
         wheel_design="team_stl", verbose=False):
    """Build and verify a deterministic spatial material assignment."""
    settings = material_settings(nose_kw)
    foam_radius = settings["foam_radius_mm"]
    path_radius = settings["path_radius_mm"]
    core_radius = settings["core_radius_mm"]
    collar_extra = settings["collar_extra_mm"]

    def log(*args):
        if verbose:
            print(*args)

    ref = float(x_front_mm - 16.0)
    block_front = float(x_front_mm + W_mm + rear_mm - NS.BLOCK_LENGTH_MM)
    available = ref - block_front
    if available < LAYOUT_RESERVE_MM - 1e-9:
        raise InfeasibleNoseError(
            f"infeasible nose layout: {available:.3f} mm ahead of Ref A inside the design block; "
            f"{LAYOUT_RESERVE_MM:.2f} mm required",
            {"layout_reserve": False}, {"layout_reserve_available_mm": available})
    att = NS.attachment(ff, x_front_mm, fwing, nose_kw, wheel_design, _with_points=True)
    if att is None:
        raise InfeasibleNoseError("infeasible spatial nose: no drawn nose/front-wing attachment")
    contacts = att.pop("_contacts")
    load = [float(v) for v in att["load_at_mm"]]
    points = [v for v in contacts.values() if len(v)]
    pts = np.vstack(points) if points else np.zeros((0, 3))

    x0 = max(ff.x_tip_mm, ref - NS.NOSE_OVERHANG_MM) - 1.0
    xs, ys, zs = NS._grid(x0, ref + ROOT_CONTEXT_MM, H_MM)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    drawn = NS.drawn_phi(ff, ref, X, Y, Z, skin_mm) < 0
    block_ok = ((X >= block_front + NS.BLOCK_MARGIN_MM)
                & (NS._foam_ok(Y, Z) < 0))
    opened = opening(drawn, radius_mm=foam_radius)
    del X, Y, Z
    ahead = (xs < ref)[:, None, None]
    root = root_band(xs, ref)
    kref = int(np.searchsorted(xs, ref)) - 1
    fixed = drawn & block_ok & (xs >= ref)[:, None, None]

    seed = np.zeros(drawn.shape, bool)
    if len(pts):
        ijk = np.rint((pts - np.array([xs[0], ys[0], zs[0]])) / H_MM).astype(int)
        ok = np.all((ijk >= 0) & (ijk < np.array(drawn.shape)), axis=1)
        ijk = ijk[ok]
        seed[tuple(ijk.T)] = True
    if not np.allclose(ys, -ys[::-1]):
        raise ValueError("nose grid is not symmetric about y=0")
    seed |= seed[:, ::-1, :]
    # Minimum printable contact-pad thickness: >= 2.5 mm (2.0 mm wall + margin)
    collar_radius = NS.COLLAR_MM + 2 * H_MM + 0.8 + collar_extra
    if seed.any():
        att_mask = ndimage.distance_transform_edt(~seed) * H_MM <= collar_radius
        near = ndimage.distance_transform_edt(~drawn) * H_MM <= collar_radius
        att_mask &= near
    else:
        att_mask = np.zeros(drawn.shape, bool)

    thin = drawn & ~opened
    thin_area = thin.sum(axis=(1, 2)) * H_MM * H_MM
    significant_thin = thin & (thin_area > NS.THIN_TOL_MM2)[:, None, None]
    nonmill = (drawn & ~block_ok) | significant_thin
    required = drawn & ahead & (nonmill | att_mask)
    # Rounded-edge dust below the established tolerance is not a significant
    # non-millable region, but every actual contact/attachment component stays.
    lab, n = components(required)
    sizes = ndimage.sum(required, lab, index=np.arange(1, n + 1)) * H_MM ** 3
    keep_ids = np.flatnonzero(sizes >= SPECK_MM3) + 1
    protected_ids = np.unique(lab[required & (seed | att_mask)])
    keep_ids = np.union1d(keep_ids, protected_ids)
    required &= np.isin(lab, keep_ids)

    candidate = drawn & block_ok & opened & ~required
    core0 = ndimage.distance_transform_edt(candidate) * H_MM > core_radius
    lab, n = components(core0 & (ahead | root))
    ids = np.unique(lab[root & (lab > 0)])
    ids = ids[ids > 0]
    if not len(ids):
        raise InfeasibleNoseError("infeasible spatial nose: no root-connected millable foam core")
    core = np.isin(lab, ids)
    core &= ~required
    log("grid", drawn.shape, "drawn", drawn.sum() * H_MM ** 3,
        "required", required.sum() * H_MM ** 3, "core", core.sum() * H_MM ** 3,
        "contacts", {k: int(len(v)) for k, v in contacts.items()})

    j0 = int(np.argmin(abs(ys)))
    sl = (slice(None), slice(j0, None), slice(None))
    Sh = drawn[sl]
    coreh = core[sl]
    reqh = required[sl]
    seedh = seed[sl]
    ah = np.broadcast_to(ahead, drawn.shape)[sl]
    rooth = np.broadcast_to(root, drawn.shape)[sl]
    allowed = Sh & ~coreh & ah  # never route a new ABS path into the fixed rear body
    root_targets = np.zeros(Sh.shape, bool)
    root_targets[kref] = allowed[kref]
    ABS = reqh.copy()

    att_h = (drawn & att_mask & ahead)[sl]
    alab, an = components(att_h)
    for ai in range(1, an + 1):
        q = alab == ai
        if q.sum() * H_MM ** 3 < SPECK_MM3 and not np.any(q & seedh):
            continue
        if not _path_add(ABS, allowed, np.argwhere(q & allowed), np.argwhere(root_targets),
                         radius_mm=path_radius):
            raise InfeasibleNoseError(f"infeasible spatial nose: no structural path for attachment {ai}")
        log("structural path", ai, "ABS", ABS.sum() * H_MM ** 3)

    def root_label(A):
        lab, n = components(A & (ah | rooth))
        ids = np.unique(lab[kref][A[kref] & (lab[kref] > 0)])
        ids = ids[ids > 0]
        return lab, n, ids

    for iteration in range(100):
        lab, n, ids = root_label(ABS)
        connected = np.isin(lab, ids) if len(ids) else np.zeros(ABS.shape, bool)
        todo = ABS & ~connected & ah
        if not todo.any():
            break
        lab2, n2 = components(todo)
        comps = []
        for i in range(1, n2 + 1):
            q = lab2 == i
            if q.sum() * H_MM ** 3 < SPECK_MM3:
                continue
            xx = np.where(q.any(axis=(1, 2)))[0]
            comps.append((int(xx.max()), int(q.sum()), i, q))
        if not comps:
            break                           # tiny islands are handled by final verified repair
        comps.sort(key=lambda q: (q[0], q[1]), reverse=True)
        q = comps[0][3]
        targets = root_targets | connected
        cost_before = ABS.copy()
        if not _path_add(ABS, allowed, np.argwhere(q), np.argwhere(targets),
                         radius_mm=path_radius):
            raise InfeasibleNoseError(f"infeasible spatial nose: disconnected ABS component at iteration {iteration}")
        if np.array_equal(cost_before, ABS):
            raise InfeasibleNoseError("infeasible spatial nose: structural path added no material")
    else:
        raise InfeasibleNoseError("infeasible spatial nose: ABS connection did not converge")

    half = ABS
    mask = np.concatenate([half[:, :0:-1], half], axis=1)

    # Thicken any paper-thin ABS shells inward into solid printable ribs/caps
    # (diameter >= 2 * ABS_WALL_RADIUS_MM = 3.0 mm) before foam cleanup runs.
    # For each thin_abs cell inside thick drawn geometry, place the nearest
    # sphere of radius ABS_WALL_RADIUS_MM contained inside drawn & ahead.
    ref_ext = (xs >= ref)[:, None, None] & drawn
    drawn_thick = opening(drawn | ref_ext, radius_mm=ABS_WALL_RADIUS_MM) & ahead
    deep_drawn = (ndimage.distance_transform_edt(np.pad(drawn | ref_ext, 1))[1:-1, 1:-1, 1:-1]
                  * H_MM > ABS_WALL_RADIUS_MM) & ahead
    deep_idx = (ndimage.distance_transform_edt(~deep_drawn, return_indices=True)[1]
                if deep_drawn.any() else None)

    def thicken_abs(cur_mask):
        """Thicken any significant thin ABS shell inward to >= 2*ABS_WALL_RADIUS_MM (bounded, no core cascade)."""
        if deep_idx is None:
            return cur_mask, 0.0
        added_total = 0.0
        for _ in range(2):
            abs_now = drawn & cur_mask & ahead
            opened_abs = opening(abs_now | ref_ext, radius_mm=ABS_WALL_RADIUS_MM) & ahead
            thin_abs = abs_now & ~opened_abs & drawn_thick
            thin_abs_area = thin_abs.sum(axis=(1, 2)) * H_MM * H_MM
            sig_thin_abs = thin_abs & (thin_abs_area > NS.THIN_TOL_MM2)[:, None, None]
            if not sig_thin_abs.any():
                break
            ti = np.argwhere(sig_thin_abs)
            centers = deep_idx[:, ti[:, 0], ti[:, 1], ti[:, 2]].T
            seed_centers = np.zeros(drawn.shape, dtype=bool)
            seed_centers[tuple(centers.T)] = True
            seed_centers |= seed_centers[:, ::-1, :]
            thick_add = (ndimage.distance_transform_edt(~seed_centers) * H_MM
                         <= ABS_WALL_RADIUS_MM) & drawn & ahead
            new_cells = thick_add & ~cur_mask
            if not new_cells.any():
                break
            added_total += float(new_cells.sum() * H_MM ** 3)
            cur_mask = cur_mask | thick_add
        return cur_mask, added_total

    mask, init_thick_mm3 = thicken_abs(mask)
    log("initial ABS thicken added_mm3", init_thick_mm3)

    for clean in range(20):
        foam = drawn & block_ok & ~mask & (ahead | root)
        fo = opening(foam | fixed, radius_mm=foam_radius) & ahead
        lab, n = components(fo)
        ids = np.unique(lab[root & (lab > 0)])
        ids = ids[ids > 0]
        keep = np.isin(lab, ids) if len(ids) else np.zeros(drawn.shape, bool)
        thin_now = foam & ~fo
        thin_now_area = thin_now.sum(axis=(1, 2)) * H_MM * H_MM
        significant_now = thin_now & (thin_now_area > NS.THIN_TOL_MM2)[:, None, None]
        extra = (foam & ~keep) | significant_now
        log("clean", clean, "foam", foam.sum() * H_MM ** 3,
            "root", keep.sum() * H_MM ** 3, "extra ABS", extra.sum() * H_MM ** 3)
        if not extra.any():
            foam = fo
            break
        mask |= extra
    else:
        raise InfeasibleNoseError("infeasible spatial nose: foam cleanup did not converge")

    abs_full = drawn & mask & ahead
    protected = required | seed | att_mask
    foam_rejected = np.zeros(drawn.shape, bool)
    edit_ahead = np.broadcast_to(ahead, drawn.shape)
    allowed_full = drawn & edit_ahead
    face = ndimage.generate_binary_structure(3, 1)
    adopted = 0.0
    bridged = 0.0

    def root_connection(mask, require_mask=None):
        """Root-band connectivity during repair; final evaluation requires one component.

        When require_mask is given, only root-touching components that also contain
        at least one cell of require_mask count as connected, so stray specks lying
        on the Ref A slice with no load-path cells are repaired instead of skipped.
        """
        lab, _n = components(mask)
        ids = np.unique(lab[root & (lab > 0)])
        ids = ids[ids > 0]
        if require_mask is not None and len(ids):
            prot_ids = np.unique(lab[require_mask & (lab > 0)])
            prot_ids = prot_ids[prot_ids > 0]
            kept = np.intersect1d(ids, prot_ids)
            if len(kept):
                ids = kept
        return np.isin(lab, ids) if len(ids) else np.zeros(mask.shape, bool)

    # Foam cleanup and ABS fragment repair are one coupled problem.  In
    # particular, adopting an ABS speck into foam can recreate the thin wall
    # that cleanup just removed.  Re-open and root-check after every repair
    # pass; rejected foam cells stay ABS so adoption cannot cycle forever.
    for repair_iteration in range(60):
        fo = opening(keep | fixed, radius_mm=foam_radius) & ahead
        connected_f = root_connection(fo)
        thin_now = keep & ~fo
        thin_now_area = thin_now.sum(axis=(1, 2)) * H_MM * H_MM
        significant_now = thin_now & (thin_now_area > NS.THIN_TOL_MM2)[:, None, None]
        extra = (keep & ~connected_f) | significant_now | (keep & ~block_ok)
        rear_extra = extra & ~edit_ahead
        if rear_extra.any():
            rear_by_x = {f"{float(xs[k]):.3f}": float(rear_extra[k].sum() * H_MM ** 3)
                         for k in range(len(xs)) if rear_extra[k].any()}
            raise InfeasibleNoseError(
                "infeasible spatial nose: foam repair would change the body behind Ref A",
                metrics={"repair_iteration": repair_iteration,
                         "rear_foam_repair_mm3": float(rear_extra.sum() * H_MM ** 3),
                         "rear_foam_repair_by_x_mm3": rear_by_x,
                         "ahead_foam_repair_mm3": float((extra & edit_ahead).sum() * H_MM ** 3),
                         "abs_volume_mm3": float(abs_full.sum() * H_MM ** 3),
                         "foam_volume_mm3": float(keep.sum() * H_MM ** 3)})
        if extra.any():
            foam_rejected |= extra
            keep &= ~extra
            mask |= extra
            abs_full |= extra & allowed_full
            log("repair", repair_iteration, "rejected foam to ABS",
                float(extra.sum() * H_MM ** 3))
            continue

        # With no extra cells, keep is exactly the opened root-connected foam.
        # Only tiny, unprotected, in-block fragments may be adopted, and only
        # through face contact.  Every other fragment needs a real ABS path.
        connected_a = root_connection(abs_full, require_mask=protected)
        disconnected = abs_full & ~connected_a
        if not disconnected.any():
            break
        lab_d, n_d = components(disconnected)
        deferred = []
        for di in range(1, n_d + 1):
            q = lab_d == di
            volume = float(q.sum() * H_MM ** 3)
            touches = np.any(ndimage.binary_dilation(q, structure=face) & connected_f)
            if (volume < SPECK_MM3 and not np.any(q & (protected | foam_rejected))
                    and np.all(block_ok[q]) and touches):
                abs_full &= ~q
                keep |= q
                mask &= ~q
                connected_f |= q
                adopted += volume
            else:
                deferred.append(q)

        # Recompute connectivity after each path: one path can absorb several
        # old fragments, and must not cause redundant material to be added.
        for q in deferred:
            connected_a = root_connection(abs_full, require_mask=protected)
            if np.any(q & connected_a):
                continue
            targets = connected_a if connected_a.any() else (root & allowed_full)
            before = abs_full.copy()
            if not _path_add(abs_full, allowed_full, np.argwhere(q),
                             np.argwhere(targets & allowed_full), radius_mm=path_radius):
                raise InfeasibleNoseError(
                    f"infeasible spatial nose: no repair path for ABS fragment at iteration {repair_iteration}")
            added = abs_full & ~before
            if not added.any():
                raise InfeasibleNoseError("infeasible spatial nose: ABS repair path added no material")
            foam_rejected |= added & keep
            keep &= ~added
            mask |= added
            bridged += float(added.sum() * H_MM ** 3)
        log("repair", repair_iteration, "adopted", adopted, "bridged", bridged)
    else:
        raise InfeasibleNoseError("infeasible spatial nose: joint foam/ABS repair did not converge")
    log("joint repair complete; adopted foam", adopted, "added ABS paths", bridged,
        "rejected foam", float(foam_rejected.sum() * H_MM ** 3))

    metrics, checks = evaluate_assignment(
        drawn, abs_full, keep, required, seed, att_mask, block_ok,
        xs, ys, zs, ref, block_front, load,
        foam_radius_mm=foam_radius, path_radius_mm=path_radius)
    failed = [k for k, ok in checks.items() if not ok]
    if failed:
        raise InfeasibleNoseError("infeasible spatial nose: " + ", ".join(failed), checks, metrics)

    material_mask = pack_material_mask(xs, ys, zs, drawn, keep, abs_full)
    return {
        "version": PLAN_VERSION,
        "feasible": True,
        "ref_a_mm": ref,
        "x_cut_mm": None,                    # deliberately no planar material boundary
        "foam_len_mm": float(metrics["foam_run_length_mm"]),
        "x_field_front_mm": float(xs[0]),   # body field covers every foam cell; ABS is cut spatially
        "block_front_mm": block_front,
        "layout_reserve_available_mm": float(available),
        "layout_reserve_required_mm": LAYOUT_RESERVE_MM,
        "skin_mm": float(skin_mm),
        "decided_by": "spatial",
        "limits_mm": {"block_design": block_front + NS.BLOCK_MARGIN_MM,
                      "block_referee": block_front + NS.BLOCK_MARGIN_MM + NS.REF_BLOCK_MARGIN_MM},
        "attachment": att,
        "contact_points_per_half": {k: int(len(v)) for k, v in contacts.items()},
        "load_at_mm": load,
        "bond": metrics["foam_root_stress_detail"],
        "abs_bond": metrics["abs_stress_worst"],
        "tenon": None,
        "tenon_walls_mm": {},
        "path_radius_mm": path_radius,
        "foam_radius_mm": foam_radius,
        "core_radius_mm": core_radius,
        "joint_collar_extra_mm": collar_extra,
        "boolean_overlap_mm": NS.OVERLAP_MM,  # mesh-only; excluded from this base assignment and its masses
        "foam_nose_drawn_cm3": float(metrics["foam_volume_mm3"] / 1e3),
        "abs_nose_drawn_cm3": float(metrics["abs_volume_mm3"] / 1e3),
        "metrics": metrics,
        "checks": checks,
        "material_mask": material_mask,
    }


MESH_SPECK_MM3 = 1e-6


def _signed_distance_mm(mask):
    """Negative inside a boolean grid, positive outside, with an explicit air border."""
    padded = np.pad(np.asarray(mask, dtype=bool), 1, constant_values=False)
    distance = (ndimage.distance_transform_edt(~padded)
                - ndimage.distance_transform_edt(padded)) * H_MM
    return distance[1:-1, 1:-1, 1:-1]


def _mesh_from_field(field, xs, ys, zs):
    """Marching cubes in mm without welding away degenerate-isosurface topology.

    Rule-cap planes can put samples exactly on phi=0.  Those samples are outside
    in the packed assignment (phi < 0), so move only exact zeros a negligible
    distance to the same, positive side before extraction.  In particular, do
    not flip their material classification or smooth the drawn exterior here.
    """
    import trimesh
    from skimage import measure
    field = np.array(field, dtype=float, copy=True)
    diagnostics = {
        "shape": list(field.shape),
        "finite_samples": int(np.isfinite(field).sum()),
        "negative_samples": int((field < 0).sum()),
        "zero_samples": int((field == 0).sum()),
        "field_min_mm": float(np.nanmin(field)),
        "field_max_mm": float(np.nanmax(field)),
    }
    if not np.all(np.isfinite(field)) or not np.any(field < 0):
        raise InfeasibleNoseError(
            "infeasible spatial nose: material field has no finite closed interior",
            metrics=diagnostics)
    # At mm-scale float32 manifold coordinates, a smaller nudge can still weld
    # the interpolated vertex back onto its grid neighbour.
    field[field == 0.0] = H_MM * 1e-3
    padded = np.pad(field, 1, constant_values=1.0)
    try:
        vertices, faces, _normals, _values = measure.marching_cubes(
            padded, 0.0, spacing=(H_MM, H_MM, H_MM))
    except Exception as exc:
        raise InfeasibleNoseError(
            "infeasible spatial nose: marching cubes failed: " + str(exc),
            metrics=diagnostics) from exc
    vertices = vertices - H_MM + np.array([xs[0], ys[0], zs[0]])
    # skimage already shares marching-cubes vertices.  trimesh process=True can
    # weld distinct near-zero intersections and open the very holes we must reject.
    mesh = trimesh.Trimesh(vertices, faces[:, ::-1], process=False)
    if mesh.volume < 0:
        mesh.invert()
    diagnostics.update({
        "vertices": int(len(mesh.vertices)), "faces": int(len(mesh.faces)),
        "watertight": bool(mesh.is_watertight),
        "winding_consistent": bool(mesh.is_winding_consistent),
        "volume_mm3": float(mesh.volume),
    })
    if not len(mesh.faces) or not mesh.is_volume:
        raise InfeasibleNoseError(
            "infeasible spatial nose: material field did not make a closed volume",
            metrics=diagnostics)
    mesh.metadata["nose_spatial_field"] = diagnostics
    return mesh


def _manifold_mm(mesh):
    import manifold3d as mf
    M = mf.Manifold(mf.Mesh(
        vert_properties=np.asarray(mesh.vertices, dtype=np.float32),
        tri_verts=np.asarray(mesh.faces, dtype=np.uint32)))
    if M.status() != mf.Error.NoError or M.is_empty() or M.volume() <= 0:
        raise InfeasibleNoseError(
            "infeasible spatial nose: invalid manifold after float32 conversion",
            metrics={"status": str(M.status()), "empty": bool(M.is_empty()),
                     "volume_mm3": float(M.volume()),
                     "field": dict(mesh.metadata.get("nose_spatial_field", {}))})
    # The established planar builder uses the same 0.01 mm cleanup to keep
    # float32/STL-scale edges closed through subsequent Boolean operations.
    M = M.simplify(0.01)
    if M.status() != mf.Error.NoError or M.is_empty() or M.volume() <= 0:
        raise InfeasibleNoseError(
            "infeasible spatial nose: manifold cleanup did not preserve a closed solid",
            metrics={"status": str(M.status()), "empty": bool(M.is_empty()),
                     "volume_mm3": float(M.volume())})
    return M


def drawn_field(ff, p):
    """Recompute and verify the exact drawn field associated with the packed mask."""
    xs, ys, zs, drawn, _foam, _abs = decode_material_mask(p)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    phi = NS.drawn_phi(ff, float(p["ref_a_mm"]), X, Y, Z, p.get("skin_mm", 0.0))
    del X, Y, Z
    if not np.array_equal(phi < 0, drawn):
        raise ValueError("freeform shape does not match the spatial plan's drawn-mask checksum")
    return phi, (xs, ys, zs)


def drawn_manifold(ff, p):
    phi, (xs, ys, zs) = drawn_field(ff, p)
    return _manifold_mm(_mesh_from_field(phi, xs, ys, zs))


def material_clip_manifold(p, printed=False):
    """A clip solid for the base ABS or its mesh-only print overlap.

    Every cell outside the drawn shape ahead of Ref A belongs to the clip, so
    the intersection with drawn_manifold gets its exterior exclusively from smooth
    drawn_phi; only internal foam/ABS boundaries come from the mask.  Cells at
    or behind Ref A are fixed rear-body context and must never enter the clip.
    """
    xs, ys, zs, drawn, _foam, abs_mask = decode_material_mask(p)
    ahead = (xs < float(p["ref_a_mm"]))[:, None, None]
    if printed:
        distance = ndimage.distance_transform_edt(~abs_mask) * H_MM
        overlap = float(p.get("boolean_overlap_mm", NS.OVERLAP_MM))
        clip = ((distance <= overlap) | abs_mask | ~drawn) & ahead
    else:
        clip = (abs_mask | ~drawn) & ahead
    field = _signed_distance_mm(clip)
    return _manifold_mm(_mesh_from_field(field, xs, ys, zs))


def _ahead_clip_box(p):
    """Exact half-space ending at Ref A so the rear-body context never leaks into ABS."""
    ref = float(p["ref_a_mm"])
    return NS._cube(-500.0, ref, -500.0, 500.0, -500.0, 500.0)


def _checked_material(M, name):
    pieces = sorted((q for q in M.decompose() if q.volume() > 0),
                    key=lambda q: q.volume(), reverse=True)
    if not pieces:
        raise InfeasibleNoseError(f"infeasible spatial nose: empty {name} mesh")
    significant = [q for q in pieces if q.volume() > MESH_SPECK_MM3]
    if len(significant) != 1:
        raise InfeasibleNoseError(
            f"infeasible spatial nose: {name} mesh has {len(significant)} significant components",
            metrics={"component_volumes_mm3": [float(q.volume()) for q in significant]})
    report = {
        "volume_mm3": float(sum(q.volume() for q in pieces)),
        "component_count": int(len(pieces)),
        "significant_component_count": int(len(significant)),
        "speck_volume_mm3": float(sum(q.volume() for q in pieces if q.volume() <= MESH_SPECK_MM3)),
    }
    return M, report


def material_manifold(ff, p, printed=False):
    name = "print" if printed else "base ABS"
    drawn = drawn_manifold(ff, p) ^ _ahead_clip_box(p)
    M = drawn ^ material_clip_manifold(p, printed=printed)
    return _checked_material(M, name)


def material_meshes(ff, p):
    """Return base ABS and print manifolds in mm plus auditable mesh metrics."""
    drawn = drawn_manifold(ff, p) ^ _ahead_clip_box(p)
    base, base_report = _checked_material(drawn ^ material_clip_manifold(p, False), "base ABS")
    printed, print_report = _checked_material(drawn ^ material_clip_manifold(p, True), "print")
    if printed.volume() + 1e-6 < base.volume():
        raise InfeasibleNoseError("infeasible spatial nose: print overlap removed base ABS material")
    overlap_only = float((printed - base).volume())
    report = {"base": base_report, "print": print_report,
              "boolean_overlap_only_mm3": overlap_only}
    return base, printed, report


def cut_body(half_m, p, ff):
    """Subtract base ABS from the right-half body; return (foam body, no tenon)."""
    if ff is None:
        raise ValueError("spatial cut_body requires the freeform associated with the plan")
    base, report = material_manifold(ff, p, printed=False)
    abs_half = base ^ NS._cube(-500.0, 500.0, 0.0, 500.0, -500.0, 500.0)
    body = NS._man(half_m)
    cut = body - abs_half
    removed = float(body.volume() - cut.volume())
    expected_max = float(base.volume() / 2.0)
    if cut.volume() <= 0 or removed < -1e-6 or removed > expected_max + max(0.5, 0.02 * expected_max):
        raise InfeasibleNoseError(
            "infeasible spatial nose: body/ABS Boolean removed an unexpected volume",
            metrics={"removed_mm3": removed, "base_half_mm3": expected_max,
                     "remaining_mm3": float(cut.volume())})
    out = NS._closed(cut)
    out.metadata["nose_spatial_cut"] = dict(
        report, removed_mm3=removed, base_half_mm3=expected_max,
        remaining_mm3=float(cut.volume()))
    return out, None


def printed_nose(ff, p, tenon_half_m=None):
    """The spatial print in metres; version 2 has no tenon."""
    if tenon_half_m is not None:
        raise ValueError("version-2 spatial noses do not accept a planar tenon")
    M, report = material_manifold(ff, p, printed=True)
    half = M ^ NS._cube(-500.0, 500.0, 0.0, 500.0, -500.0, 500.0)
    full_out = NS._closed(M)
    half_out = NS._closed(half)
    full_out.metadata["nose_spatial_print"] = dict(report)
    half_out.metadata["nose_spatial_print"] = dict(report)
    return {"nose": half_out, "_full": full_out}


def printed_mass_com(half_m, p, rho_g_cm3, shell_wall_mm=None):
    """Solid base-ABS mass, excluding the Boolean-only overlap; pylons are weighed separately."""
    if shell_wall_mm is not None:
        raise ValueError("version-2 spatial ABS load paths are solid; shell weighting is legacy-v1 only")
    M = NS._man(half_m) ^ material_clip_manifold(p, printed=False)
    volume = float(M.volume())
    if volume <= 1e-9:
        raise InfeasibleNoseError("infeasible spatial nose: base-ABS mass clip is empty")
    centre = NS._manifold_centroid_mm(M)
    mass_kg = 2.0 * volume / 1e3 * float(rho_g_cm3) * 1e-3
    return mass_kg, (float(centre[0]) / 1e3, 0.0, float(centre[2]) / 1e3)


def verify_referee_block(p, measurement):
    """Verify the measured block without moving or remapping the spatial assignment."""
    if measurement is None:
        raise InfeasibleNoseError(
            "infeasible spatial nose: the referee block could not be measured",
            {"referee_block": False})
    front = float(measurement["front_mm"])
    axis_z = float(measurement["axis_z_mm"])
    from geometry_contract import CHAMBER_AXIS_Z_MM
    xs, ys, zs, _drawn, foam, _abs = decode_material_mask(p)
    X = xs[:, None, None]
    Y = ys[None, :, None]
    Z = zs[None, None, :]
    margin = NS.REF_BLOCK_MARGIN_MM
    section_ok = NS._foam_ok(Y, Z - (axis_z - CHAMBER_AXIS_Z_MM)) < 0
    block_ok = (X >= front + margin) & section_ok
    outside = foam & ~block_ok
    outside_volume = float(outside.sum() * H_MM ** 3)
    report = {
        "design_front_mm": float(p.get("block_front_design_mm", p["block_front_mm"])),
        "measured_front_mm": front,
        "measured_axis_z_mm": axis_z,
        "required_front_margin_mm": float(margin),
        "referee_reserve_available_mm": float(p["ref_a_mm"] - front),
        "foam_outside_mm3": outside_volume,
        "pass": bool(outside_volume <= 1e-9),
    }
    checks = dict(p.get("checks") or {})
    checks["referee_block"] = report["pass"]
    if not report["pass"]:
        raise InfeasibleNoseError(
            f"infeasible spatial nose: {outside_volume:.6f} mm3 of foam lies outside the measured referee block",
            checks, {"referee_block": report})
    q = dict(p)
    q["block_front_design_mm"] = report["design_front_mm"]
    q["block_front_mm"] = front
    q["limits_mm"] = dict(p.get("limits_mm") or {}, block_referee=front + margin)
    q["checks"] = checks
    q["referee_block"] = report
    return q


def gates(p):
    """Numeric margins for the version-2 assignment; zero is a passing boundary."""
    m = p["metrics"]
    reserve = (p.get("referee_block") or {}).get(
        "referee_reserve_available_mm", m["layout_reserve_available_mm"])
    partition_violation = max(m["unassigned_drawn_mm3"], m["overlapping_materials_mm3"],
                              m["abs_outside_drawn_mm3"])
    return {
        "nose_joint_foam_stress": float(NS.FOAM_BOND_MPA - m["foam_root_stress_mpa"]),
        "nose_joint_abs_stress": float(NS.ABS_ALLOW_MPA - m["abs_stress_max_mpa"]),
        "nose_foam_inside_block": float(reserve - p["layout_reserve_required_mm"]),
        "nose_foam_not_thin": float(NS.THIN_TOL_MM2 - m["foam_thin_max_section_area_mm2"]),
        "nose_foam_continuous_run": float(m["foam_run_length_mm"] - MIN_FOAM_RUN_MM),
        "nose_spatial_contact_coverage": float(-m["contact_uncovered_mm3"]),
        "nose_spatial_required_coverage": float(-m["required_uncovered_mm3"]),
        "nose_spatial_abs_root_connected": float(-m["abs_components"]["disconnected_volume_mm3"]),
        "nose_spatial_foam_root_connected": float(-m["foam_components"]["disconnected_volume_mm3"]),
        "nose_spatial_drawn_partition": float(-partition_violation),
    }
