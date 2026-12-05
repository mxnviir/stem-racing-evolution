"""rear_wing_engine.py -- the searches' rear wing and the supports it grows (user 2026-11-23).

The wing is STRAIGHT: a symmetric NACA section, level, square to the car -- no sweep, no dihedral, no angle
of attack, no camber ("make all wings so that they HAVE to be straight with NO tilt and NO angling"). What
is searched: its chord, its thickness, its half span, and its height over the lowest T9.6 / T9.7 allow (its
place behind Ref B is the layout's).

Its supports are LOFTS, not struts (wing_loft.py: "similar to the halo loft ... attach on the sides of the
wings and connect it to the rest"): each grows from a patch of the wing -- anywhere from just off the centre
line (team rule, user 2026-11-23: nothing on the centre line of a rear wing) out to the tip, over part or
all of the chord -- down to the nearest point of the body under or beside it, its outline morphing from the
patch's to its foot's, flared or narrowed, pinched or not. Its base is trimmed to the body's surface (a
glued joint that fits the milled body). Mirrored: each support is a pair. Numbers per support: width at the
wing (under the print wall it is not there), where on the span, how much of the chord, the foot's scale,
the waist. Where it lands is the body's.

Measured (gates()): T9.4.1 (wing and supports behind Ref B), T9.4.2 (within 40 mm of it), T9.4.3 (65 mm),
T9.5.1 (span >= 50, one piece), T9.5.2 (chord 15-25), T9.5.3 (2-6 mm thick), T9.6 (5 mm clear air but within
5 mm sideways of a support's joint), T9.7, T3.4, T7.9's zones and the rear wheel's clearance for the
supports, the centre-line rule, and that the wing is held."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

import numpy as np

import component_contract as cc

N_SUPPORTS = 2
MARGIN_MM = 0.3
WHEEL_CLEAR_MM = 1.0
HALF_WIDTH_MAX_MM = 42.5        # T3.4: 85 mm
CENTRE_CLEAR_MM = 2.5           # team (user 2026-11-23): nothing on the centre line -- a support's inner face this far off it
ROOT_MIN = 0.15                # a pylon no nearer the centre line than this share of the half span
ROOT_FALLBACK = (1.0, 0.8, 0.6, 0.4)   # where else a support is tried when the asked one cannot be built
TIP_ONLY = True                # owner 2026-11-29: "the wing support geometry can only attach to the ends of the tips":
                               # every support leaves through the tip's aerofoil face (root 1); the root number and the
                               # inboard fallbacks are not used (rwsup_root stays in the genomes, unread)
STRUT_ROOM_MM = 4.0             # the half span leaves its side struts this much of T3.4's 42.5 mm
ZONE_MARGIN_MM = 0.6            # the wing this far clear of T7.9's zones (its struts' first section is 0.1 mm bigger)
FOOT_REACH_MM = 60.0            # a support reaches no further than this to the body
N_SPAN = 6


@dataclass
class Support:
    """The pair of side struts (wing_strut.py): each leaves the wing through its tip -- its first section the
    wing's own aerofoil -- and sweeps, as the search shapes it, to the body. Only shape numbers."""
    aim_out_deg: float = 0.0    # from straight down: leaning outward (+) or inward (-)
    aim_fwd_deg: float = 0.0    # leaning forward (+) or aft (-)
    leave: float = 0.35         # how far it carries on out of the tip before it bends (share of its length)
    arrive: float = 0.35        # how far it comes in square to the body (share of its length)
    chord_mm: float = 10.0      # its own section, along the flow
    thick_mm: float = 3.0       # and across it
    flare: float = 1.4          # its foot, times its section
    round: float = 2.5
    mid_x: float = 0.0          # a free point its path is drawn towards half way (share of its length) ...
    mid_y: float = 0.0
    mid_z: float = 0.0
    swell: float = 1.0          # its section half way, times its own          # 2 an ellipse, higher squarer
    root: float = 1.0           # where it leaves the wing, share of the half span: 1 through the tip's face, below 1 a
                                # pylon out of the wing's underside at that share (owner 2026-11-28: not only struts)


# Owner, 2026-11-28: every wing section is a NACA 0015 (thickness 15 % of its own chord, no camber) at 0 deg angle
# of attack; everything else the regulations allow stays free (span shape, sweep, taper, height, supports).
# T9.5.2/T9.5.3 are met at any legal chord: 15.3-25 mm -> 2.3-3.75 mm thick, inside 2-6 mm.
T_C = 0.15


