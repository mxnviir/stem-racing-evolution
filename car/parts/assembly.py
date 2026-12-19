"""
assembly.py -- every non-body part of the car, as CFD patches + a mass rollup.

    build(W, x_front, d_halo, body_half_stl, out_dir) -> dict

writes, in out_dir (right halves, metres, ASCII STL):
    wheelF.stl, wheelR.stl   closed wheels as the car stands (axle at R); *_cfd.stl the same sunk 0.3 mm, ROTATING
    supports.stl             v2 CAD wheel supports (Part 1 hardware_cad)
    halo.stl                 halo + helmet (Part 1 hardware_cad)
    fwing.stl                front wing + its centreline mount
    rwing.stl                rear wing + pylon
    tethers.stl              T6 tether line guides
    assembly.json            everything below

assembly.json carries:
    extra_surfaces           exactly what Part 2's OpenFOAMRunConfig /
                             AdjointRunConfig.extra_surfaces take
    fixed_hardware_kwargs    exactly what Part 2's FixedHardwareSpec takes, so
                             Part 3's mass rollup sees the real parts
    wheel_moi_kg_m2          the designed wheel, for the race objective
    gates                    every regulation margin Part 4 can measure (mm)

Why each part is in the CFD: measured on GitHub Actions (rnd-cfd, 2026-09-25)
wheels are 64-75 % of the car's drag and the body only 13-22 %.
"""
from __future__ import annotations

import json
import math
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for _p in ("body", "race"):
    _d = HERE.parent / _p
    if _d.is_dir() and str(_d) not in sys.path:
        sys.path.append(str(_d))

import component_contract as cc   # noqa: E402
import wheel as wh                # noqa: E402
import wings as wg                # noqa: E402
import nose as ns                 # noqa: E402
import beam_support as bsm        # noqa: E402
import support_engine as se      # noqa: E402
import front_wing_engine as fwe   # noqa: E402

SPEED_MPS = 20.0
SINK_MM = 0.3
# evo_patches P3: ABS, as the team prints (team, 2026-11-14) and as joints.DENSITY_G_CM3 weighs the same parts.
PART_MATERIAL = "ABS"           # nose, wings, mounts, tether guides: printed, solid


def _is_spatial_split(p):
    return bool(p and p.get("version") == 2)


def _combined_mass_com(*items):
    mass = sum(item[0] for item in items)
    if mass <= 0:
        return 0.0, (0.0, 0.0, 0.0)
    centre = sum((item[0] * np.asarray(item[1]) for item in items), np.zeros(3)) / mass
    return float(mass), tuple(float(v) for v in centre)


def _spatial_pylon_mass_com(nose_with, bare_nose, foam_body, rho_g_cm3):
    """Weigh only pylon material outside the base insert and the spatially cut foam body."""
    import trimesh
    extra = trimesh.boolean.difference([nose_with, bare_nose, foam_body], engine="manifold")
    if extra is None or extra.is_empty:
        return 0.0, (0.0, 0.0, 0.0)
    if not extra.is_volume:
        raise ValueError("illegal car: spatial pylon mass remainder is not a closed solid")
    return _full_mass_com([extra], rho_g_cm3)
# No separate axles (team spec 2026-09-27): 3 mm stubs printed as part of each
# support, bearings pressed on. Their mass is in the support's.


def _clip_y_ge_0(m):
    """Clip a mesh (metres) cleanly to y >= 0 using manifold3d instead of in-place vertex clamping
    (which folded triangles flat onto y = 0 and created non-manifold edges on printed_front_assembly)."""
    import manifold3d as mf
    import support_engine as se
    if len(m.vertices) == 0 or float(m.bounds[0, 1]) >= -1e-7:
        if len(m.vertices):
            m = m.copy()
            m.vertices[m.vertices[:, 1] < 0.0, 1] = 0.0
        return m
    try:
        q = m.copy(); q.apply_scale(1e3)
        M = se._to_manifold(q)
        half = mf.Manifold.cube([2e3, 1e3, 2e3]).translate([-1e3, 0.0, -1e3])
        C = M ^ half
        pcs = [p for p in C.decompose() if p.volume() > 1e-3]
        if pcs:
            out = pcs[0]
            for p in pcs[1:]:
                out = out + p
            t = se._to_trimesh(out)
            t.apply_scale(1e-3)
            return t
    except Exception:  # noqa: BLE001
        pass
    m = m.copy()
    m.vertices[m.vertices[:, 1] < 0.0, 1] = 0.0
    return m


def _export_half(mesh, path: Path) -> None:
    import trimesh
    m = _clip_y_ge_0(mesh)
    pcs = m.split(only_watertight=False)
    if len(pcs) == 1:
        if m.is_volume:
            m = _stl_safe(m)
    elif len(pcs) > 1:
        # Clean each solid component individually (multi-piece support_field / rwing previously bypassed _stl_safe!).
        cleaned = []
        for p in pcs:
            if abs(float(p.volume)) < 1e-11:   # drop < 0.01 mm^3 boolean dust
                continue
            cleaned.append(_stl_safe(p) if p.is_volume else p)
        if cleaned:
            m = cleaned[0] if len(cleaned) == 1 else trimesh.util.concatenate(cleaned)
    m.export(str(path), file_type="stl_ascii")


STL_EDGE_MM = 0.01       # mm: merged before a part is written (_stl_safe); above support_engine._weld's 2 um


