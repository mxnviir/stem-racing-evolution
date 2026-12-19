"""nose_split.py -- (written by evo_patches/nose_material.py) the nose's material, decided per car: milled foam (one piece with the body, from the same
official block) wherever it can be, printed ABS only where it must be. Written into the checkout by
evo_patches/nose_material.py; the why, the rules and the numbers are in evo_patches/NOSE.md.

The nose is still ONE drawn shape (the free-form field ahead of Ref A, car/body/freeform.py): the front wing is
designed against it exactly as before (front_wing_engine.build on freeform.build_nose), and every T8 rule is
measured on the union. Only the material inside it is split, by one plane x = x_cut (car frame, mm):

  ahead of x_cut   printed ABS: it holds the front wing (where the wing runs through the nose, where its struts
                   or underside pylons land, plus COLLAR_MM of ABS behind them, the joint checked against the
                   strut generator's load case), and everything outside the official block (the block's front is
                   223 mm ahead of the rear face) or thinner than the foam's 3 mm wall.
  behind x_cut     foam: the body's own field, milled with the body (same masks, same 3-axis ball, same skin),
                   so between x_cut and Ref A there is no joint at all; the foam meets the print at x_cut, flush.

x_cut = the most rearward of those limits, never behind Ref A (x_cut = Ref A: the whole nose is printed, as
before, but the body's front face is cut exactly and the print fills to it, so the junction is flush).
The print is glued to the foam on the whole x_cut face and by a tenon (joints.nose_part's 8 x 8 mm, from the
underside up to the section's centre) in a pocket milled from the bottom.

plan()          the decision (pure numbers, JSON): x_cut, why, the tenon, the joint's stresses.
field_front()   how far ahead of x_cut the body's field runs (LAP_MM), so that the mesh's rounding of the
                field's front edge is cut off and the foam's face at x_cut is sharp.
cut_body()      the milled body's half mesh cut exactly at x_cut, the tenon's pocket taken out (and the tenon).
printed_nose()  the printed piece: the same field ahead of x_cut (OVERLAP_MM into the foam), with the tenon.
foam_weight()   per-cell weight for unified_phi.compute_mass_com: the field's cells ahead of x_cut and in the
                pocket are not foam (they are printed, weighed at the printed density).
"""
from __future__ import annotations

import math

import numpy as np

H_MM = 0.25                  # grid the nose is evaluated on (as freeform.build_nose)
LAP_MM = 5.0                 # the body's field runs this far ahead of x_cut; the mesh is cut at x_cut
OVERLAP_MM = 0.3             # the printed piece runs this far into the foam (one closed solid in the union)
BLOCK_MARGIN_MM = 1.0        # plan(): foam this far inside the block's DESIGN front (rear face - 223) ...
REF_BLOCK_MARGIN_MM = 0.5    # fit_to_block(): ... and this far inside the block as the REFEREE places it on the built
                             # body (the measured bore end + 52 - 223: 1.2-2.3 mm aft of the design front on the
                             # 1 mm grid, sweep3; the bore is drawn a cell long and its closed end gauged at 0.6 r)
COLLAR_MM = 1.2              # ABS behind the last point the wing / its supports touch (load-bearing minimum)
TENON_LEN_MM = 8.0           # joints.nose_part: 8 mm aft of the joint face ...
TENON_HALF_W_MM = 4.0        # ... 8 mm wide (the 6.35 mm ball needs >= 6.35) ...
TENON_MIN_HALF_W_MM = 3.175 + 0.15   # ... never under the ball plus the glue gap
TENON_MIN_H_MM = 3.0
FOAM_WALL_MM = 3.0           # rules_constants.MACHINED_MIN_WALL_MM / geometry_contract.MIN_MACHINED_WALL_MM
THIN_TOL_MM2 = 1.0           # a section with more than this under the 3 mm wall is thin (rounded edges: less)
Y_CAP_MM, Z_CAP_MM = 14.5, 24.5      # unified_phi.build_rule_masks' T8.5.1 cap on the body's field
Z_TRACK_MM = 1.7             # T3.7's 1.5 mm + freeform.MARGIN_MM
NOSE_OVERHANG_MM = 40.0      # T8.2
LOAD_N = (1.0, 0.5, 2.0)     # wing_strut.LOAD_N: per strut / half wing at the wing: drag, side, down
N_HALVES = 2                 # both halves of the wing load the nose (side loads taken the same way: crosswind)
FOAM_BOND_MPA = 0.5          # support_engine.FOAM_BEARING_MPA: the foam side of a glued face (assumption)
ABS_ALLOW_MPA = 20.0         # wing_strut.ALLOW_MPA
BLOCK_LENGTH_MM = 223.0      # rules_constants.BLOCK_LENGTH_MM