@dataclass
class RearWingDesign:
    chord_mm: float = 15.3      # T9.5.2 minimum + 0.3
    t_mm: float = 2.3           # T9.5.3 minimum + 0.3
    half_span_mm: float = 26.0  # T9.5.1: >= 25 a side
    x_le_mm: float = 3.5        # leading edge behind Ref B
    lift_mm: float = 0.0        # above the lowest height T9.6 and T9.7 allow
    # evo_patches/rear_wing_shape.py W1: the shape along the span (every section's chord line level: AoA 0)
    camber: float = 0.0         # NACA camber, fraction of chord: + lifts, - presses down
    camber_pos: float = 0.4     # where the camber peaks, share of the chord
    rise_mm: float = 0.0        # the tip's height above the root (- droops): T9.5.4
    rise_p: float = 2.0         # how the height runs out to the tip: s^rise_p
    sweep_mm: float = 0.0       # the tip's leading edge behind the root's (- forward)
    sweep_p: float = 1.0
    tip_chord_ratio: float = 1.0
    tip_t_ratio: float = 1.0
    support: Support = field(default_factory=Support)


def from_dict(d: dict) -> RearWingDesign:
    d = dict(d)
    sp = d.pop("support", None) or {}
    keep = {f.name for f in dataclasses.fields(RearWingDesign)}
    return RearWingDesign(**{k: v for k, v in d.items() if k in keep and k != "supports"},
                          support=Support(**sp) if isinstance(sp, dict) else sp)


def params_dict(d: RearWingDesign) -> dict:
    return dataclasses.asdict(d)


def section(d: RearWingDesign) -> np.ndarray:
    """The straight wing's section, (x from the LE, z about the chord line): symmetric, its thickness t_mm
    (the printable blunt trailing edge included)."""
    import wings as wg
    tf = d.t_mm / d.chord_mm
    P = None
    for _ in range(3):
        P = wg.naca4(d.chord_mm, tf, 0.0, te_mm=cc.BUILD_WALL_MM)
        th = 2 * P[:, 1].max()
        if th <= 0 or abs(th - d.t_mm) < 1e-3:
            break
        tf *= d.t_mm / th
    return P


def span_shape(d, y):
    """evo_patches W1: (dx, dz, chord, t) of the section at span position y (mm, |y| used): the leading edge's and
    the chord line's offsets from the root's, the local chord and thickness."""
    hs = max(float(d.half_span_mm), 1e-6)
    s = np.clip(np.abs(np.asarray(y, float)) / hs, 0.0, 1.0)
    dx = float(d.sweep_mm) * s ** max(float(d.sweep_p), 0.5)
    dz = float(d.rise_mm) * s ** max(float(d.rise_p), 0.5)
    c = d.chord_mm + (tip_chord(d) - d.chord_mm) * s
    t = T_C * c                                                     # NACA 0015 at every section (owner 2026-11-28)
    return dx, dz, c, t


def tip_chord(d):
    return float(np.clip(d.chord_mm * float(d.tip_chord_ratio), cc.REAR_CHORD_MIN + MARGIN_MM, cc.REAR_CHORD_MAX - MARGIN_MM))


def tip_t(d):
    return T_C * tip_chord(d)                                      # NACA 0015 (owner 2026-11-28); tip_t_ratio unused


def section_at(d, y):
    """evo_patches W1: the section at span position y, (x from its LE, z about its chord line): NACA 4-digit with the
    local chord and thickness, camber of either sign, chord line level."""
    import wings as wg
    _dx, _dz, c, t = span_shape(d, y)
    c, t = float(c), float(t)
    m = 0.0                                                         # NACA 0015: no camber (owner 2026-11-28)
    tf = t / c
    P = None
    for _ in range(3):
        P = wg.naca4(c, tf, abs(m), float(getattr(d, "camber_pos", 0.4)), te_mm=cc.BUILD_WALL_MM)
        th = _thickness_of(P)
        if th <= 0 or abs(th - t) < 1e-3:
            break
        tf *= t / th
    if m < 0:
        P = P * np.array([1.0, -1.0])
        P = P[::-1]                                       # keep the loop's orientation
    return P


def _thickness_of(P):
    """The section's thickness: its largest vertical extent at one x (its upper minus lower surface)."""
    xs = np.linspace(P[:, 0].min(), P[:, 0].max(), 60)[1:-1]
    n = len(P) // 2
    up, lo = P[: n + 1], P[n:]
    zu = np.interp(xs, up[:, 0], up[:, 1]) if up[0, 0] < up[-1, 0] else np.interp(xs, up[::-1, 0], up[::-1, 1])
    zl = np.interp(xs, lo[:, 0], lo[:, 1]) if lo[0, 0] < lo[-1, 0] else np.interp(xs, lo[::-1, 0], lo[::-1, 1])
    return float(np.max(np.abs(zu - zl)))


def stations(d, n=24):
    return np.linspace(-0.5, float(d.half_span_mm), max(N_SPAN, n))


def _wing(d, x_le, z):
    """Right half of the straight wing (manifold, mm), its root just across the centre line."""
    import support_engine as se
    st = []
    for y in stations(d):                                 # evo_patches W1: each section its own
        dx, dz, _c, _t = span_shape(d, y)
        sec = section_at(d, y)
        st.append((float(y), np.c_[x_le + float(dx) + sec[:, 0], z + float(dz) + sec[:, 1]]))
    return se.loft_sections(st) ^ se._box(-1e3, 1e3, 0.0, 1e3, -1e3, 1e3)