def _stl_safe(m):
    """A closed part (metres) that is still closed once written to STL and read back: tries a
    multi-tolerance simplify ladder (0.01..0.05 mm) and drops < 0.001 mm^3 boolean slivers."""
    import io
    import trimesh
    import support_engine as se
    q = m.copy(); q.apply_scale(1e3)
    try:
        M0 = se._to_manifold(q)
    except Exception:  # noqa: BLE001
        return m
    for tol in (STL_EDGE_MM, 0.02, 0.05, 0.005):
        try:
            M = M0.simplify(tol)
            pcs = [p for p in M.decompose() if p.volume() > 1e-3]
            if not pcs:
                continue
            U = pcs[0]
            for p in pcs[1:]:
                U = U + p
            t = se._to_trimesh(U)
            if not t.is_volume:
                continue
            t.apply_scale(1e-3)
            back = trimesh.load(io.BytesIO(t.export(file_type="stl_ascii").encode()), file_type="stl")
            if back.is_volume:
                return t
        except Exception:  # noqa: BLE001
            continue
    return m


def _half_of(mesh):
    """Right half (y >= 0) of a centreline part, capped on the symmetry plane."""
    import trimesh
    return trimesh.intersections.slice_mesh_plane(mesh, [0, 1, 0], [0, 0, 0], cap=True)


def tether_guide(x_mm: float, id_mm: float = cc.TETHER_GUIDE_ID, od_mm: float = cc.TETHER_GUIDE_OD,
                 length_mm: float = 2.0, z_bottom_mm: float = cc.TETHER_GUIDE_BOTTOM_Z):
    import trimesh
    ring = trimesh.creation.annulus(r_min=id_mm / 2e3, r_max=od_mm / 2e3,
                                    height=length_mm / 1e3, sections=48)
    ring.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    ring.apply_translation([x_mm / 1e3, 0.0, (z_bottom_mm + od_mm / 2) / 1e3])
    return _half_of(ring), dict(id_mm=id_mm, od_mm=od_mm, x_mm=x_mm,
                                bottom_mm=z_bottom_mm)


def _full_mass_com(half_meshes, density_g_cm3: float):
    """Mass (kg) and COM (m) of the FULL symmetric part from its right half."""
    vol = sum(abs(m.volume) for m in half_meshes)
    if vol <= 0:
        return 0.0, (0.0, 0.0, 0.0)
    cx = sum(abs(m.volume) * m.center_mass[0] for m in half_meshes) / vol
    cz = sum(abs(m.volume) * m.center_mass[2] for m in half_meshes) / vol
    return 2 * vol * density_g_cm3 * 1e3, (cx, 0.0, cz)


def fixed_hardware_kwargs(W_mm, x_front_mm, d_halo_mm, parts_mass: dict,
                          wheel_design, support_kg=(1.396e-3, 1.545e-3),
                          rear_face_mm: float | None = None,
                          support_com_mm: tuple | None = None) -> dict:
    """Kwargs for Part 2's FixedHardwareSpec from the REAL parts.

    The spec has a single "rear_wing" slot; it carries every aero part here
    (front wing + mount, rear wing + pylon, tether guides) at their combined
    COM, replacing the old 5 g placeholder.
    """
    import fixed_hardware as fh
    from geometry_contract import CO2_MASS_KG, R_WHEEL_M
    ref_a = cc.ref_plane_A(x_front_mm) / 1e3
    ref_b = cc.ref_plane_B(x_front_mm, W_mm) / 1e3
    rear_face = ref_b + 0.040 if rear_face_mm is None else rear_face_mm / 1e3
    hw = fh.compute_default_fixed_hardware_inputs(W_mm, x_front_mm, d_halo_mm,
                                                  ref_a, ref_b, rear_face_x_m=rear_face)
    halo = hw["halo_geometry"]
    hz = [z for _y, z in halo.cross_section_yz_m]
    f, r = wh.design(wheel_design)
    sup_f, sup_r = support_kg                       # each; default = v2 CAD (fixed_hardware)
    wf_kg, wr_kg = 2 * f.mass * 1e-3, 2 * r.mass * 1e-3
    sf_kg, sr_kg = 2 * sup_f, 2 * sup_r
    mf = wf_kg + sf_kg
    mr = wr_kg + sr_kg
    xf, xr = x_front_mm / 1e3, (x_front_mm + W_mm) / 1e3
    # Combine wheel COM (at axle height R_WHEEL_M) with actual support_engine COM when available
    # (underside saddles sit 4-8 mm below axle height; ~9 ms race-time impact under R12).
    if support_com_mm is not None and len(support_com_mm) == 2:
        sc_f, sc_r = support_com_mm
        zf = (wf_kg * R_WHEEL_M + sf_kg * (sc_f[2] / 1e3)) / mf if mf > 0 else R_WHEEL_M
        zr = (wr_kg * R_WHEEL_M + sr_kg * (sc_r[2] / 1e3)) / mr if mr > 0 else R_WHEEL_M
        xff = (wf_kg * xf + sf_kg * (sc_f[0] / 1e3)) / mf if mf > 0 else xf
        xrr = (wr_kg * xr + sr_kg * (sc_r[0] / 1e3)) / mr if mr > 0 else xr
    else:
        xff, xrr, zf, zr = xf, xr, R_WHEEL_M, R_WHEEL_M
    aero = [v for k, v in parts_mass.items() if k in ("fwing", "rwing", "tethers", "nose")]
    m_aero = sum(m for m, _c in aero)
    c_aero = tuple(sum(m * c[i] for m, c in aero) / m_aero for i in range(3)) if m_aero else (rear_face, 0, 0.05)
    return {
        "co2_cartridge_mass_kg": CO2_MASS_KG,
        "co2_cartridge_com": tuple(v / 1e3 for v in hw["canister_com_mm"]),
        "rear_wing_mass_kg": m_aero,
        "rear_wing_com": c_aero,
        "wheels_axles_mass_kg": mf + mr,
        "wheels_axles_com": ((mf * xff + mr * xrr) / (mf + mr), 0.0, (mf * zf + mr * zr) / (mf + mr)),
        "wheels_front_mass_kg": mf, "wheels_front_com": (xff, 0.0, zf),
        "wheels_rear_mass_kg": mr, "wheels_rear_com": (xrr, 0.0, zr),
        "halo_mass_kg": fh.HALO_MASS_KG,
        "halo_com": (0.5 * (halo.x_front_m + halo.x_rear_m), 0.0, 0.5 * (min(hz) + max(hz))),
    }