def _block():
    from geometry_contract import (CHAMBER_AXIS_Z_MM, MODEL_BLOCK_BORE_ABOVE_BOTTOM_MM,
                                   MODEL_BLOCK_SLOT_DEPTH_MM, MODEL_BLOCK_SLOT_WIDTH_MM)
    z0 = CHAMBER_AXIS_Z_MM - MODEL_BLOCK_BORE_ABOVE_BOTTOM_MM
    return z0, MODEL_BLOCK_SLOT_WIDTH_MM / 2.0, z0 + MODEL_BLOCK_SLOT_DEPTH_MM


def _grid(x0, x1, h=H_MM):
    xs = np.arange(x0, x1 + 0.5 * h, h)
    ys = np.arange(-Y_CAP_MM - 1.0, Y_CAP_MM + 1.0 + 0.5 * h, h)
    ys = ys - ys[np.argmin(np.abs(ys))]                    # a cell centred on y = 0
    zs = np.arange(0.0, Z_CAP_MM + 1.5 + 0.5 * h, h)
    return xs, ys, zs


def drawn_phi(ff, ref_a, X, Y, Z, skin_mm=0.0):
    """The drawn nose and body (mm, negative inside) as the body's field sees it ahead of Ref A: the free-form
    field less the skin, inside T8.5.1's cap (|y| 14.5, z 24.5), T3.7 and T8.2, and out of T6.1's tether corridor
    (the printed nose was drawn into the line's path: 8 of 18 seeds, geo_fix4)."""
    import freeform as fr
    phi = fr.field(ff, X, Y, Z, ff.x_tip_mm, ff.x_rear_mm) - skin_mm
    # Extend T8.5.1 cap past ref_a + OVERLAP_MM + H_MM so marching cubes never interpolates
    # across an uncapped X > ref_a slice into x < ref_a (fixes OS5/OS8/OS10/streamline1).
    cap = np.where(X <= ref_a + OVERLAP_MM + H_MM, np.maximum(np.abs(Y) - Y_CAP_MM, Z - Z_CAP_MM), -1e3)
    from geometry_contract import TETHER_CORRIDOR_HALF_Y_MM, TETHER_CORRIDOR_TOP_Z_MM
    tether = np.minimum(TETHER_CORRIDOR_HALF_Y_MM - np.abs(Y), TETHER_CORRIDOR_TOP_Z_MM - Z)   # T6.1: > 0 inside
    box = np.maximum.reduce([cap, Z_TRACK_MM - Z, (ref_a - NOSE_OVERHANG_MM + 0.2) - X, tether])
    return np.maximum(phi, box)


def _foam_ok(Y, Z):
    """Inside the block's section (above its underside, out of its 6 x 6 mm slot): signed, mm, negative inside."""
    zb, sh, st = _block()
    slot = np.minimum(sh - np.abs(Y), st - Z)                 # > 0 inside the slot
    return np.maximum(zb - Z, slot)


def _sections(S, ys, zs, h=H_MM):
    """Per x: area (mm2), centroid z, I about y and z (mm4), extreme fibres (mm), from a boolean (x, y, z) solid."""
    Yg, Zg = np.meshgrid(ys, zs, indexing="ij")
    out = []
    for k in range(S.shape[0]):
        m = S[k]
        n = int(m.sum())
        if n == 0:
            out.append(None)
            continue
        y, z = Yg[m], Zg[m]
        A = n * h * h
        zc = float(z.mean())
        Iy = float(((z - zc) ** 2).sum() * h * h + A * h * h / 12.0)
        Iz = float((y ** 2).sum() * h * h + A * h * h / 12.0)
        out.append(dict(A=A, zc=zc, Iy=Iy, Iz=Iz, cz=float(np.abs(z - zc).max() + h / 2), cy=float(np.abs(y).max() + h / 2),
                        zmin=float(z.min() - h / 2), zmax=float(z.max() + h / 2), ymax=float(np.abs(y).max() + h / 2)))
    return out


