"""
legality.py -- the assembled car, measured the way a scrutineer measures it.

Part 1's hard masks keep the body legal DURING descent; this module is the
independent audit on the finished geometry. Two of those masks were found wrong
on 2026-09-25 (block envelope, T5.5 wall), which is exactly why the audit exists.

    check(body_half_stl, assembly_json, mass_state) -> {rule: {margin, pass, note}}

Margins are in mm (or g for mass). margin >= 0 passes.
"""
from __future__ import annotations

import math
import os

import numpy as np
from pathlib import Path

import paths  # noqa: F401
import rules_constants as rc

# The chamber height of the usual layout: only for callers of t55_wall_fraction that do
# not pass the measured one. check() always measures it.
DEFAULT_AXIS_Z_MM = 31.0

REGS = {
    "T3.4_width_min": 65.0, "T3.4_width_max": 85.0, "T3.5_height": 65.0,
    "T3.7_clearance": 1.5, "T3.6_mass_g": 48.0, "T7.3_W_min": 120.0, "T7.3_W_max": 140.0,
    "T8.2_nose_overhang": 40.0, "T8.5.1_nose_z": 25.0, "T8.5.1_nose_half_width": 15.0,
    "T9.4.2_rear_overhang": 40.0, "T5.5_wall": 3.0,
    "block_length": 223.0, "block_width": 65.0, "block_height": 50.0,
}


def _entry(margin: float, note: str = "") -> dict:
    return {"margin": float(margin), "pass": bool(margin >= -1e-6), "note": note}


def _x_cylinder(r_m: float, x0_m: float, x1_m: float, z_m: float):
    import trimesh
    c = trimesh.creation.cylinder(radius=r_m, height=x1_m - x0_m, sections=96)
    c.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    c.apply_translation([(x0_m + x1_m) / 2.0, 0.0, z_m])
    return c


def t55_wall_fraction(body_half, rear_face_mm: float, depth_mm: float | None = None,
                      bore_r_mm: float | None = None, axis_z_mm: float | None = None,
                      angle_deg: float = 0.0) -> float:
    """Fraction of probe points inside the body in the 3 mm annulus around the
    chamber, along the whole bore (T5.5). 1.0 = a full 3 mm wall."""
    depth_mm = rc.BLOCK_BORE_DEPTH_MM if depth_mm is None else depth_mm
    bore_r_mm = rc.BLOCK_BORE_DIA_MM / 2.0 if bore_r_mm is None else bore_r_mm
    axis_z_mm = DEFAULT_AXIS_Z_MM if axis_z_mm is None else axis_z_mm
    if not body_half.is_volume:             # a zero-volume sliver sends a good car to the points
        import trimesh
        shells = [p for p in body_half.split(only_watertight=False) if p.is_volume]
        if shells:
            body_half = trimesh.util.concatenate(shells)
    # The wall's own volume when the body is a true solid. With points, one of 468 misread
    # on one machine failed a good car (100 % here, 99.8 % there), and a real thin patch
    # between the points would pass.
    if body_half.is_volume:
        import trimesh
        # T5.5 (p.26): minimum 3.0 mm wall around the 45.0 mm minimum chamber depth (0.5 mm inset at mouth/end for bevel).
        span = min(depth_mm, 45.0)
        x0, x1 = (rear_face_mm - span + 0.5) / 1e3, (rear_face_mm - 0.5) / 1e3
        tube = trimesh.boolean.difference(
            [_x_cylinder((bore_r_mm + 3.0) / 1e3, x0, x1, axis_z_mm / 1e3),
             _x_cylinder((bore_r_mm + 1.0) / 1e3, x0 - 1e-3, x1 + 1e-3, axis_z_mm / 1e3)], engine="manifold")
        if angle_deg:                                   # along a tilted bore, from its rim
            tube.apply_transform(trimesh.transformations.rotation_matrix(
                -math.radians(angle_deg), [0, 1, 0], [rear_face_mm / 1e3, 0.0, axis_z_mm / 1e3]))
        right = trimesh.creation.box(bounds=[[x0 - 1e-3, 1e-5, 0.0], [x1 + 1e-3, 0.1, 0.1]])
        tube = trimesh.boolean.intersection([tube, right], engine="manifold")
        return _volume_in(body_half, tube) / abs(tube.volume)
    span = min(depth_mm, 45.0)
    xs = np.linspace(rear_face_mm - span + 0.5, rear_face_mm - 0.5, 12)
    # From 1 mm outside the bore: the bore is a fixed air mask the optimiser
    # cannot touch, and on a 1 mm voxel STL its facets bulge ~0.5 mm at 45 deg
    # (every miss on the 2026-09-26 optimised car was r = 9.5 at 47/133 deg).
    # The wall the optimiser CAN thin is the outside, probed to 3.0 mm (T5.5 absolute min).
    rs = (bore_r_mm + 1.0, bore_r_mm + 2.0, bore_r_mm + 3.0)
    # Right half, but NOT on the symmetry plane itself: a containment test on
    # the capped y=0 face is ambiguous and reported false misses at 0/180 deg.
    ang = np.linspace(0.08, math.pi - 0.08, 13)
    pts = np.array([(x, r * math.sin(a), axis_z_mm + r * math.cos(a))
                    for x in xs for r in rs for a in ang]) / 1e3
    pts[:, 1] = np.maximum(pts[:, 1], 1e-6)
    inside = _contains(body_half, pts)
    return float(inside.mean())


# Volumes below this (mm3, about 0.8 mg of foam) are mesh round-off, not material: a
# remesh may move a whole surface 0.05 mm.
_ROUND_OFF_MM3 = 5.0
CARTRIDGE_LENGTH_MIN_MM = rc.CARTRIDGE_LENGTH_MIN_MM
MESH_MAX_EDGE_MM = 8.0             # measured 1.9-7.6 after the remesh, 106 before it
MESH_MAX_SLIVER_BODY_PCT = 4.0     # measured 0.4-3.2 % after (highest at 0.3 mm), 3.3 % before
MESH_MAX_SLIVER_PRINTED_PCT = 12.0 # 5.7-11 % after, 25 % before: a wing's sharp trailing edge
PRINTED_MIN_WALL_MM = 1.0         # the print minimum (Part 4 component_contract.MIN_WALL_MM; typed here, the
#                                  referee imports nothing from the builders). Team printer figure to come.
WALL_MEASURE_TOL_MM = 0.0         # no tolerance (reviewer, 2026-11-14): walls are built at or above the minimum


def _contains(mesh, pts, chunk: int = 300):
    """mesh.contains in small batches. All at once, 8000 points took 7 GB on a 1 mm car and
    killed the 16 GB machine on a 0.5 mm one, when the ray cast gathered every candidate."""
    pts = np.asarray(pts)
    return np.concatenate([mesh.contains(pts[i:i + chunk]) for i in range(0, len(pts), chunk)])


def _nearest_gap_m(mesh, pts, chunk: int = 300) -> float:
    pts = np.asarray(pts)
    return min(float(mesh.nearest.on_surface(pts[i:i + chunk])[1].min()) for i in range(0, len(pts), chunk))


def _volume_in(mesh, region) -> float:
    import trimesh
    r = trimesh.boolean.intersection([mesh, region], engine="manifold")
    return 0.0 if r is None or r.is_empty else abs(float(r.volume))


def _where(mesh, n: int = 3) -> str:
    """"; at" the largest pieces of a mesh and their boxes (mm), so a failure can be traced."""
    if mesh is None or mesh.is_empty:
        return ""
    ps = sorted(mesh.split(only_watertight=False), key=lambda p: -abs(p.volume))[:n]
    return "; at " + "; ".join(f"{abs(p.volume):.1f} mm3 in {np.round(p.bounds, 1).tolist()}" for p in ps)


def _absent(volume_mm3: float, note: str) -> dict:
    return _entry(0.0 if volume_mm3 <= _ROUND_OFF_MM3 else -volume_mm3 / 1e3, note)


def _foam_nose_half_width(assembly: dict, solids: dict) -> float:
    """evo_patches/nose_material.py: the widest point of the body ahead of Ref A (a foam nose), mm; 0 if none.
    T8.7's and T8.8's "within 5 mm of the nose" is measured on the whole nose, printed and foam."""
    body = solids.get("machined_body")
    if body is None:
        return 0.0
    v = np.asarray(body.vertices)
    a = v[v[:, 0] < assembly["x_front_mm"] - 16.0 - 0.5]
    return float(np.abs(a[:, 1]).max()) if len(a) else 0.0


NOSE_JOINT_LOAD_N = (1.0, 0.5, 2.0)    # the strut generator's case (wing_strut.LOAD_N) per half wing: drag, side, down
NOSE_JOINT_HALVES = 2
NOSE_JOINT_FOAM_MPA = 0.5              # the foam side of a glued face (support_engine.FOAM_BEARING_MPA): assumption
NOSE_TENON_MIN_MM = 4.0                # joints.cut's embed: a tenon at least this far into the foam


def _yz_section(m_mm, x):
    """The (y, z) section of a closed mesh (mm) at x, both halves, as a shapely geometry (None if empty)."""
    import manifold3d as mf
    from shapely.affinity import scale
    from shapely.geometry import Polygon
    M = mf.Manifold(mf.Mesh(vert_properties=np.asarray(m_mm.vertices, np.float32),
                            tri_verts=np.asarray(m_mm.faces, np.uint32)))
    cs = M.warp_batch(lambda V: np.c_[V[:, 1], V[:, 2], V[:, 0]]).slice(float(x))
    g = None
    for ring in cs.to_polygons():
        if len(ring) < 3:
            continue
        p = Polygon(np.asarray(ring)).buffer(0)
        g = p if g is None else g.symmetric_difference(p)
    if g is None or g.is_empty:
        return None
    return g.union(scale(g, xfact=-1.0, origin=(0, 0))).buffer(0)


def nose_joint_checks(assembly: dict, body_mm, nose_mm, fwing_mm) -> dict:
    """evo_patches/nose_material.py: the printed nose glued to the foam nose, measured on the files: the face
    they share (the body's section just behind its front face, inside the print's just ahead of it), the stress on
    it from the strut generator's load case at the wing (NOSE_JOINT_HALVES x NOSE_JOINT_LOAD_N), and the tenon's
    reach into the foam."""
    from shapely import contains_xy
    r = {}
    xf = float(body_mm.bounds[0, 0])
    a, b = _yz_section(body_mm, xf + 0.2), _yz_section(nose_mm, xf - 0.2)
    # When a tenon extends into a pocket milled into body_mm, slicing body_mm at xf + 0.2 has the
    # tenon pocket cut out of it, previously removing 35-44 mm^2 of glued area while crediting 0 for
    # the tenon's own glued pocket walls. Union nose_mm's tenon section (at xf + 0.5, past the 0.3 mm
    # overlap) back into `a` to evaluate the true gross joint section.
    if (assembly.get("info") or {}).get("nose_split", {}).get("tenon"):
        a_ten = _yz_section(nose_mm, xf + 0.5)
        if a is not None and a_ten is not None and not a_ten.is_empty:
            a = a.union(a_ten).buffer(0)
    face = a.intersection(b) if a is not None and b is not None else None
    if face is None or face.is_empty or fwing_mm is None:
        r["nose_joint_bond_stress"] = _entry(-1.0, "no glued face between the printed nose and the foam")
        return r
    y0, z0, y1, z1 = face.bounds
    h = 0.1
    Yg, Zg = np.meshgrid(np.arange(y0, y1, h) + h / 2, np.arange(z0, z1, h) + h / 2, indexing="ij")
    inside = contains_xy(face, Yg, Zg)
    if not inside.any():                                  # evo_patches L6: a sliver thinner than the grid
        r["nose_joint_bond_stress"] = _entry(-1.0, f"no usable glued face (a sliver of {face.area:.3f} mm2)")
        return r
    y, z = Yg[inside], Zg[inside]
    A = inside.sum() * h * h
    zc = float(z.mean())
    Iy, Iz = float(((z - zc) ** 2).sum() * h * h), float((y ** 2).sum() * h * h)
    if Iy <= 0.0 or Iz <= 0.0:                            # one cell, or one row of cells: no bending stiffness
        r["nose_joint_bond_stress"] = _entry(-1.0, f"no usable glued face ({inside.sum()} cell(s), {face.area:.3f} mm2)")
        return r
    cz, cy = float(np.abs(z - zc).max()), float(np.abs(y).max())
    wc = fwing_mm.center_mass if fwing_mm.is_volume else fwing_mm.bounds.mean(axis=0)
    F = np.array(NOSE_JOINT_LOAD_N) * NOSE_JOINT_HALVES * np.array([1.0, 1.0, -1.0])
    M = np.cross(np.array([wc[0] - xf, 0.0, wc[2] - zc]), F)
    sigma = abs(F[0]) / A + abs(M[1]) * cz / Iy + abs(M[2]) * cy / Iz
    tau = float(np.hypot(F[1], F[2])) / A + abs(M[0]) * float(np.hypot(cy, cz)) / (Iy + Iz)
    r["nose_joint_bond_stress"] = _entry(NOSE_JOINT_FOAM_MPA - (sigma + tau),
                                         f"glued face at x {xf:.2f} mm, {A:.0f} mm2: {sigma:.3f} MPa normal + "
                                         f"{tau:.3f} shear under {NOSE_JOINT_HALVES} x {NOSE_JOINT_LOAD_N} N at the wing "
                                         f"(foam {NOSE_JOINT_FOAM_MPA} MPa)")
    if (assembly.get("info") or {}).get("nose_split", {}).get("tenon"):
        import trimesh
        aft = trimesh.intersections.slice_mesh_plane(nose_mm, [1.0, 0, 0], [xf + 0.5, 0, 0], cap=True)
        L = float(aft.bounds[1, 0] - xf) if aft is not None and len(aft.vertices) else 0.0
        r["nose_has_tenon"] = _entry(L - NOSE_TENON_MIN_MM, f"tenon {L:.2f} mm into the foam, in a pocket from the bottom")
    return r


SPATIAL_CONTACT_TOL_MM = 0.05


def _spatial_contact_distance_mm(a, b) -> float:
    """Deterministic surface-to-surface distance in mm, sampled in both directions."""
    import trimesh

    def points(m):
        pts = np.asarray(m.vertices, dtype=float)
        if len(m.faces):
            pts = np.vstack([pts, trimesh.sample.sample_surface(m, 1200, seed=7)[0]])
        if len(pts) > 2500:
            pts = pts[np.linspace(0, len(pts) - 1, 2500, dtype=int)]
        return pts

    pa, pb = points(a), points(b)
    if not len(pa) or not len(pb):
        return float("inf")
    dab = float(np.asarray(b.nearest.on_surface(pa)[1]).min())
    dba = float(np.asarray(a.nearest.on_surface(pb)[1]).min())
    return min(dab, dba)