def _union_closed(parts_m):
    """Union of closed parts (metres) as ONE closed solid: in mm through manifold3d and support_engine's
    cleanup (Boolean seams leave zero-area flaps; a plain trimesh union of the nose and its pylons came out
    open, gallery G02, and the referee could not measure it). Not one closed solid: the car is refused."""
    import manifold3d as mf
    import support_engine as se
    import wing_loft as wl
    Ms = []
    for p in parts_m:
        q = p.copy(); q.apply_scale(1e3); Ms.append(se._to_manifold(q))
    # its own mesh if closed, else the cleaned one, else with its slivers merged (wing_loft.to_trimesh): the
    # nose and its swept struts came out open through the cleanup alone (gallery 7 G00)
    t = wl.to_trimesh(mf.Manifold.batch_boolean(Ms, mf.OpType.Add))
    if not t.is_volume:
        raise ValueError("illegal car: the nose and its wing pylons do not make one closed solid")
    t.apply_scale(1e-3)
    return t


def _legacy_front_wing(front, nm, x_front_mm, R, body, out, gates, info, surfaces, parts_mass):
    """Part 4's parametric front wing (wings.FrontWing) through the nose, on its centreline mount."""
    import trimesh
    fwm = wg.build_front_wing(front, x_front_mm, R, body)
    blockers = [body] + ([nm["nose"]] if nm is not None else [])
    y_cut = wg.front_span_cut_mm(fwm["wing"], blockers)
    need = y_cut + cc.FRONT_SPAN_SEGMENT_MIN + 0.05
    if y_cut > front.mount_t_mm / 2 and front.half_span_mm < need:
        front = replace(front, half_span_mm=need)
        fwm = wg.build_front_wing(front, x_front_mm, R, body)
        y_cut = wg.front_span_cut_mm(fwm["wing"], blockers)
    info["front_span_cut_mm"] = y_cut
    gates.update(wg.front_wing_gates(front, fwm, x_front_mm, R, nose_half_width_mm=y_cut))
    _export_half(trimesh.util.concatenate(list(fwm.values())), out / "fwing.stl")
    surfaces.append({"name": "fwing", "stl": str(out / "fwing.stl"), "rotating": None})
    parts_mass["fwing"] = _full_mass_com(list(fwm.values()), cc.DENSITY_G_CM3[PART_MATERIAL])