def joint_stress(sec, x_joint, load_at, n_halves=N_HALVES):
    """Stresses (MPa) on a glued face (a section `sec` at x_joint) from the wing's load at load_at = (x, z):
    N_HALVES x LOAD_N (drag, side, down). Normal: axial + both bendings; shear: both forces + the torsion."""
    F = np.array(LOAD_N) * n_halves
    F[2] = -F[2]                                               # down
    r = np.array([load_at[0] - x_joint, 0.0, load_at[1] - sec["zc"]])
    M = np.cross(r, F)                                         # N mm about the face's centroid
    A, Iy, Iz = sec["A"], sec["Iy"], sec["Iz"]
    sigma = abs(F[0]) / A + abs(M[1]) * sec["cz"] / Iy + abs(M[2]) * sec["cy"] / Iz
    tau = math.hypot(F[1], F[2]) / A + abs(M[0]) * math.hypot(sec["cy"], sec["cz"]) / (Iy + Iz)
    return dict(sigma_mpa=float(sigma), tau_mpa=float(tau), util_mpa=float(sigma + tau), area_mm2=float(A),
                lever_mm=float(-r[0]), load_n=F.tolist())


def _contact_points(wing_mm, nose_mm, tol=0.3):
    """Deterministic surface points inside the drawn nose or within tol of it, in mm.

    trimesh.proximity.signed_distance is positive inside this builder's closed nose meshes.
    """
    import trimesh
    if wing_mm is None or not len(wing_mm.vertices):
        return np.zeros((0, 3), dtype=float)
    pts = np.vstack([wing_mm.vertices, trimesh.sample.sample_surface(wing_mm, 6000, seed=7)[0]])
    near = np.abs(pts[:, 1]) <= nose_mm.bounds[1, 1] + tol
    pts = pts[near & (pts[:, 0] <= nose_mm.bounds[1, 0] + tol)]
    if not len(pts):
        return np.zeros((0, 3), dtype=float)
    sd = np.concatenate([trimesh.proximity.signed_distance(nose_mm, pts[i:i + 256])
                         for i in range(0, len(pts), 256)])
    return pts[sd > -tol]


def _wing_contact_x(wing_mm, nose_mm, tol=0.3):
    """The most rearward x at which the wing touches the nose (or runs inside it), or None."""
    hit = _contact_points(wing_mm, nose_mm, tol)
    return float(hit[:, 0].max()) if len(hit) else None


def attachment(ff, x_front_mm, fwing, nose_kw, wheel_design="team_stl", _with_points=False):
    """The front wing as assembly.build makes it (front_wing_engine.build on freeform.build_nose: the same
    calls, so the same wing), and how far back it holds on to the nose."""
    import component_contract as cc
    import freeform as fr
    import front_wing_engine as fwe
    import wheel as wh
    from geometry_contract import FRONT_WHEEL_INNER_Y_MM as FY
    ref_a = cc.ref_plane_A(x_front_mm)
    nm = fr.build_nose(ff, ff.x_tip_mm, ff.x_rear_mm, ref_a, blend_after_mm=nose_kw.get("blend_after_ref_a_mm", 1.0))
    if nm is None:
        return None
    f, r = wh.design(wheel_design)
    R = 0.5 * (f.R + r.R)
    res = fwe.build(fwe.from_dict(fwing), nm["nose"], x_front_mm, (x_front_mm, FY, R), None)
    nose = nm["nose"].copy(); nose.apply_scale(1e3)
    wing = res["wing"].copy(); wing.apply_scale(1e3)
    xs = {}
    if res["pylons"] is not None:
        xs["supports"] = float(res["pylons"].bounds[1, 0] * 1e3)
    xw = _wing_contact_x(wing, nose)
    if xw is not None:
        xs["wing"] = xw
    info = res["info"]
    out = dict(x_mm=max(xs.values()) if xs else None, by=xs,
               load_at_mm=[float(info["x_le_root_mm"] + 0.5 * fwing["chord_mm"]), float(info["z_mm"])],
               held_by_nose=bool(info.get("held_by_nose")), root_in_nose=bool(info.get("root_in_nose")),
               struts=len(info.get("struts", [])))
    if _with_points:
        pylons = None
        if res["pylons"] is not None:
            pylons = res["pylons"].copy()
            pylons.apply_scale(1e3)
        out["_contacts"] = {"wing": _contact_points(wing, nose),
                            "supports": _contact_points(pylons, nose)}
    return out


