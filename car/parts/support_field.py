"""support_field.py -- the wings' supports as a FIELD the searches design (owner 2026-11-28 / 2026-11-29).

"Start building the free form geometry builder for the wing support structures" (owner 2026-11-29); the design and its
rules: evo_patches/wing_field/WING_FIELD.md. The supports of a wing are the solid where

    P(p) = seed(p) - AMP_MM * sum_j u_j exp(-|p - c_j|^2 / 2 sigma^2) < 0

- seed: the signed distance of the strut engine's own supports (rear_wing_engine), or nothing;
- c_j: control points on a lattice FIXED relative to the car's reference planes (rear: Ref B; front: Ref A), so a
  genome's numbers mean the same place on every layout;
- u_j in [-1, 1]: the numbers the searches move (evolution's moves, the adjoint later). u > 0 grows material round its
  point, u < 0 removes it: one leg or two, a fairing, a bridge, a pod-like foot, a hole -- any topology they reach.

What is kept (support_solid): only inside the zone where the rules allow a support, walls at least the print wall,
only pieces that join the wing to the body. Where the plastic meets the foam's outside, a rolling-ball fillet of the
6.35 mm ball's radius is filled with plastic (appendage.joint without the pocket). Hard limits, never objectives:
- strength: voxel FE of wing + support under wing_strut's load case at the wing, both vertical signs, glued where it
  touches the body; von Mises <= 20 MPa (ABS, as wing_strut and support_engine);
- the cartridge chamber's 3 mm foam wall is never plastic (T5.5);
- joined: at least one piece from the wing to the body.

u = 0 everywhere returns the strut engine's supports untouched: today's car exactly.

NOT YET (stated, 2026-11-29): the exact milled POCKET (the plastic as the positive of a ball-cut cavity in the foam,
WING_FIELD.md section 4). First version: the support is glued on the foam's surface with the fillet. The pocket changes
the body file and its mass; it comes next. The front wing's zone is built the same way (build_front), its base is the
printed nose.
"""
from __future__ import annotations

import numpy as np

import appendage as AP

H_MM = 0.5                         # the field's grid (WING_FIELD.md's rear prototype)
FE_FACTOR_H05 = 1.15               # measured: on a 2 mm cantilever, 4 cells across, the 0.5 mm grid reads 13.2 MPa
                                   # against beam theory's 15.0 (the 0.25 mm grid 15.5): stresses are scaled up by this
CENTRE_CLEAR_MM = 2.5              # team rule: nothing on a rear wing's centre line
MARGIN_MM = 0.3 + H_MM             # the voxel surface (marching cubes, smoothed) stands up to ~half a cell proud of the
                                   # last solid cell: measured 0.25 mm over T8.5.1's 15 / 25 mm with 0.3 (sfield1), so
                                   # the zone stops a further cell short of every rule plane
TIP_BAND_MM = 1.5                  # owner 2026-11-29: a rear support touches the wing only at the ends of its tips:
                                   # within this of the tip's end (y), the end face and its edge
CLEAR_AIR_MM = 5.0                 # T9.6: off the tip's joint, no support within this of the wing
SEED_FAR_MM = 3.0                  # the seed's distance is clipped here: away from the engine's struts the field is this
                                   # far from solid everywhere, so a leg the numbers draw can appear ANYWHERE in the zone
                                   # (a leg of u = 1 along a lattice row: AMP 4 mm x 1.57 of summed bumps > 3; about
                                   # 6 mm thick at u = 1, thinner at smaller u, nothing under u ~ 0.5). The zero set at
                                   # u = 0 is unchanged (clipping a distance keeps its sign).

# the lattices, relative to the reference plane (mm): x, y, z axes of control points
REAR_LATTICE = (np.arange(2.0, 40.0, 4.0), np.arange(4.5, 42.0, 4.0), np.arange(2.0, 65.0, 4.0))
FRONT_LATTICE = (np.arange(-38.0, 10.0, 4.0), np.arange(1.0, 15.0, 4.0), np.arange(1.0, 25.0, 4.0))
N_REAR = int(np.prod([len(a) for a in REAR_LATTICE]))
N_FRONT = int(np.prod([len(a) for a in FRONT_LATTICE]))


def lattice(axes, ref_x_mm):
    X, Y, Z = np.meshgrid(*axes, indexing="ij")
    return np.c_[X.ravel() + ref_x_mm, Y.ravel(), Z.ravel()]