def spatial_nose_checks(assembly: dict, body_mm, nose_mm, plan_path, prefix="nose_spatial") -> dict:
    """Version-2 plan integrity and measured body/print contact, never a planar tenon proxy."""
    import json
    import trimesh

    prefix = prefix.rstrip("_")
    try:
        p = json.loads(Path(plan_path).read_text())
        info = (assembly.get("info") or {}).get("nose_split") or {}
        import nose_spatial as nsp
        xs, _ys, _zs, drawn, foam, abs_mask = nsp.decode_material_mask(p)
        problems = []
        if p.get("version") != 2 or p.get("feasible") is not True:
            problems.append("full plan is not a feasible version-2 plan")
        if not p.get("checks") or not all(p["checks"].values()):
            problems.append("failed plan checks: " + ", ".join(
                k for k, v in (p.get("checks") or {}).items() if not v))
        if "x_cut_mm" not in p or p["x_cut_mm"] is not None or p.get("tenon") is not None:
            problems.append("version 2 must not contain a planar cut or tenon")
        if info.get("version") != 2:
            problems.append("assembly info is not version 2")
        if info.get("material_mask_sha256") != nsp.material_mask_digest(p):
            problems.append("assembly info names a different complete material assignment")
        if info.get("material_mask_drawn_sha256") != p["material_mask"]["drawn_sha256"]:
            problems.append("assembly info names a different drawn mask")
        if not math.isclose(float(info.get("ref_a_mm", float("nan"))), float(p["ref_a_mm"]), abs_tol=1e-9):
            problems.append("assembly info names a different Ref A")
        ahead = (xs < float(p["ref_a_mm"]))[:, None, None]
        if np.any((foam | abs_mask) & ~drawn) or np.any(foam & abs_mask):
            problems.append("packed materials overlap or lie outside the drawn mask")
        if not np.array_equal(drawn & ahead, (foam | abs_mask) & ahead):
            problems.append("packed materials do not partition the drawn nose ahead of Ref A")
        h = float(p["material_mask"]["h_mm"])
        for key, mask in (("abs_volume_mm3", abs_mask), ("foam_volume_mm3", foam)):
            measured = float(mask.sum() * h ** 3)
            if not math.isclose(float((p.get("metrics") or {}).get(key, float("nan"))), measured, abs_tol=1e-6):
                problems.append(f"{key} does not match the packed mask")
        gates = nsp.gates(p)
        bad_gates = [k for k, v in gates.items() if not np.isfinite(v) or v < -1e-6]
        if bad_gates:
            problems.append("failed spatial gates: " + ", ".join(bad_gates))
        if problems:
            raise ValueError("; ".join(problems))
    except Exception as exc:
        return {prefix + "_plan": _entry(-1.0, f"{type(exc).__name__}: {exc}")}

    r = {prefix + "_plan": _entry(
        0.0, f"valid packed mask {drawn.shape}, {len(p['checks'])} plan checks and {len(gates)} gates")}
    try:
        union = trimesh.boolean.union([body_mm, nose_mm], engine="manifold")
        if union is None or union.is_empty:
            raise ValueError("empty body/print union")
        pieces = list(union.split(only_watertight=False))
        significant = [q for q in pieces if abs(float(q.volume)) > _ROUND_OFF_MM3]
        closed = bool(union.is_volume and len(significant) == 1 and significant[0].is_volume)
        r[prefix + "_union_closed"] = _entry(
            0.0 if closed else -1.0,
            f"{len(pieces)} pieces, {len(significant)} above {_ROUND_OFF_MM3:g} mm3; "
            f"volumes {[round(abs(float(q.volume)), 6) for q in significant]}")
    except Exception as exc:
        r[prefix + "_union_closed"] = _entry(-1.0, f"{type(exc).__name__}: {exc}")
    try:
        overlap = _volume_in(body_mm, nose_mm)
        distance = 0.0 if overlap > _ROUND_OFF_MM3 else _spatial_contact_distance_mm(body_mm, nose_mm)
        contact = overlap > _ROUND_OFF_MM3 or distance <= SPATIAL_CONTACT_TOL_MM
        margin = 0.0 if overlap > _ROUND_OFF_MM3 else SPATIAL_CONTACT_TOL_MM - distance
        r[prefix + "_material_contact"] = _entry(
            margin if contact else -1.0,
            f"overlap {overlap:.6f} mm3, sampled surface gap {distance:.6f} mm "
            f"(tolerance {SPATIAL_CONTACT_TOL_MM:g} mm)")
    except Exception as exc:
        r[prefix + "_material_contact"] = _entry(-1.0, f"{type(exc).__name__}: {exc}")
    return r