def _front_view_top(wing, forward_parts) -> float:
    """Highest top (mm) of what stands ahead of the wing within its span."""
    b = wing.bounds
    top = 0.0
    for m in forward_parts:
        q = m.slice_plane([b[0, 0], 0, 0], [-1.0, 0, 0])
        if q is None or q.is_empty:
            continue
        q = q.slice_plane([0, b[1, 1], 0], [0, -1.0, 0])
        if q is None or q.is_empty:
            continue
        top = max(top, float(q.bounds[1, 2]))
    return top


def build(d: RearWingDesign, body_half_m, x_front_mm, W_mm, wheel_rear, clear_of=(), forward_parts=()):
    """evo_patches L5: _build_at, and if none of the wing's supports could be placed, again further forward (the
    x_le gene halved, then at Ref B): the first supported wing is kept, else the first."""
    first = _build_at(d, body_half_m, x_front_mm, W_mm, wheel_rear, clear_of, forward_parts)
    if first["info"].get("supported"):
        return first
    for x_le in (0.5 * d.x_le_mm, 0.0):
        if x_le >= d.x_le_mm - 1e-6:
            continue
        r = _build_at(dataclasses.replace(d, x_le_mm=x_le), body_half_m, x_front_mm, W_mm, wheel_rear, clear_of,
                      forward_parts)
        if r["info"].get("supported"):
            r["info"]["moved_forward_for_supports_mm"] = float(d.x_le_mm - x_le)
            return r
    # then narrower, where the tip struts were refused for the car's width: the supports may only stand at the tips
    # (TIP_ONLY, owner 2026-11-29), and a tip over the rear wheel had no way down inside T3.4's 42.5 mm (BO smoke
    # B001 / B004, half spans 35.0 / 36.3: every strut T3.4; the same on the owner's branch, 2026-12-04). 1.5 mm at
    # a time, never under T9.5.1's span (the clip in _build_at).
    why = (first["info"].get("supports_not_placed") or {}).get("refused_by") or {}
    if why.get("T3.4_width", 0) * 2 >= sum(why.values()) > 0:
        hs0 = float(first["info"].get("half_span_mm") or d.half_span_mm)
        best_narrow = None
        for k in (1, 2, 3, 4):
            hs = hs0 - 1.5 * k
            if hs < cc.REAR_SPAN_MIN / 2 + 0.6:
                break
            r = _build_at(dataclasses.replace(d, half_span_mm=hs), body_half_m, x_front_mm, W_mm, wheel_rear, clear_of,
                          forward_parts)
            if r["info"].get("supported"):
                r["info"]["narrowed_for_supports_mm"] = round(hs0 - hs, 2)
                if min(r["gates"].values()) >= 0:
                    return r
                if best_narrow is None or min(r["gates"].values()) > min(best_narrow["gates"].values()):
                    best_narrow = r
        if best_narrow is not None:
            return best_narrow
    return first