def plan_planar(ff, x_front_mm, W_mm, rear_mm, fwing, nose_kw, skin_mm=0.0, wheel_design="team_stl") -> dict:
    """Where the foam ends and the print begins (x_cut), and why. Deterministic: the same car, the same plan."""
    from scipy import ndimage
    ref_a = x_front_mm - 16.0
    rear_face = x_front_mm + W_mm + rear_mm
    block_front = rear_face - BLOCK_LENGTH_MM
    att = attachment(ff, x_front_mm, fwing, nose_kw, wheel_design)
    x0 = max(ff.x_tip_mm, ref_a - NOSE_OVERHANG_MM) - 1.0
    xs, ys, zs = _grid(x0, ref_a + TENON_LEN_MM + 2.0)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    phi = drawn_phi(ff, ref_a, X, Y, Z, skin_mm)
    S_all = phi < 0
    S = S_all & (_foam_ok(Y, Z) < 0)                           # what foam the block can give
    del X, Y, Z, phi
    # (c) thin: the drawn nose where no ball of the 3 mm wall fits (its opening by a 1.5 mm ball). On the drawn
    # shape: the block's slot and underside are (b), and cut the body behind Ref A the same way
    r = 0.5 * FOAM_WALL_MM / H_MM
    core = ndimage.distance_transform_edt(np.pad(S_all, 1)) > r
    opened = ndimage.distance_transform_edt(~core) <= r
    thin = S_all & ~opened[1:-1, 1:-1, 1:-1]
    thin_area = thin.sum(axis=(1, 2)) * H_MM * H_MM
    del core, opened, thin
    sel = (xs < ref_a) & (thin_area > THIN_TOL_MM2) & S_all.any(axis=(1, 2))
    x_thin = float(xs[sel].max()) + H_MM if sel.any() else float(xs[0])
    limits = {"block": block_front + BLOCK_MARGIN_MM, "thin": x_thin,
              "overhang": ref_a - NOSE_OVERHANG_MM + 0.2}
    if att and att["x_mm"] is not None:
        limits["attachment"] = att["x_mm"] + COLLAR_MM
    secs = _sections(S, ys, zs)
    secs_all = _sections(S_all, ys, zs)
    load_at = att["load_at_mm"] if att else [ref_a - 10.0, 10.0]
    x_c = max(limits.values())
    why = max(limits, key=limits.get)
    bond = None
    if x_c < ref_a - 1e-9:
        x_first = x_c
        x_c, why_c = ref_a, "bond"                             # unless a face below carries the loads
        for k in range(int(np.searchsorted(xs, x_first - 1e-9)), len(xs)):
            if xs[k] >= ref_a - 1e-9:
                break
            sec = secs[k]
            if sec is None or secs_all[k] is None:
                continue
            b = joint_stress(sec, xs[k], load_at)              # (d) the glued face carries the wing's loads
            if b["util_mpa"] <= FOAM_BOND_MPA:
                x_c, bond, why_c = float(xs[k]), b, why
                break
        if why_c == "bond":
            limits["bond"] = float(x_c)
        elif x_c > x_first + H_MM + 1e-9:
            limits["bond"] = float(x_c); why_c = "bond"
        why = why_c
    else:
        x_c = ref_a
    k = int(np.argmin(np.abs(xs - x_c)))
    sec = secs[k] if secs[k] is not None else secs_all[k]
    if bond is None and sec is not None:
        bond = joint_stress(sec, x_c, load_at)
    bond = dict(bond or {}, abs_sigma_mpa=(bond or {}).get("sigma_mpa"))
    # the tenon: from the underside to the section's centre (joints.nose_part), its pocket's walls >= 3 mm
    tenon, walls = None, {}
    kk = (xs >= x_c - 1e-9) & (xs <= x_c + TENON_LEN_MM + 1e-9)
    if sec is not None and kk.any():
        zc = 0.5 * (sec["zmin"] + sec["zmax"])
        hw = TENON_HALF_W_MM
        Sk = S[kk]
        Yg, Zg = np.meshgrid(ys, zs, indexing="ij")
    # no solid within the tenon's width in its run: no tenon (min() of nothing crashed here; audit 2026-11-29)
    if sec is not None and kk.any() and any((m & (np.abs(Yg) <= hw)).any() for m in Sk):
        top = min(float(Zg[m & (np.abs(Yg) <= hw)].max()) for m in Sk if (m & (np.abs(Yg) <= hw)).any())
        bot = max(float(Zg[m & (np.abs(Yg) <= hw)].min()) for m in Sk if (m & (np.abs(Yg) <= hw)).any())
        zc = min(zc, top - FOAM_WALL_MM)
        band = (Zg >= bot) & (Zg <= zc)
        side = min(float(np.abs(Yg[m & band]).max()) for m in Sk if (m & band).any()) if zc > bot else 0.0
        hw = min(hw, side - FOAM_WALL_MM)
        walls = {"top_mm": top - zc, "side_mm": side - hw, "height_mm": zc - bot}
        if hw >= TENON_MIN_HALF_W_MM and zc - bot >= TENON_MIN_H_MM:
            tenon = {"x0": float(x_c), "x1": float(x_c + TENON_LEN_MM), "hw": float(hw),
                     "z0": float(sec["zmin"] - 1.0), "z1": float(zc)}
    foam_cm3 = float(S[(xs >= x_c) & (xs < ref_a)].sum() * H_MM ** 3 / 1e3)
    return {"version": 1, "ref_a_mm": float(ref_a), "x_cut_mm": float(x_c), "foam_len_mm": float(ref_a - x_c),
            "x_field_front_mm": float(x_c - LAP_MM), "block_front_mm": float(block_front), "skin_mm": float(skin_mm),
            "decided_by": why, "limits_mm": {k_: float(v) for k_, v in limits.items()},
            "attachment": att, "bond": bond, "tenon": tenon, "tenon_walls_mm": walls,
            "foam_nose_drawn_cm3": foam_cm3}