def _visibility_checks(assembly: dict, solids: dict) -> dict:
    """T4.4.2, T4.4.3, T7.10, T7.11, T8.7, T8.8, T9.6, T9.7, measured on the files that get made (mm)."""
    import math
    import trimesh
    stl = {s["name"]: s["stl"] for s in assembly.get("extra_surfaces", [])}
    r = {}

    def half(name):
        m = trimesh.load(stl[name], force="mesh")
        m.apply_scale(1e3)
        return m

    def in_box(lo, hi, among=solids):
        box = trimesh.creation.box(bounds=[lo, hi])
        hits = {k: _volume_in(m, box) for k, m in among.items()}
        return {k: v for k, v in hits.items() if v > _ROUND_OFF_MM3}

    def report(hits):
        return _absent(sum(hits.values()), ", ".join(f"{k} {v:.1f} mm3" for k, v in hits.items()) or "clear")

    if "halo" in stl:
        b = half("halo").bounds
        x0, x1, hy, zt = b[0, 0], b[1, 0], b[1, 1], b[1, 2]
        z_seen = b[0, 2] + 4.0                     # the outlines stop 4 mm above its base
        with_wheels = dict(solids)                                 # a wheel in front of the halo hides it too
        with_wheels.update({k: half(k) for k in ("wheelF", "wheelR") if k in stl})
        r["T4.4.2_halo_seen_from_front"] = report(in_box((-50.0, -hy, z_seen), (x0, hy, zt), with_wheels))
        r["T4.4.2_halo_seen_from_side"] = report(in_box((x0, hy, z_seen), (x1, 150.0, zt), with_wheels))
        # The pocket's walls stand on the halo's outline. On a very low body they are 0.3-1.4 mm
        # tall, and 0.6 mm triangles round that step off (6 mm3 in a 150 mm rim failed a good
        # car), so the outer 0.5 mm is not counted: far under what the 6.25 mm cutter can see.
        rim = 0.5
        # Nor the floor's own top 0.3 mm: the final remesh left a 0.2 mm skin over the whole
        # floor of one car (9.2 mm3, z 24.0-24.2). The halo just sits on it, inside T4.4.4's
        # +-1 mm, and nothing stands over the halo.
        skin = 0.3
        r["T4.4.3_halo_seen_from_top"] = _seen_from_top(half("halo"), solids, rim, skin)
        if not r["T4.4.3_halo_seen_from_top"]["pass"]:      # where, so a fault can be traced
            top = trimesh.creation.box(bounds=[(x0 + rim, -hy + rim, b[0, 2] + skin), (x1 - rim, hy - rim, 150.0)])
            where = [f"{k} in {np.round(i.bounds, 1).tolist()}" for k, m in solids.items()
                     if (i := trimesh.boolean.intersection([m, top], engine="manifold")) is not None and not i.is_empty]
            r["T4.4.3_halo_seen_from_top"]["note"] += f"; halo x {x0:.1f}-{x1:.1f} y +-{hy:.1f} base {b[0, 2]:.2f}; " + "; ".join(where)

    # Supports and hubcaps may cover a wheel from the side (T7.10); nothing else may.
    others = {k: m for k, m in solids.items() if not k.startswith(("printed_support", "printed_hubcaps"))}
    for name in ("wheelF", "wheelR"):
        if name not in stl:
            continue
        b = half(name).bounds
        rad, xc, zc, yo = (b[1, 2] - b[0, 2]) / 2.0, b[:, 0].mean(), b[:, 2].mean(), b[1, 1]
        cyl = trimesh.creation.cylinder(radius=rad, height=100.0, sections=64)
        cyl.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
        cyl.apply_translation([xc, yo + 50.0, zc])
        hits = {k: _volume_in(m, cyl) for k, m in others.items()}
        r[f"T7.10_{name}_seen_from_side"] = report({k: v for k, v in hits.items() if v > _ROUND_OFF_MM3})
        if name == "wheelF":
            # Ahead of the tread above 20 mm. A hub behind the tread is hidden by the wheel.
            from shapely.geometry import Polygon
            arc = [(xc - math.sqrt(max(rad ** 2 - (z - zc) ** 2, 0.0)), z) for z in np.linspace(20.0, b[1, 2], 24)]
            ahead = trimesh.creation.extrude_polygon(Polygon([(-50.0, 20.0)] + arc + [(-50.0, b[1, 2])]), yo - b[0, 1])
            ahead.apply_transform([[1, 0, 0, 0], [0, 0, 1, b[0, 1]], [0, 1, 0, 0], [0, 0, 0, 1.0]])
            if ahead.volume < 0:
                ahead.invert()
            hits = {k: _volume_in(m, ahead) for k, m in solids.items()}
            r["T7.11_front_wheel_seen_from_front"] = report({k: v for k, v in hits.items() if v > _ROUND_OFF_MM3})

    # T8.8: "visibility of the front wing(s) must not be physically obstructed by any other component when viewed
    # in the front view". The wing is its elements (not supports / end plates). T8.6.1: where another part of the car
    # intersects the span, the wing is the (up to two) segments outboard of it -- the rule's own figures show the
    # nose over the middle of the wing -- so the stretch of span the centre break covers (the same break T8.6.1
    # measures, _front_breaks: nose, body or the wing's own supports touching, inside, or passing through the wing)
    # is not wing to be seen; every point outboard of it is. A wing nothing breaks (one piece under a nose) is seen
    # whole (F12). Before (db1ea4c5) only points buried in the nose were left out, and the wing's own top and bottom
    # under the nose that splits it read as "hidden" (1.0-2.8 % on 5 of 8 bo_1 cars).
    if "fwing" in stl:
        fw_half_88 = half("fwing")
        el_88, rest_88 = _wing_split(fw_half_88)
        wing = trimesh.util.concatenate(el_88) if el_88 else fw_half_88
        ahead = dict(solids)
        ahead.pop("printed_front_assembly", None)
        if "nose" in stl:
            ahead["nose"] = half("nose")
        y_break = None
        if el_88:
            tip_88 = min(_edge_span_y(e) for e in el_88)
            mounts_88 = [p for p in rest_88 if not (p.bounds[0, 1] > 0.5 and p.bounds[1, 1] >= tip_88 - 0.5)]
            y_break = _front_breaks(el_88, list(ahead.values()) + mounts_88)[0]
            # the wing's own supports are components too (T1.6.1): they may not stand in front of it outboard
            ahead.update({f"fwing_support{i}": p for i, p in enumerate(mounts_88)})
        pts = trimesh.sample.sample_surface(wing, 3000, seed=2)[0]
        if y_break is not None:
            pts = pts[pts[:, 1] > y_break]
        for k_h in ("nose", "machined_body"):
            if k_h in ahead and len(pts):
                try:
                    pts = pts[trimesh.proximity.signed_distance(ahead[k_h], pts) <= 0.05]
                except Exception:  # noqa: BLE001
                    pass
        what = "the front wing" + (f" outboard of the centre break (y > {y_break:.2f} mm)" if y_break is not None else "")
        r["T8.8_front_wing_seen_from_front"] = (_hidden_from_front(pts, ahead, what) if len(pts) else
                                                _entry(-1.0, f"no surface of {what} to see"))

    # T9.7: the same, for the rear wing (all wing elements, not just the widest single vane).
    if "rwing" in stl:
        el, rest = _wing_split(half("rwing"), across_centre=True)
        wing = trimesh.util.concatenate(el) if el else max(rest, key=lambda s: s.extents[1])
        ahead = {k: m for k, m in solids.items() if k != "printed_rwing"}
        if "halo" in stl:
            ahead["halo"] = half("halo")
        ahead.update({k: half(k) for k in ("wheelF", "wheelR") if k in stl})      # wheels hide a wing too
        pts = trimesh.sample.sample_surface(wing, 3000, seed=2)[0]
        r["T9.7_rear_wing_seen_from_front"] = _hidden_from_front(pts, ahead, "the rear wing")

    # T8.7 and T9.6: 5 mm of clear air from each wing's surface to ANY other part of the car
    # or the track. The gates in Part 4 measure only the front wing to the track and its
    # wheel, and the rear wing to the body (a Mistral audit, checked against the rule text).
    # The wing's own support, where it joins, is the fillet the rule allows for: points within
    # 5 mm (sideways) of the nose or the pylon are left out.
    wheels = {k: half(k) for k in ("wheelF", "wheelR") if k in stl}
    if "fwing" in stl:
        from scipy.spatial import cKDTree
        fw_half = half("fwing")
        el_f, rest_f = _wing_split(fw_half)
        fw_wing = trimesh.util.concatenate(el_f) if el_f else fw_half
        pts = trimesh.sample.sample_surface(fw_wing, 3000, seed=3)[0]
        all_pts = pts
        others = {k: m for k, m in solids.items() if k != "printed_front_assembly"}
        others.update(wheels)
        if "nose" in stl:
            others["nose"] = half("nose")
        if "halo" in stl:
            others["halo"] = half("halo")
        # T8.7 is measured "normal from any part of the wing's surface": wing buried in the part that holds it (its root
        # run into the nose or the body) is not surface the air meets, it is the joint. Measured, it read 4.4-4.75 mm
        # from a wing root inside the nose to the pylon below (OS7, geo_fix9 / 10). The track check keeps every point.
        for k in ("nose", "machined_body"):
            if k in others and len(pts):
                try:
                    pts = pts[trimesh.proximity.signed_distance(others[k], pts) <= 0.05]
                except Exception:  # noqa: BLE001
                    pass
        # T8.7 joint fillet exemption (5.5 mm 3-D from where the wing's own support/nose touches it),
        # applied ONLY to that touching support/nose (not to unrelated parts like machined_body or wheels!).
        # Fixes test_legality_visibility (_foam_nose_half_width masked machined_body 2 mm behind fwing)
        # and catches 1-piece wings passing < 5 mm under a nose without touching it.
        worst_gap, worst_part = float(all_pts[:, 2].min()), "the track"
        if not len(pts):
            worst_gap, worst_part = 0.0, "embedded in nose/body"
        for k, m in others.items():
            q_pts = pts
            if k in ("nose", "machined_body"):
                # Exempt only where a nose/foam-nose actually contacts the wing (within 0.5 mm)
                # AND only for that joining part itself (not a body sitting 2 mm behind the wing).
                m_check = m
                if k == "machined_body":
                    ref_a = assembly["x_front_mm"] - 16.0
                    m_check = _clip(m, [-1.0, 0.0, 0.0], [ref_a, 0.0, 0.0])
                if m_check is not None:
                    Cp = support_contact_points(fw_wing, m_check)
                    if len(Cp):
                        q_pts = pts[cKDTree(Cp).query(pts)[0] > 5.5]
            if not len(q_pts):
                continue
            d_k = _nearest_gap_m(m, q_pts)
            if d_k < worst_gap:
                worst_gap, worst_part = d_k, k
        # The wing's own supports in its file (not its end plates: they reach the tip, T1.6.3) are "other parts"
        # too: 5 mm from the wing except within 5.5 mm of where each joins it (the fillet T8.7 allows; DECISIONS
        # R13 "Unchanged"). Neither this nor the version before d803a53 measured them.
        tip_f = max(float(e.bounds[1, 1]) for e in el_f) if el_f else float(fw_half.bounds[1, 1])
        own = [p for p in rest_f if not (p.bounds[0, 1] > 0.5 and p.bounds[1, 1] >= tip_f - 0.5)] if el_f else []
        for i, p in enumerate(own):
            Cp = support_contact_points(fw_wing, p)
            q_pts = pts[cKDTree(Cp).query(pts)[0] > 5.5] if len(Cp) else pts
            if not len(q_pts):
                continue
            d_k = _nearest_gap_m(p, q_pts)
            if d_k < worst_gap:
                worst_gap, worst_part = d_k, f"front_wing_support_{i}"
        r["T8.7_front_wing_clear_air_all_parts"] = _entry(
            worst_gap - 5.0, f"{worst_gap:.2f} mm to {worst_part}")
    if "rwing" in stl:
        el, rest = _wing_split(half("rwing"), across_centre=True)
        pieces = el + rest
        wing = trimesh.util.concatenate(el) if el else max(pieces, key=lambda s: s.extents[1])
        pts = trimesh.sample.sample_surface(wing, 3000, seed=3)[0]
        all_pts = pts
        sups = rest if el else [p for p in pieces if p is not wing]
        from scipy.spatial import cKDTree
        y_tip = float(wing.bounds[1, 1])
        inboard = []
        sup_cps = []
        for p in sups:
            Cp = support_contact_points(wing, p)
            sup_cps.append(Cp)
            if len(Cp):
                inboard += Cp[Cp[:, 1] < y_tip - REAR_TIP_BAND_MM, 1].tolist()
        # team rule (owner 2026-11-29): the rear wing's supports join it only at the ends of its tips
        r["team_rear_supports_at_tips"] = _entry(
            0.0 if not inboard else -(y_tip - REAR_TIP_BAND_MM - min(inboard)),
            "every support joins the wing at its tips" if not inboard else
            f"a support joins the wing inboard, at y {min(inboard):.1f}-{max(inboard):.1f} (tip at {y_tip:.1f})")
        others = {k: m for k, m in solids.items() if k != "printed_rwing"}
        others.update(wheels)
        if "halo" in stl:
            others["halo"] = half("halo")
        # Exempt points within 5.5 mm of a support's joint ONLY against that support (not against body/wheels!).
        worst_gap, worst_part = float(all_pts[:, 2].min()), "the track"
        if not len(pts):
            worst_gap, worst_part = 0.0, "embedded in nose/body"
        for k, m in others.items():
            d_k = _nearest_gap_m(m, pts)
            if d_k < worst_gap:
                worst_gap, worst_part = d_k, k
        for i, (p, Cp) in enumerate(zip(sups, sup_cps)):
            q_pts = pts[cKDTree(Cp).query(pts)[0] > 5.5] if len(Cp) else pts
            if not len(q_pts):
                continue
            d_k = _nearest_gap_m(p, q_pts)
            if d_k < worst_gap:
                worst_gap, worst_part = d_k, f"rwing_support_{i}"
        r["T9.6_rear_wing_clear_air_all_parts"] = _entry(
            worst_gap - 5.0, f"{worst_gap:.2f} mm to {worst_part}")

    # T4.6: the 30 x 15 mm logo decal (T1.12) wholly on each side, all of it seen from the
    # side. T4.7: the team number, 8 mm tall, on the body between Ref A and the halo's front,
    # seen from above. Looked for on a 1 mm grid of rays: a point counts where the first thing
    # the ray meets is the body, on a surface facing the viewer. The car is symmetric, so the
    # right side stands for both.
    if "machined_body" in solids:
        view = dict(solids)
        view.update(wheels)
        view.update({k: half(k) for k in ("halo", "nose") if k in stl})
        names = list(view)
        allm = trimesh.util.concatenate([view[k] for k in names])
        owner = np.repeat(np.arange(len(names)), [len(view[k].faces) for k in names])
        body_i = names.index("machined_body")
        lo, hi = solids["machined_body"].bounds

        # T4.6 puts the decal on "each side of the car": any part but a wheel or the halo.
        # T4.7 puts the number "on the car body".
        car_i = np.array([i for i, k in enumerate(names) if not k.startswith(("wheel", "printed_hubcaps", "halo"))])

        def on_body(xs, ys, zs, d, allowed=(body_i,)):
            X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
            o = np.c_[X.ravel(), Y.ravel(), Z.ravel()]
            d = np.asarray(d, float)
            tri, ray = allm.ray.intersects_id(o, np.tile(d, (len(o), 1)), multiple_hits=False)
            ok = np.zeros(len(o), bool)
            ok[ray] = np.isin(owner[tri], allowed) & (allm.face_normals[tri] @ -d >= 0.3)
            return ok.reshape(X.shape).squeeze()

        def fits(grid, a, b, allow_transpose=True):          # an a x b window of grid points
            c = np.pad(grid.astype(int).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
            orientations = ((a, b), (b, a)) if allow_transpose else ((a, b),)
            for h, w in orientations:
                if grid.shape[0] >= h and grid.shape[1] >= w:
                    s = c[h:, w:] - c[:-h, w:] - c[h:, :-w] + c[:-h, :-w]
                    if (s == h * w).any():
                        return True
            return False

        side = on_body(np.arange(lo[0] - 45.0, hi[0] + 45.0, 1.0), [hi[1] + 50.0], np.arange(0.5, 65.0, 1.0), (0, -1, 0),
                       allowed=car_i)
        def tallest(grid, w):          # tallest all-good run of rows across any w columns
            if grid.shape[0] < w:
                return 0
            col = np.lib.stride_tricks.sliding_window_view(grid, w, axis=0).all(axis=-1)   # (nx-w+1, nz)
            best = 0
            for c in col:
                run = 0
                for v in c:
                    run = run + 1 if v else 0
                    best = max(best, run)
            return best

        # T1.12 / T4.6: horizontal 30 mm x vertical 15 mm (never transposed 15 x 30).
        ok46 = fits(side, 31, 16, allow_transpose=False)
        r["T4.6_logo_decal_room"] = _entry(
            0.0 if ok46 else -1.0,
            "30 x 15 mm decal fits on the side" if ok46 else
            f"no 30 x 15 mm patch of the car seen from the side: tallest 30 mm wide patch "
            f"{max(tallest(side, 31) - 1, 0)} mm, longest 15 mm tall {max(tallest(side.T, 16) - 1, 0)} mm, "
            f"{int(side.sum())} of {side.size} points usable")
        if "halo" in stl:
            ref_a = assembly["x_front_mm"] - 16.0
            xs = np.arange(ref_a, half("halo").bounds[0, 0], 1.0)
            top = on_body(xs, np.arange(lo[1], hi[1], 1.0), [hi[2] + 50.0], (0, 0, -1)) if len(xs) else np.zeros((0, 0))
            ok = top.ndim == 2 and fits(top, 9, 15)
            r["T4.7_team_number_room"] = _entry(0.0 if ok else -1.0,
                                                "8 mm number fits ahead of the halo" if ok
                                                else "no 8 x 14 mm patch of body between Ref A and the halo")
    return r


def support_joint_y(wing, support, tol_mm: float = 0.5):
    """(lo, hi) y of where a support joins a wing (mm): its vertices on the wing's surface OR buried in it.
    A pylon's top sits up to its own depth inside the wing; by surface distance alone only its centre-plane
    corners were found, so T9.6's fillet was measured from y = 0 instead of the pylon's face (team car, 4.51 mm)."""
    import trimesh
    jy = support.vertices[trimesh.proximity.signed_distance(wing, support.vertices) > -tol_mm, 1]
    return (float(jy.min()), float(jy.max())) if len(jy) else (float(support.bounds[0, 1]), float(support.bounds[1, 1]))


def support_contact_points(wing, support, tol_mm: float = 0.5):
    """Points (mm) of a support's surface where it touches or enters a wing (signed distance > -tol_mm): its joint."""
    import trimesh
    P = np.vstack([support.vertices, support.sample(int(min(40000, max(4000, support.area * 4))), seed=17)])
    return P[trimesh.proximity.signed_distance(wing, P) > -tol_mm]


def support_joint_ys(wing, support, tol_mm: float = 0.5, gap_mm: float = 1.0):
    """The y intervals (mm) where a support joins a wing, one per leg: support_joint_y's joined vertices, split where
    they are more than gap_mm apart in y. A designed field support (car/parts/support_field.py) is one mesh with any
    number of legs; one interval from its innermost to its outermost joint left no wing to measure T9.6 on (sfield3)."""
    import trimesh
    P = np.vstack([support.vertices, support.sample(int(min(40000, max(4000, support.area * 4))), seed=17)])
    jy = np.sort(P[trimesh.proximity.signed_distance(wing, P) > -tol_mm, 1])     # surface samples: mesh-density free
    if not len(jy):
        return [(float(support.bounds[0, 1]), float(support.bounds[1, 1]))]
    cut = np.nonzero(np.diff(jy) > gap_mm)[0]
    starts, ends = np.r_[0, cut + 1], np.r_[cut, len(jy) - 1]
    return [(float(jy[a]), float(jy[b])) for a, b in zip(starts, ends)]


def _clear_air(pts, others: dict, need_mm: float = 5.0, track_pts=None) -> dict:
    """Closest approach (mm) from points on a wing to the other parts and the track. track_pts: the points the track
    gap is measured on (default pts): the whole wing, since the fillet exemption at a support's joint is only for
    that support, not for the track (audit 2026-11-29)."""
    if not len(pts):
        return _entry(-1.0, "no point of the wing outside its supports' joints to measure")
    gaps = {k: _nearest_gap_m(m, pts) for k, m in others.items()}
    gaps["track"] = float((pts if track_pts is None else track_pts)[:, 2].min())
    worst = min(gaps, key=gaps.get)
    return _entry(gaps[worst] - need_mm, f"{gaps[worst]:.2f} mm to {worst}")


def _hidden_from_front(pts, ahead: dict, what: str) -> dict:
    """Points on a part, looking forward: how many have another part in the way."""
    dirs = np.tile([-1.0, 0.0, 0.0], (len(pts), 1))
    blocked = np.zeros(len(pts), bool)
    for m in ahead.values():
        blocked |= m.ray.intersects_any(pts + dirs * 1e-3, dirs)
    return _entry(0.0 if blocked.mean() <= 0.005 else -float(blocked.mean()),
                  f"{100 * blocked.mean():.1f} % of {what} is hidden")


# --------------------------------------------------------------- wings, measured
# T8.5-T8.6 and T9.4-T9.5 on the wing meshes themselves, not Part 4's design values.
# A wing file holds separate solids: the wing elements (they run across the span),
# and supports or end plates (narrow sideways). Measurements are in mm on the right half.
WING_ELEMENT_MIN_Y_MM = 12.5    # a wing element spans >= 25 per side; an end plate <= 10


def _section_polys(mesh, y):
    """Vertical sections of a mesh at y, as shapely polygons in (x, -z)."""
    s = mesh.section(plane_origin=[0.0, y, 0.0], plane_normal=[0.0, 1.0, 0.0])
    if s is None:
        return []
    to2d = np.array([[1.0, 0, 0, 0], [0, 0, -1.0, 0], [0, 1.0, 0, -y], [0, 0, 0, 1.0]])
    p, _ = s.to_planar(to_2D=to2d, check=False)
    return list(p.polygons_full)


def _thickness(poly) -> float:
    """Largest thickness of a section: the widest circle that fits inside (calipers
    closed on the thickest point, whatever the wing's tilt). Uses shapely's exact
    maximum_inscribed_circle (30x faster than binary-searching poly.buffer(-r))."""
    if poly is None or poly.is_empty:
        return 0.0
    try:
        from shapely import maximum_inscribed_circle
        line = maximum_inscribed_circle(poly, tolerance=1e-3)
        if line is not None and not line.is_empty:
            return float(2.0 * line.length)
    except Exception:  # noqa: BLE001
        pass
    lo, hi = 0.0, max(poly.bounds[2] - poly.bounds[0], poly.bounds[3] - poly.bounds[1])
    for _ in range(30):
        mid = 0.5 * (lo + hi)
        if poly.buffer(-mid / 2.0).is_empty:
            hi = mid
        else:
            lo = mid
    return lo


def _clip(mesh, normal, origin):
    """The part of a mesh on the side `normal` points to, or None."""
    import trimesh
    try:
        m = trimesh.intersections.slice_mesh_plane(mesh, normal, origin, cap=False)
    except (ValueError, IndexError):
        return None
    return m if m is not None and len(m.vertices) else None


def _wing_split(mesh_mm, across_centre=False):
    """(wing elements, supports and end plates). An element spans at least WING_ELEMENT_MIN_Y_MM a side and
    runs along the span: its longest direction (the principal axis of its surface) within 35 deg of y (a
    dihedral is capped well under that). A strut leaning sideways can be as wide as an element (a pair
    splayed onto a narrow tail: 15.7 mm, gallery 5 G01, measured as a second element): its longest
    direction is up and down.
    across_centre: the wing is one piece across the car (the rear, T9.5.1), so in the right half it reaches
    the centre plane; its supports never do (team rule: no centre strut). A strut that sweeps out of the tip
    and curves back in can run along the span as far as the wing does (gallery 7 G01: 26.5 mm against the
    wing's 25.5, measured as the wing)."""
    pieces = mesh_mm.split(only_watertight=False)

    def along_span(p):
        P = p.sample(2000, seed=7) if p.area > 0 else p.vertices         # seeded: the same verdict every run
        P = P - P.mean(axis=0)
        w, V = np.linalg.eigh(P.T @ P)
        return abs(V[1, -1]) >= np.cos(np.radians(35.0))
    el = [p for p in pieces if p.extents[1] >= WING_ELEMENT_MIN_Y_MM and along_span(p)]
    if across_centre:
        # the wing is one piece across the car and no support reaches the centre plane (team rule): the piece that does
        # IS the wing, whatever its shape. A strongly dihedral wing failed along_span, and its tip strut (sweeping out
        # past the tip, along y) was taken for the wing instead: OS4, geo_fix10 / 11
        centre = [p for p in pieces if p.bounds[0, 1] < 0.5 and p.extents[1] >= WING_ELEMENT_MIN_Y_MM]
        if centre:
            el = centre
    rest = [p for p in pieces if not any(p is e for e in el)]
    return el, rest


def _span_blocker_y(elements, others) -> float | None:
    """Furthest y out at which another part passes through the wing (each element's
    convex hull, so the gap between its surfaces counts but not the air around a wing
    that slopes or tilts): the span is split there (T8.6.1's figures). None if nothing does."""
    import trimesh
    y = None
    for e in elements:
        hull = e.convex_hull
        for m in others:
            if not m.is_volume:
                continue
            i = trimesh.boolean.intersection([m, hull], engine="manifold")
            if i is not None and not i.is_empty and abs(i.volume) > 1e-3:
                y = max(y or 0.0, float(i.bounds[1, 1]))
    return y


def _wing_sections(elements, n: int = 9):
    """Across the span (where the longest element exists): per y, each element's sections."""
    main = max(elements, key=lambda e: e.extents[1])
    y0, y1 = main.bounds[:, 1]
    out = []
    for y in np.linspace(y0 + 0.01, y1 - 0.01, n):
        polys = [p for e in elements for p in _section_polys(e, y)]
        if polys:
            out.append((y, polys))
    return out


def _edge_span_y(e, n: int = 20000) -> float:
    """How far out (y, mm) the element's SHORTEST edge reaches: T8.6.1 / T9.5.1 measure the span "along the leading
    edge, trailing edge, top surface and bottom surface ..., whichever is shortest". Each surface sample is assigned
    to the edge its normal faces (leading -x, trailing +x, top +z, bottom -z; the tip's own face, +-y, to none), and
    the smallest of the four outermost y is returned. Before: the element's outermost point, which a raked or rounded
    tip over-reads (audit 2026-11-29)."""
    P, fi = e.sample(n, return_index=True, seed=5)
    N = e.face_normals[fi]
    reach = []
    for ax, sg in ((0, -1.0), (0, 1.0), (2, 1.0), (2, -1.0)):
        k = sg * N[:, ax] > 0.5
        if k.any():
            reach.append(float(P[k, 1].max()))
    return min(reach) if reach else float(e.bounds[1, 1])


def _wing_measures(prefix: str, rule: dict, elements, blockers, n_vanes_max: int) -> dict:
    """Span, chord, vane overlap and thickness of one wing, against `rule`'s ids."""
    r = {}
    y_hi = min(_edge_span_y(e) for e in elements)                # the shortest edge (T8.6.1 / T9.5.1)
    y_lo = max(float(e.bounds[0, 1]) for e in elements)
    cut = _span_blocker_y(elements, blockers)
    if rule["span_segments"]:                                    # front: 1 x 50 or 2 x 25
        if cut is None and y_lo <= 0.05:
            r[rule["span"]] = _entry(2 * y_hi - 50.0, f"{2 * y_hi:.2f} mm, one piece")
        else:
            seg = y_hi - max(cut or 0.0, y_lo)
            r[rule["span"]] = _entry(seg - 25.0, f"two segments of {seg:.2f} mm")
    else:                                                        # rear: one unbroken 50
        span = 2 * y_hi if (cut is None and y_lo <= 0.05) else y_hi - max(cut or 0.0, y_lo)
        r[rule["span"]] = _entry(span - 50.0, f"{span:.2f} mm unbroken")
    chords, thick, gaps, tops = [], [], [], []
    for y, polys in _wing_sections(elements):
        iv = sorted((p.bounds[0], p.bounds[2]) for p in polys)
        chords.append(max(b for _, b in iv) - iv[0][0])          # horizontal, LE to last TE
        reach = iv[0][1]
        for a, b in iv[1:]:
            gaps.append(a - reach)                               # > 0: the vanes do not overlap
            reach = max(reach, b)
        thick += [_thickness(p) for p in polys]
        tops.append(-min(p.bounds[1] for p in polys))
    if chords:
        r[rule["chord"] + "_min"] = _entry(min(chords) - 15.0, f"shortest {min(chords):.2f} mm")
        r[rule["chord"] + "_max"] = _entry(25.0 - max(chords), f"longest {max(chords):.2f} mm")
        r[rule["thick"] + "_min"] = _entry(min(thick) - 2.0, f"thinnest {min(thick):.2f} mm")
        r[rule["thick"] + "_max"] = _entry(6.0 - max(thick), f"thickest {max(thick):.2f} mm")
        r[prefix + "_vanes_overlap"] = _entry(
            0.0 if (not gaps or max(gaps) <= 0.0) and len(elements) <= n_vanes_max else -1.0,
            f"{len(elements)} element(s); " + (f"widest gap {max(gaps):.2f} mm" if gaps else "one element"))
        if "deviation" in rule:
            dev = max(tops) - min(tops)
            r[rule["deviation"]] = _entry(15.0 - dev, f"top surface varies {dev:.2f} mm")
    return r


def _span_breaks(elements, blockers, tol_mm=0.05):
    """Where other parts break a wing's span (T8.6.1 / T9.5.1; owner 2026-11-29): the y intervals (right half, mm) at
    which a blocker touches the wing (within tol_mm), is inside it, or passes between its surfaces (inside an
    element's convex hull: between the vanes or through the aerofoil). Returns (intervals, y_lo, y_hi): y_lo the
    wing's inner end, y_hi how far its SHORTEST edge reaches (LE, TE, top, bottom)."""
    import trimesh
    W = trimesh.util.concatenate(list(elements))
    hulls = [e.convex_hull for e in elements]
    y_hi = float(min(_edge_span_y(e) for e in elements))
    y_lo = float(max(0.0, max(e.bounds[0, 1] for e in elements)))
    hit = []
    for m in blockers:
        if m is None or not len(getattr(m, "faces", [])):
            continue
        n = int(min(80000, max(4000, m.area * 6)))
        P = m.sample(n, seed=11)                                          # seeded: deterministic pass / fail
        P = P[(P[:, 1] >= y_lo - 1.0) & (P[:, 1] <= y_hi + 1.0) & (P[:, 0] >= W.bounds[0, 0] - 1.0)
              & (P[:, 0] <= W.bounds[1, 0] + 1.0) & (P[:, 2] >= W.bounds[0, 2] - 1.0) & (P[:, 2] <= W.bounds[1, 2] + 1.0)]
        if not len(P):
            continue
        dist = np.concatenate([trimesh.proximity.closest_point(W, P[i:i + 512])[1] for i in range(0, len(P), 512)])
        inside = np.zeros(len(P), bool)
        for h in hulls:
            inside |= h.contains(P)
        hit.extend(P[(dist <= tol_mm) | inside, 1].tolist())
    # and the wing's own surface inside a blocker (a solid passing through: its faces cross the wing only at its sides)
    Pw = W.sample(int(min(60000, max(6000, W.area * 8))), seed=13)
    for m in blockers:
        if m is not None and len(getattr(m, "faces", [])) and m.is_volume:
            hit.extend(Pw[m.contains(Pw), 1].tolist())
    if not hit:
        return [], y_lo, y_hi
    ys = np.sort(np.clip(np.asarray(hit), y_lo, y_hi))
    iv, a, b = [], ys[0], ys[0]
    for y in ys[1:]:
        if y - b > 0.3:
            iv.append((a, b)); a = y
        b = y
    iv.append((a, b))
    return [(float(a), float(b)) for a, b in iv], y_lo, y_hi


def _rear_span(elements, blockers):
    """T9.5.1: the longest stretch of the rear wing that no OTHER part breaks -- the wing's own supports (T1.6.2: the
    structure that joins the wing to the body) do not break it (owner 2026-11-29; the rule's figure shows the wing on
    its own supports). On the full car: a stretch through the centre counts both halves. Returns (span, breaks)."""
    iv, y_lo, y_hi = _span_breaks(elements, blockers)
    whole = 2.0 if y_lo <= 0.05 else 1.0
    if not iv:
        return whole * (y_hi - y_lo), []
    runs, prev = [], y_lo
    for a, b in iv:
        runs.append((prev, a)); prev = b
    runs.append((prev, y_hi))
    best = max((b - a) * (whole if a <= y_lo + 0.05 else 1.0) for a, b in runs)
    return best, [(round(a, 2), round(b, 2)) for a, b in iv]


CENTRE_JOIN_MM = 1.0


def _front_breaks(elements, blockers):
    """T8.6.1's breaks of the front span: (centre_end, off, y_hi). centre_end: how far out (y, mm, right half) the
    one break the rule allows -- across the centre line, by the nose or the wing's own supports -- reaches, None if
    the wing is one unbroken piece; off: the (a, b) breaks anywhere else; y_hi: the shortest edge's reach."""
    iv, y_lo, y_hi = _span_breaks(elements, blockers)
    centre_end = y_lo if y_lo > 0.05 else None          # wing halves that stop short of the centre: the gap is the break
    off = []
    for a, b in iv:
        # contiguous with the centre break: a support leaving through the wing's inner end flares onto it (the team
        # car: inner end 8.0, joint to 9.64, 0.3 mm untouched between them at the sample spacing); a stretch of wing
        # under CENTRE_JOIN_MM is no segment
        if a <= (centre_end if centre_end is not None else y_lo) + CENTRE_JOIN_MM:
            centre_end = max(centre_end or 0.0, b)
        else:
            off.append((round(a, 2), round(b, 2)))
    return centre_end, off, y_hi


def _front_span(elements, blockers) -> dict:
    """T8.6.1 (owner 2026-11-29): the front span may be broken ONLY in the middle -- by the nose or the wing's own
    supports, one break across the centre line -- leaving two segments of >= 25.0 mm each; unbroken, >= 50.0 mm in
    one piece. A break anywhere off the centre fails. Measured on the shortest of LE, TE, top and bottom."""
    centre_end, off, y_hi = _front_breaks(elements, blockers)
    if off:
        return _entry(-max(b - a for a, b in off) - 0.1, f"broken off the centre at y {off} (only the middle may be)")
    if centre_end is None:
        return _entry(2.0 * y_hi - 50.0, f"{2.0 * y_hi:.2f} mm, one piece")
    seg = y_hi - centre_end
    return _entry(seg - 25.0, f"two segments of {seg:.2f} mm (centre break to y {centre_end:.2f})")


def _wing_checks(assembly: dict, body_mm, parts_mm: dict) -> dict:
    """The wing rules measured on the wing files (mm)."""
    W, xf = assembly["W_mm"], assembly["x_front_mm"]
    ref_a, ref_b = xf - 16.0, xf + W + 16.0
    r = {}
    others = {k: m for k, m in parts_mm.items() if not k.startswith(("wheel", "fwing", "rwing"))}
    if "fwing" in parts_mm:
        el, rest = _wing_split(parts_mm["fwing"])
        # end plates reach the wing's tip (T1.6.3: outside the minimum span); every other piece is a support
        tip = min(_edge_span_y(e) for e in el) if el else 0.0
        plates = [p for p in rest if p.bounds[0, 1] > 0.5 and p.bounds[1, 1] >= tip - 0.5]
        mounts = [p for p in rest if not any(p is q for q in plates)]
        if el:
            r.update(_wing_measures("T8.6.2_front", {"span": "T8.6.1_front_span", "span_segments": True,
                                                     "chord": "T8.6.2_front_chord", "thick": "T8.6.3_front_thickness"},
                                    el, [body_mm] + list(others.values()) + mounts, 3))
            # Exclude end plates (outside the minimum span per T1.6.3 / T8.5.3) from front-span blockers.
            r["T8.6.1_front_span"] = _front_span(el, [body_mm] + list(others.values()) + mounts)
            front = max(float(m.bounds[1, 0]) for m in el + plates)
            r["T8.5.2_front_wing_ahead_of_ref_A"] = _entry(ref_a - front, f"reaches {front - ref_a:+.2f} mm past Ref A")
            out = [c for e in el if (c := _clip(e, [0, 1.0, 0], [0, 15.0, 0])) is not None]
            if out:
                z = max(float(c.bounds[1, 2]) for c in out)
                r["T8.5.2_front_wing_height_outboard"] = _entry(20.0 - z, f"{z:.2f} mm high beyond 15 mm out")
        wheel_y = parts_mm["wheelF"].bounds[1, 1] if "wheelF" in parts_mm else 0.0
        for i, p in enumerate(plates):
            w = float(p.extents[1])
            r[f"T8.5.3_endplate{i}_width"] = _entry(10.0 - w, f"{w:.2f} mm wide")
            r[f"T8.5.3_endplate{i}_outside_span"] = _entry(float(p.bounds[0, 1]) - 25.0,
                                                           f"starts {p.bounds[0, 1]:.2f} mm out")
            c = _clip(p, [0, 1.0, 0], [0, wheel_y, 0])
            if c is not None:
                r[f"T8.5.3_endplate{i}_height"] = _entry(25.0 - float(c.bounds[1, 2]),
                                                         f"{c.bounds[1, 2]:.2f} mm high beyond the wheel")
        others = dict(others, **{f"fwing_support{i}": m for i, m in enumerate(mounts)})
    if "rwing" in parts_mm:
        el, rest = _wing_split(parts_mm["rwing"], across_centre=True)
        # T9.5.1: the wing's own supports do not break its span; any other part does (owner 2026-11-29)
        if el:
            r.update(_wing_measures("T9.5.2_rear", {"span": "T9.5.1_rear_span", "span_segments": False,
                                                    "chord": "T9.5.2_rear_chord", "thick": "T9.5.3_rear_thickness",
                                                    "deviation": "T9.5.4_rear_height_deviation"},
                                    el, [body_mm] + list(others.values()), 2))
            _span, _breaks = _rear_span(el, [body_mm] + list(others.values()))
            r["T9.5.1_rear_span"] = _entry(_span - 50.0, f"{_span:.2f} mm unbroken (its own supports do not break it; "
                                                         f"other parts break it at y {_breaks})")
        back = float(parts_mm["rwing"].bounds[0, 0])
        r["T9.4.1_rear_wing_behind_ref_B"] = _entry(back - ref_b, f"starts {back - ref_b:+.2f} mm behind Ref B")
    # T8.5.1 for the printed nose and the front wing's supports (the body's own nose is
    # measured in check()).
    ahead = [c for k, m in others.items() if k == "nose" or k.startswith("fwing_support")
             if (c := _clip(m, [-1.0, 0, 0], [ref_a - 0.05, 0, 0])) is not None]
    r["_nose_parts_zy"] = (max((float(c.bounds[1, 2]) for c in ahead), default=None),
                           max((float(c.bounds[1, 1]) for c in ahead), default=None))
    return r


# --------------------------------------------------------------- wheels, measured
TREAD_TOL_MM = 0.05     # a tread vertex is within this of the largest radius


def wheel_measures(mesh_mm) -> dict:
    """A wheel's own file (mm): diameter on the tread, and the track contact width,
    the axial length of the tread at full radius, so chamfers and fillets fall out (T7.4).
    The axle is the shortest bounding-box direction."""
    ax = int(np.argmin(mesh_mm.extents))
    v = mesh_mm.vertices - mesh_mm.bounds.mean(axis=0)
    r = np.hypot(*np.delete(v, ax, axis=1).T)
    R = float(r.max())
    tread = v[r >= R - TREAD_TOL_MM, ax]
    return {"diameter_mm": 2.0 * R, "contact_mm": float(tread.max() - tread.min())}


TEAM_WHEELS = {"front": "front_wheel.stl", "rear": "rear_wheel.stl"}


def _wheel_checks(assembly: dict, parts_mm: dict) -> dict:
    """T7.2, T7.3, T7.4, T7.5 measured: the wheel files themselves, and where the car's
    wheels stand (mm). assembly["wheel_files"] may name other files than the team's."""
    import trimesh
    from paths import PARTS
    files = assembly.get("wheel_files") or {k: str(PARTS["body"] / "hardware_cad" / f)
                                            for k, f in TEAM_WHEELS.items()}
    r = {}
    for tag, need in (("front", 13.0), ("rear", 17.0)):
        m = wheel_measures(trimesh.load(files[tag], force="mesh"))
        d, w = m["diameter_mm"], m["contact_mm"]
        r[f"T7.5_{tag}_diameter_min"] = _entry(d - 28.0, f"{d:.2f} mm")
        r[f"T7.5_{tag}_diameter_max"] = _entry(32.0 - d, f"{d:.2f} mm")
        r[f"T7.4_{tag}_contact_width"] = _entry(w - need, f"{w:.2f} mm at full diameter")
    r["T7.1_four_wheels"] = _entry(0.0 if {"wheelF", "wheelR"} <= set(parts_mm) else -1.0,
                                   "a front and a rear wheel each side" if {"wheelF", "wheelR"} <= set(parts_mm)
                                   else "wheels missing: " + ", ".join(sorted({"wheelF", "wheelR"} - set(parts_mm))))
    for tag, name, need in (("front", "wheelF", 38.0), ("rear", "wheelR", 30.0)):
        if name in parts_mm:
            b = parts_mm[name].bounds
            gap = 2.0 * float(b[0, 1])
            r[f"T7.2_{tag}_gap"] = _entry(gap - need, f"{gap:.2f} mm between the wheels")
            # T7.6: on the track (the CFD wheels sit 0.3 mm into it); 0.05 mm of round-off.
            r[f"T7.6_{tag}_on_track"] = _entry(0.05 - float(b[0, 2]), f"lowest point {b[0, 2]:+.2f} mm")
    # T7.12.1: each wheel support only inside the cylinder through its axle's wheels (bounded in Y by wheel outer face).
    if "supports" in parts_mm and {"wheelF", "wheelR"} <= set(parts_mm):
        axles = {}
        for tag, name in (("front", "wheelF"), ("rear", "wheelR")):
            b = parts_mm[name].bounds
            axles[tag] = (float(b[:, 0].mean()), float(b[:, 2].mean()),
                          float(b[1, 2] - b[0, 2]) / 2.0, float(b[1, 1]))
        sup_pieces = list(parts_mm["supports"].split(only_watertight=False))
        for hk in ("hubcapF", "hubcapR"):
            if hk in parts_mm:
                sup_pieces.extend(parts_mm[hk].split(only_watertight=False))
        for p in sup_pieces:
            xc = float(p.bounds[:, 0].mean())
            tag = min(axles, key=lambda t: abs(axles[t][0] - xc))
            x0, z0, R, y_out = axles[tag]
            v = p.vertices
            far = float(np.hypot(v[:, 0] - x0, v[:, 2] - z0).max())
            y_max = float(np.abs(v[:, 1]).max())
            key = f"T7.12.1_{tag}_support_in_cylinder"
            m = min(R - far, y_out - y_max)
            if key not in r or m < r[key]["margin"]:
                r[key] = _entry(m, f"reaches r={far:.2f} mm (wheel R={R:.2f} mm), y={y_max:.2f} mm (wheel outer {y_out:.2f} mm)")
    return r


# --------------------------------------------------------------- chamber, measured
def _x_section_holes(body_mm, x):
    """Holes in the body's cross-section at x, as shapely polygons in (y, z). A right
    half is mirrored first, so a bore cut by the symmetry plane closes into a hole."""
    from shapely import affinity
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    s = body_mm.section(plane_origin=[x, 0.0, 0.0], plane_normal=[1.0, 0.0, 0.0])
    if s is None:
        return []
    to2d = np.array([[0, 1.0, 0, 0], [0, 0, 1.0, 0], [1.0, 0, 0, -x], [0, 0, 0, 1.0]])
    p, _ = s.to_planar(to_2D=to2d, check=False)
    polys = [q.buffer(0) for q in p.polygons_full]
    if body_mm.bounds[0, 1] > -0.01:                              # a right half
        polys += [affinity.scale(q, -1.0, 1.0, origin=(0, 0)) for q in polys]
    u = unary_union([q.buffer(1e-4) for q in polys]).buffer(-1e-4)
    geoms = getattr(u, "geoms", [u])
    return [Polygon(i) for g in geoms for i in g.interiors]


def chamber_measures(body_mm) -> dict | None:
    """The cartridge chamber as a scrutineer finds it on the milled body (mm): the hole
    open at the back, its diameter along the minimum depth, centre height, depth from
    the rim to the end, and its angle to the track. None when there is no chamber."""
    x_back = float(body_mm.bounds[1, 0])
    # the bore as a scrutineer finds it: the first section in from the back whose hole is bore-sized (T5.1's
    # 18.0-18.5 mm, read loosely); a tail whose last millimetres leave the bore's wall open there has no such hole
    # 3 mm in, and the largest hole that was there (OS9: at y 3.5, z 38.8) put the block 7.8 mm high (geo_fix8)
    h = None
    for back in (3.0, 5.0, 8.0, 12.0, 16.0, 20.0):
        bore = [q for q in _x_section_holes(body_mm, x_back - back) if 15.0 <= 2.0 * math.sqrt(q.area / math.pi) <= 21.0]
        if bore:
            h = max(bore, key=lambda q: q.area)
            break
    if h is None:
        holes = _x_section_holes(body_mm, x_back - 3.0)
        if not holes:
            return None
        h = max(holes, key=lambda q: q.area)
    yc, zc = h.centroid.x, h.centroid.y
    r0 = math.sqrt(h.area / math.pi)
    # The end of the bore: rays from behind the car, all round at 60 % of the radius (as a
    # depth gauge's rod would sit; one ray down the axis met the milled file's seam).
    ends = []
    for a in np.linspace(0.3, 2 * math.pi - 0.3, 8):
        o = [x_back + 5.0, yc + 0.6 * r0 * math.sin(a), zc + 0.6 * r0 * math.cos(a)]
        if body_mm.bounds[0, 1] > -0.01:                         # a right half: its own side
            o[1] = abs(o[1]) + 0.01
        loc, _, _ = body_mm.ray.intersects_location([o], [[-1.0, 0, 0]])
        if len(loc):
            ends.append(float(loc[:, 0].max()))
    if not ends:
        return None
    x_end = float(np.median(ends))
    # The rim: rays in the wall, 1.5 mm out from the bore, all round; the rim is where
    # the wall starts (the depth is measured from the opening, T5.3).
    rims = []
    for a in np.linspace(0.1, math.pi - 0.1, 9):
        o = [x_back + 5.0, max(yc + (r0 + 1.5) * math.sin(a), 0.01), zc + (r0 + 1.5) * math.cos(a)]
        loc, _, _ = body_mm.ray.intersects_location([o], [[-1.0, 0, 0]])
        if len(loc):
            rims.append(float(loc[:, 0].max()))
    x_rim = min(rims) if rims else x_back
    x_rim_max = max(rims) if rims else x_back
    depth = x_rim - x_end
    depth_max = x_rim_max - x_end
    # T5.1 by plug gauges, as scrutineers check a bore: the 18.0 mm plug must go in all
    # through the minimum depth, the 18.5 mm one must go in nowhere. A plug sees the widest
    # circle that fits each section. Calipers would also catch a narrow notch: the milled
    # file has one, where its two halves meet at y = 0 along the bore's top and bottom (lab
    # 2026-11-09: 0.85 mm deep, widest across 19.85 mm on a bore whose area is that of an
    # 18.16 mm circle). The real bore comes drilled in the block, so that notch is in the
    # file only; it is reported in the note, and as `chamber_widest_across_mm`.
    plug, across, area_d, cz = [], [], [], []
    for x in np.linspace(max(x_rim - 45.0, x_end) + 1.0, x_rim - 1.0, 7):
        hs = [q for q in _x_section_holes(body_mm, x) if q.distance(h.centroid) < r0]
        if not hs:
            plug.append(0.0)
            continue
        q = max(hs, key=lambda q: q.area)
        c = q.centroid
        plug.append(_thickness(q))
        # Across the bore, where it is a bore: the last 2 mm is the mouth, whose edge the
        # remesh rounds (Part 1 scan, 2026-11-09: 18.15 mm to 2 mm from the face, 21 mm at 0.6 mm).
        if x <= x_rim - 2.0:
            across.append(2.0 * max(math.hypot(px - c.x, pz - c.y) for px, pz in q.exterior.coords))
        area_d.append(2.0 * math.sqrt(q.area / math.pi))
        cz.append((x, c.y))
    ang = (math.degrees(math.atan2(cz[-1][1] - cz[0][1], cz[-1][0] - cz[0][0]))
           if len(cz) >= 2 else 0.0)
    return {"rim_x_mm": x_rim, "depth_mm": depth, "depth_max_mm": depth_max, "axis_z_mm": zc, "axis_y_mm": yc,
            "diameter_min_mm": min(plug), "diameter_max_mm": max(plug),
            # the bore's own size: the median section (the mouth's rounded edge is wider)
            "diameter_area_mm": float(np.median(area_d)) if area_d else 0.0,
            "chamber_widest_across_mm": max(across) if across else 0.0, "angle_deg": ang}


MOUTH_ROUND_MM = 1.0     # the remeshed mouth's rounded edge: the rim rays 1.5 mm out land up to 0.6 mm in from the face


def _chamber_exit_x(body_mm, ch: dict) -> float:
    """Where the cartridge leaves the car (mm): the rearmost point of the chamber's wall, the body inside the T5.5
    3.0 mm zone round the bore. A sloping mouth is chamber (T5.3 measures the depth "anywhere around the chamber
    circumference from the opening"), so this is its rearmost point, not the shallowest; it is capped at the rim rays'
    rearmost point (T5.3's depth_max) + MOUTH_ROUND_MM, so foam reaching back over the cartridge past the opening
    T5.3 measures is never taken for wall."""
    import trimesh
    r_b, z, x_rim = ch["diameter_area_mm"] / 2.0, ch["axis_z_mm"], ch["rim_x_mm"]
    x_rim_max = x_rim + ch.get("depth_max_mm", ch["depth_mm"]) - ch["depth_mm"]
    x0, x1 = x_rim - 5.0, x_rim_max + MOUTH_ROUND_MM + 5.0
    try:
        tube = trimesh.boolean.difference([_x_cylinder(r_b + 3.0, x0, x1, z), _x_cylinder(r_b, x0 - 1.0, x1 + 1.0, z)],
                                          engine="manifold")
        if ch.get("angle_deg"):
            tube.apply_transform(trimesh.transformations.rotation_matrix(
                -math.radians(ch["angle_deg"]), [0, 1, 0], [x_rim, 0.0, z]))
        w = trimesh.boolean.intersection([body_mm, tube], engine="manifold")
    except Exception:                                   # noqa: BLE001  (then the opening as T5.3 measures it)
        w = None
    wall_end = float(w.bounds[1, 0]) if w is not None and not w.is_empty else x_rim
    return min(max(wall_end, x_rim), x_rim_max + MOUTH_ROUND_MM)


def _chamber_checks(ch: dict | None) -> dict:
    if ch is None:
        return {"T5_chamber_found": _entry(-1.0, "no chamber open at the back of the body")}
    d0, d1, z, dep, dep_max, a = (ch["diameter_min_mm"], ch["diameter_max_mm"], ch["axis_z_mm"],
                                  ch["depth_mm"], ch.get("depth_max_mm", ch["depth_mm"]), ch["angle_deg"])
    return {
        "T5.1_diameter_min": _entry(d0 - 18.0, f"18.0 plug: the bore takes {d0:.3f} mm all through"),
        "T5.1_diameter_max": _entry(18.5 - d1, f"18.5 plug: widest {d1:.3f} mm fits; "
                                               f"widest across {ch['chamber_widest_across_mm']:.2f} mm"),
        "T5.2_height_min": _entry(z - 30.0, f"centre {z:.2f} mm above the track"),
        "T5.2_height_max": _entry(40.0 - z, f"centre {z:.2f} mm above the track"),
        "T5.3_depth_min": _entry(dep - 45.0, f"{dep:.2f} mm min deep"),
        "T5.3_depth_max": _entry(58.0 - dep_max, f"{dep_max:.2f} mm max deep"),
        "T5.4_angle": _entry(3.0 - abs(a), f"{a:+.2f} deg to the track"),
        "T5.6_protrusion": _entry(CARTRIDGE_LENGTH_MIN_MM - dep - 5.0,
                                  f"shortest cartridge sticks out {CARTRIDGE_LENGTH_MIN_MM - dep:.2f} mm"),
    }


# --------------------------------------------------------------- tether guides, measured
def _tether_checks(parts_mm: dict, x_front: float, x_rear: float) -> dict:
    """T6.1 and T6.2 on the guides as made (mm): exactly two, each a closed ring within
    10 mm of its axle (ahead of the front, behind the rear), the hole taking a 3.5 mm tool
    and no more than a 6.0 mm one (the widest circle that fits through it)."""
    if "tethers" not in parts_mm:
        return {"T6.1_two_guides": _entry(-1.0, "no tether guides")}
    pieces = parts_mm["tethers"].split(only_watertight=False)
    r = {"T6.1_two_guides": _entry(0.0 if len(pieces) == 2 else -1.0, f"{len(pieces)} guide(s)")}
    mid = 0.5 * (x_front + x_rear)
    for p in pieces:
        x = float(p.bounds[:, 0].mean())
        tag = "front" if x < mid else "rear"
        off = x_front - x if tag == "front" else x - x_rear          # >= 0: on the outer side
        r[f"T6.1_{tag}_guide_position"] = _entry(min(off, 10.0 - off),
                                                 f"{off:+.2f} mm {'ahead of the front' if tag == 'front' else 'behind the rear'} axle")
        holes = _x_section_holes(p, x)
        if not holes:
            r[f"T6.3_{tag}_guide_closed"] = _entry(-1.0, "no closed hole through the guide")
            continue
        d = _thickness(max(holes, key=lambda q: q.area))
        r[f"T6.2_{tag}_hole_min"] = _entry(d - 3.5, f"{d:.2f} mm tool fits")
        r[f"T6.2_{tag}_hole_max"] = _entry(6.0 - d, f"{d:.2f} mm tool fits")
    return r


# --------------------------------------------------------------- halo and helmet, unchanged
HALO_FILE = "halo_helmet.stl"     # the official download (T4.4.1, T4.5), kept with the team's CAD


def _halo_checks(parts_mm: dict) -> dict:
    """T1.21 / T4.4.1 / T4.5: the halo and helmet are on the car and unchanged: the car's
    file has the official file's size in every direction, within 0.1 mm."""
    import trimesh
    from paths import PARTS
    if "halo" not in parts_mm:
        return {"T4.4.1_halo_unchanged": _entry(-1.0, "no halo on the car (T1.21: it must be)")}
    off = trimesh.load(str(PARTS["body"] / "hardware_cad" / HALO_FILE), force="mesh")
    h = parts_mm["halo"]
    # Length, full width (the car's file is the right half, or both halves on the centreline)
    # and height. Volume is not compared: the official file is not a closed solid.
    # The official file is itself one half: the left, y -12.5 to 0 (the drawn width is 25.0, p56).
    def full_width(m):
        lo, hi = float(m.bounds[0, 1]), float(m.bounds[1, 1])
        return 2.0 * max(abs(lo), abs(hi)) if lo > -0.01 or hi < 0.01 else hi - lo
    car = np.array([h.extents[0], full_width(h), h.extents[2]])
    ref = np.array([off.extents[0], full_width(off), off.extents[2]])
    dims = float(np.abs(car - ref).max())
    return {"T4.4.1_halo_unchanged": _entry(
        0.1 - dims, f"length, width, height {np.round(car, 2).tolist()} mm (y {h.bounds[0, 1]:.2f} to "
                    f"{h.bounds[1, 1]:.2f}); official {np.round(ref, 2).tolist()} mm (file y "
                    f"{off.bounds[0, 1]:.2f} to {off.bounds[1, 1]:.2f})")}


def official_block_mm(rear_face_mm: float, slack_mm: float = 0.06, axis_z_mm: float = DEFAULT_AXIS_Z_MM):
    """The Model Block as it arrives (Appendix ii), placed in the car: rear face
    at the car's rear face, bore on the chamber axis, slot along the underside.
    slack_mm: every face eased by this, as the final remesh may move a surface
    0.05 mm. That is well below what the mill can tell apart."""
    import trimesh
    L, y = rc.BLOCK_LENGTH_MM, rc.BLOCK_WIDTH_MM / 2.0 + slack_mm
    z0 = axis_z_mm - rc.BLOCK_BORE_ABOVE_BOTTOM_MM
    block = trimesh.creation.box(bounds=[[rear_face_mm - L - slack_mm, -y, z0 - slack_mm],
                                         [rear_face_mm + slack_mm, y, z0 + rc.BLOCK_HEIGHT_MM + slack_mm]])
    d = rc.BLOCK_BORE_DEPTH_MM - slack_mm
    bore = trimesh.creation.cylinder(radius=rc.BLOCK_BORE_DIA_MM / 2.0 - slack_mm, height=d + 2.0, sections=96)
    bore.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    bore.apply_translation([rear_face_mm - d / 2.0 + 1.0, 0.0, axis_z_mm])
    s = rc.BLOCK_SLOT_WIDTH_MM / 2.0 - slack_mm
    slot = trimesh.creation.box(bounds=[[rear_face_mm - L - 1.0, -s, z0 - 1.0],
                                        [rear_face_mm + 1.0, s, z0 + rc.BLOCK_SLOT_DEPTH_MM - slack_mm]])
    return trimesh.boolean.difference([block, bore, slot], engine="manifold")


def zone_polygons_mm(wheels: dict) -> dict:
    """The four T7.9 zones on the right side, (x, y) outlines in mm, drawn from where the
    car's wheels stand: wheels = {"front"|"rear": (x_axle, R, y_inner)}."""
    xf, Rf, fy = wheels["front"]
    xr, Rr, ry = wheels["rear"]
    w = rc.T79_WIDTH_Y_MM
    fa, ra, ff, rr = xf + Rf, xr - Rr, xf - Rf, xr + Rr
    t2 = w / math.tan(math.radians(rc.T79_2_ANGLE_DEG))
    t3 = w / math.tan(math.radians(rc.T79_3_ANGLE_DEG))
    return {
        "T7.9.1": [(ff - rc.T79_1_DEPTH_MM, fy), (ff, fy), (ff, fy + w), (ff - rc.T79_1_DEPTH_MM, fy + w)],
        "T7.9.2": [(fa, fy), (fa + rc.T79_2_NEAR_MM, fy), (fa + rc.T79_2_NEAR_MM + t2, fy + w), (fa, fy + w)],
        "T7.9.3": [(ra, ry), (ra, ry + w), (ra - rc.T79_3_NEAR_MM - t3, ry + w), (ra - rc.T79_3_NEAR_MM, ry)],
        "T7.9.4": [(rr, ry), (rr + rc.T79_4_DEPTH_MM, ry), (rr + rc.T79_4_DEPTH_MM, ry + w), (rr, ry + w)],
    }


def _seen_from_top(halo_half_mm, solids, rim=0.5, skin=0.3, step=0.25) -> dict:
    """T4.4.3: "The Halo must not be physically obstructed in the plan view". Looking down every 0.25 mm
    over the halo's plan outline, nothing may be higher than the halo there: the volume of any part over
    the halo's top in each column (mm3). The halo's base is rounded and sits in a pocket cut by the ball,
    so the pocket's wall runs in under the base's rounded edge: under the halo, not over it. (A box over
    the halo's bounding box counted that wall: the pocket had to be a square trench to pass.) As before,
    the outer `rim` mm of the outline and the floor's own top `skin` mm are not counted."""
    import trimesh
    h = halo_half_mm.copy()
    mir = h.copy(); mir.vertices[:, 1] *= -1.0; mir.invert()
    h = trimesh.util.concatenate([h, mir])
    b = h.bounds
    xs = np.arange(b[0, 0] + rim + step / 2, b[1, 0] - rim, step)
    ys = np.arange(-b[1, 1] + rim + step / 2, b[1, 1] - rim, step)
    XX, YY = np.meshgrid(xs, ys, indexing="ij")
    O = np.c_[XX.ravel(), YY.ravel(), np.full(XX.size, 200.0)]
    D = np.tile([0.0, 0.0, -1.0], (len(O), 1))

    def tops(m):
        t = np.full(len(O), -np.inf)
        loc, ri, _ = m.ray.intersects_location(O, D, multiple_hits=False)
        if len(loc):
            np.maximum.at(t, ri, loc[:, 2])
        return t
    th = tops(h)
    on = np.isfinite(th)                                   # columns with halo under them
    hits = {}
    for k, m in solids.items():
        t = tops(m)
        over = on & (t > th + 1e-3) & (t > b[0, 2] + skin)
        v = float(np.sum(t[over] - th[over])) * step * step
        if v > _ROUND_OFF_MM3:
            hits[k] = v
    return _absent(sum(hits.values()), ", ".join(f"{k} {v:.1f} mm3 over the halo" for k, v in hits.items()) or "clear")


def halo_face_joined(halo_half_mm, body_mm, gap_mm=0.6, step=0.5) -> dict:
    """Team (user 2026-11-23): "the loft connects 100% of the halo face to the canister". Every point of
    the halo's rear face (looking forward from behind, every `step` mm over its outline) has the body
    directly behind it, within gap_mm (the seat's 0.1 mm fit and the zones' margins): the share of the
    face that is backed, which must be all of it."""
    h = halo_half_mm
    b = h.bounds
    ys = np.arange(step / 2, b[1, 1], step)
    zs = np.arange(b[0, 2] + step / 2, b[1, 2], step)
    YY, ZZ = np.meshgrid(ys, zs, indexing="ij")
    O = np.c_[np.full(YY.size, b[1, 0] + 50.0), YY.ravel(), ZZ.ravel()]
    loc, ri, _ = h.ray.intersects_location(O, np.tile([-1.0, 0.0, 0.0], (len(O), 1)), multiple_hits=False)
    face = np.full(len(O), np.nan)
    face[ri] = loc[:, 0]                                        # the halo's rearmost point in each row
    # rows that are its rear face, above the pocket's rim: below it the halo's rounded base sits in the
    # App. ix pocket the ball cuts, whose wall is the regulation's, not the loft
    rim = rc.HALO_POCKET_FLOOR_Z_MM + rc.HALO_POCKET_DEPTH_MM
    on = np.isfinite(face) & (face > b[1, 0] - 3.0) & (O[:, 2] >= rim)
    if not on.any():
        return {"team_halo_face_joined": _entry(-1.0, "no rear face found on the halo")}
    P = np.c_[face[on] + 1e-3, O[on, 1], O[on, 2]]
    loc, ri, _ = body_mm.ray.intersects_location(P, np.tile([1.0, 0.0, 0.0], (len(P), 1)), multiple_hits=False)
    hit = np.full(len(P), np.inf)
    hit[ri] = loc[:, 0] - P[ri, 0]
    inside = body_mm.contains(P + np.array([gap_mm / 2, 0.0, 0.0]))
    backed = (hit <= gap_mm) | inside
    share = float(backed.mean())
    miss = P[~backed]
    note = f"{100 * share:.1f} % of the halo's rear face has body behind it"
    if len(miss):
        note += f"; not behind y {miss[:, 1].min():.1f}-{miss[:, 1].max():.1f}, z {miss[:, 2].min():.1f}-{miss[:, 2].max():.1f}"
    return {"team_halo_face_joined": _entry(share - 0.995, note)}


def halo_pocket_mm(assembly: dict) -> dict:
    """The halo pocket's box (Appendix ix), its front where the halo's own front is when
    there is a halo file, else at Ref A + d_halo; floor at 24.0 (T4.4.4)."""
    halo = next((s["stl"] for s in assembly.get("extra_surfaces", []) if s["name"] == "halo"), None)
    if halo:
        import trimesh
        x0 = float(trimesh.load(halo, force="mesh").bounds[0, 0]) * 1e3
    else:
        x0 = assembly["x_front_mm"] - rc.REF_A_AHEAD_OF_FRONT_AXLE_MM + assembly["d_halo_mm"]
    z = rc.HALO_POCKET_FLOOR_Z_MM
    return {"x0": x0, "x1": x0 + rc.HALO_POCKET_LENGTH_MM, "half_w": rc.HALO_POCKET_WIDTH_MM / 2.0,
            "z0": z, "z1": z + rc.HALO_POCKET_DEPTH_MM}


REAR_TIP_BAND_MM = 2.0  # team rule (owner 2026-11-29): a rear support joins the wing only within this of the tip's end
HALO_WALL_MM = 3.0      # team rule (owner 2026-11-29): the halo's seat milled into foam all round, walls >= the thinnest
                        # machined wall (rules_constants.MACHINED_MIN_WALL_MM)


def halo_walled(halo_mm, body_mm, floor_z_mm: float, wall_mm: float = HALO_WALL_MM) -> dict:
    """Team rule: the body holds the halo all round -- foam within wall_mm outside the halo's base, from the pocket
    floor to the rim (floor + 3.175). Measured on the built halo and body: the halo's section at mid-seat, grown by
    0.5 .. wall - 0.5 mm outside its outline at the rim, sampled at three heights; at most 2 % of those points may be
    air."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    rim = floor_z_mm + 3.175
    sec = halo_mm.section(plane_origin=[0.0, 0.0, rim - 0.1], plane_normal=[0.0, 0.0, 1.0])   # its outline at the rim
    if sec is None:
        return {"team_halo_walled": _entry(-1.0, "no halo section at the seat's height")}
    polys = [Polygon(p[:, :2]) for p in sec.discrete if len(p) >= 4]
    base = unary_union([q.buffer(0) for q in polys if q.area > 0.5])
    pts = []
    for d in np.arange(0.5, wall_mm - 0.49, 0.5):
        ring = base.buffer(d).exterior if base.geom_type == "Polygon" else unary_union(
            [g.buffer(d) for g in base.geoms]).convex_hull.exterior
        n = max(int(ring.length / 0.5), 8)
        xy = np.array([ring.interpolate(t * ring.length / n).coords[0] for t in range(n)])
        for z in (floor_z_mm + 0.5, 0.5 * (floor_z_mm + rim), rim - 0.5):
            pts.append(np.c_[xy, np.full(len(xy), z)])
    P = np.vstack(pts)
    P = P[P[:, 1] >= 0.05]                                 # the right half (the body file is one half)
    air = ~body_mm.contains(P)
    share = float(air.mean()) if len(P) else 1.0
    where = ""
    if air.any():
        A = P[air]
        zs = {round(float(z), 2): round(float(np.mean(air[P[:, 2] == z])) * 100, 1) for z in np.unique(P[:, 2])}
        where = (f"; air at x {A[:, 0].min():.1f}-{A[:, 0].max():.1f}, y {A[:, 1].min():.1f}-{A[:, 1].max():.1f}; "
                 f"% air by height {zs}")
    return {"team_halo_walled": _entry(0.02 - share, f"{100 * share:.1f} % of the {wall_mm:.0f} mm wall round the "
                                                     f"halo's seat is air{where}")}


def ballast_capsule_mm(pocket: dict, above_floor_mm: float = 1.0, grow_mm: float = 0.0):
    """The legal ballast container (Appendix ix) as a solid in mm, open to the pocket; grow_mm: its sides and
    bottom moved out that far (ballast_container_enclosed's probe)."""
    import trimesh
    from shapely.geometry import LineString
    cx = pocket["x0"] + rc.BALLAST_CENTRE_FROM_POCKET_FRONT_MM
    r, rb = rc.BALLAST_WIDTH_MM / 2.0 + grow_mm, rc.BALLAST_BOTTOM_R_MM + grow_mm
    hs = (rc.BALLAST_LENGTH_MM - rc.BALLAST_WIDTH_MM) / 2.0
    z_bot = pocket["z0"] - rc.BALLAST_DEPTH_MM - grow_mm
    zc = z_bot + rb
    t = np.linspace(0.0, 2.0 * np.pi, 96, endpoint=False)

    def outline(rad):                                   # the slot's plan outline at radius rad (R ends)
        return np.c_[rad * np.cos(t) + np.where(np.cos(t) >= 0.0, hs, -hs) + cx, rad * np.sin(t)]
    pts = [np.c_[outline(r), np.full(len(t), z)] for z in (pocket["z0"] + above_floor_mm, zc)]
    for a in np.linspace(0.0, 0.5 * np.pi, 13)[1:]:    # the ball-nose round the floor's edge (convex: the hull is exact)
        pts.append(np.c_[outline(r - rb + rb * np.cos(a)), np.full(len(t), zc - rb * np.sin(a))])
    return trimesh.convex.convex_hull(np.vstack(pts))


LEAD_G_CM3 = 11.34     # T1.22 names fishing lead; the densest common choice, so the most that fits


def ballast_checks(body_mm, pocket: dict, ballast_g: float) -> dict:
    """T1.22: ballast only in the container under the halo, reached through the halo's
    aperture. With ballast on board the container must be cut out of the body (open to
    the pocket) and hold that much lead. No ballast: nothing to check."""
    if not ballast_g or ballast_g <= 0:
        return {}
    cap = ballast_capsule_mm(pocket, above_floor_mm=0.0)
    vol = abs(cap.volume)
    held_g = vol * 1e-3 * LEAD_G_CM3
    foam = _volume_in(body_mm, cap)
    return {
        "T1.22_ballast_fits_container": _entry(
            held_g - ballast_g, f"{ballast_g:.2f} g of lead is {ballast_g / LEAD_G_CM3 * 1e3:.0f} mm3; "
                                f"the container holds {vol:.0f} mm3 ({held_g:.2f} g)"),
        "T1.22_ballast_container_open": _absent(foam, f"{foam:.1f} mm3 of body left in the ballast container"),
    }


BALLAST_WALL_PROBE_MM = 1.0     # the shell round the container that must be body (ballast_container_enclosed)


def ballast_container_enclosed(body_mm, pocket: dict, wall_mm: float = BALLAST_WALL_PROBE_MM) -> dict:
    """App. ix / T1.22: the container is part of the pocket CUT into the body ("a pocket cut (which will include a
    Ballast container directly below the helmet aperture)"; ballast "only in the container under the halo, accessible
    through the halo/helmet aperture"), so the body holds it: sides and bottom are foam, open only to the pocket. Since
    F01 (2026-12-05) no forced solid keeps foam round it (the halo seat's ring stops 3 mm under the floor, z 21; the
    container reaches z 17.65), so it is measured: the shell wall_mm thick round the container, from 0.2 mm under the
    pocket floor down, must be body. Checked with or without ballast (the container is part of the required cut). How
    thick the foam must be to mill is machined_min_wall's (3 mm), not this rule's."""
    import trimesh
    outer = ballast_capsule_mm(pocket, above_floor_mm=-0.2, grow_mm=wall_mm)
    inner = ballast_capsule_mm(pocket, above_floor_mm=1.0)
    shell = trimesh.boolean.difference([outer, inner], engine="manifold")
    need = abs(float(shell.volume))
    missing = max(need - _volume_in(body_mm, shell), 0.0)
    gap = (trimesh.boolean.difference([shell, body_mm], engine="manifold") if missing > _ROUND_OFF_MM3 else None)
    return {"T1.22_ballast_container_enclosed": _absent(
        missing, f"{missing:.1f} of {need:.0f} mm3 of the {wall_mm:.1f} mm shell round the ballast container is not body"
                 + (_where(gap) if gap is not None else ""))}


def as_drawn_solids(assembly: dict, body_half_stl: str) -> dict:
    """The car's solids as drawn (no manufacturing files: the searches build with --no-joints), both
    halves, mm, under the names manufactured_checks uses: the body, the nose with the front wing (printed
    as one), the rear wing, each axle's support, the tether guides, the hubcaps."""
    import trimesh
    stl = {s["name"]: s["stl"] for s in assembly.get("extra_surfaces", [])}

    def full(path):
        m = trimesh.load(str(path), force="mesh")
        m.apply_scale(1e3)
        # the halves overlap by 0.2 um across the centre plane: two faces exactly on y = 0 stayed inside the union as an
        # internal seam, and booleans / inside tests along it read a slit (T4.2 cargo "missing" 4-27 mm3 under the
        # ballast container on 3 of 6 seeds, 2026-11-29); 1e-4 mm moves nothing measurable
        if m.bounds[0, 1] > -1e-3:
            m.apply_translation([0.0, -1e-4, 0.0])
        mir = m.copy()
        mir.vertices[:, 1] *= -1.0
        mir.invert()
        try:
            u = trimesh.boolean.union([m, mir], engine="manifold")
        except ValueError:                       # an open part: kept as it is, and the checks that need a
            u = None                             # solid say so (manufactured_files_measurable)
        return u if u is not None and not u.is_empty else trimesh.util.concatenate([m, mir])
    out = {"machined_body": full(body_half_stl)}
    front = [full(stl[n]) for n in ("nose", "fwing") if n in stl]
    if front:
        try:
            out["printed_front_assembly"] = trimesh.boolean.union(front, engine="manifold") if len(front) > 1 else front[0]
        except ValueError:                       # an open part: as full() does, kept for the checks to report
            out["printed_front_assembly"] = trimesh.util.concatenate(front)
    if "rwing" in stl:
        out["printed_rwing"] = full(stl["rwing"])
    if "tethers" in stl:
        out["printed_tether"] = full(stl["tethers"])
    if "supports" in stl:
        sup = full(stl["supports"])
        xf, W = assembly["x_front_mm"], assembly["W_mm"]
        for p in sup.split(only_watertight=False):
            tag = "front" if abs(p.bounds[:, 0].mean() - xf) < abs(p.bounds[:, 0].mean() - xf - W) else "rear"
            k = f"printed_support_{tag}"
            out[k] = trimesh.util.concatenate([out[k], p]) if k in out else p
    for tag, path in (assembly.get("info", {}).get("hubcap_stls") or {}).items():
        if Path(path).exists():
            out[f"printed_hubcaps_{tag}"] = full(path)
    return out


def manufactured_checks(assembly: dict, solids: dict | None = None) -> dict:
    """Rules measured on the files that get made, read back from disk: nothing in
    the T7.9 zones, the body inside the real block, the tether line clear, the
    printed parts clear of the foam. solids: the car as drawn instead (as_drawn_solids), when no
    manufacturing files were made; then the checks that only the made files can answer (the
    nose's tenon, printed parts clear of the pockets' foam) are left out."""
    import trimesh
    from shapely.geometry import Polygon
    W, xf = assembly["W_mm"], assembly["x_front_mm"]
    as_drawn = solids is not None
    if not as_drawn:
        files = {k: v["file"] for k, v in assembly["joints"]["manufactured"].items() if "file" in v}
        solids = {k: trimesh.load(f, force="mesh") for k, f in files.items()}
    r = {}
    open_files = [k for k, m in solids.items() if not m.is_volume]
    if open_files:     # nothing can be measured on these; the car is rejected, not a crash
        r["manufactured_files_measurable"] = _entry(-1.0, "not a solid: " + ", ".join(open_files))
        return r

    # T7.9 from where the wheels stand (the CFD wheel files: axle, radius, inner face).
    stl = {s["name"]: s["stl"] for s in assembly.get("extra_surfaces", [])}
    wheels = {}
    for tag, name, x_ax in (("front", "wheelF", xf), ("rear", "wheelR", xf + W)):
        if name in stl:
            b = trimesh.load(stl[name], force="mesh").bounds * 1e3
            wheels[tag] = (float(b[:, 0].mean()), float(b[1, 2] - b[0, 2]) / 2.0, float(b[0, 1]))
        else:
            R = assembly["wheel_design"][tag]["R_mm"]
            wheels[tag] = (x_ax, R, None)
    if all(w[2] is not None for w in wheels.values()):
        for rule, outline in zone_polygons_mm(wheels).items():
            zone = trimesh.creation.extrude_polygon(Polygon(outline), rc.T79_HEIGHT_MM)
            hits = {k: _volume_in(m, zone) for k, m in solids.items()}
            hits = {k: v for k, v in hits.items() if v > _ROUND_OFF_MM3}
            r[f"{rule}_zone_clear"] = _absent(sum(hits.values()), ", ".join(
                f"{k} {v:.1f} mm3" for k, v in hits.items()) or "nothing in the zone")
    else:
        r["T7.9_zones_measurable"] = _entry(-1.0, "no wheel files to place the zones by")

    body = solids["machined_body"]
    ch = chamber_measures(body)
    # Where the block was: its bore is drilled 52 mm from its rear face (Appendix ii), and the
    # mill can take the rear face back but not move the bore's end. So the block's rear face is
    # the measured bore end + 52 mm. (The body's own back put the block 0.77 mm forward on a car
    # whose back was milled back that much, 181 mm3 "outside" it; lab 2026-11-09.)
    rear_face = (ch["rim_x_mm"] - ch["depth_mm"] + rc.BLOCK_BORE_DEPTH_MM if ch
                 else float(body.bounds[1, 0]))
    axis_z = ch["axis_z_mm"] if ch else DEFAULT_AXIS_Z_MM
    over = trimesh.boolean.difference([body, official_block_mm(rear_face, axis_z_mm=axis_z)], engine="manifold")
    outside = abs(float(over.volume)) if over is not None and not over.is_empty else 0.0
    r["block_body_inside_official_block"] = _absent(outside, f"{outside:.1f} mm3 outside the block"
                                                    + (_where(over) if outside > _ROUND_OFF_MM3 else ""))
    # T5.5: "the entire circumference and depth of the chamber must not be intersected by
    # any object": nothing made, other than the body round it, inside the measured bore.
    if ch:
        bore = _x_cylinder(ch["diameter_area_mm"] / 2.0 - 0.05, ch["rim_x_mm"] - ch["depth_mm"] + 0.5,
                           ch["rim_x_mm"], ch["axis_z_mm"])
        bore.apply_translation([0.0, ch["axis_y_mm"], 0.0])
        hits = {k: _volume_in(m, bore) for k, m in solids.items()}
        hits = {k: v for k, v in hits.items() if v > _ROUND_OFF_MM3}
        r["T5.5_chamber_clear"] = _absent(sum(hits.values()), ", ".join(
            f"{k} {v:.1f} mm3" for k, v in hits.items()) or "nothing in the chamber")

    pk = halo_pocket_mm(assembly)
    place = assembly.get("cargo_placement")
    if "cargo_placement" in assembly and not place:
        r["T4.2_cargo_inside_body"] = _entry(-1.0, "no virtual cargo placement")
    if place:
        x0, z0 = place["x_start_m"] * 1e3, place["z_base_m"] * 1e3
        L_, a, b = rc.CARGO_LENGTH_MM, rc.CARGO_WIDE_MM / 2.0, rc.CARGO_NARROW_MM / 2.0
        if place.get("flip"):
            a, b = b, a
        wedge = trimesh.creation.extrude_polygon(
            # Its top is on the pocket floor; 0.1 mm off it for the remesh's own move.
            Polygon([(x0, -a), (x0 + L_, -b), (x0 + L_, b), (x0, a)]),
            rc.CARGO_HEIGHT_MM - 0.1)
        wedge.apply_translation([0.0, 0.0, z0])
        # The rule lets the cargo share space with the ballast container, NOT the halo pocket.
        wanted = trimesh.boolean.difference([wedge, ballast_capsule_mm(pk, above_floor_mm=0.0)], engine="manifold")
        missing = abs(wanted.volume) - _volume_in(body, wanted)
        gap = trimesh.boolean.difference([wanted, body], engine="manifold") if missing > _ROUND_OFF_MM3 else None
        r["T4.2_cargo_inside_body"] = _absent(max(missing, 0.0), f"{max(missing, 0.0):.1f} mm3 missing"
                                              + (_where(gap) if gap is not None else ""))
        # T4.2: cargo may not coincide with the halo pocket (z >= pk["z0"] within pocket x-span).
        ox_halo = (x0 < pk["x1"] - 1e-3) and (pk["x0"] < x0 + L_ - 1e-3)
        if ox_halo and (z0 + rc.CARGO_HEIGHT_MM - 0.1 > pk["z0"] + 1e-3):
            r["T4.2_cargo_clear_of_halo_pocket"] = _entry(
                pk["z0"] - (z0 + rc.CARGO_HEIGHT_MM),
                f"cargo top {z0 + rc.CARGO_HEIGHT_MM:.2f} mm enters halo pocket floor {pk['z0']:.2f} mm")
        # "Wholly positioned between the front and rear wheel centre lines" (T4.2).
        lo, hi = x0 - wheels["front"][0], wheels["rear"][0] - (x0 + L_)
        r["T4.2_cargo_between_axles"] = _entry(min(lo, hi), f"{lo:.1f} mm behind the front axle, "
                                                            f"{hi:.1f} mm ahead of the rear")

    # T4.4.4: the floor itself, ahead of and behind the ballast slot, and the halo fits.
    pk = {"x_min_m": pk["x0"] / 1e3, "x_max_m": pk["x1"] / 1e3, "z_min_m": pk["z0"] / 1e3}
    px0 = pk["x_min_m"] * 1e3
    o = np.array([(px0 + dx, y, 70.0) for dx in (8.0, 48.0) for y in (-8.0, -1.0, 1.0, 8.0)])
    loc, ray, _ = body.ray.intersects_location(o, np.tile([0.0, 0.0, -1.0], (len(o), 1)))
    tops = [loc[ray == i, 2].max() if (ray == i).any() else np.nan for i in range(len(o))]
    off = float(np.nanmax(np.abs(np.array(tops) - pk["z_min_m"] * 1e3))) if not np.isnan(tops).any() else np.inf
    # T4.4.4 allows the notch centre +-1.0 mm (34 mm, floor at 24). Half of that is allowed
    # here: a 0.43 mm dip at two of eight points failed a car whose halo sits on the rest.
    r["T4.4.4_pocket_floor"] = _entry(0.5 - off, "no floor under the halo" if np.isinf(off)
                                      else f"within {off:.3f} mm of {pk['z_min_m'] * 1e3:.1f} mm; tops "
                                      f"{[round(float(t), 2) for t in tops]} at x {px0 + 8.0:.1f}/{px0 + 48.0:.1f}, "
                                      f"pocket x {px0:.1f}-{pk['x_max_m'] * 1e3:.1f}")
    halo = next((s["stl"] for s in assembly.get("extra_surfaces", []) if s["name"] == "halo"), None)
    if halo:
        hm = trimesh.load(halo, force="mesh")
        hm.apply_scale(1e3)
        lost = _volume_in(body, hm)
        r["T4.4.4_halo_fits_pocket"] = _absent(lost, f"{lost:.1f} mm3 of one half of the halo in the foam")
        if not r["T4.4.4_halo_fits_pocket"]["pass"]:      # where, so the carver's zone can be fixed
            i = trimesh.boolean.intersection([body, hm], engine="manifold")
            if i is not None and not i.is_empty:
                parts = [np.round(p.bounds, 2).tolist() for p in i.split(only_watertight=False)]
                r["T4.4.4_halo_fits_pocket"]["note"] += (f"; halo bounds mm {np.round(hm.bounds, 2).tolist()}"
                                                         f"; foam in halo, bounds mm {parts}")
    if halo:
        r.update(halo_face_joined(hm, body))
        r.update(halo_walled(hm, body, pk["z_min_m"] * 1e3))
    r.update(ballast_checks(body, halo_pocket_mm(assembly), float(assembly.get("ballast_g") or 0.0)))
    r.update(ballast_container_enclosed(body, halo_pocket_mm(assembly)))
    r.update(_visibility_checks(assembly, solids))
    # T6.1: "the track tether line must only pass through the two tether line guides". The line runs the whole track,
    # so it is checked along the WHOLE car (owner 2026-11-30), from ahead of its nose to past its tail, not only between
    # the guides: a nose under the line's height ahead of the front guide would ride on it. A bundle 2 mm across through
    # the guides' centres; the guides themselves (and 1.5 mm either side of each, their own bodies) are the only
    # parts it may meet. Run on search (as_drawn) and finalist builds alike.
    guides = assembly.get("info", {}).get("tethers", [])
    if len(guides) == 2:
        x0, x1 = float(guides[0]["x_mm"]), float(guides[1]["x_mm"])
        z0 = float(guides[0]["bottom_mm"]) + float(guides[0]["od_mm"]) / 2.0
        z1 = float(guides[1]["bottom_mm"]) + float(guides[1]["od_mm"]) / 2.0
        xs_lo = min(float(m.bounds[0, 0]) for m in solids.values()) - 5.0
        dx_g = max(x1 - x0, 1e-6)
        slope_z = (z1 - z0) / dx_g
        z_start = z0 + slope_z * (xs_lo - x0)
        d_vec = np.array([1.0, 0.0, slope_z], float)
        d_vec /= np.linalg.norm(d_vec)
        o = np.array([(xs_lo, y, z_start + dz) for y, dz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))], float)
        dirs = np.tile(d_vec, (len(o), 1))
        blocked, where = [], []
        for k, m in solids.items():
            # Skip standalone tether-guide solids only (singular/plural/front/rear).
            # Never exempt non-tether solids inside x0/x1 +- 1.5 mm (F04: a solid plug inside the guide must fail).
            if k.startswith("printed_tether"):
                continue
            loc, _, _ = m.ray.intersects_location(o, dirs)
            if not len(loc):
                continue
            xh = loc[:, 0]
            blocked.append(k)
            side = ("ahead of the front guide" if xh.min() < x0 else
                    "behind the rear guide" if xh.min() > x1 else "between the guides")
            where.append(f"{k} at x {xh.min():.1f} mm ({side})")
        r["T6.1_tether_line_clear"] = _entry(0.0 if not blocked else -1.0,
                                             ("line at z %.2f..%.2f mm blocked by " % (z0, z1) + "; ".join(where)) if blocked
                                             else f"line at z {z0:.2f} mm clear from nose to tail")
    if as_drawn:
        return r
    split_info = (assembly.get("info") or {}).get("nose_split") or {}
    spatial_split = split_info.get("version") == 2
    if spatial_split:
        front = solids.get("printed_front_assembly")
        body_file = files.get("machined_body")
        if front is None or body_file is None:
            r["manufactured_nose_spatial_files"] = _entry(
                -1.0, "version 2 requires the manufactured body and printed front assembly")
        else:
            plan_path = Path(body_file).resolve().parent.parent / "nose_split.json"
            r.update(spatial_nose_checks(
                assembly, body, front, plan_path, prefix="manufactured_nose_spatial"))
    nose_row = assembly["joints"]["parts"].get("nose")
    if nose_row is not None and not spatial_split:  # legacy v1: a surface bond alone has no tenon
        r["nose_has_tenon"] = _entry(0.0 if "pocket_cm3_per_side" in nose_row else -1.0, nose_row["joint"])

    printed = {k: m for k, m in solids.items() if k != "machined_body"}
    hits = {k: _volume_in(body, m) for k, m in printed.items()}
    hits = {k: v for k, v in hits.items() if v > _ROUND_OFF_MM3}
    r["fit_printed_parts_clear_of_foam"] = _absent(sum(hits.values()), ", ".join(
        f"{k} {v:.1f} mm3" for k, v in hits.items()) or "no overlap")

    # Even triangles throughout: no long slivers left in any file that gets made.
    parts = assembly["joints"]["manufactured"]
    meshed = {k: v for k, v in parts.items() if "max_edge_mm" in v}
    if meshed:
        worst = max(v["max_edge_mm"] for v in meshed.values())
        r["mesh_longest_edge"] = _entry(MESH_MAX_EDGE_MM - worst, f"{worst:.1f} mm")
        body_s = parts["machined_body"].get("faces_under_5deg_pct", 0.0)
        r["mesh_slivers_body"] = _entry(MESH_MAX_SLIVER_BODY_PCT - body_s, f"{body_s:.2f} % of faces under 5 deg")
        sk = max((k for k in meshed if k != "machined_body"), key=lambda k: meshed[k]["faces_under_5deg_pct"])
        slivers = meshed[sk]["faces_under_5deg_pct"]
        r["mesh_slivers_printed"] = _entry(MESH_MAX_SLIVER_PRINTED_PCT - slivers,
                                           f"{slivers:.2f} % of faces under 5 deg in {sk}")
    # Measured wall of every printed file (construction floors it at the print minimum;
    # this measures it). The printer's figure is still to come from the team: until then
    # PRINTED_MIN_WALL_MM, raised by setting P4_MIN_WALL_MM.
    walls = {k: _min_wall_mm(v["file"]) for k, v in parts.items()
             if k.startswith("printed_") and v.get("file") and os.path.exists(v["file"])}
    if walls:
        lim = float(os.environ.get("P4_MIN_WALL_MM", PRINTED_MIN_WALL_MM))
        k = min(walls, key=lambda q: walls[q][0])
        t, where = walls[k]
        e = _entry(t - (lim - WALL_MEASURE_TOL_MM), f"{t:.3f} mm in {k} at {where} (print minimum {lim} mm)")
        if os.environ.get("P4_WALL_GATE") != "1":
            # NOT A GATE YET (reviewer, 2026-11-14): on the reference cars and the first 186
            # carved cars it read 0.001-0.5 mm on every car, at pod ends and in the front
            # assembly, not yet traced to real walls or to the measure. Reported on every car;
            # it gates only once traced (P4_WALL_GATE=1 turns it on).
            e = dict(e, pass_=e["pass"], **{"pass": True}, note="NOT GATING (validation pending): " + e["note"])
        r["P4.printed_min_wall"] = e
    # The milled body: its thinnest wall straight across (an opposite face, so convex edges
    # and corners are not counted), against the team's machining minimum, no tolerance.
    body_file = parts.get("machined_body", {}).get("file")
    if body_file and os.path.exists(body_file):
        t, where = _min_wall_mm(body_file, n=8000)
        r["machined_min_wall"] = _entry(t - rc.MACHINED_MIN_WALL_MM,
                                        f"{t:.3f} mm at {where} (machining minimum {rc.MACHINED_MIN_WALL_MM} mm)")
    # T5.1-T5.4 and T5.6 are measured on the milled body in check().
    return r