def _occ(mesh_mm, g):
    return AP.occupancy(mesh_mm, g) if mesh_mm is not None and len(getattr(mesh_mm, "faces", [])) else np.zeros(g.shape, bool)


def _chamber(body_mm):
    """(rim x, depth, radius, axis z) of the cartridge chamber measured on the body (mm), or the block's values."""
    try:
        import legality
        ch = legality.chamber_measures(body_mm)
        if ch:
            return ch["rim_x_mm"], ch["depth_mm"], ch["diameter_area_mm"] / 2.0, ch["axis_z_mm"]
    except Exception:                                    # noqa: BLE001
        pass
    from geometry_contract import MODEL_BLOCK_BORE_DIA_MM, MODEL_BLOCK_BORE_DEPTH_MM, CHAMBER_AXIS_Z_MM
    return float(body_mm.bounds[1, 0]), MODEL_BLOCK_BORE_DEPTH_MM, MODEL_BLOCK_BORE_DIA_MM / 2.0, CHAMBER_AXIS_Z_MM


def _strength(plastic, wing, body, g, load_n):
    """Max von Mises (MPa, both vertical load signs) of wing + support glued where it touches the body."""
    from scipy.ndimage import label as _label
    solid = plastic | wing
    fixed = solid & AP.dilate(body, g.h * 1.01, g.h)
    # Keep only the component(s) of solid attached to fixed so disconnected fillet islands cannot
    # produce a singular stiffness matrix (NaN von Mises, which previously silently passed!).
    lab, _ = _label(solid)
    keep_labs = set(np.unique(lab[fixed])) - {0}
    if not keep_labs:
        return float("inf"), [{"error": "support disconnected from fixed base"}]
    solid = np.isin(lab, list(keep_labs))
    fixed = fixed & solid
    loaded = wing & solid
    worst, info = 0.0, []
    for sz in (1.0, -1.0):
        vm, cell, umax, how = AP.fe_check(solid, fixed, loaded, (load_n[0], load_n[1], sz * load_n[2]), g.h)
        if not np.isfinite(vm):
            vm = float("inf")
        worst = max(worst, vm * (FE_FACTOR_H05 if abs(g.h - 0.5) < 1e-9 else 1.0))
        info.append({"sign_z": sz, "vm_mpa": vm, "u_max_mm": umax, "solver": how})
    return worst, info


def _field_support(u, axes, ref_x, lo, hi, wing_mm, base_mm, seed_meshes, zone_extra, keep_fn):
    """The support (voxels) the numbers draw over [lo, hi] (mm), its fillet, the grid and the masks."""
    g = AP.Grid(lo, hi, H_MM)
    wing = _occ(wing_mm, g)
    base = _occ(base_mm, g)
    X, Y, Z = np.meshgrid(g.xs, g.ys, g.zs, indexing="ij")
    keep = keep_fn(g) if keep_fn else np.zeros(g.shape, bool)
    zone = zone_extra(g, X, Y, Z) & ~keep
    seed = np.zeros(g.shape, bool)
    for m in seed_meshes:
        seed |= _occ(m, g)
    ctrl = lattice(axes, ref_x)
    P = AP.field(np.minimum(AP.sdf(seed, g.h), SEED_FAR_MM) if seed.any() else np.full(g.shape, SEED_FAR_MM),
                 u, ctrl, g)
    sup = AP.support_solid(P, zone, wing, base, g)
    plastic0 = sup & ~base & ~keep
    diag = {"wing_cells": int(wing.sum()), "base_cells": int(base.sum()), "seed_cells": int(seed.sum()),
                           "zone_cells": int(zone.sum()), "field_cells": int(((P < 0) & zone).sum()),
                           "kept_cells": int(sup.sum())}
    closed = AP.closing(base | plastic0, AP.R_MM, g.h)
    near = AP.dilate(plastic0, AP.R_MM + g.h, g.h) & AP.dilate(base, AP.R_MM + g.h, g.h)
    fillet = closed & ~(base | plastic0) & near & zone
    return g, wing, base, keep, zone, plastic0, fillet, diag