def _build_at(d: RearWingDesign, body_half_m, x_front_mm, W_mm, wheel_rear, clear_of=(), forward_parts=()):
    """The wing and its supports, right halves (trimesh, metres), on this body. wheel_rear = (x_axle,
    y_inner, R, width); clear_of: other parts the wing keeps T9.6's 5 mm from; forward_parts: what T9.7
    looks over. Returns {"wing", "struts" (the supports), "plugs" ([]), "gates", "info"}."""
    import trimesh
    import support_engine as se
    import wing_loft as wl
    from scipy.spatial import cKDTree
    body = body_half_m.copy(); body.apply_scale(1e3)
    others = [m.copy() for m in clear_of]
    for m in others:
        m.apply_scale(1e3)
    fwd = [m.copy() for m in forward_parts]
    for m in fwd:
        m.apply_scale(1e3)
    info = {"design": params_dict(d)}
    ref_b = cc.ref_plane_B(x_front_mm, W_mm)
    sp = d.support
    hs = float(np.clip(d.half_span_mm, cc.REAR_SPAN_MIN / 2 + MARGIN_MM, HALF_WIDTH_MAX_MM - MARGIN_MM - STRUT_ROOM_MM))
    chord = float(np.clip(d.chord_mm, cc.REAR_CHORD_MIN + MARGIN_MM, cc.REAR_CHORD_MAX - MARGIN_MM))
    t = float(np.clip(d.t_mm, cc.WING_THICK_MIN + MARGIN_MM, cc.WING_THICK_MAX - MARGIN_MM))
    # evo_patches L1: the wing (and its supports) also end before the body's back face: behind it, T5.6 wants
    # nothing round the protruding cartridge. A short tail therefore gets a shorter chord (never below T9.5.2).
    body_back = float(body.bounds[1, 0])
    x_aft_max = min(ref_b + cc.REAR_OVERHANG_MAX, body_back) - MARGIN_MM
    chord = float(np.clip(min(chord, x_aft_max - ref_b - MARGIN_MM - 0.05), cc.REAR_CHORD_MIN + MARGIN_MM, cc.REAR_CHORD_MAX - MARGIN_MM))
    t = T_C * chord                                                 # NACA 0015 at the root as everywhere
    info["x_aft_max_mm"] = x_aft_max
    # evo_patches W1/W2: the shape numbers clipped to the rules, and the whole span placed (not the root alone)
    hs = float(max(hs, cc.REAR_SPAN_MIN / 2 + 0.6))                     # W4: 2 x (hs - 0.35) >= 50.5
    d = dataclasses.replace(d, half_span_mm=hs, chord_mm=chord, t_mm=t,
                            camber=0.0, tip_t_ratio=1.0,                  # NACA 0015, no camber (owner)
                            camber_pos=float(np.clip(getattr(d, "camber_pos", 0.4), 0.2, 0.6)),
                            rise_mm=float(np.clip(getattr(d, "rise_mm", 0.0), -13.5, 13.5)),
                            sweep_mm=float(np.clip(getattr(d, "sweep_mm", 0.0), -15.0, 15.0)))

    def _ext(dd):
        ys = stations(dd)
        sh = [span_shape(dd, y) for y in ys]
        return min(float(a) for a, _, _, _ in sh), max(float(a) + float(c) for a, _, c, _ in sh)
    for _ in range(30):                                   # a sweep the room cannot take is scaled down
        lo_dx, hi_ext = _ext(d)
        room = (x_aft_max - ref_b) - MARGIN_MM - (hi_ext - lo_dx)
        if room >= 0 or abs(d.sweep_mm) < 1e-6:
            break
        d = dataclasses.replace(d, sweep_mm=0.8 * d.sweep_mm if abs(d.sweep_mm) > 0.2 else 0.0)
        info["sweep_cut_for_room"] = True
    lo_dx, hi_ext = _ext(d)
    room = (x_aft_max - ref_b) - MARGIN_MM - (hi_ext - lo_dx)
    x_le = float(np.clip(ref_b + d.x_le_mm, ref_b + MARGIN_MM - lo_dx, ref_b + MARGIN_MM - lo_dx + max(room, 0.0)))
    # T7.9's zones run the car's full height: a wing tip in one moves aft until clear
    import exact_zones as ez
    Y_, Z_ = np.meshgrid(np.linspace(0.0, hs, 40), np.linspace(0.0, cc.REAR_Z_MAX, 14), indexing="ij")
    for _ in range(40):
        zv = ez.t79_zones(x_le + np.asarray(span_shape(d, Y_.ravel())[0], float) - ZONE_MARGIN_MM, Y_.ravel(), Z_.ravel(),
                          W_mm, x_front_mm)                    # evo_patches W2: every section's LE
        if not (zv > -MARGIN_MM).any():
            break
        x_le += float(zv.max()) + MARGIN_MM + 0.05
        info["moved_aft_of_T7.9"] = True
    # evo_patches L1: T7.9 may have pushed the wing aft: cut the chord so the trailing edge stays ahead of the
    # body's back face (the section's own x extent, so a cambered or pitched section is measured as built)
    for _ in range(3):
        _dd = dataclasses.replace(d, half_span_mm=hs, chord_mm=chord, t_mm=t)
        over = x_le + _ext(_dd)[1] - x_aft_max                # evo_patches W2: the furthest-aft section
        if over <= 0 or chord <= cc.REAR_CHORD_MIN + MARGIN_MM + 1e-6:
            break
        chord = float(max(cc.REAR_CHORD_MIN + MARGIN_MM, chord - over - 0.05))
        info["chord_cut_for_T5.6_mm"] = round(float(d.chord_mm) - chord, 3)
    d = dataclasses.replace(d, half_span_mm=hs, chord_mm=chord, t_mm=t)
    info.update(half_span_mm=hs, chord_mm=chord, t_mm=t, x_le_mm=x_le,
                shape={k: getattr(d, k) for k in ("camber", "camber_pos", "rise_mm", "rise_p", "sweep_mm", "sweep_p")},
                tip_chord_mm=tip_chord(d), tip_t_mm=tip_t(d))

    def bands():
        return [(hs - cc.CLEAR_AIR, hs + 99.0)]           # the joints with the side struts, at the tips

    # -- height: the lowest T9.6 (but at the joints) and T9.7 allow, then the search's lift --------------
    cloud = np.vstack([m.sample(int(min(400000, max(20000, m.area * 8))), seed=1) for m in [body] + others])
    tree = cKDTree(cloud)
    import wing_strut as _ws0
    _top_max = cc.REAR_Z_MAX - MARGIN_MM - _ws0.FACE_GROW_MM - 0.05
    for _rise_try in range(8):                        # evo_patches W7: a rise the height limit (T9.4.3) cannot take
                                                      # is cut and the height found again (as W2 does for the sweep)
        base = se._to_trimesh(_wing(d, x_le, 0.0))
        pts0, _ = trimesh.sample.sample_surface_even(base, 1500, seed=1)
        keep = np.ones(len(pts0), bool)
        for a, b in bands():
            keep &= ~((pts0[:, 1] >= a) & (pts0[:, 1] <= b))
        q0 = pts0[keep] if keep.any() else pts0
        lo0 = float(base.bounds[0, 2])

        def short(zr, exact=False):
            q = q0 + np.array([0.0, 0.0, zr])
            if exact:
                gap = min(float(np.concatenate([trimesh.proximity.closest_point(m, q[i:i + 256])[1]
                                                for i in range(0, len(q), 256)]).min()) for m in [body] + others)
            else:
                gap = float(tree.query(q)[0].min()) - 0.15
            gap = min(gap, float(q[:, 2].min()))
            w_ = base.copy(); w_.apply_translation([0.0, 0.0, zr])
            return cc.CLEAR_AIR + MARGIN_MM - gap, _front_view_top(w_, fwd) + 0.1 - (lo0 + zr)
        lo, hi = 0.0, cc.REAR_Z_MAX - 1.0
        if max(short(hi)) > 0:
            z = hi
        else:
            for _ in range(16):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if max(short(mid)) > 0 else (lo, mid)
            z = hi
            for _ in range(3):
                a, b = short(z, exact=True)
                if max(a, b) <= 0:
                    break
                z += max(a, b) + 0.05
        wing_tm = se._to_trimesh(_wing(d, x_le, z))
        _over = float(wing_tm.bounds[1, 2]) - _top_max
        if _over <= 0 or abs(float(d.rise_mm)) < 1e-6:
            break
        _r = float(d.rise_mm)
        d = dataclasses.replace(d, rise_mm=float(np.sign(_r) * max(0.0, abs(_r) - _over - 0.1)))
        info["rise_cut_for_T9.4.3_mm"] = round(float(info["shape"]["rise_mm"]) - float(d.rise_mm), 3)
    info["shape"]["rise_mm"] = float(d.rise_mm)
    import wing_strut as _ws                              # (its struts' first section is FACE_GROW_MM bigger)
    room_up = (cc.REAR_Z_MAX - MARGIN_MM - _ws.FACE_GROW_MM - 0.05) - float(wing_tm.bounds[1, 2])
    lift = float(np.clip(d.lift_mm, 0.0, max(room_up, 0.0)))
    if lift > 0:
        z += lift
        wing_tm = se._to_trimesh(_wing(d, x_le, z))
    info.update(z_chord_mm=z, lift_used_mm=lift)

    # -- the side struts: out of the wing's tips (their aerofoil faces), swept to the body ---------------
    import wing_strut as ws
    # evo_patches W3: the tip section as built (its own chord, thickness, camber, height and LE)
    _tdx, _tdz, _tc, _tt = span_shape(d, hs)
    sec = section_at(d, hs)
    face_xz = np.c_[x_le + float(_tdx) + sec[:, 0], z + float(_tdz) + sec[:, 1]]
    face_pt = np.array([x_le + float(_tdx) + 0.5 * float(_tc), hs, z + float(_tdz)])
    Mbody = se._to_manifold(body)
    half = se._box(-1e3, 1e3, 0.0, 1e3, -1e3, 1e3)

    def trimmed(M):
        pcs = sorted(((M - Mbody) ^ half).decompose(), key=lambda p: -p.volume())
        return pcs[0] if pcs else None

    # T9.6 against its own support: the wing away from the joint (5.5 mm 3-D from tip contact) keeps 5 mm from it.
    import trimesh as _tm
    Pw_all, _ = _tm.sample.sample_surface_even(wing_tm, 2500, seed=3)
    Pw_dense, _ = _tm.sample.sample_surface_even(wing_tm, 8000, seed=3)   # as the final gate (measure)
    # Intersect against the actual wing solid inside y <= hs - 0.5 (not its giant AABB, which formed a
    # 15 mm solid wall under dihedral/upturned tips and falsely rejected tip struts on OL3/OL5/OS4/OL1).
    span_solid = se._to_manifold(wing_tm) ^ se._box(-1e3, 1e3, -1.0, hs - 0.5, -1e3, 1e3)
    g = dataclasses.asdict(sp)
    root0 = float(np.clip(g.pop("root", 1.0), ROOT_MIN, 1.0))

    # Pre-sample candidate landing points on the legal rear body (top deck, upper shoulder, and outer side
    # behind Ref B and clear of T7.9/wheels) for multi-target fallback on narrow/curved organic tails.
    whole_body = ws.whole(body)
    extra_feet = []
    try:
        cand_pts, cand_tri = _tm.sample.sample_surface_even(body, 2000, seed=7)
        cand_n = body.face_normals[cand_tri]
        ok_x = (cand_pts[:, 0] >= ref_b + 2.0) & (cand_pts[:, 0] <= min(ref_b + cc.REAR_OVERHANG_MAX - 2.0, x_aft_max - 1.5))
        ok_y = (cand_pts[:, 1] >= CENTRE_CLEAR_MM + 1.5) & (cand_pts[:, 1] <= HALF_WIDTH_MAX_MM - 2.0)
        ok_z = (cand_pts[:, 2] >= cc.TRACK_CLEAR_MIN + 2.0) & (cand_pts[:, 2] <= float(face_pt[2]) - 4.0)
        ok_n = (cand_n[:, 1] >= -0.2) & (cand_n[:, 2] >= -0.3)
        m_c = ok_x & ok_y & ok_z & ok_n
        if m_c.any():
            cp, cn = cand_pts[m_c], cand_n[m_c]
            # Filter out T7.9 forbidden zones
            zv_c = ez.t79_zones(cp[:, 0], cp[:, 1], cp[:, 2], W_mm, x_front_mm)
            keep_c = zv_c < -1.0
            cp, cn = cp[keep_c], cn[keep_c]
            if len(cp):
                # Pick diverse targets: highest deck near tip x, widest outer side, lower side, aft side
                x_mid = float(face_pt[0])
                scores = [
                    np.abs(cp[:, 0] - x_mid) - 2.0 * cp[:, 1] - 0.5 * cp[:, 2],   # outboard shoulder near wing x
                    np.abs(cp[:, 0] - x_mid) - 2.0 * cp[:, 2],                    # high deck near wing x
                    np.abs(cp[:, 0] - x_mid) - 2.0 * cp[:, 1] + 0.5 * cp[:, 2],   # lower outer side near wing x
                    -cp[:, 0] - 1.5 * cp[:, 1],                                   # aft outboard side
                    cp[:, 0] - 1.5 * cp[:, 1],                                    # forward outboard side (behind Ref B)
                ]
                seen_idx = set()
                for sc in scores:
                    idx = int(np.argmin(sc))
                    if idx not in seen_idx:
                        seen_idx.add(idx)
                        extra_feet.append((cp[idx], cn[idx]))
    except Exception:  # noqa: BLE001
        extra_feet = []

    def attempt(root):
        """One support leaving at `root` (share of the half span): (manifold or None, info, joint y)."""
        if root >= 1.0 - 1e-6:                            # through the tip's aerofoil face, out and down (as before)
            tip_pts = Pw_all[Pw_all[:, 1] >= hs - 1.5]
            if len(tip_pts):
                Pw = Pw_all[cKDTree(tip_pts).query(Pw_all)[0] > cc.CLEAR_AIR + 0.5]
            else:
                Pw = Pw_all[Pw_all[:, 1] < hs - cc.CLEAR_AIR - 0.5]
            fxz, fpt, n_out, fv, around, y_j = face_xz, face_pt, np.array([0.0, 1.0, 0.0]), None, True, hs
            check_span = True
        else:                                             # a pylon: its footprint under the wing at y_s, straight down
            w = max(float(g["thick_mm"]), cc.BUILD_WALL_MM)
            y_s = float(np.clip(root * hs, CENTRE_CLEAR_MM + 0.5 * w + 0.5, hs - 0.5 * w - 0.5))
            # T9.5.1: the wing's own pylon does not break its span (owner 2026-11-29; was refused here under the
            # strict reading, evo_patches W4)
            _pdx, _pdz, _pc, _pt = span_shape(d, y_s)          # evo_patches W3: the section above the pylon
            xa, xb = x_le + float(_pdx) + 0.2 * float(_pc), x_le + float(_pdx) + 0.8 * float(_pc)
            fxz = np.array([[xa, y_s - 0.5 * w], [xb, y_s - 0.5 * w], [xb, y_s + 0.5 * w], [xa, y_s + 0.5 * w]])
            fpt, n_out, fv, around, y_j = np.array([x_le + float(_pdx) + 0.5 * float(_pc), y_s, z + float(_pdz)]), np.array([0.0, 0.0, -1.0]), np.array([0.0, 1.0, 0.0]), False, y_s
            Pw = Pw_all[np.abs(Pw_all[:, 1] - y_s) > 0.5 * w + cc.CLEAR_AIR + 0.5]
            check_span = False

        why = {}                                          # evo_patches W9: why each strut tried was refused

        def no(k):
            why[k] = why.get(k, 0) + 1
            return False

        def accept(M):
            if check_span and (M ^ span_solid).volume() > 1e-3:   # a tip strut: not back into the wing's own span
                return no("back_into_span")
            T = trimmed(M)
            if T is None:
                return no("nothing_outside_body")
            t = wl.to_trimesh(T)
            b = t.bounds
            if check_span:
                # a tip strut: T9.6 as the final gate and the referee measure it (the wing outside 5.45 mm of where this
                # strut touches it keeps 5 mm, on 8000 points); the fixed ball round the tip let OS2 / OS9 through here
                # and fail the gate after (4.84 / 4.96 mm, geo_fix10)
                S = np.vstack([t.vertices, t.sample(int(min(20000, max(3000, t.area * 4))), seed=17)])
                sdw = _tm.proximity.signed_distance(wing_tm, S)
                C = S[sdw > -0.5]
                q = Pw_dense[cKDTree(C).query(Pw_dense)[0] > cc.CLEAR_AIR + 0.45] if len(C) else Pw_dense
                if len(q) and _tm.proximity.closest_point(t, q)[1].min() < cc.CLEAR_AIR + 0.05:
                    return no("T9.6_clear_of_own_wing")
            elif len(Pw) and _tm.proximity.closest_point(t, Pw)[1].min() < cc.CLEAR_AIR + 0.05:
                return no("T9.6_clear_of_own_wing")
            for k, ok in (("T9.4.1_ahead_of_ref_B", b[0, 0] >= ref_b + MARGIN_MM),
                          ("T9.4.2_overhang_or_body_back", b[1, 0] <= min(ref_b + cc.REAR_OVERHANG_MAX - MARGIN_MM, x_aft_max)),
                          ("T3.4_width", b[1, 1] <= HALF_WIDTH_MAX_MM - MARGIN_MM),
                          ("centre_clear", b[0, 1] >= CENTRE_CLEAR_MM),
                          ("T9.4.3_height", b[1, 2] <= cc.REAR_Z_MAX - MARGIN_MM),
                          ("T7.9_or_wheel", _clear(t, wheel_rear, W_mm, x_front_mm))):
                if not ok:
                    return no(k)
            return True
        M, sinfo = ws.design(fxz, fpt, n_out, whole_body, np.array([0.0, 0.0, -1.0]), g,
                             reach_mm=FOOT_REACH_MM, accept=accept, wall_mm=cc.BUILD_WALL_MM, go_around=around,
                             face_v=fv, extra_feet=extra_feet if check_span else ())
        sinfo = dict(sinfo, refused_by=dict(why))
        return M, sinfo, y_j

    sup, placed, tried = None, [], []
    roots = [1.0] if TIP_ONLY else [root0] + [r for r in ROOT_FALLBACK if abs(r - root0) > 1e-6]
    for root in roots:
        M, sinfo, y_j = attempt(root)
        tried.append(round(root, 2))
        info.setdefault("attempts", []).append(dict(root=round(root, 2), **{k: v for k, v in sinfo.items()
                                                                           if k in ("refused", "refused_by", "too_weak",
                                                                                    "folds", "in_target", "leaned_back",
                                                                                    "stress_mpa")}))   # evo_patches W9
        if M is not None:
            sup = wl.to_trimesh(trimmed(M), written_closed=True)   # the strut that is kept: closed as written
            placed = [dict(y_mm=round(y_j, 2), width_mm=0.0, plate_mm=cc.BUILD_WALL_MM, root=round(root, 2), **sinfo)]
            break
    info["roots_tried"] = tried
    if not placed:
        info["supports_not_placed"] = sinfo
    info["struts"] = placed
    info["supported"] = bool(placed)
    gates = measure(d, wing_tm, sup, body, others, fwd, ref_b, wheel_rear, x_front_mm, W_mm, placed)
    out = {"gates": gates, "info": info, "plugs": []}
    q = wing_tm.copy(); q.apply_scale(1e-3); out["wing"] = q
    out["struts"] = []
    if sup is not None:
        q = sup.copy(); q.apply_scale(1e-3); out["struts"].append(q)
    return out


