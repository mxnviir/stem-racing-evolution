"""Continuous-foam / minimal-ABS spatial nose planning (version 2).

The drawn outer shape remains nose_split.drawn_phi.  This module assigns every
0.25 mm cell ahead of Ref A to root-connected foam or printed ABS, using actual
wing/support contacts, sized structural paths, and non-millable regions.  The
packed mask is the single base assignment for later cutting, printing and mass
weighting.  Boolean-only print overlap is deliberately not part of this mask.

New infeasible layouts raise InfeasibleNoseError; this module never silently
turns them into an all-ABS nose.  Version-1 planar plans remain in nose_split.
"""
from __future__ import annotations

import base64
import hashlib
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
MIN_FOAM_RUN_MM = 3.25       # 3 mm wall + one 0.25 mm cell
LAYOUT_RESERVE_MM = 4.75     # run + 1.0 design-block + 0.5 referee-block margins
SPECK_MM3 = 0.25
PLAN_VERSION = 2
MASK_VERSION = 1


class InfeasibleNoseError(ValueError):
    """A spatial assignment failed explicit feasibility checks."""

    def __init__(self, message, checks=None, metrics=None):
        super().__init__(message)
        self.checks = dict(checks or {})
        self.metrics = dict(metrics or {})


def is_spatial(p):
    return bool(p and p.get("version") == PLAN_VERSION and p.get("material_mask"))


def opening(S, radius_mm=PATH_RADIUS_MM):
    r = radius_mm / H_MM
    core = ndimage.distance_transform_edt(np.pad(S, 1)) > r
    opened = ndimage.distance_transform_edt(~core) <= r
    return S & opened[1:-1, 1:-1, 1:-1]


def components(S):
    return ndimage.label(S, structure=np.ones((3, 3, 3), dtype=bool))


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


def foam_weight_at_points(p, points_mm):
    """Trilinear foam fraction sampled from the same base mask used for cutting."""
    pts = np.asarray(points_mm, dtype=float).reshape(-1, 3)
    xs, ys, zs, _drawn, foam, _abs = decode_material_mask(p)
    h = float(p["material_mask"]["h_mm"])
    origin = np.array([xs[0], ys[0], zs[0]])
    out = np.ones(len(pts), dtype=float)       # the body behind Ref A is foam
    ahead = pts[:, 0] < float(p["ref_a_mm"])
    if ahead.any():
        coords = ((pts[ahead] - origin) / h).T
        out[ahead] = ndimage.map_coordinates(
            foam.astype(float), coords, order=1, mode="constant", cval=0.0, prefilter=False)
    return np.clip(out, 0.0, 1.0)


def _public_components(metrics):
    return {k: v for k, v in metrics.items() if k not in ("label", "connected")}