def _anchors(wing_mm, base_mm, box_lo, box_hi, n=48, up_only=True):
    """Points (mm, rounded) on the built wing's surface and on the base's surface inside the rule box: where evolution's
    grow move starts and lands a leg (genome.support_anchor). Geometry as built, nothing judged."""
    def pick(m, lo, hi, up):
        P, fi = m.sample(4000, return_index=True, seed=5)
        ok = np.all((P >= lo) & (P <= hi), axis=1)
        if up:
            ok &= m.face_normals[fi][:, 2] > 0.3
        P = P[ok]
        if len(P) > n:
            P = P[np.random.default_rng(0).choice(len(P), n, replace=False)]
        return np.round(P, 2).tolist()
    return {"wing": pick(wing_mm, np.array(box_lo), np.array(box_hi), False),
            "land": pick(base_mm, np.array(box_lo), np.array(box_hi), up_only)}


def _clear_of_wing(z, wocc, joint_occ, g):
    """T8.7 / T9.6 in the field's zone (z, edited in place), as the referee measures it: the wing's surface within
    5.5 mm (3-D) of a support's joint is exempt, every other point of the wing keeps CLEAR_AIR_MM from the support.
    joint_occ: the wing where supports may join it. The exempt wing is taken MARGIN_MM smaller and the clear air
    MARGIN_MM larger (the voxel surface), so a support the field keeps passes the referee."""
    exempt = AP.dilate(joint_occ, 5.5 - MARGIN_MM, g.h) if joint_occ.any() else np.zeros(g.shape, bool)
    rest = wocc & ~exempt
    if rest.any():
        z &= ~AP.dilate(rest, CLEAR_AIR_MM + MARGIN_MM, g.h)
    return z


def build_rear(res, body_m, x_front_mm, W_mm, wheel_rear_m, u, seed="engine"):
    """The rear wing's supports from the field numbers u (N_REAR). res: rear_wing_engine.build's result (metres).
    Returns (support meshes in metres, gates, info). u all zero: the engine's own supports, unchanged."""
    import component_contract as cc
    import wing_strut as ws
    u = np.asarray(u, float)
    if u.size != N_REAR:
        raise ValueError(f"support_field.build_rear: {u.size} numbers, the rear lattice has {N_REAR}")
    mm = lambda m: (lambda c: (c.apply_scale(1e3), c)[1])(m.copy())      # noqa: E731
    wing_mm, body_mm = mm(res["wing"]), mm(body_m)
    ref_b = cc.ref_plane_B(x_front_mm, W_mm)
    body_back = float(body_mm.bounds[1, 0])
    x1 = min(ref_b + cc.REAR_OVERHANG_MAX, body_back) - MARGIN_MM              # T9.4.2, and ahead of the back (T5.6)
    lo = (ref_b, 0.0, 0.0)
    hi = (x1, 42.5 - MARGIN_MM, cc.REAR_Z_MAX - MARGIN_MM)                     # T3.4 width, T9.4.3 height
    y_tip = float(wing_mm.bounds[1, 1])
    anchors = _anchors(wing_mm, body_mm, (ref_b + MARGIN_MM, CENTRE_CLEAR_MM, 0.0), hi)
    anchors["wing"] = [p for p in anchors["wing"] if p[1] >= y_tip - TIP_BAND_MM] or anchors["wing"]   # the tip's end
    if not np.any(u):
        return res["struts"], {}, {"mode": "engine (u = 0)", "anchors": anchors}
    seeds = [mm(s) for s in res["struts"]] if seed == "engine" else []
    rim, depth, r_b, axis_z = _chamber(body_mm)
    wheel_mm = mm(wheel_rear_m) if wheel_rear_m is not None else None

    def zone(g, X, Y, Z):
        import exact_zones as ez
        # Enforce T9.4.1/2, T3.4, T9.4.3, T3.7 track clearance, team centre-line margin, and exact T7.9 zones.
        z = ((X >= ref_b + MARGIN_MM) & (X <= x1)
             & (Y >= CENTRE_CLEAR_MM + MARGIN_MM) & (Y <= hi[1])
             & (Z >= cc.TRACK_CLEARANCE_MIN + MARGIN_MM) & (Z <= hi[2]))
        z &= ez.t79_zones(X, Y, Z, W_mm, x_front_mm) < -MARGIN_MM
        if wheel_mm is not None:                                               # clear of the rear wheel by 1 mm
            z &= ~AP.dilate(_occ(wheel_mm, g), 1.0 + MARGIN_MM, g.h)
        wocc = _occ(wing_mm, g)
        # Owner V11: touch the wing ONLY at the tip end (Y >= y_tip - TIP_BAND_MM).
        # T9.6 as the referee measures it (legality._visibility_checks): points ON THE WING within 5.5 mm (3-D)
        # of where a support joins it are exempt; the rest of the wing keeps 5 mm from the support. So the
        # field keeps CLEAR_AIR_MM + MARGIN_MM from the wing's NON-exempt part (the wing farther than
        # 5.5 - MARGIN_MM from its tip end, where the joints are). Keeping the plastic itself near the tip
        # (d803a53) refused a leg straight down from the tip to a body under it, which the referee passes.
        _clear_of_wing(z, wocc, wocc & (Y >= y_tip - TIP_BAND_MM), g)
        z &= ~(AP.dilate(wocc, 2.0 * g.h, g.h) & (Y < y_tip - TIP_BAND_MM))
        return z

    keep = lambda g: AP.chamber_keep(g, rim, depth, r_b, axis_z)                # noqa: E731  T5.5: 3 mm foam, always
    g, wing, base, keepm, zonem, plastic0, fillet, diag = _field_support(u, REAR_LATTICE, ref_b, lo, hi, wing_mm, body_mm,
                                                                    seeds, zone, keep)
    plastic = plastic0 | fillet
    gates, info = {}, {"mode": "field", "seed": seed, "cells": int(plastic.sum()), "grid_mm": g.h,
                       "diag": diag, "anchors": anchors,
                       "support_mm3": float(plastic0.sum()) * g.h ** 3, "fillet_mm3": float(fillet.sum()) * g.h ** 3}
    gates["field_support_joined"] = 0.0 if plastic0.any() else -1.0
    if not plastic0.any():
        return [], gates, info
    vm, fe = _strength(plastic, wing, base, g, ws.LOAD_N)
    gates["field_support_stress"] = ws.ALLOW_MPA - vm
    gates["field_chamber_keep"] = -float((plastic & keepm).sum()) * g.h ** 3
    info.update(stress_mpa=vm, fe=fe,
                concave_radius_mm3=AP.concave_radius_check(base | plastic, g, region=AP.dilate(plastic, AP.R_MM, g.h)))
    mesh = AP.mesh_of(plastic, g)
    if mesh is None:
        gates["field_support_joined"] = -1.0
        return [], gates, info
    mesh.apply_scale(1e-3)
    return [mesh], gates, info