def _spatial_module():
    if __package__:
        from . import nose_spatial as module
    else:
        import nose_spatial as module
    return module


def plan(ff, x_front_mm, W_mm, rear_mm, fwing, nose_kw, skin_mm=0.0,
         wheel_design="team_stl", verbose=False, version=2):
    """Plan a new nose; version=1 is retained only for legacy reproduction."""
    if version == 1:
        return plan_planar(ff, x_front_mm, W_mm, rear_mm, fwing, nose_kw,
                           skin_mm, wheel_design)
    if version != 2:
        raise ValueError(f"unsupported nose plan version: {version}")
    return _spatial_module().plan(ff, x_front_mm, W_mm, rear_mm, fwing, nose_kw,
                                  skin_mm, wheel_design, verbose)


def field_front(p) -> float:
    return p["x_field_front_mm"]


def _box_sdf(X, aY, Z, t):
    return np.maximum.reduce([t["x0"] - X, X - t["x1"], aY - t["hw"], t["z0"] - Z, Z - t["z1"]])


def foam_weight(geom, p, dx_mm):
    """Weight (0..1) of each cell of geom's grid as foam: 0 ahead of x_cut and in the tenon's pocket."""
    r = geom.region
    xs = r.origin_m[0] * 1e3 + np.arange(r.shape[0]) * dx_mm
    ys = r.origin_m[1] * 1e3 + np.arange(r.shape[1]) * dx_mm
    zs = r.origin_m[2] * 1e3 + np.arange(r.shape[2]) * dx_mm
    if p.get("version") == 2:
        return _spatial_module().foam_weight_on_grid(p, xs, ys, zs)
    wx = np.clip((xs - p["x_cut_mm"]) / dx_mm + 0.5, 0.0, 1.0)[:, None, None]
    w = np.broadcast_to(wx, r.shape).copy()
    t = p.get("tenon")
    if t:
        X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
        inside = np.clip(-_box_sdf(X, np.abs(Y), Z, t) / dx_mm + 0.5, 0.0, 1.0)
        w *= 1.0 - inside
    return w