def build(W_mm: float, x_front_mm: float, d_halo_mm: float, body_half_stl: str,
          out_dir: str, wheel_design="team_stl",
          front: wg.FrontWing = wg.FrontWing(), rear: wg.RearWing = wg.RearWing(),
          rotate_wheels: bool = True, nose: "ns.NoseCone | None" = None,
          support: "bsm.BeamSupport | None" = None, support_modes: dict | None = None,
          supports: bool = True, tethers: bool = True, rear_face_mm: float | None = None,
          tether_offsets_mm: tuple = (5.0, 5.0), freeform=None, nose_split=None,
          front_field=None, rear_field=None) -> dict:
    """support: None = the team's v2 CAD supports (reference), or a BeamSupport.
    supports / tethers False: no wheel supports / tether guides at all (the layout search,
    search/layout/layout_car.py, adds them later); the wheels then float in the CFD.
    rear_face_mm: the body's rear face when it is not Ref B + 40 (sets the cartridge's mass)."""
    import trimesh
    import hardware_geometry as hg
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    body = trimesh.load(str(body_half_stl), force="mesh")
    f, r = wh.design(wheel_design)
    from geometry_contract import FRONT_WHEEL_INNER_Y_MM as FY, REAR_WHEEL_INNER_Y_MM as RY
    x_rear = x_front_mm + W_mm
    R = 0.5 * (f.R + r.R)

    surfaces, gates, parts_mass, info = [], {}, {}, {}
    wheel_meshes = {}

    # -- wheels (rotating closed cylinders) --------------------------------
    for name, x, y_in, w in (("wheelF", x_front_mm, FY, f.w), ("wheelR", x_rear, RY, r.w)):
        # two files: the wheel as the car stands on it (axle at R: what the referee judges, the parts are built
        # round and the mass counts) and the CFD's, sunk SINK_MM into the track so its contact line meshes
        cyl = wh.cfd_surface(R, w, x, y_in, 0.0)
        wheel_meshes[name] = cyl
        _export_half(cyl, out / f"{name}.stl")
        _export_half(wh.cfd_surface(R, w, x, y_in, SINK_MM), out / f"{name}_cfd.stl")
        origin = (x / 1e3, (y_in + w / 2) / 1e3, (R - SINK_MM) / 1e3)         # the CFD wheel's own axis
        surfaces.append({"name": name, "stl": str(out / f"{name}.stl"), "cfd_stl": str(out / f"{name}_cfd.stl"),
                         "rotating": ({"origin": origin, "axis": (0, 1, 0),
                                       "omega": -SPEED_MPS / (R / 1e3)} if rotate_wheels else None)})
    gates["T7.5_diameter_min"] = 2 * R - cc.WHEEL_DIA_MIN
    gates["T7.5_diameter_max"] = cc.WHEEL_DIA_MAX - 2 * R
    gates["T7.4_front_contact"] = f.w - cc.FRONT_CONTACT_MIN
    gates["T7.4_rear_contact"] = r.w - cc.REAR_CONTACT_MIN
    gates["T7.2_front_gap"] = 2 * FY - cc.FRONT_GAP_MIN
    gates["T7.2_rear_gap"] = 2 * RY - cc.REAR_GAP_MIN

    # -- supports: v2 CAD, or the parametric beam -------------------------
    support_kg = (1.396e-3, 1.545e-3)
    support_com_mm = None
    if not supports:
        sup, support_kg = [], (0.0, 0.0)
    elif isinstance(support, se.SupportDesign):
        # the searches' own supports, generated from THIS body at each axle (support_engine.py):
        # a saddle flush with the underside, a lofted arm, a fillet into the disc, the axle stub
        hubs = wh.hub_span_mm()
        import manifold3d as mf
        from geometry_contract import CHAMBER_AXIS_Z_MM, MIN_MACHINED_WALL_MM, MODEL_BLOCK_BORE_DIA_MM, \
            MODEL_BLOCK_BORE_DEPTH_MM
        import joints as _jko
        face = rear_face_mm if rear_face_mm is not None else cc.ref_plane_B(x_front_mm, W_mm) + 40.0
        # F11: match joints.t55_keep_out radius (bore/2 + 3.0 + TOOL_R_MM + 0.5 = 15.75 mm) and x-span so
        # finalist joint cutting never guillotines a support_engine saddle that passed here.
        rk = MODEL_BLOCK_BORE_DIA_MM / 2 + MIN_MACHINED_WALL_MM + _jko.TOOL_R_MM + 0.5
        x0 = face - MODEL_BLOCK_BORE_DEPTH_MM - 4.0
        chamber = mf.Manifold.cylinder(face + 1.0 - x0, rk, rk, 96).rotate([0.0, 90.0, 0.0]).translate([x0, 0.0, CHAMBER_AXIS_Z_MM])
        # the axle at R: the car stands on its wheels (SINK_MM is the CFD's contact patch only, the wheel meshes and
        # their rotation origins above). At R - 0.3 the real car rode 0.3 mm higher than designed (T5.2, T4.4.4, the
        # COM: R12) and the supports sat 0.3 mm off Part 1's axle zones, which are at R
        res = se.build(support, body, [("front", x_front_mm, R, R, FY, f.total_width, hubs[0]),
                                       ("rear", x_rear, R, R, RY, r.total_width, hubs[1])], out_dir=out,
                       keep_out_mm=chamber)
        sup = [res["support"]]
        support_kg = tuple(res["net_kg_each"])               # per side: the part and its hubcap, less the foam it replaces
        support_com_mm = tuple(res["com_mm"]) if res.get("com_mm") else None
        gates.update(res["gates"])
        info["support_engine"] = dict(res["info"], design=se.params_dict(support))
        info["support_mode"] = {"front": "engine", "rear": "engine"}
        for tag, cap in res["hubcaps"].items():
            cap.export(str(out / f"hubcap_{tag}.stl"))
            info.setdefault("hubcap_stls", {})[tag] = str(out / f"hubcap_{tag}.stl")
    elif support is None:
        sup = [hg.build_wheel_assembly(a, x)[f"{a}_wheel_support_right"]
               for a, x in (("front", x_front_mm), ("rear", x_rear))]
        # Safety net: the rear CAD bottomed at 1.40 mm before it was fixed.
        sup = [trimesh.intersections.slice_mesh_plane(
            m, [0, 0, 1.0], [0, 0, (cc.TRACK_CLEARANCE_MIN + 0.01) / 1e3], cap=True) for m in sup]
    else:
        # The team's architecture, parametric: one PA12 beam per axle through
        # the body, stub axles, optional wheel-face discs.
        sup, support_kg = [], []
        for tag, x, y_in, w, disc, hub in zip(
                ("front", "rear"), (x_front_mm, x_rear), (FY, RY), (f.total_width, r.total_width),
                (support.disc_front, support.disc_rear), wh.hub_span_mm()):
            # the pod's channel comes from THIS body at this axle, so the
            # support follows the body through the search and the sizing
            ch = bsm.pod_channel(support, body, x, R, R) if support.pod else {}
            bm = bsm.build(support, x, R, y_in, w, disc, hub_mm=hub, R_mm=R, channel=ch,
                           mode=(support_modes or {}).get(tag))
            info.setdefault("support_mode", {})[tag] = bm["support_mode"]
            gates.update(bsm.gates(support, bm, x, R, R, tag))
            if bm["_pod"]:
                info.setdefault("pod", {})[tag] = ch
                half = ch["length_mm"] / 2
                corner = max(math.hypot(half, R - ch["z_floor_mm"]),
                             math.hypot(half, ch["z_arch_mm"] - R))
                gates[f"T7.12.1_{tag}_pod_in_cylinder"] = R - corner
                gates[f"machining_{tag}_foam_over_pod"] = ch["z_body_top_mm"] - ch["z_arch_mm"] - 4.0
            sup.append(bm["support"])
            support_kg.append(bsm.mass_kg(support, bm) / 2)      # per side, hubcap included
            info.setdefault("support_structure", {})[tag] = bm["_struct"]
            if bm["hubcap"] is not None:
                # its own printed part (pressed on the stub's end): not a CFD
                # surface, it sits flush inside the wheel's disc
                bm["hubcap"].export(str(out / f"hubcap_{tag}.stl"))
                info.setdefault("hubcap_stls", {})[tag] = str(out / f"hubcap_{tag}.stl")
        support_kg = tuple(support_kg)
    if sup:
        _export_half(trimesh.util.concatenate(sup), out / "supports.stl")
        surfaces.append({"name": "supports", "stl": str(out / "supports.stl"), "rotating": None})
    halo = hg.build_halo(cc.ref_plane_A(x_front_mm) / 1e3, d_halo_mm)["halo_right"]
    _export_half(halo, out / "halo.stl")
    surfaces.append({"name": "halo", "stl": str(out / "halo.stl"), "rotating": None})

    # -- front wing --------------------------------------------------------
    # -- nose cone (printed, ahead of Ref A) --------------------------------
    nm = nm_drawn = None             # evo_patches/nose_material.py: nm_drawn, the whole drawn nose (foam + print)
    if nose is not None:
        if freeform is not None:
            # the free-form car's nose: its own surfaces ahead of Ref A (car/body/freeform.py)
            import freeform as fr
            nm = fr.build_nose(freeform, freeform.x_tip_mm, freeform.x_rear_mm, cc.ref_plane_A(x_front_mm),
                               blend_after_mm=nose.blend_after_ref_a_mm)
            if nm is None:
                raise ValueError("illegal car: the free-form surfaces leave no nose ahead of Ref A")
        else:
            nm = ns.build_nose(nose, x_front_mm, body)
        gates.update(ns.nose_gates(nose, nm, x_front_mm))
        nm_drawn = nm
        if nose_split is not None and freeform is not None:
            # evo_patches/nose_material.py: the printed piece only (ahead of x_cut, and the tenon); the foam nose
            # is the body's (car/body/nose_split.py). The wing is designed against the whole drawn nose, as before.
            import nose_split as nsx
            _pj = Path(body_half_stl).with_name("nose_split.json")      # as fitted to the referee's block
            if _pj.exists():
                nose_split = json.loads(_pj.read_text())
            _tp = Path(body_half_stl).with_name("nose_tenon_half.stl")
            if _is_spatial_split(nose_split) and _tp.exists():
                raise ValueError("stale planar tenon beside a version-2 spatial nose plan")
            _tenon = trimesh.load(str(_tp), force="mesh") if _tp.exists() else None
            nm = nsx.printed_nose(freeform, nose_split, _tenon)
            if nm is None:
                raise ValueError("illegal car: no printed nose ahead of the foam")
            gates.update(nsx.gates(nose_split))
        _export_half(nm["nose"], out / "nose.stl")
        surfaces.append({"name": "nose", "stl": str(out / "nose.stl"), "rotating": None})
        if nm is not nm_drawn:       # (evo_patches/nose_material.py) the print, as nose_mass_com weighs a nose
            parts_mass["nose"] = nsx.printed_mass_com(
                nm["nose"], nose_split, cc.DENSITY_G_CM3[nose.material],
                shell_wall_mm=None if _is_spatial_split(nose_split) else nose.wall_mm)
        else:
            parts_mass["nose"] = ns.nose_mass_com(nose, nm["_full"])

    # -- front wing --------------------------------------------------------
    # A nose or body the wing passes through splits its span there (T8.6.1): each outer
    # segment must then be 25 mm, so the tip goes out to the crossing + 25 (Part 1 found
    # 24.23 mm segments on car 41518/1, 2026-11-12, when the gate assumed no crossing).
    if isinstance(front, fwe.FrontWingDesign):
        # the searches' wing (front_wing_engine.py): one piece or two, its own pylons to THIS nose, printed
        # with the nose (nose.stl), and every T8 rule measured
        if nm is None:
            raise ValueError("the generated front wing needs a nose to hold it")
        # placed on the drawn nose (it holds the wing behind the print's cut too); T8.7 judged on the printed nose,
        # the file the referee reads (the two differ: OS5 passed the engine at the drawn nose, 4.30 mm at the print)
        res = fwe.build(front, (nm_drawn or nm)["nose"], x_front_mm, (x_front_mm, FY, R), body,
                        judged_nose_m=nm["nose"] if (nm_drawn is not None and nm is not nm_drawn) else None)
        if front_field is not None:                       # support_field.py: the pylons as a field the searches design
            import support_field as sf
            pyl, fg, finf = sf.build_front(res, (nm_drawn or nm)["nose"], body, x_front_mm, front_field)
            info["front_support_field"] = finf
            if finf.get("mode") == "field":
                eg = {k: v for k, v in res["gates"].items()
                      if "pylon" not in k and "strut" not in k
                      and not k.startswith(("fw_supported", "T8.5.1_fw_support"))}
                eg["fw_supported"] = 1.0 if fg.get("field_front_support_joined", -1.0) >= 0 else -1.0
                res = dict(res, pylons=pyl, gates={**eg, **fg})
        gates.update({k[3:] if k.startswith("P4.") else k: v for k, v in res["gates"].items()})
        info["front_wing_engine"] = {k: v for k, v in res["info"].items()}
        if res["pylons"] is not None:
            # Save bare nose (before unioning front-wing pylons) so genome.fitback never bakes pylons into the body.
            _export_half(nm["nose"], out / "nose_bare.stl")
            nose_with = _union_closed([nm["nose"], res["pylons"]])
            _export_half(nose_with, out / "nose.stl")
            if nm is not nm_drawn and _is_spatial_split(nose_split):
                # Base ABS is already weighed from the packed mask. Add only pylon material
                # outside that insert and outside the foam, never their overlaps twice.
                pylon_mass = _spatial_pylon_mass_com(
                    nose_with, nm["nose"], body, cc.DENSITY_G_CM3[PART_MATERIAL])
                parts_mass["nose"] = _combined_mass_com(parts_mass["nose"], pylon_mass)
            else:
                parts_mass["nose"] = _full_mass_com([nose_with], cc.DENSITY_G_CM3[PART_MATERIAL])
                if nm is not nm_drawn:   # legacy-v1: the print only, not its 0.3 mm into the foam
                    parts_mass["nose"] = nsx.printed_mass_com(nose_with, nose_split, cc.DENSITY_G_CM3[PART_MATERIAL])
        _export_half(res["wing"], out / "fwing.stl")
        surfaces.append({"name": "fwing", "stl": str(out / "fwing.stl"), "rotating": None})
        parts_mass["fwing"] = _full_mass_com([res["wing"]], cc.DENSITY_G_CM3[PART_MATERIAL])
    else:
        _legacy_front_wing(front, nm, x_front_mm, R, body, out, gates, info, surfaces, parts_mass)

    if nm is not None and nm is not nm_drawn:
        # evo_patches/nose_material.py: the nose's two materials, for the reports and the race model's breakdown
        fk, fc = nsx.foam_mass_com(body, nose_split)
        common = dict(foam_g=fk * 1e3, foam_com_mm=[v * 1e3 for v in fc],
                      printed_g=parts_mass["nose"][0] * 1e3,
                      printed_com_mm=[v * 1e3 for v in parts_mass["nose"][1]])
        if _is_spatial_split(nose_split):
            import nose_spatial as nsp
            m = nose_split.get("metrics") or {}
            # The full packed assignment stays in nose_split.json, not duplicated in assembly.json.
            info["nose_split"] = dict(
                version=2, ref_a_mm=nose_split["ref_a_mm"], x_cut_mm=None,
                foam_len_mm=nose_split["foam_len_mm"], decided_by="spatial", tenon=None,
                checks=nose_split.get("checks") or {},
                abs_volume_mm3=m.get("abs_volume_mm3"),
                foam_volume_mm3=m.get("foam_volume_mm3"),
                abs_stress_max_mpa=m.get("abs_stress_max_mpa"),
                foam_root_stress_mpa=m.get("foam_root_stress_mpa"),
                foam_run_length_mm=m.get("foam_run_length_mm"),
                layout_reserve_available_mm=m.get("layout_reserve_available_mm"),
                referee_block=nose_split.get("referee_block"),
                material_mask_version=(nose_split.get("material_mask") or {}).get("version"),
                material_mask_sha256=nsp.material_mask_digest(nose_split),
                material_mask_drawn_sha256=(nose_split.get("material_mask") or {}).get("drawn_sha256"),
                **common)
        else:
            info["nose_split"] = dict(nose_split, **common)

    # -- rear wing ---------------------------------------------------------
    forward = [body, halo, wheel_meshes["wheelF"], wheel_meshes["wheelR"]] + sup
    import rear_wing_engine as rwe
    if isinstance(rear, rwe.RearWingDesign):
        # the searches' rear wing (rear_wing_engine.py): its struts cast to this body, wherever it is
        wheel_r = (x_rear, RY, R, r.w)
        res = rwe.build(rear, body, x_front_mm, W_mm, wheel_r, clear_of=[halo] + sup + [wheel_meshes["wheelR"]],
                        forward_parts=forward)
        try:                                              # evo_patches W8: the engine's inputs, for the wing gradient
            import pickle                                 # (carhybrid/wing_grad.py rebuilds the wing at perturbed numbers)
            with open(out / "rwing_ctx.pkl", "wb") as _fh:
                pickle.dump(dict(design=rear, body=body, x_front_mm=x_front_mm, W_mm=W_mm, wheel_rear=wheel_r,
                                 clear_of=[halo] + sup + [wheel_meshes["wheelR"]], forward_parts=forward), _fh)
        except Exception as _e:                           # noqa: BLE001  (never fails the build)
            info["rwing_ctx_error"] = repr(_e)
        if rear_field is not None:                        # support_field.py: the supports as a field the searches design
            import support_field as sf
            struts, fg, finf = sf.build_rear(res, body, x_front_mm, W_mm, wheel_meshes["wheelR"], rear_field)
            info["rear_support_field"] = finf
            if finf.get("mode") == "field":               # the engine's strut gates are about its own struts
                eg = {k: v for k, v in res["gates"].items() if not k.startswith(("rw_support", "rw_supported"))}
                eg["rw_supported"] = 1.0 if fg.get("field_support_joined", -1.0) >= 0 else -1.0
                res = dict(res, struts=struts, gates={**eg, **fg})
        gates.update({k[3:] if k.startswith("P4.") else k: v for k, v in res["gates"].items()})
        info["rear_wing_engine"] = res["info"]
        rparts = [res["wing"]] + res["struts"]
        info["rear_wing_slot_mm3"] = float(sum(abs(p.volume) for p in res["plugs"]) * 1e9)
    else:
        rwm = wg.build_rear_wing(rear, x_front_mm, W_mm, body, forward)
        rd = {k: rwm[k] for k in ("wing", "pylon")}
        gates.update(wg.rear_wing_gates(rear, rd, x_front_mm, W_mm, body, forward))
        rparts = list(rd.values())
        info["rear_wing_z_chord_mm"] = rwm["_z_chord_mm"]
        info["body_top_under_rear_wing_mm"] = rwm["_body_top_mm"]
    # the wing and its supports as separate solids in one file: the referee tells them apart (T9.5.1)
    _export_half(trimesh.util.concatenate([_stl_safe(p) if p.is_volume else p for p in rparts]), out / "rwing.stl")
    surfaces.append({"name": "rwing", "stl": str(out / "rwing.stl"), "rotating": None})
    parts_mass["rwing"] = _full_mass_com(rparts, cc.DENSITY_G_CM3[PART_MATERIAL])

    # -- tether guides (T6) -------------------------------------------------
    tg = []
    for x in ((x_front_mm - tether_offsets_mm[0], x_rear + tether_offsets_mm[1]) if tethers else ()):
        m, meta = tether_guide(x)
        # A guide must be held by something (T6.3): where the floor is above the ring,
        # a stalk takes it up into the body.
        ring_top = meta["bottom_mm"] + meta["od_mm"]
        up, _, _ = body.ray.intersects_location([[x / 1e3, 0.002, 0.0]], [[0.0, 0.0, 1.0]],
                                                multiple_hits=False)
        if len(up) and up[0, 2] * 1e3 > ring_top - 0.5:
            stalk = wg.box(x - 1.0, x + 1.0, 0.0, 1.5, ring_top - 0.5, up[0, 2] * 1e3 + 1.0)
            m = trimesh.boolean.union([m, stalk], engine="manifold")
        tg.append(m)
        info.setdefault("tethers", []).append(meta)
    if tg:
        _export_half(trimesh.util.concatenate(tg), out / "tethers.stl")
        surfaces.append({"name": "tethers", "stl": str(out / "tethers.stl"), "rotating": None})
        parts_mass["tethers"] = _full_mass_com(tg, cc.DENSITY_G_CM3[PART_MATERIAL])
        gates["T6.1_front_guide"] = min(tether_offsets_mm[0], cc.TETHER_FROM_AXLE_MAX - tether_offsets_mm[0])
        gates["T6.1_rear_guide"] = min(tether_offsets_mm[1], cc.TETHER_FROM_AXLE_MAX - tether_offsets_mm[1])
        gates["T6.2_id_min"] = cc.TETHER_GUIDE_ID - cc.TETHER_ID_MIN
        gates["T6.2_id_max"] = cc.TETHER_ID_MAX - cc.TETHER_GUIDE_ID
        gates["T3.7_tether_clearance"] = cc.TETHER_GUIDE_BOTTOM_Z - cc.TRACK_CLEARANCE_MIN

    fhk = fixed_hardware_kwargs(W_mm, x_front_mm, d_halo_mm, parts_mass, wheel_design,
                                support_kg, rear_face_mm=rear_face_mm, support_com_mm=support_com_mm)
    info["support_mass_g_each"] = [m * 1e3 for m in support_kg]
    result = {
        "W_mm": W_mm, "x_front_mm": x_front_mm, "d_halo_mm": d_halo_mm,
        "wheel_design": wh.summary(wheel_design),
        "wheel_moi_kg_m2": wh.mean_inertia_kg_m2(wheel_design),
        "extra_surfaces": surfaces,
        "parts_mass_g": {k: v[0] * 1e3 for k, v in parts_mass.items()},
        "fixed_hardware_kwargs": fhk,
        "gates": gates,
        "failed_gates": sorted(k for k, v in gates.items() if (not np.isfinite(v)) or v < -1e-9),
        "front_wing": wg.params_dict(front), "rear_wing": wg.params_dict(rear),
        "nose": None if nose is None else wg.params_dict(nose),
        "support": None if support is None else (se.params_dict(support) if isinstance(support, se.SupportDesign)
                                                  else wg.params_dict(support)),
        "info": info,
    }
    (out / "assembly.json").write_text(json.dumps(result, indent=2, default=list))
    return result