def check(body_half_stl: str, assembly: dict, mass_state: dict | None = None,
          field_bodies: int | None = None, machined_stl: str | None = None) -> dict:
    """machined_stl: the milled body (pockets cut, nose removed, Part 4
    joints.py). T5.5 is probed on it -- a pocket must not thin the wall."""
    import trimesh
    W, xf = assembly["W_mm"], assembly["x_front_mm"]
    ref_a, ref_b = xf - 16.0, xf + W + 16.0
    body = trimesh.load(str(body_half_stl), force="mesh")
    parts = {s["name"]: trimesh.load(s["stl"], force="mesh") for s in assembly["extra_surfaces"]}
    # F12: include hubcaps (written to info["hubcap_stls"]) in T3.4/T3.5/T3.7/T7.12.1 checks.
    hubcaps = {}
    for hk, hp in ((assembly.get("info") or {}).get("hubcap_stls") or {}).items():
        if hp and os.path.exists(hp):
            tag = "hubcapF" if "front" in hk.lower() or hk.endswith("F") else "hubcapR"
            hubcaps[tag] = trimesh.load(hp, force="mesh")
    # T3.3 / T1.1: only the listed components (the halo file carries the helmet).
    listed = {"wheelF", "wheelR", "supports", "halo", "fwing", "nose", "rwing", "tethers"}
    extra = sorted(set(parts) - listed)
    r_t33 = _entry(0.0 if not extra else -1.0, "other parts: " + ", ".join(extra) if extra else "listed parts only")
    everything = [body] + list(parts.values()) + list(hubcaps.values())
    non_wheel = [body] + [m for n, m in parts.items() if not n.startswith("wheel")] + list(hubcaps.values())
    bb = lambda ms: np.vstack([m.bounds for m in ms]) * 1e3  # noqa: E731
    allb, nwb = bb(everything), bb(non_wheel)
    wheels_bb = bb([m for n, m in parts.items() if n.startswith("wheel")]) if any(
        n.startswith("wheel") for n in parts) else allb

    r = {"T3.3_only_listed_parts": r_t33}
    width = 2 * allb[:, 1].max()
    r["T3.4_width_min"] = _entry(width - REGS["T3.4_width_min"], f"{width:.1f} mm")
    r["T3.4_width_max"] = _entry(REGS["T3.4_width_max"] - width, f"{width:.1f} mm")
    top = allb[:, 2].max()
    r["T3.5_height"] = _entry(REGS["T3.5_height"] - top, f"{top:.1f} mm")
    lows = {"body": body.bounds[0, 2] * 1e3}
    lows.update({n: m.bounds[0, 2] * 1e3 for n, m in parts.items() if not n.startswith("wheel")})
    lows.update({n: m.bounds[0, 2] * 1e3 for n, m in hubcaps.items()})
    low_part = min(lows, key=lows.get)
    clr = lows[low_part]
    r["T3.7_clearance"] = _entry(clr - REGS["T3.7_clearance"],
                                 f"lowest non-wheel part: {low_part} at {clr:.2f} mm")
    # Wheelbase between the wheels as they stand (the layout's W when there are none).
    if "wheelF" in parts and "wheelR" in parts:
        wb = float(parts["wheelR"].bounds[:, 0].mean() - parts["wheelF"].bounds[:, 0].mean()) * 1e3
    else:
        wb = W
    r["T7.3_W_min"] = _entry(wb - REGS["T7.3_W_min"], f"{wb:.2f} mm")
    r["T7.3_W_max"] = _entry(REGS["T7.3_W_max"] - wb, f"{wb:.2f} mm")
    front = nwb[:, 0].min()
    front_part = ["body"] + [n for n in parts if not n.startswith("wheel")]
    front_part = front_part[int(nwb[:, 0].argmin()) // 2]   # bb stacks 2 rows per mesh
    r["T8.2_nose_overhang"] = _entry(REGS["T8.2_nose_overhang"] - (ref_a - front),
                                     f"{ref_a - front:.1f} mm ahead of Ref A ({front_part})")
    # T9.4.2 is the rear WING and its support, not the body (team's reading, 2026-11-22: "the rear wing and
    # wing support structure overhang is a maximum of 40.0mm"; their own car's body ends 47.75 mm behind Ref B).
    # The body's length is limited by the 223 mm block (block_length). No rear wing: nothing to measure.
    if "rwing" in parts:
        rear = float(parts["rwing"].bounds[1, 0]) * 1e3
        r["T9.4.2_rear_overhang"] = _entry(REGS["T9.4.2_rear_overhang"] - (rear - ref_b),
                                           f"rear wing and support end {rear - ref_b:.2f} mm behind Ref B")

    # Wings measured on their own meshes; the printed nose and the wing mount ahead of Ref A.
    def mm(m):
        c = m.copy()
        c.apply_scale(1e3)
        return c
    wr =_wing_checks(assembly, mm(body), {n: mm(m) for n, m in parts.items()})
    pz, py = wr.pop("_nose_parts_zy")
    r.update(wr)
    wheel_parts_mm = {n: mm(m) for n, m in parts.items() if n.startswith("wheel") or n == "supports"}
    wheel_parts_mm.update({n: mm(m) for n, m in hubcaps.items()})
    r.update(_wheel_checks(assembly, wheel_parts_mm))
    xF = float(parts["wheelF"].bounds[:, 0].mean()) * 1e3 if "wheelF" in parts else xf
    xR = float(parts["wheelR"].bounds[:, 0].mean()) * 1e3 if "wheelR" in parts else xf + W
    r.update(_tether_checks({n: mm(m) for n, m in parts.items() if n == "tethers"}, xF, xR))
    r.update(_halo_checks({n: mm(m) for n, m in parts.items() if n == "halo"}))

    # Nose: body material forward of Ref A, and the printed nose and wing supports there.
    v = body.vertices * 1e3
    nose = v[v[:, 0] < ref_a - 0.05]          # ahead of Ref A (0.05 mm: the cut face itself; was a 0.5 mm dead zone)
    zs = ([float(nose[:, 2].max())] if len(nose) else []) + ([pz] if pz is not None else [])
    ys = ([float(nose[:, 1].max())] if len(nose) else []) + ([py] if py is not None else [])
    if zs:
        r["T8.5.1_nose_z"] = _entry(REGS["T8.5.1_nose_z"] - max(zs), f"{max(zs):.2f} mm high")
        r["T8.5.1_nose_half_width"] = _entry(REGS["T8.5.1_nose_half_width"] - max(ys), f"{max(ys):.2f} mm out")
    split_info = (assembly.get("info") or {}).get("nose_split") or {}
    if split_info and "nose" in parts:
        if split_info.get("version") == 2:
            r.update(spatial_nose_checks(
                assembly, mm(body), mm(parts["nose"]),
                Path(body_half_stl).resolve().with_name("nose_split.json"),
                prefix="as_drawn_nose_spatial"))
        else:                                       # legacy-v1 planar glued face and tenon
            r.update(nose_joint_checks(assembly, mm(body), mm(parts["nose"]),
                                       mm(parts["fwing"]) if "fwing" in parts else None))

    # Model Block: milled body is everything aft of Ref A.
    milled = v[v[:, 0] >= ref_a - 0.5]
    L = milled[:, 0].max() - milled[:, 0].min()
    Wd = 2 * milled[:, 1].max()
    H = milled[:, 2].max() - milled[:, 2].min()
    r["block_length"] = _entry(REGS["block_length"] - L, f"{L:.1f} mm")
    r["block_width"] = _entry(REGS["block_width"] - Wd, f"{Wd:.1f} mm")
    r["block_height"] = _entry(REGS["block_height"] - H, f"{H:.1f} mm")

    # T4.1 one piece (F03: never let pre-cut field_bodies=1 mask a severed multi-piece STL).
    n_mesh = len(body.split(only_watertight=False))
    n = max(n_mesh, field_bodies) if field_bodies is not None else n_mesh
    r["T4.1_single_body"] = _entry(0.0 if n == 1 else -1.0, f"{n} bodies (mesh {n_mesh})")

    # Every non-wheel part must touch the body. The mass term can carve the
    # printed nose away (seen 2026-09-26), leaving the front-wing mount in air.
    # For "tethers" (both front and rear guides in one mesh), check each guide
    # separately so an attached rear guide cannot mask a floating front guide
    # (seen on evo_v1 L0008, 2026-12-05: 68.25 mm3 detached front guide).
    for name, m in parts.items():
        if name.startswith("wheel"):
            continue
        pieces = m.split(only_watertight=False) if name == "tethers" else [m]
        gap = 0.0
        for piece in pieces:
            v = np.asarray(piece.vertices)[:: max(1, len(piece.vertices) // 4000)]
            # Over the surface as well as the vertices: a box has only its corners, and
            # none of them need be anywhere near where it meets the body.
            v = np.vstack([v, trimesh.sample.sample_surface(piece, 4000, seed=1)[0]])
            # Embedded counts: an extruded strut has vertices only at its ends,
            # 2 mm inside the body and nowhere near its surface.
            pg = 0.0 if _contains(body, v).any() else _nearest_gap_m(body, v) * 1e3
            if name == "fwing" and "nose" in parts:      # printed as one with the nose
                pg = min(pg, _nearest_gap_m(parts["nose"], v) * 1e3)
            gap = max(gap, pg)
        r[f"attached_{name}"] = _entry(0.3 - gap, f"closest {gap:.2f} mm to the body")

    # T5.5 chamber wall (probe points inside the body).
    # Measured on the file that is milled (mm, both halves) where there is one: the half-body
    # copy read 0 % on a car whose milled file has the full 3 mm wall (31015/8, 1 in 400).
    made = (assembly.get("joints", {}).get("manufactured", {}).get("machined_body") or {}).get("file")
    if made:
        probe_body = trimesh.load(made, force="mesh")
        probe_body.apply_scale(1e-3)
    else:
        probe_body = trimesh.load(machined_stl, force="mesh") if machined_stl else body
    # The chamber itself, found and measured on that body (T5.1-T5.4, T5.6); the wall
    # (T5.5) is then probed round the chamber that is there, not the one designed.
    pm = probe_body.copy()
    pm.apply_scale(1e3)
    ch = chamber_measures(pm)
    r.update(_chamber_checks(ch))
    if ch is not None:
        # F05: T5.6 (p.27) measures cartridge protrusion from the REAR OF THE CAR, not just the chamber rim,
        # and radial visibility is checked unconditionally over the protruding length.
        x_cart_rear = ch["rim_x_mm"] + CARTRIDGE_LENGTH_MIN_MM - ch["depth_mm"]
        x_car_rear = float(allb[:, 0].max())
        prot = x_cart_rear - x_car_rear
        r["T5.6_protrusion"] = _entry(
            prot - 5.0,
            f"shortest cartridge protrudes {prot:.2f} mm past rear of car (x {x_car_rear:.1f} mm)")
        # T5.6 "... and be visible in its entirety when viewed radially": the cartridge from where it leaves the car,
        # the end of the chamber's wall (_chamber_exit_x), with nothing round it -- body (a tail reaching back over it)
        # and every other part alike. F05 counted from the shallowest rim ray + 0.1 mm, so the body's own rear face
        # round the mouth, 0.15-0.24 mm behind that ray (which lands on the remeshed mouth's rounded edge), read as
        # "body 5.2-8.5 mm3 round the cartridge" on 7 of 8 bo_1 cars.
        x_exit = _chamber_exit_x(mm(body), ch)
        x0 = x_exit + 0.1
        x1 = x_cart_rear
        if x1 <= x0:
            r["T5.6_cartridge_seen_all_round"] = _entry(-1.0, f"cartridge does not protrude past the chamber's "
                                                               f"wall (ends at x {x_exit:.2f} mm)")
        else:
            slab = trimesh.creation.box(bounds=[[x0, -150.0, -10.0], [x1, 150.0, 150.0]])
            cart = _x_cylinder(ch["diameter_area_mm"] / 2.0, x0 - 1.0, x1 + 1.0, ch["axis_z_mm"])
            ring = trimesh.boolean.difference([slab, cart], engine="manifold")
            seen = {"body": body, **{n: m for n, m in parts.items()}}
            hits = {}
            for n, m in seen.items():
                mm_ = m.copy()
                mm_.apply_scale(1e3)
                if mm_.is_volume:
                    v = _volume_in(mm_, ring)
                    if v > _ROUND_OFF_MM3:
                        hits[n] = v
            r["T5.6_cartridge_seen_all_round"] = _absent(sum(hits.values()), (", ".join(
                f"{k} {v:.1f} mm3" for k, v in hits.items()) or "nothing round the cartridge")
                + f" (from x {x0:.2f} mm, the chamber's wall ending at {x_exit:.2f})")
        frac = t55_wall_fraction(probe_body, rear_face_mm=ch["rim_x_mm"], depth_mm=ch["depth_mm"],
                                 bore_r_mm=ch["diameter_area_mm"] / 2.0, axis_z_mm=ch["axis_z_mm"],
                                 angle_deg=ch["angle_deg"])
    else:
        frac = t55_wall_fraction(probe_body, rear_face_mm=W + xf + 16.0 + 40.0)
    r["T5.5_wall"] = _entry(0.0 if frac >= 0.999 else -(1 - frac) * REGS["T5.5_wall"],
                            f"{100*frac:.1f}% of the 3 mm annulus is solid")

    if mass_state is not None:
        # as manufactured when the joints report it: the scale reads the
        # parts that are made, not the model's rollup
        comp = mass_state.get("manufactured_mass_g", mass_state["competition_mass_g"])
        r["T3.6_mass"] = _entry(comp - REGS["T3.6_mass_g"],
                                f"{comp:.2f} g incl. {mass_state.get('ballast_g', 0):.2f} g ballast"
                                + (" (as manufactured)" if "manufactured_mass_g" in mass_state else ""))
        if "capacity_g" in mass_state:
            r["T1.22_ballast_capacity"] = _entry(mass_state["capacity_g"] - mass_state["ballast_g"])

    # T7.13 wheel safety test: a 3-finger claw hooks each wheel's inner corner
    # with a 1.5 x 1.5 mm lip (regulation figure, p.34). The annulus 1.5 mm
    # in from the inner face, over the outer 1.5 mm of radius, must be clear of
    # the body and every other part.
    # Where the wheels stand, measured on the car's wheels.
    lip = rc.CLAW_LIP_MM
    for tag in ("front", "rear"):
        wm = parts.get("wheelF" if tag == "front" else "wheelR")
        if wm is None:
            r[f"T7.13_{tag}_claw_clearance"] = _entry(-1.0, "no wheel to test")
            continue
        b = wm.bounds * 1e3
        x_ax, y_in, R, zc = b[:, 0].mean(), b[0, 1], (b[1, 2] - b[0, 2]) / 2.0, b[:, 2].mean()
        pts = []
        for yy in np.linspace(y_in - lip + 0.05, y_in - 0.05, 4):
            for rr in np.linspace(R - lip + 0.05, R - 0.05, 4):
                for t in np.linspace(0, 2 * math.pi, 36, endpoint=False):
                    pts.append((x_ax + rr * math.cos(t), yy, zc + rr * math.sin(t)))
        pts = np.array(pts) / 1e3
        pts = pts[pts[:, 2] > 0.0005]                    # above the track
        # Wings are exported as concatenated shells (wing + flap + mount), so
        # test each closed piece; an open piece cannot be tested and is named.
        hit, skipped, blocked = 0, [], {}
        for name, m in [("body", body)] + [(n, m) for n, m in parts.items()
                                           if not n.startswith("wheel")]:
            for piece in m.split(only_watertight=False):
                if piece.is_watertight:
                    inside = _contains(piece, pts)
                    if inside.any():
                        hit += int(inside.sum())
                        blocked.setdefault(name, []).extend(
                            np.round(pts[inside] * 1e3, 2).tolist())
                        blocked.setdefault(f"{name} piece bounds mm", []).append(
                            np.round(piece.bounds * 1e3, 2).tolist())
                else:
                    skipped.append(name)
        note = f"{hit} of {len(pts)} claw points blocked"
        if blocked:
            note += f"; blocked by {sorted(blocked)}; points mm {blocked}"
        if skipped:
            note += f"; open meshes not tested: {sorted(set(skipped))}"
        r[f"T7.13_{tag}_claw_clearance"] = _entry(0.0 if hit == 0 and not skipped else -1.0, note)

    j = assembly.get("joints")
    if j is not None and any("file" in v for v in j.get("manufactured", {}).values()):
        r.update(manufactured_checks(assembly))
    elif assembly.get("as_drawn_checks", True):
        # no manufacturing files (the searches build with --no-joints): the zone, visibility, clear-air,
        # chamber, cargo and halo rules on the car as drawn, so no rule goes unmeasured. (Off only for
        # test_rules_edges' synthetic box car, a block with the halo sunk in it that tests check()'s own
        # rules: it was never a car as drawn.)
        r.update(manufactured_checks(assembly, solids=as_drawn_solids(assembly, body_half_stl)))
    if j is not None:
        # every manufacturing file, RE-READ from disk, must be closed solids
        # and as many of them as the part has (an in-memory mesh can be closed
        # while the STL written from it is torn: 5 of 7 files were, 2026-09-30)
        bad = [k for k, v in j.get("manufactured", {}).items()
               if "closed" in v and not (v["closed"] and v["pieces"] == v["pieces_expected"])]
        r["manufacture_files_are_solids"] = _entry(
            0.0 if j["machined_body_watertight"] and not bad else -1.0,
            "not solid: " + ", ".join(       # short: car rows keep 80 characters
                f"{k} closed {j['manufactured'][k]['closed']} pieces {j['manufactured'][k]['pieces']}"
                f"/{j['manufactured'][k]['pieces_expected']} remeshed {j['manufactured'][k].get('remeshed')}" for k in bad)
            if bad else
            ("milled half not watertight before the fuse" if not j["machined_body_watertight"]
             else f"{len(j.get('manufactured', {}))} files"))
    for k, m in assembly.get("gates", {}).items():
        key = k if k.startswith("P4.") else f"P4.{k}"
        r[key] = _entry(m, (f"bare beam (no pod fits at this axle): tightest slot corner {m:+.3f} mm against the {3.175} mm ball"
                            if k.endswith("slot_corner_radius") else f"margin {m:+.3f}"))
    return r


def summary(report: dict) -> dict:
    failed = {k: v for k, v in report.items() if not v["pass"]}
    return {"n_checks": len(report), "n_failed": len(failed), "failed": sorted(failed)}


def _min_wall_mm(path: str, n: int = 4000, seed: int = 1) -> tuple:
    """Thinnest wall of a closed part (file in mm): from n area-uniform surface points a
    ray goes straight in along the inward normal; where it leaves the part through a face
    turned back toward it (normals at least 120 deg apart, i.e. an opposite wall, not a
    side face met at an edge or corner, where a ray only grazes) the length is the wall
    there. Returns (thinnest wall, where it is in mm)."""
    import trimesh
    m = trimesh.load(path, force="mesh")
    pts, fi = trimesh.sample.sample_surface_even(m, n, seed=seed)
    nrm = m.face_normals[fi]
    origins = pts - nrm * 1e-4
    loc, ray, tri = _first_hits(m, origins, -nrm)
    if not len(ray):
        return float("inf"), None
    opposite = (m.face_normals[tri] * nrm[ray]).sum(axis=1) < -0.5
    if not opposite.any():
        return float("inf"), None
    d = np.linalg.norm(loc[opposite] - pts[ray[opposite]], axis=1)
    i = int(np.lexsort((ray[opposite], d))[0])        # thinnest; a tie goes to the lowest ray
    return float(d[i]), np.round(pts[ray[opposite]][i], 2).tolist()


def _first_hits(m, origins, dirs, chunk: int = 200):
    """m.ray.intersects_location(..., multiple_hits=False) in batches of `chunk` rays. Each ray's
    first hit does not depend on the others, so the answer is the same; casting all 8000 rays
    at once on a dense remeshed body peaked at 11.8 GB (legality._min_wall_mm, round2 car,
    anass 43885298807) from the ray-vs-triangle candidate lists."""
    locs, rays, tris = [np.zeros((0, 3))], [np.zeros(0, int)], [np.zeros(0, int)]
    for s in range(0, len(origins), chunk):
        l, r, t = m.ray.intersects_location(origins[s:s + chunk], dirs[s:s + chunk], multiple_hits=False)
        locs.append(np.asarray(l, float).reshape(-1, 3))
        rays.append(np.asarray(r, int) + s)
        tris.append(np.asarray(t, int))
    return np.concatenate(locs), np.concatenate(rays), np.concatenate(tris)