def build_front(res, nose_m, body_m, x_front_mm, u, seed="engine"):
    """The front wing's supports from the field numbers u (N_FRONT), between the wing and the printed nose (and the
    foam behind its cut). T8.5.1: ahead of Ref A no higher than 25 mm and within 15 mm each side. Returns (pylon mesh
    in metres or None, gates, info); u all zero: the engine's pylons, unchanged."""
    import component_contract as cc
    import wing_strut as ws
    import trimesh
    u = np.asarray(u, float)
    if u.size != N_FRONT:
        raise ValueError(f"support_field.build_front: {u.size} numbers, the front lattice has {N_FRONT}")
    mm = lambda m: (lambda c: (c.apply_scale(1e3), c)[1])(m.copy())      # noqa: E731
    wing_mm = mm(res["wing"])
    base_mm = mm(nose_m) if body_m is None else trimesh.util.concatenate([mm(nose_m), mm(body_m)])
    ref_a = cc.ref_plane_A(x_front_mm)
    x_overhang_min = ref_a - cc.NOSE_OVERHANG_MAX + MARGIN_MM
    lo = (max(float(wing_mm.bounds[0, 0]) - 2.0, x_overhang_min), 0.0, 0.0)
    hi = (ref_a, 15.0 - MARGIN_MM, 25.0 - MARGIN_MM)                           # T8.5.1
    # T8.6.1 (owner, DECISIONS R13): a support may break the front span only in the middle, contiguous with
    # the centreline / nose break, leaving >= 25 mm outboard.
    y_span_lim = float(wing_mm.bounds[1, 1]) - 25.0 - MARGIN_MM
    nose_mm_only = mm(nose_m)
    y_touch = min(y_span_lim, float(nose_mm_only.bounds[1, 1]) + 0.5) if len(getattr(nose_mm_only, "vertices", [])) else y_span_lim
    anchors = _anchors(wing_mm, base_mm, (lo[0], 0.0, cc.TRACK_CLEARANCE_MIN + MARGIN_MM),
                       (ref_a - MARGIN_MM, min(hi[1], max(y_touch, 0.0)), hi[2]), up_only=False)
    if not np.any(u):
        return res.get("pylons"), {}, {"mode": "engine (u = 0)", "anchors": anchors}
    seeds = [mm(res["pylons"])] if (seed == "engine" and res.get("pylons") is not None) else []

    def zone(g, X, Y, Z):
        z = ((X >= x_overhang_min) & (X <= ref_a - MARGIN_MM)
             & (Y <= hi[1]) & (Z >= cc.TRACK_CLEARANCE_MIN + MARGIN_MM) & (Z <= hi[2]))
        # T6.1 (owner O12): out of the tether line's corridor along the car (geometry_contract)
        from geometry_contract import TETHER_CORRIDOR_HALF_Y_MM, TETHER_CORRIDOR_TOP_Z_MM
        z &= ~((Y <= TETHER_CORRIDOR_HALF_Y_MM + MARGIN_MM) & (Z <= TETHER_CORRIDOR_TOP_Z_MM + MARGIN_MM))
        wocc = _occ(wing_mm, g)
        # Touch wing only in the central break (Y <= y_touch); T8.7 clear air from the rest of the wing, measured
        # as the referee does (see build_rear's zone): from the wing outside 5.5 mm of the central joint.
        _clear_of_wing(z, wocc, wocc & (Y <= max(y_touch, 0.0)), g)
        z &= ~(AP.dilate(wocc, 2.0 * g.h, g.h) & (Y > y_touch))
        return z

    g, wing, base, keepm, zonem, plastic0, fillet, diag = _field_support(u, FRONT_LATTICE, ref_a, lo, hi, wing_mm, base_mm,
                                                                    seeds, zone, None)
    plastic = plastic0 | fillet
    gates, info = {}, {"mode": "field", "seed": seed, "cells": int(plastic.sum()), "grid_mm": g.h,
                       "diag": diag, "anchors": anchors,
                       "support_mm3": float(plastic0.sum()) * g.h ** 3}
    gates["field_front_support_joined"] = 0.0 if plastic0.any() else -1.0
    if not plastic0.any():
        return None, gates, info
    vm, fe = _strength(plastic, wing, base, g, ws.LOAD_N)
    gates["field_front_support_stress"] = ws.ALLOW_MPA - vm
    info.update(stress_mpa=vm, fe=fe)
    mesh = AP.mesh_of(plastic, g)
    if mesh is None:
        return None, gates, info
    mesh.apply_scale(1e-3)
    return mesh, gates, info