CARTRIDGE_LENGTH_MM = 65.0       # Appendix vi, nominal (65.00 -0.5)


LEAD_G_CM3 = 11.34


def ballast_com_mm(asm: dict, lead_g_cm3: float = LEAD_G_CM3) -> list:
    """Centre of the lead in the T1.22 container under the halo, filled from the bottom
    (it was put at the halo's own centre before 2026-11-11, ~10 mm too high)."""
    import trimesh
    from halo_pocket import ballast_capsule_mesh_m
    cap = ballast_capsule_mesh_m((asm["x_front_mm"] - 16.0) / 1e3, asm["d_halo_mm"], above_floor_mm=0.0)
    cap.apply_scale(1e3)
    want = min(asm["ballast_g"] / lead_g_cm3 * 1e3, abs(cap.volume))
    lo, hi = cap.bounds[0, 2], cap.bounds[1, 2]
    fill = cap
    for _ in range(40):                              # the level that holds that volume
        z = 0.5 * (lo + hi)
        fill = trimesh.intersections.slice_mesh_plane(cap, [0, 0, -1], [0, 0, z], cap=True)
        lo, hi = (z, hi) if abs(fill.volume) < want else (lo, z)
    c = fill.center_mass
    return [float(c[0]), 0.0, float(c[2])]