def _man(mesh_m):
    import manifold3d as mf
    v = np.asarray(mesh_m.vertices, np.float64) * 1e3
    return mf.Manifold(mf.Mesh(vert_properties=v.astype(np.float32), tri_verts=np.asarray(mesh_m.faces, np.uint32)))


def _tm(M, scale=1e-3):
    import trimesh
    g = M.to_mesh()
    t = trimesh.Trimesh(np.asarray(g.vert_properties)[:, :3], np.asarray(g.tri_verts), process=True)
    t.apply_scale(scale)
    return t


def _cube(x0, x1, y0, y1, z0, z1):
    import manifold3d as mf
    return mf.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def _closed(M, scale=1e-3):
    """The largest piece of a manifold as a trimesh that stays one closed solid when written to an ASCII STL and read
    back (edges under 0.01 mm merged, as freeform.build_nose: Boolean cuts leave 2 um slivers an STL collapses)."""
    import io
    import trimesh
    for tol in (0.0, 0.01, 0.02, 0.05):             # 0: the Boolean's own mesh (the body untouched away from the cut)
        Q = max((M.simplify(tol) if tol > 0 else M).decompose(), key=lambda q: q.volume())
        t = _tm(Q, scale)
        back = trimesh.load(io.BytesIO(t.export(file_type="stl_ascii").encode()), file_type="stl")
        if t.is_volume and back.is_volume and len(back.split(only_watertight=False)) == 1:
            return t
        if tol == 0.0 and t.is_volume:
            # what the file's rounding leaves is the solid and a few zero-volume two-face slivers at the cut:
            # the solid alone, as read back (no re-meshing of the rest of the body)
            pcs = sorted(back.split(only_watertight=False), key=lambda q: -abs(q.volume))
            if pcs and pcs[0].is_volume and sum(abs(q.volume) for q in pcs[1:]) < 1e-3 * scale ** 3:   # 0.001 mm3
                again = trimesh.load(io.BytesIO(pcs[0].export(file_type="stl_ascii").encode()), file_type="stl")
                if again.is_volume and len(again.split(only_watertight=False)) == 1:
                    return pcs[0]
    return t


def referee_block_measurement(half_m):
    """Measured referee-block front and chamber axis, or None when unavailable."""
    try:
        import legality
        import rules_constants as rc
        import trimesh
    except ImportError:
        return None
    m = half_m.copy()
    m.apply_scale(1e3)
    mir = m.copy()
    mir.vertices[:, 1] *= -1.0
    mir.invert()
    try:
        full = trimesh.boolean.union([m, mir], engine="manifold")
    except ValueError:
        return None
    ch = legality.chamber_measures(full)
    if ch is None:
        return None
    return {"front_mm": float(ch["rim_x_mm"] - ch["depth_mm"]
                               + rc.BLOCK_BORE_DEPTH_MM - rc.BLOCK_LENGTH_MM),
            "axis_z_mm": float(ch["axis_z_mm"])}


def referee_block_front(half_m):
    """The measured block front in mm, retained for legacy-v1 fitting."""
    measurement = referee_block_measurement(half_m)
    return measurement["front_mm"] if measurement is not None else None