# ------------------------------------------------------------------ evolution's moves on the numbers
def mutate(u, rng, axes, ref_x, wing_box, land_fn, p_grow=0.3, p_cut=0.15, sigma=0.4):
    """One variation of a support field's numbers (no CFD, no geometry beyond what is given):
    - grow (p_grow): appendage.grow_path from a point in the wing's box to a landing point land_fn(rng) returns
      (on the body or nose): a new connected leg;
    - cut (p_cut): the same path with negative numbers: a leg removed or thinned;
    - otherwise: a smooth local change, N(0, sigma) on the control points within 6 mm of a random one.
    wing_box: ((x0, y0, z0), (x1, y1, z1)) mm, where the wing is. Which move, where, and whether it stays is the CFD's
    (and the referee's) to judge."""
    ctrl = lattice(axes, ref_x)
    u = np.array(u, float, copy=True)
    r = rng.random()
    if r < p_grow + p_cut:
        a = np.array([rng.uniform(wing_box[0][k], wing_box[1][k]) for k in range(3)])
        b = np.asarray(land_fn(rng), float)
        if r < p_grow:
            return AP.grow_path(u, ctrl, a, b, rng)
        return np.clip(u - (AP.grow_path(np.zeros_like(u), ctrl, a, b, rng) > 0) * 1.0, -1, 1)
    c = ctrl[rng.integers(len(ctrl))]
    near = np.linalg.norm(ctrl - c, axis=1) <= 6.0
    u[near] += rng.normal(0, sigma, int(near.sum()))
    return np.clip(u, -1, 1)