def write_mass_report(asm: dict, path) -> dict:
    """mass_report.json: the car as it is made. Every manufactured file's own volume x its
    material at its own centre of mass, the wheels with their bearings on their axles, the
    halo and helmet, any ballast in its container; then the cartridge. Masses in g, centres
    in mm (x from the nose, z up from the track; y = 0, the car is symmetric)."""
    import json
    import trimesh
    rows = {}
    for k, v in asm["joints"]["manufactured"].items():
        if "file" not in v:
            continue
        m = trimesh.load(v["file"], force="mesh")
        c = m.center_mass if m.is_volume else m.bounds.mean(axis=0)
        rows[k] = (float(v["g"]), [float(c[0]), 0.0, float(c[2])])
    wd, fhk = asm["wheel_design"], asm["fixed_hardware_kwargs"]
    for tag, x in (("front", asm["x_front_mm"]), ("rear", asm["x_front_mm"] + asm["W_mm"])):
        R = wd[tag]["R_mm"]
        rows[f"wheels_{tag}_x2"] = (2.0 * wd[tag]["mass_g"], [x, 0.0, R])         # the real car's axle
    hc = fhk["halo_com"]
    rows["halo_and_helmet"] = (fhk["halo_mass_kg"] * 1e3, [hc[0] * 1e3, 0.0, hc[2] * 1e3])
    if asm.get("ballast_g"):
        rows["ballast"] = (float(asm["ballast_g"]), ballast_com_mm(asm))
    car_g = sum(g for g, _c in rows.values())
    com = [sum(g * c[i] for g, c in rows.values()) / car_g for i in range(3)]
    # The cartridge's EMPTY shell (Appendix vi: 28.9-29.4 g full, less the 8 g charge): Part 2's
    # race model adds the gas itself.
    cart_g = fhk["co2_cartridge_mass_kg"] * 1e3
    cc_ = [v * 1e3 for v in fhk["co2_cartridge_com"]]
    tot = car_g + cart_g
    com_w = [(car_g * com[i] + cart_g * cc_[i]) / tot for i in range(3)]
    jr = asm["joints"]
    guides = asm.get("info", {}).get("tethers", [])
    report = {
        "car_weight_kg": tot * 1e-3,                       # car + empty cartridge shell, no CO2
        "com_mm": com_w,                                   # [x from the nose tip, y, z], same, no CO2
        "wheel_moi_kg_m2": asm["wheel_moi_kg_m2"],         # one wheel; the race model takes 4
        "mass_g_without_cartridge": car_g,                # T3.6, the scrutineer's scale
        "com_mm_without_cartridge": com,
        "cartridge_shell_g": cart_g,
        # A 65.0 mm cartridge (Appendix vi) home against the chamber's closed end.
        "cartridge_rear_centre_x_mm": (jr["bore_end_x_mm"] + CARTRIDGE_LENGTH_MM
                                       if "bore_end_x_mm" in jr else None),
        "cartridge_axis_z_mm": jr.get("bore_axis_z_mm"),
        # The tether line through the guides' centres (T6), as built.
        "tether_line_z_mm": (guides[0]["bottom_mm"] + guides[0]["od_mm"] / 2.0) if guides else None,
        "parts": {k: {"g": g, "com_mm": c, **{f: asm["joints"]["manufactured"][k][f]
                                              for f in ("cm3", "g_cm3", "density_source", "weighed")
                                              if f in asm["joints"]["manufactured"].get(k, {})}}
                  for k, (g, c) in rows.items()},
        "placeholders": "printed-part masses are volume x datasheet density (each row names its source); "
                        "none is weighed yet, nor the wheels: replace with the team's real print weights",
    }
    Path(path).write_text(json.dumps(report, indent=1))
    return report


def extra_surfaces_from(assembly_json: str) -> tuple:
    """Load the Part 2 extra_surfaces tuple back from assembly.json."""
    d = json.loads(Path(assembly_json).read_text())
    out = []
    for s in d["extra_surfaces"]:
        rot = s["rotating"]
        if rot:
            rot = {"origin": tuple(rot["origin"]), "axis": tuple(rot["axis"]),
                   "omega": rot["omega"]}
        out.append({"name": s["name"], "stl": s.get("cfd_stl") or s["stl"], "rotating": rot})   # the CFD's wheel
    return tuple(out)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--W", type=float, default=120.3)
    ap.add_argument("--x-front", type=float, default=46.0)
    ap.add_argument("--d-halo", type=float, default=43.72)
    ap.add_argument("--body", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--wheels", default="team_stl")
    a = ap.parse_args()
    res = build(a.W, a.x_front, a.d_halo, a.body, a.out, a.wheels)
    print(json.dumps({k: res[k] for k in ("parts_mass_g", "wheel_moi_kg_m2", "failed_gates")},
                     indent=2))