def fit_to_block(half_m, p):
    """Verify a spatial plan, or fit a legacy planar plan to the measured block.

    Legacy v1 moves its planar foam face and tenon. Version 2 never moves or
    remaps the packed assignment; a measured-block violation is rejected.
    """
    if p.get("version") == 2:
        return _spatial_module().verify_referee_block(p, referee_block_measurement(half_m))
    f = referee_block_front(half_m)
    q = dict(p)
    if f is None:
        return q
    q["block_front_design_mm"] = p.get("block_front_design_mm", p["block_front_mm"])
    q["block_front_mm"] = f
    need = f + REF_BLOCK_MARGIN_MM
    q["limits_mm"] = dict(p["limits_mm"], block_referee=float(need))
    if p["x_cut_mm"] < need - 1e-9 and p["x_cut_mm"] < p["ref_a_mm"] - 1e-9:
        x = float(min(math.ceil(need / H_MM - 1e-9) * H_MM, p["ref_a_mm"]))
        dx = x - p["x_cut_mm"]
        q.update(x_cut_mm=x, foam_len_mm=float(p["ref_a_mm"] - x), decided_by="block_referee",
                 moved_for_referee_block_mm=float(dx))
        if p.get("tenon"):
            q["tenon"] = dict(p["tenon"], x0=p["tenon"]["x0"] + dx, x1=p["tenon"]["x1"] + dx)
    return q


def cut_body(half_m, p, freeform=None):
    """Cut the milled right half by the version-appropriate material assignment."""
    if p.get("version") == 2:
        return _spatial_module().cut_body(half_m, p, freeform)
    M = _man(half_m)
    M = M ^ _cube(p["x_cut_mm"], 1e3, -1.0, 1e3, -1e3, 1e3)
    ten = None
    t = p.get("tenon")
    if t:
        box = _cube(t["x0"] - 0.01, t["x1"], -1.0, t["hw"], t["z0"], t["z1"])
        T = M ^ box
        if T.volume() > 1.0:
            ten = _closed(T)
            M = M - box
    return _closed(M), ten


def printed_nose(ff, p, tenon_half_m=None):
    """Build the printed insert from the version-appropriate material assignment."""
    if p.get("version") == 2:
        return _spatial_module().printed_nose(ff, p, tenon_half_m)
    import manifold3d as mf
    import trimesh
    from skimage import measure
    ref_a, x1 = p["ref_a_mm"], p["x_cut_mm"] + OVERLAP_MM
    x0 = max(ff.x_tip_mm, ref_a - NOSE_OVERHANG_MM) - 1.0
    xs, ys, zs = _grid(x0, x1 + H_MM)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    phi = np.maximum(drawn_phi(ff, ref_a, X, Y, Z, p.get("skin_mm", 0.0)), X - x1)
    del X, Y, Z
    if (phi < 0).sum() < 10:
        return None
    phi = np.pad(phi, 1, constant_values=1.0)
    v, f, _, _ = measure.marching_cubes(phi, 0.0, spacing=(H_MM,) * 3)
    v = v - H_MM + np.array([xs[0], ys[0], zs[0]])
    full = trimesh.Trimesh(v, f[:, ::-1], process=True)
    if full.volume < 0:
        full.invert()
    M = mf.Manifold(mf.Mesh(vert_properties=np.asarray(full.vertices, np.float32), tri_verts=np.asarray(full.faces, np.uint32)))
    M = sorted(M.decompose(), key=lambda q: -q.volume())[0].simplify(0.01)
    if tenon_half_m is not None:
        T = _man(tenon_half_m)
        # Overlap across y = 0 slightly so mirroring T never creates a coplanar y = 0 seam.
        T = T.translate([0.0, -0.01, 0.0]) + T.mirror([0.0, 1.0, 0.0]).translate([0.0, 0.01, 0.0])
        M = (M + T).simplify(0.01)
    half = M ^ _cube(-500.0, 500.0, 0.0, 500.0, -500.0, 500.0)
    return {"nose": _closed(half), "_full": _closed(M)}


def _manifold_centroid_mm(q):
    """Exact volume-weighted centroid (mm) from signed tetrahedra of a closed manifold3d solid,
    avoiding trimesh.is_volume false negatives that previously zeroed out the nose COM (~50 ms error)."""
    g = q.to_mesh()
    V = np.asarray(g.vert_properties, dtype=np.float64)[:, :3]
    F = np.asarray(g.tri_verts, dtype=np.int64)
    if len(F) == 0:
        return np.zeros(3)
    v0, v1, v2 = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    dV = np.einsum("ij,ij->i", v0, np.cross(v1, v2)) / 6.0
    tot = float(dV.sum())
    if abs(tot) < 1e-12:
        return V.mean(axis=0)
    return ((dV[:, None] * (v0 + v1 + v2) * 0.25).sum(axis=0)) / tot