def _component_metrics(mask, xs, ys, zs, ref, h, contact=None):
    structure = np.ones((3, 3, 3), dtype=bool)
    lab, n = ndimage.label(mask, structure=structure)
    sizes = np.bincount(lab.ravel(), minlength=n + 1)[1:].astype(float) * h ** 3
    root = ((xs >= ref - h) & (xs <= ref + h))[:, None, None]
    root = np.broadcast_to(root, mask.shape)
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
                        xs, ys, zs, ref, block_front, load):
    """Measure one base assignment; no check is relaxed to obtain a pass."""
    h = H_MM
    ahead = (xs < ref)[:, None, None]
    root = ((xs >= ref - h) & (xs <= ref + h))[:, None, None]
    kref = int(np.searchsorted(xs, ref)) - 1
    contact = seed & drawn & ahead
    required_full = required & drawn & ahead
    attachment_full = att & drawn & ahead
    abs_components = _component_metrics(abs_mask, xs, ys, zs, ref, h, contact)
    foam_components = _component_metrics(foam & (ahead | root), xs, ys, zs, ref, h)
    connected_abs = abs_components["connected"]
    connected_foam = foam_components["connected"]

    opened_foam = opening(foam)
    thin_foam = foam & ~opened_foam
    thin_area = thin_foam.sum(axis=(1, 2)) * h * h
    areas = connected_foam.sum(axis=(1, 2)) * h * h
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
        "foam_root_stress_mpa": foam_root_util,
        "foam_root_stress_detail": foam_root_stress,
        "foam_run_start_mm": float(xs[start]) if continuous else None,
        "foam_run_end_mm": float(xs[kref]) if continuous else None,
        "foam_run_length_mm": run_length,
        "foam_run_min_area_mm2": min_run_area,
        "foam_outside_block_mm3": float(foam_outside_block.sum() * h ** 3),
        "foam_thin_volume_mm3": float(thin_foam.sum() * h ** 3),
        "foam_thin_max_section_area_mm2": float(thin_area.max()) if thin_area.size else 0.0,
        "block_front_mm": float(block_front),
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
        "abs_root_connected": abs_components["disconnected_volume_mm3"] <= 1e-9,
        "no_significant_disconnected_abs": abs_components["significant_disconnected_count"] == 0,
        "no_abs_grid_specks": abs_components["speck_count"] == 0,
        "abs_stress": abs_util is not None and abs_util <= NS.ABS_ALLOW_MPA,
        "foam_root_connected": foam_root_area > 0 and foam_components["disconnected_volume_mm3"] <= 1e-9,
        "foam_continuous_run": run_length >= MIN_FOAM_RUN_MM - 1e-9,
        "foam_inside_block": metrics["foam_outside_block_mm3"] <= 1e-9,
        "foam_wall": metrics["foam_thin_max_section_area_mm2"] <= NS.THIN_TOL_MM2,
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
    mcp = MCP_Geometric(cost, fully_connected=True)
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
    xs, ys, zs = NS._grid(x0, ref + 1.0, H_MM)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    drawn = NS.drawn_phi(ff, ref, X, Y, Z, skin_mm) < 0
    block_ok = ((X >= block_front + NS.BLOCK_MARGIN_MM)
                & (NS._foam_ok(Y, Z) < 0))
    opened = opening(drawn)
    del X, Y, Z
    ahead = (xs < ref)[:, None, None]
    root = ((xs >= ref - H_MM) & (xs <= ref + H_MM))[:, None, None]
    kref = int(np.searchsorted(xs, ref)) - 1

    seed = np.zeros(drawn.shape, bool)
    if len(pts):
        ijk = np.rint((pts - np.array([xs[0], ys[0], zs[0]])) / H_MM).astype(int)
        ok = np.all((ijk >= 0) & (ijk < np.array(drawn.shape)), axis=1)
        ijk = ijk[ok]
        seed[tuple(ijk.T)] = True
    if not np.allclose(ys, -ys[::-1]):
        raise ValueError("nose grid is not symmetric about y=0")
    seed |= seed[:, ::-1, :]
    if seed.any():
        att_mask = ndimage.distance_transform_edt(~seed) * H_MM <= NS.COLLAR_MM + 2 * H_MM
        near = ndimage.distance_transform_edt(~drawn) * H_MM <= NS.COLLAR_MM + 2 * H_MM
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
    core0 = ndimage.distance_transform_edt(candidate) * H_MM > CORE_RADIUS_MM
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
    allowed = Sh & ~coreh
    root_targets = np.zeros(Sh.shape, bool)
    root_targets[kref] = allowed[kref]
    ABS = reqh.copy()

    att_h = (drawn & att_mask & ahead)[sl]
    alab, an = components(att_h)
    for ai in range(1, an + 1):
        q = alab == ai
        if q.sum() * H_MM ** 3 < SPECK_MM3 and not np.any(q & seedh):
            continue
        if not _path_add(ABS, allowed, np.argwhere(q & allowed), np.argwhere(root_targets)):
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
        if not _path_add(ABS, allowed, np.argwhere(q), np.argwhere(targets)):
            raise InfeasibleNoseError(f"infeasible spatial nose: disconnected ABS component at iteration {iteration}")
        if np.array_equal(cost_before, ABS):
            raise InfeasibleNoseError("infeasible spatial nose: structural path added no material")
    else:
        raise InfeasibleNoseError("infeasible spatial nose: ABS connection did not converge")

    half = ABS
    mask = np.concatenate([half[:, :0:-1], half], axis=1)
    for clean in range(20):
        foam = drawn & block_ok & ~mask & (ahead | root)
        fo = opening(foam)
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
    adopted = 0.0
    for _repair_iteration in range(20):
        lab_a, _n_a = components(abs_full)
        ids_a = np.unique(lab_a[root & (lab_a > 0)])
        ids_a = ids_a[ids_a > 0]
        connected_a = np.isin(lab_a, ids_a) if len(ids_a) else np.zeros(abs_full.shape, bool)
        disconnected = abs_full & ~connected_a
        lab_d, n_d = components(disconnected)
        lab_f, _n_f = components(keep)
        ids_f = np.unique(lab_f[root & (lab_f > 0)])
        ids_f = ids_f[ids_f > 0]
        connected_f = np.isin(lab_f, ids_f) if len(ids_f) else np.zeros(keep.shape, bool)
        changed = False
        for di in range(1, n_d + 1):
            q = lab_d == di
            volume = float(q.sum() * H_MM ** 3)
            if volume >= SPECK_MM3 or np.any(q & protected):
                continue
            touches = np.any(ndimage.binary_dilation(q, structure=np.ones((3, 3, 3), bool)) & connected_f)
            if not touches:
                continue
            abs_full &= ~q
            keep |= q
            mask &= ~q
            adopted += volume
            changed = True
        if not changed:
            break
    else:
        raise InfeasibleNoseError("infeasible spatial nose: ABS speck repair did not converge")
    log("adopted cleanup specks to connected foam", adopted)

    metrics, checks = evaluate_assignment(
        drawn, abs_full, keep, required, seed, att_mask, block_ok,
        xs, ys, zs, ref, block_front, load)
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
        "path_radius_mm": PATH_RADIUS_MM,
        "core_radius_mm": CORE_RADIUS_MM,
        "boolean_overlap_mm": NS.OVERLAP_MM,  # mesh-only; excluded from this base assignment and its masses
        "foam_nose_drawn_cm3": float(metrics["foam_volume_mm3"] / 1e3),
        "abs_nose_drawn_cm3": float(metrics["abs_volume_mm3"] / 1e3),
        "metrics": metrics,
        "checks": checks,
        "material_mask": material_mask,
    }