def ws_allow():
    import wing_strut as ws
    return ws.ALLOW_MPA


def _clear(m, wheel_rear, W_mm, x_front_mm) -> bool:
    """A support (mm) out of T7.9's zones and clear of the rear wheel."""
    import exact_zones as ez
    P = m.sample(2000, seed=1)
    if (ez.t79_zones(P[:, 0], np.abs(P[:, 1]), P[:, 2], W_mm, x_front_mm) > -MARGIN_MM).any():
        return False
    xa, y_in, R, wdt = wheel_rear
    inside_y = (P[:, 1] > y_in - WHEEL_CLEAR_MM) & (P[:, 1] < y_in + wdt + WHEEL_CLEAR_MM)
    return not (inside_y & (np.hypot(P[:, 0] - xa, P[:, 2] - R) < R + WHEEL_CLEAR_MM)).any()


def measure(d, wing, sup, body, others, fwd, ref_b, wheel_rear, x_front_mm, W_mm, placed) -> dict:
    import trimesh
    import exact_zones as ez
    g = {}
    b = wing.bounds
    allb = trimesh.util.concatenate([wing, sup]).bounds if sup is not None else b
    g["T9.4.1_rw_behind_ref_B"] = float(allb[0, 0]) - ref_b
    g["T9.4.2_rw_overhang"] = cc.REAR_OVERHANG_MAX - (float(allb[1, 0]) - ref_b)
    g["T9.4.3_rw_height"] = cc.REAR_Z_MAX - float(allb[1, 2])
    g["T3.4_rw_width"] = HALF_WIDTH_MAX_MM - float(allb[1, 1])
    g["T3.7_rw_clearance"] = float(allb[0, 2]) - 1.5
    # evo_patches W5: per section (a bent or swept wing's bounding box says nothing); T9.5.1 as the owner reads it
    ys = stations(d)
    secs = [section_at(d, y) for y in ys]
    sh = [span_shape(d, y) for y in ys]
    chords = [float(P[:, 0].max() - P[:, 0].min()) for P in secs]
    thick = [_thickness_of(P) for P in secs]
    tops = [float(dz) + float(P[:, 1].max()) for P, (_dx, dz, _c, _t) in zip(secs, sh)]
    unbroken = 2.0 * (float(b[1, 1]) - 0.35)              # T9.5.1: its own pylons do not break it (owner 2026-11-29)
    unbroken -= 0.3                                      # the referee measured 0.2 mm less on a pylon (test, 2026-11-28)
    g["T9.5.1_rw_span"] = unbroken - cc.REAR_SPAN_MIN
    g["T9.5.2_rw_chord_min"] = min(chords) - cc.REAR_CHORD_MIN
    g["T9.5.2_rw_chord_max"] = cc.REAR_CHORD_MAX - max(chords)
    g["T9.5.3_rw_thick_min"] = min(thick) - cc.WING_THICK_MIN
    g["T9.5.3_rw_thick_max"] = cc.WING_THICK_MAX - max(thick)
    g["T9.5.4_rw_height_deviation"] = 15.0 - (max(tops) - min(tops))
    # denser than the referee's 3000 random points (OS2 passed at 2500 and read 4.84 mm at the referee, geo_fix8)
    pts, _ = trimesh.sample.sample_surface_even(wing, 8000, seed=3)
    from scipy.spatial import cKDTree as _KD
    # T9.6 exactly as the referee measures it (legality._visibility_checks): the body and every other part against
    # the WHOLE wing; the wing's own supports against the wing outside 5.5 mm (3-D) of where they touch it (their
    # surface within 0.5 mm of the wing: legality.support_contact_points), here 5.45 mm. Before: a 5 mm band in y
    # (then a 5.4 mm ball round the tip face) also measured wing the referee exempts, failing the team car against
    # its own strut (engine 4.94 mm, referee 5.10, geo_fix2 / geo_fix4), and exempted the tip against the body,
    # which the referee does not.
    gaps = [float(np.concatenate([trimesh.proximity.closest_point(m, pts[i:i + 256])[1]
                                  for i in range(0, len(pts), 256)]).min()) for m in [body] + others]
    if sup is not None:
        S = np.vstack([sup.vertices, sup.sample(int(min(40000, max(4000, sup.area * 4))), seed=17)])
        sdw = np.concatenate([trimesh.proximity.signed_distance(wing, S[i:i + 2048]) for i in range(0, len(S), 2048)])
        C = S[sdw > -0.5]
        qs = pts[_KD(C).query(pts)[0] > cc.CLEAR_AIR + 0.45] if len(C) else pts
        if len(qs):
            gaps.append(float(np.concatenate([trimesh.proximity.closest_point(sup, qs[i:i + 256])[1]
                                              for i in range(0, len(qs), 256)]).min()))
    g["T9.6_rw_clear_air"] = min(gaps + [float(pts[:, 2].min())]) - cc.CLEAR_AIR
    g["T9.7_rw_seen_from_front"] = float(b[0, 2]) - _front_view_top(wing, fwd)
    Pw = wing.sample(3000, seed=1)
    zw = ez.t79_zones(Pw[:, 0], np.abs(Pw[:, 1]), Pw[:, 2], W_mm, x_front_mm)
    g["rw_T7.9_zones"] = -float(zw.max()) if (zw > 0).any() else 1.0
    g["rw_supported"] = 1.0 if placed else -1.0
    if sup is not None:
        P = sup.sample(4000, seed=1)
        g["team_rw_no_centre_strut"] = float(np.abs(sup.vertices[:, 1]).min()) - (CENTRE_CLEAR_MM - 0.05)
        xa, y_in, R, wdt = wheel_rear
        r = np.hypot(P[:, 0] - xa, P[:, 2] - R)
        inside_y = (P[:, 1] > y_in - WHEEL_CLEAR_MM) & (P[:, 1] < y_in + wdt + WHEEL_CLEAR_MM)
        g["rw_support_wheel_clear"] = float(np.where(inside_y, r - (R + WHEEL_CLEAR_MM), 99.0).min())
        zv = ez.t79_zones(P[:, 0], np.abs(P[:, 1]), P[:, 2], W_mm, x_front_mm)
        g["rw_support_T7.9_zones"] = -float(zv.max()) if (zv > 0).any() else 1.0
        g["rw_support_abs_stress"] = ws_allow() - max(p.get("stress_mpa", 0.0) for p in placed)
    return g