def printed_mass_com(half_m, p, rho_g_cm3, shell_wall_mm=None):
    """(kg, COM m) of a printed nose (right half, m: the piece, its tenon, any pylons): what is ahead of x_cut and
    in the tenon's pocket, both halves; the OVERLAP_MM into the foam is the foam's. shell_wall_mm: weighed as a
    shell of that wall (nose.nose_mass_com's rule for a nose with no pylons), the tenon solid."""
    if p.get("version") == 2:
        return _spatial_module().printed_mass_com(half_m, p, rho_g_cm3, shell_wall_mm)
    M = _man(half_m)
    ahead = M ^ _cube(-1e3, p["x_cut_mm"], -1e3, 1e3, -1e3, 1e3)
    parts = [ahead]
    t = p.get("tenon")
    if t:
        parts.append(M ^ _cube(p["x_cut_mm"], t["x1"] + 0.01, -1.0, t["hw"] + 0.01, t["z0"] - 0.01, t["z1"] + 0.01))
    vols = [q.volume() for q in parts]                         # mm3, right half
    if shell_wall_mm is not None and vols[0] > 0:
        a = _tm(ahead, 1.0)
        side = a.face_normals[:, 0] < 0.99
        side &= ~(np.abs(a.triangles_center[:, 1]) < 1e-6)     # nor the symmetry cap
        vols[0] = min(float(a.area_faces[side].sum()) * shell_wall_mm, vols[0])
    vol = sum(vols)
    if vol <= 0:
        return 0.0, (p["x_cut_mm"] / 1e3, 0.0, 0.0)
    cs = [_manifold_centroid_mm(q) if v > 0 else np.zeros(3) for q, v in zip(parts, vols)]
    c = sum(v * np.asarray(cc_) for v, cc_ in zip(vols, cs)) / vol
    return 2 * vol / 1e3 * rho_g_cm3 * 1e-3, (float(c[0]) / 1e3, 0.0, float(c[2]) / 1e3)


def foam_mass_com(body_half_m, p, rho_g_cm3=0.163):
    """(kg, COM m) of the foam nose: the milled body ahead of Ref A, both halves (it is in the body's mass)."""
    M = _man(body_half_m) ^ _cube(-1e3, p["ref_a_mm"], -1e3, 1e3, -1e3, 1e3)
    v = M.volume()
    if v <= 0:
        return 0.0, (p["ref_a_mm"] / 1e3, 0.0, 0.0)
    c = _tm(M, 1.0).center_mass
    return 2 * v / 1e3 * rho_g_cm3 * 1e-3, (float(c[0]) / 1e3, 0.0, float(c[2]) / 1e3)


def gates(p) -> dict:
    """Margins (+ passes) the builder measures on its own plan (the referee copies them in as P4.*)."""
    if p.get("version") == 2:
        return _spatial_module().gates(p)
    g = {}
    b = p.get("bond") or {}
    if b.get("util_mpa") is not None:
        g["nose_joint_foam_stress"] = FOAM_BOND_MPA - b["util_mpa"]
        g["nose_joint_abs_stress"] = ABS_ALLOW_MPA - b["util_mpa"]
    if p["foam_len_mm"] > 0:
        g["nose_foam_inside_block"] = p["x_cut_mm"] - p["block_front_mm"]       # (the referee's, once fitted)
        g["nose_foam_not_thin"] = p["x_cut_mm"] - p["limits_mm"]["thin"]
        if p.get("attachment") and p["attachment"].get("x_mm") is not None:
            g["nose_foam_behind_wing_attachment"] = p["x_cut_mm"] - p["attachment"]["x_mm"] - COLLAR_MM
    w = p.get("tenon_walls_mm") or {}
    if p.get("tenon") and w:
        g["nose_tenon_pocket_walls"] = min(w["top_mm"], w["side_mm"]) - FOAM_WALL_MM
    return {k: float(v) for k, v in g.items()}
