"""Whole-car genomes for evolution + adjoint (carhybrid/EVOLUTION.md). Two body representations, compared head to
head (owner 2026-11-28: "try both and see which one turns out better"):

  surfaces  the millable-surface body: freeform.Freeform's top(x, |y|), bottom(x, |y|) and side(x, z) control grids
            (24 x 9 x 12) as ABSOLUTE numbers (mm) - no fixed team seed, no +-6 mm box. Exactly the bodies a ball
            mill working from the top, the bottom and the sides can cut; no closed tunnels, no internal voids.
  levelset  a 3-D level-set body: a cubic B-spline field on one fixed lattice (4 mm, car_box below) for every car, so
            any two genomes cross over node by node. Any topology the field draws; the milling closes what the ball
            cannot reach, as for any body.

A genome is a dict (JSON): {"id", "kind", "genes" (the 12 layout numbers in [0, 1]), "wing" (rear-wing / strut
numbers by layout_params name, or {}), "body" (Freeform.as_dict or LevelSetBody.as_dict), optional "nose_material" (four normalized spatial controls) and "nose_version" (default 2), "op", "parents"}.

Organic seeds (seed()): implicit bodies drawn at random in the car's own frame for its layout - streamlined bodies,
chains of ellipsoids, a fuselage with pods, CPPN-shaped fields - converted to either representation. The team's own
body is one more seed (the incumbent). No seed is a parametric family of the final car: each is only a start that
mutation, crossover and the adjoint reshape freely.

The rules are part of every genome, not a filter: project() moves a body to the nearest one that meets every rule
row its representation can meet (surfaces: HiGHS QP on carhybrid/constraints.py's rows, sharp rows left to the
masks; levelset: the B-spline coefficients pushed until required solid is inside and rule air outside, enclosed
voids filled). The builder's masks and referee remain the final word on every car.
"""
from __future__ import annotations

import copy, json, sys, time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
KINDS = ("surfaces", "levelset")
SURF_GRID = (24, 9, 12)                       # the Freeform control grid (nu along, nv across, nw up)
LS_ORIGIN, LS_H, LS_SHAPE = (-12.0, -4.0, -8.0), 4.0, (76, 12, 19)   # x -12..288, |y| -4..40, z -8..64 mm
MASK_MM = 2.0                                 # the rule masks the projection uses (the builder's own 1 mm masks stay final)
AIR_M, SOLID_M = 0.6, 0.6                     # projection margins (mm) for the level set


def builder(evo=None):
    evo = Path(evo or ROOT).resolve()
    if str(evo) not in sys.path:
        sys.path.insert(0, str(evo))
    import repo_paths  # noqa: F401
    repo_paths.add()
    sys.path.insert(0, str(HERE))
    return evo


def decode(genes, evo=None):
    builder(evo)
    import layout_genes as LG
    return LG.decode(np.asarray(genes, float))


def nose_material_of(g, evo=None):
    """Validate and decode a genome's optional spatial material controls."""
    builder(evo)
    version = int(g.get("nose_version", 2))
    if version not in (1, 2):
        raise ValueError(f"unsupported nose plan version: {version}")
    if "nose_material" not in g:
        return None, version
    if version != 2:
        raise ValueError("spatial nose material genes require plan version 2; "
                         "refusing to drop them from the genome")
    import nose_material_genes as NMG
    return NMG.decode(g["nose_material"]), version


def frame(d):
    """(x_tip, x_rear) of a decoded layout: the nose tip and the rear face (the seed's own frame)."""
    f = d["freeform"]
    return float(f["x_tip_mm"]), float(f["x_rear_mm"])


# ------------------------------------------------------------------ organic implicit bodies (mm, negative inside)
def _spline(rng, n, lo, hi, smooth=True):
    """A random smooth function on [0, 1] (n knots in [lo, hi], cubic through them)."""
    from scipy.interpolate import CubicSpline
    k = rng.uniform(lo, hi, n)
    xs = np.linspace(0, 1, n)
    cs = CubicSpline(xs, k, bc_type="natural")
    return lambda t: np.clip(cs(np.clip(t, 0, 1)), min(lo, hi), max(lo, hi))


def _smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0, 1)
    return b * (1 - h) + a * h - k * h * (1 - h)


def _envelope(d):
    """Where any body may be at all (the block: |y| <= 32.5 between the wheels, 28 elsewhere; z 2..52)."""
    x_tip, x_rear = frame(d)
    xf, xr = d["x_front"], d["x_front"] + d["W"]

    def env(X, Y, Z):
        ymax = np.where((X > xf + 10) & (X < xr - 10), 32.0, 27.5)
        return np.maximum.reduce([np.abs(Y) - ymax, 2.0 - Z, Z - 52.0, x_tip - X, X - x_rear])
    return env


def gen_streamline(rng, d):
    """A streamlined body: superelliptic sections, centre height, half-width, half-height and squareness each a
    random smooth function along the car, tapered to the nose tip and the tail."""
    x_tip, x_rear = frame(d)
    L = x_rear - x_tip
    zc, w, hh, p = _spline(rng, 6, 12, 28), _spline(rng, 7, 8, 30), _spline(rng, 7, 5, 18), _spline(rng, 5, 1.7, 4.0)
    nose = rng.uniform(0.08, 0.25)

    def f(X, Y, Z):
        t = (X - x_tip) / L
        taper = np.clip(t / nose, 0.15, 1.0) ** 0.6
        W_, H_ = w(t) * taper, hh(t) * taper
        P_ = p(t)
        r = ((np.abs(Y) / W_) ** P_ + (np.abs(Z - zc(t)) / H_) ** P_) ** (1 / P_)
        return (r - 1.0) * np.minimum(W_, H_)
    return f


def gen_blobs(rng, d):
    """A chain of 7-14 ellipsoids along the car (mirrored), joined by a smooth minimum, over a thin spine."""
    x_tip, x_rear = frame(d)
    n = int(rng.integers(7, 15))
    cx = np.sort(rng.uniform(x_tip + 8, x_rear - 6, n))
    cy, cz = rng.uniform(0, 22, n), rng.uniform(8, 32, n)
    rx, ry, rz = rng.uniform(10, 40, n), rng.uniform(5, 20, n), rng.uniform(5, 16, n)
    spine = gen_streamline(np.random.default_rng(rng.integers(1 << 30)), d)

    def f(X, Y, Z):
        out = spine(X, Y, Z) + 4.0                          # a thinner spine keeps the chain one piece
        for i in range(n):
            r = np.sqrt(((X - cx[i]) / rx[i]) ** 2 + ((np.abs(Y) - cy[i]) / ry[i]) ** 2 + ((Z - cz[i]) / rz[i]) ** 2)
            out = _smin(out, (r - 1) * min(rx[i], ry[i], rz[i]), 4.0)
        return out
    return f


def gen_pods(rng, d):
    """A fuselage with two side pods between (or across) the wheels, each its own streamlined body."""
    fus = gen_streamline(rng, d)
    x_tip, x_rear = frame(d)
    xa = rng.uniform(d["x_front"] - 10, d["x_front"] + 30)
    xb = rng.uniform(d["x_front"] + d["W"] - 40, x_rear - 5)
    yc, zc = rng.uniform(12, 24), rng.uniform(8, 22)
    w, hh = rng.uniform(5, 12), rng.uniform(5, 12)

    def f(X, Y, Z):
        t = np.clip((X - xa) / max(xb - xa, 1), 0, 1)
        prof = np.sin(np.pi * np.clip(t, 0.02, 0.98)) ** 0.5
        pod = (np.sqrt(((np.abs(Y) - yc) / (w * prof)) ** 2 + ((Z - zc) / (hh * prof)) ** 2) - 1) * min(w, hh) * prof
        pod = np.maximum(pod, np.maximum(xa - X, X - xb))
        return _smin(fus(X, Y, Z) + 3.0, pod, 3.0)
    return f


def gen_cppn(rng, d):
    """A streamlined envelope reshaped by a random CPPN (sin / gauss / tanh of the coordinates): organic lumps,
    waists and grooves that no parametric family draws."""
    env = gen_streamline(rng, d)
    x_tip, x_rear = frame(d)
    acts = [np.sin, lambda v: np.exp(-v * v), np.tanh]
    W1 = rng.normal(0, 2.5, (8, 3)); b1 = rng.normal(0, 1, 8)
    W2 = rng.normal(0, 1.0, (4, 8)); b2 = rng.normal(0, 0.5, 4)
    a1 = [acts[i] for i in rng.integers(0, 3, 8)]; a2 = [acts[i] for i in rng.integers(0, 3, 4)]
    w3 = rng.normal(0, 1, 4)
    amp = rng.uniform(3, 8)

    def f(X, Y, Z):
        q = np.stack([(X - x_tip) / (x_rear - x_tip), np.abs(Y) / 30.0, Z / 40.0], -1)
        h1 = np.stack([a1[i](q @ W1[i] + b1[i]) for i in range(8)], -1)
        h2 = np.stack([a2[i](h1 @ W2[i] + b2[i]) for i in range(4)], -1)
        return env(X, Y, Z) - amp * np.tanh(h2 @ w3)
    return f


def gen_thin_nose_dart(rng, d):
    """Slim tapered dart nose + low narrow forward body: narrow width (8.5-10.5 mm at Ref A) and low crown
    (19.5-21.5 mm at Ref A) tapering smoothly forward to a sharp dart tip, with slim sculpted mid-body."""
    x_tip, x_rear = frame(d)
    L = x_rear - x_tip
    ref_a = d["x_front"] - 16.0
    t_ref = np.clip((ref_a - x_tip) / L, 0.05, 0.35)
    hw_ref = rng.uniform(8.8, 10.6)
    z_top_ref = rng.uniform(19.8, 21.8)
    zc_ref = 0.5 * (4.0 + z_top_ref)
    hh_ref = 0.5 * (z_top_ref - 4.0)
    mid_w = rng.uniform(18.0, 27.0)
    rear_w = rng.uniform(14.5, 19.0)
    rear_hh = rng.uniform(11.0, 14.5)

    def f(X, Y, Z):
        t = np.clip((X - x_tip) / L, 0.0, 1.0)
        # Sharp dart nose ahead of Ref A, smoothly flaring into mid-body and pinching before rear wheels
        s_front = np.clip(t / max(t_ref, 1e-3), 0.0, 1.0)
        w_nose = hw_ref * (0.28 + 0.72 * (s_front ** 0.72))
        h_nose = hh_ref * (0.35 + 0.65 * (s_front ** 0.75))
        s_aft = np.clip((t - t_ref) / max(1.0 - t_ref, 1e-3), 0.0, 1.0)
        pinch = 1.0 - 0.35 * np.exp(-((s_aft - 0.68) / 0.16) ** 2)
        bell = np.sin(np.pi * np.clip(s_aft * 1.15, 0.0, 1.0)) ** 0.85
        W_ = np.where(t <= t_ref, w_nose, (hw_ref + (mid_w - hw_ref) * bell) * pinch * (1.0 - 0.18 * s_aft) + rear_w * (s_aft ** 2.2) * 0.25)
        H_ = np.where(t <= t_ref, h_nose, hh_ref + (rear_hh - hh_ref) * (s_aft ** 1.3))
        zc = zc_ref + 9.0 * (s_aft ** 1.5)
        p = 2.1 + 0.6 * bell
        r = ((np.abs(Y) / np.maximum(W_, 1.5)) ** p + (np.abs(Z - zc) / np.maximum(H_, 1.5)) ** p) ** (1.0 / p)
        return (r - 1.0) * np.minimum(W_, H_)
    return f


def _gen_sidepod_channel(rng, d, mode="straight"):
    """Team-style flat-deck sidepod (between front and rear wheels, |y| up to ~27-28.5 mm, z up to ~25-27 mm)
    that is hollow from the bottom with a carved aerodynamic flow channel:
      - straight: longitudinal front-to-back channel under each sidepod
      - outwash:  inside-to-outside catamaran channel curving from inner hull out ahead of rear wheel
      - inwash:   outside-to-inside scoop curving from outer leading edge into rear waist
    """
    base = gen_thin_nose_dart(rng, d)
    xf, xr = d["x_front"], d["x_front"] + d["W"]
    xa = rng.uniform(xf + 16.0, xf + 24.0)
    xb = rng.uniform(xr - 24.0, xr - 16.0)
    pod_outer = rng.uniform(25.5, 28.5)
    pod_inner = 7.5
    z_bot = rng.uniform(3.2, 4.2)
    z_top = rng.uniform(24.2, 26.8)
    z_mid = 0.5 * (z_bot + z_top)
    hh_pod = 0.5 * (z_top - z_bot)
    hw_pod = 0.5 * (pod_outer - pod_inner)
    ym_pod = 0.5 * (pod_outer + pod_inner)
    z_arch = rng.uniform(13.0, 17.0)

    if mode == "straight":
        yc0 = yc1 = rng.uniform(16.5, 20.0)
        cw = rng.uniform(4.5, 6.2)
        x_c0, x_c1 = xa - 4.0, xb + 4.0
    elif mode == "outwash":
        yc0 = rng.uniform(7.5, 10.5)
        yc1 = rng.uniform(21.5, 25.5)
        cw = rng.uniform(4.2, 5.8)
        x_c0, x_c1 = xa - 4.0, xb + 2.0
    else:  # inwash
        yc0 = rng.uniform(19.5, 23.5)
        yc1 = rng.uniform(9.5, 13.0)
        cw = rng.uniform(4.2, 5.8)
        x_c0, x_c1 = xa - 8.0, xb + 6.0

    def f(X, Y, Z):
        # Team-style sidepod envelope: steep flat-sided block tapering cleanly at front/rear edges
        end_tap = np.minimum(1.0, np.minimum((X - xa) / 10.0, (xb - X) / 10.0))
        w_eff = hw_pod * np.clip(0.35 + 0.65 * np.maximum(end_tap, 0.0), 0.25, 1.0)
        pod_r = ((np.abs(np.abs(Y) - ym_pod) / np.maximum(w_eff, 1.5)) ** 3.6 + (np.abs(Z - z_mid) / hh_pod) ** 3.2) ** (1.0 / 3.4)
        pod = (pod_r - 1.0) * min(hw_pod, hh_pod)
        pod = np.maximum(pod, np.maximum(xa - X, X - xb))
        hull = _smin(base(X, Y, Z), pod, 3.0)
        # Carve hollow-bottom channel strictly open from the track (no floor cut wall) along y_c(x)
        tc = np.clip((X - x_c0) / max(x_c1 - x_c0, 1.0), 0.0, 1.0)
        yc = yc0 + (yc1 - yc0) * (tc ** 1.05)
        # Keep arch higher through middle of pod, smoothly tapering down before exiting behind/ahead
        arch_z = z_arch - 2.5 * ((2.0 * tc - 1.0) ** 2)
        chan = np.maximum.reduce([np.abs(np.abs(Y) - yc) - cw, Z - arch_z, x_c0 - X, X - x_c1])
        if mode == "outwash":
            # Blend from central catamaran intake behind the front axle into the two outwash channels
            cat_in = np.maximum.reduce([np.abs(Y) - (yc0 + 2.0), Z - (z_arch - 2.5), (xa - 6.0) - X, X - (xa + 12.0)])
            chan = np.minimum(chan, cat_in)
        return -_smin(-hull, chan, 1.8)
    return f


def gen_sidepod_channel_straight(rng, d):
    return _gen_sidepod_channel(rng, d, "straight")


def gen_sidepod_channel_outwash(rng, d):
    return _gen_sidepod_channel(rng, d, "outwash")


def gen_sidepod_channel_inwash(rng, d):
    return _gen_sidepod_channel(rng, d, "inwash")


def gen_minimal_halo(rng, d):
    """Minimalist shrink-wrapped 'essentials-only' fuselage: very small compact nose (not a long cone, sized cleanly
    to carry the front wing and Ref A joint), ultra-slim central spine, and a softly blended ('baked in') halo pocket
    and canister shroud with smooth rear-wing mounting shoulders."""
    x_tip, x_rear = frame(d)
    ref_a = d["x_front"] - 16.0
    xf, xr = d["x_front"], d["x_front"] + d["W"]
    xh0 = ref_a + d["d_halo"]
    xh1 = xh0 + 50.0
    # Compact blunt/oval stub nose just ahead of Ref A (around 22-32 mm overhang, sized for FW & joint)
    nose_len = rng.uniform(22.0, 32.0)
    x_nose = max(x_tip + 2.0, ref_a - nose_len)
    hw_nose = rng.uniform(6.5, 9.2)
    zc_nose = rng.uniform(12.0, 14.0)
    hh_nose = rng.uniform(5.2, 6.8)
    hw_spine = rng.uniform(9.5, 11.5)
    halo_w = rng.uniform(13.2, 14.8)

    def f(X, Y, Z):
        # 1. Small compact nose stub ahead of Ref A
        tn = np.clip((X - x_nose) / max((ref_a + 12.0) - x_nose, 1.0), 0.0, 1.0)
        ns_prof = (tn ** 0.35) * np.clip(1.0, 0.0, 1.0)
        nose = (np.sqrt(((Y) / np.maximum(hw_nose * ns_prof, 1.5)) ** 2 + ((Z - zc_nose) / np.maximum(hh_nose * ns_prof, 1.5)) ** 2) - 1.0) * min(hw_nose, hh_nose)
        nose = np.maximum(nose, x_nose - X)
        # 2. Minimal narrow spine / chassis beam carrying axles & canister
        ta = np.clip((X - ref_a) / max(x_rear - ref_a, 1.0), 0.0, 1.0)
        zc_sp = 12.5 + 14.0 * (ta ** 1.65)
        hh_sp = 8.2 + 5.8 * (ta ** 1.4)
        w_sp = hw_nose + (hw_spine - hw_nose) * np.clip(ta / 0.25, 0.0, 1.0) + 2.5 * (ta ** 2.2)
        sp_r = ((np.abs(Y) / w_sp) ** 2.4 + (np.abs(Z - zc_sp) / hh_sp) ** 2.2) ** (1.0 / 2.3)
        spine = np.maximum((sp_r - 1.0) * min(hw_spine, 8.2), ref_a - 4.0 - X)
        hull = _smin(nose, spine, 4.0)
        # 3. Softly blended / baked-in halo fairing wrapping the halo pocket and flowing smoothly into the rear shroud
        halo_cx = 0.5 * (xh0 + xh1)
        halo_rx = 0.5 * (xh1 - xh0) + 18.0
        th = np.clip((X - (halo_cx - halo_rx)) / (2.0 * halo_rx), 0.0, 1.0)
        h_prof = np.sin(np.pi * th) ** 0.55
        hw_h = np.maximum(halo_w * h_prof, 2.0)
        hh_h = np.maximum(9.0 * h_prof, 2.0)
        halo_f = (np.sqrt((Y / hw_h) ** 2 + ((Z - 18.5) / hh_h) ** 2) - 1.0) * 5.0
        halo_f = np.maximum(halo_f, np.maximum((halo_cx - halo_rx) - X, X - (halo_cx + halo_rx)))
        hull = _smin(hull, halo_f, 5.0)
        # 4. Softened ramp from halo trailing edge up to canister top deck (no sharp step behind halo)
        tr = np.clip((X - (xh1 - 10.0)) / max((xr + 18.0) - (xh1 - 10.0), 1.0), 0.0, 1.0)
        z_ramp = 23.0 + 13.0 * (tr * tr * (3.0 - 2.0 * tr))
        ramp = (np.sqrt((Y / 11.8) ** 2 + ((Z - z_ramp) / 9.5) ** 2) - 1.0) * 9.5
        ramp = np.maximum(ramp, np.maximum((xh1 - 12.0) - X, X - x_rear))
        return _smin(hull, ramp, 5.0)
    return f


def gen_catamaran_tunnels(rng, d):
    """True twin-hull catamaran body: slim nose branching into two outer pontoons (|y| = 14..21 mm) with a
    central underbody air tunnel along y = 0 behind Ref A while keeping upper halo/cargo roof deck intact."""
    base = gen_thin_nose_dart(rng, d)
    x_tip, x_rear = frame(d)
    xf, xr = d["x_front"], d["x_front"] + d["W"]
    y_hull = rng.uniform(13.5, 20.0)
    z_hull = rng.uniform(9.5, 13.5)
    w_hull = rng.uniform(6.0, 8.8)
    h_hull = rng.uniform(6.5, 9.0)
    tun_top = rng.uniform(9.5, 12.2)
    tun_hw = rng.uniform(5.5, 9.0)
    tx0 = rng.uniform(xf + 12.0, xf + 28.0)
    tx1 = rng.uniform(xr - 34.0, xr - 20.0)   # close catamaran arch ahead of rear axle saddle (P4 underside flush)

    def f(X, Y, Z):
        t_h = np.clip((X - (xf - 5.0)) / max((xr + 15.0) - (xf - 5.0), 1.0), 0.0, 1.0)
        prof = 0.55 + 0.45 * np.sin(np.pi * t_h)
        sponson = (np.sqrt(((np.abs(Y) - y_hull) / (w_hull * prof)) ** 2 + ((Z - z_hull) / h_hull) ** 2) - 1.0) * min(w_hull, h_hull)
        sponson = np.maximum(sponson, np.maximum((xf - 5.0) - X, X - (xr + 15.0)))
        cat = _smin(base(X, Y, Z), sponson, 3.0)
        # Central catamaran underbody tunnel from bottom up to tun_top (preserves T4.2 cargo deck above z=13.5 mm)
        tun = np.maximum.reduce([np.abs(Y) - tun_hw, Z - tun_top, tx0 - X, X - tx1])
        return np.maximum(cat, -tun + 1.5)
    return f


def gen_rearpods(rng, d):
    """Slim dart front fuselage transitioning into bold twin aerodynamic rear pods fairing into and past the rear wheels,
    naturally matched with rearward cargo placement."""
    base = gen_thin_nose_dart(rng, d)
    xf, xr = d["x_front"], d["x_front"] + d["W"]
    x_rear = frame(d)[1]
    xa = rng.uniform(xf + 0.34 * d["W"], xf + 0.48 * d["W"])
    xb = rng.uniform(xr - 10.0, xr - 2.0)
    yc = rng.uniform(17.5, 22.5)
    zc = rng.uniform(13.0, 17.5)
    pw = rng.uniform(8.0, 11.0)
    ph = rng.uniform(7.5, 10.0)
    ay = rng.uniform(11.5, 14.5)
    az = rng.uniform(21.0, 26.0)

    def f(X, Y, Z):
        t = np.clip((X - xa) / max(xb - xa, 1.0), 0.0, 1.0)
        # Bold tear-drop rear pod peaking ahead of the rear wheels + twin tail pods behind the rear wheels
        prof = (np.sin(np.pi * np.clip(t, 0.02, 0.98)) ** 0.38) * (0.45 + 0.55 * (t ** 0.4))
        pod = (np.sqrt(((np.abs(Y) - yc) / (pw * prof + 0.5)) ** 2 + ((Z - zc) / (ph * prof + 0.5)) ** 2) - 1.0) * min(pw, ph) * prof
        pod = np.maximum(pod, np.maximum(xa - X, X - xb))
        ta = np.clip((X - (xr + 14.0)) / max((x_rear - 4.0) - (xr + 14.0), 1.0), 0.0, 1.0)
        aprof = np.sin(np.pi * np.clip(ta, 0.02, 0.98)) ** 0.55
        aft = (np.sqrt(((np.abs(Y) - ay) / (5.5 * aprof + 0.5)) ** 2 + ((Z - az) / (6.5 * aprof + 0.5)) ** 2) - 1.0) * 5.5 * aprof
        aft = np.maximum(aft, np.maximum((xr + 14.0) - X, X - (x_rear - 4.0)))
        return _smin(_smin(base(X, Y, Z), pod, 4.0), aft, 3.0)
    return f


def gen_venturi_floor(rng, d):
    """Full-length ground-effect Venturi throat behind the front axle bounded by twin side skirts ramping to a rear diffuser."""
    base = gen_thin_nose_dart(rng, d)
    xf, xr = d["x_front"], d["x_front"] + d["W"]
    x_rear = frame(d)[1]
    y_sk = rng.uniform(12.5, 16.5)
    w_sk = rng.uniform(5.5, 8.0)
    z_sk = rng.uniform(9.5, 12.2)
    h_sk = rng.uniform(5.5, 7.5)
    hw = rng.uniform(5.2, 8.0)
    z_throat = rng.uniform(6.2, 8.0)
    z_diff = rng.uniform(8.8, 10.4)

    def f(X, Y, Z):
        t = np.clip((X - (xf + 8.0)) / max((x_rear - 10.0) - (xf + 8.0), 1.0), 0.0, 1.0)
        # Sealed Venturi side skirts / sponsons keeping the side walls solid around the central throat
        sk_prof = 0.65 + 0.35 * np.sin(np.pi * t)
        skirt = (np.sqrt(((np.abs(Y) - y_sk) / (w_sk * sk_prof)) ** 2 + ((Z - z_sk) / h_sk) ** 2) - 1.0) * min(w_sk, h_sk)
        skirt = np.maximum(skirt, np.maximum((xf + 8.0) - X, X - (x_rear - 10.0)))
        hull = _smin(base(X, Y, Z), skirt, 3.5)
        z_arch = z_throat + (z_diff - z_throat) * (t ** 1.6)
        vent = np.maximum.reduce([np.abs(Y) - hw, Z - z_arch, (xf + 10.0) - X, X - (x_rear - 14.0)])
        return np.maximum(hull, -vent + 1.0)
    return f


def gen_coke_bottle(rng, d):
    """Sleek F1 coke-bottle waist pinching sharply behind the mid-body cargo, flanked by tapered wheel shields."""
    x_tip, x_rear = frame(d)
    L = x_rear - x_tip
    ref_a = d["x_front"] - 16.0
    t_ref = np.clip((ref_a - x_tip) / L, 0.05, 0.35)
    hw_ref = rng.uniform(9.0, 10.8)
    z_top_ref = rng.uniform(20.0, 22.0)
    mid_w = rng.uniform(22.0, 29.0)
    waist_w = rng.uniform(11.5, 15.0)

    def f(X, Y, Z):
        t = np.clip((X - x_tip) / L, 0.0, 1.0)
        s_f = np.clip(t / max(t_ref, 1e-3), 0.0, 1.0)
        s_a = np.clip((t - t_ref) / max(1.0 - t_ref, 1e-3), 0.0, 1.0)
        W_mid = hw_ref + (mid_w - hw_ref) * np.exp(-((s_a - 0.35) / 0.22) ** 2)
        W_waist = W_mid * (1.0 - 0.45 * np.exp(-((s_a - 0.72) / 0.14) ** 2))
        W_ = np.where(t <= t_ref, hw_ref * (0.25 + 0.75 * (s_f ** 0.7)), np.maximum(waist_w, W_waist))
        zc = 12.5 + 10.5 * (s_a ** 1.35)
        hh = np.where(t <= t_ref, 0.5 * (z_top_ref - 4.0) * (0.35 + 0.65 * (s_f ** 0.75)), 9.5 + 4.5 * s_a)
        p = 2.2
        r = ((np.abs(Y) / np.maximum(W_, 1.5)) ** p + (np.abs(Z - zc) / np.maximum(hh, 1.5)) ** p) ** (1.0 / p)
        return (r - 1.0) * np.minimum(W_, hh)
    return f


def gen_blended_chine(rng, d):
    """Sharp aero chine / delta-planform body transitioning cleanly from a slim nose into wide outer chines."""
    x_tip, x_rear = frame(d)
    L = x_rear - x_tip
    ref_a = d["x_front"] - 16.0
    t_ref = np.clip((ref_a - x_tip) / L, 0.05, 0.35)
    hw_ref = rng.uniform(9.0, 11.0)
    z_top_ref = rng.uniform(20.0, 22.2)

    def f(X, Y, Z):
        t = np.clip((X - x_tip) / L, 0.0, 1.0)
        s_f = np.clip(t / max(t_ref, 1e-3), 0.0, 1.0)
        s_a = np.clip((t - t_ref) / max(1.0 - t_ref, 1e-3), 0.0, 1.0)
        chine_w = hw_ref + rng.uniform(14.0, 20.0) * (np.sin(np.pi * np.clip(s_a, 0.0, 1.0)) ** 0.75)
        W_ = np.where(t <= t_ref, hw_ref * (0.28 + 0.72 * (s_f ** 0.7)), chine_w)
        # Asymmetric cross-section: flat chine floor (slight pinch up at outer edge), domed spine
        zc = 11.5 + 11.0 * (s_a ** 1.4) - 2.0 * (np.abs(Y) / np.maximum(W_, 2.0))
        hh = np.where(t <= t_ref, 0.5 * (z_top_ref - 4.0) * (0.35 + 0.65 * (s_f ** 0.75)),
                      8.5 + 4.5 * s_a - 3.5 * (np.abs(Y) / np.maximum(W_, 2.0)))
        hh = np.maximum(hh, 3.0)
        r = ((np.abs(Y) / np.maximum(W_, 1.5)) ** 2.6 + (np.abs(Z - zc) / hh) ** 2.0) ** 0.5
        return (r - 1.0) * np.minimum(W_, hh)
    return f


def gen_team(rng, d):
    """The team car's own body (the layout's seed Freeform): the incumbent, as one seed among the organic ones."""
    import freeform as fr
    ff = fr.Freeform.from_dict(d["freeform"])
    return lambda X, Y, Z: fr.field(ff, X, Y, Z, ff.x_tip_mm, ff.x_rear_mm)


GENERATORS = {
    "streamline": gen_streamline,
    "thin_nose_dart": gen_thin_nose_dart,
    "minimal_halo": gen_minimal_halo,
    "sidepod_channel_straight": gen_sidepod_channel_straight,
    "sidepod_channel_outwash": gen_sidepod_channel_outwash,
    "sidepod_channel_inwash": gen_sidepod_channel_inwash,
    "catamaran_tunnels": gen_catamaran_tunnels,
    "rearpods": gen_rearpods,
    "venturi_floor": gen_venturi_floor,
    "coke_bottle": gen_coke_bottle,
    "blended_chine": gen_blended_chine,
    "pods": gen_pods,
    "cppn": gen_cppn,
    "blobs": gen_blobs,
    "team": gen_team,
}


# ------------------------------------------------------------------ an implicit body -> either representation
def to_surfaces(fn, d, dz=0.25):
    """The millable-surface body of an implicit one: at each top/bottom control column the highest and lowest point
    inside; at each side control row the widest |y| inside (an empty column: top 4 mm under bottom, as seed_nose)."""
    import freeform as fr
    x_tip, x_rear = frame(d)
    nu, nv, nw = SURF_GRID
    xs = np.linspace(x_tip, x_rear, nu)
    ys = np.linspace(0, fr.Y_MAX_MM, nv)
    zs = np.linspace(0, fr.Z_MAX_MM, nw)
    zz = np.arange(0, fr.Z_MAX_MM + dz, dz)
    yy = np.arange(0, fr.Y_MAX_MM + dz, dz)
    X, Y, Z = np.meshgrid(xs, ys, zz, indexing="ij")
    ins = fn(X, Y, Z) < 0
    top = np.where(ins.any(2), np.where(ins, Z, -1e9).max(2), np.nan)
    bot = np.where(ins.any(2), np.where(ins, Z, 1e9).min(2), np.nan)
    mid = np.nanmean(np.r_[top[np.isfinite(top)], [20.0]])
    empty = ~np.isfinite(top)
    top[empty], bot[empty] = mid - fr.EMPTY_MM, mid + fr.EMPTY_MM
    X2, Y2, Z2 = np.meshgrid(xs, yy, zs, indexing="ij")
    ins2 = fn(X2, Y2, Z2) < 0
    side = np.where(ins2.any(1), np.where(ins2, Y2, -1e9).max(1), 0.0)
    top, bot, side = (fr.coef_of(v) for v in (top, bot, side))       # samples -> coefficients (they interpolate)
    return fr.Freeform(nu=nu, nv=nv, nw=nw, top=tuple(top.ravel()), bottom=tuple(bot.ravel()), side=tuple(side.ravel()),
                       x_tip_mm=x_tip, x_rear_mm=x_rear, bspline=True)


def to_levelset(fn, d):
    import levelset_body as lsb
    x_tip, x_rear = frame(d)
    c = lsb.fit_coef(fn, LS_ORIGIN, LS_H, LS_SHAPE)
    return lsb.LevelSetBody.from_coef(LS_ORIGIN, LS_H, c, x_tip, x_rear)


def shape_params(evo=None):
    """The "shape" parameters (layout_params.json): the rear wing's shape and struts, the front wing's chord and
    supports, the wheel supports. {name: (lo, hi, catalogue value)}."""
    builder(evo)
    import layout_genes as LG
    return {q["name"]: (float(q["lo"]), float(q["hi"]), float(q["value"])) for q in LG.PARAMS if q.get("mode") == "shape"}


HUBCAP_ARCHETYPES = ("no_hubcap", "full_diameter", "small_boss", "dished_aero", "domed_spinner", "free_radius")
AIRFOIL_ARCHETYPES = ("0015", "0018", "0021", "0024", "0028", "0032", "free_00xx")
AERO_THIN_FW_SEEDS = (
    "thin_nose_dart",
    "minimal_halo",
    "sidepod_channel_straight",
    "sidepod_channel_outwash",
    "sidepod_channel_inwash",
    "catamaran_tunnels",
    "rearpods",
    "venturi_floor",
    "coke_bottle",
    "blended_chine",
)


def seed_hubcap(rng, archetype=None, prefix="sup_hubcap"):
    """Diverse wheel hubcap seed archetypes (front 'sup_hubcap' or rear 'sup_rear_hubcap'; owner 2026-12-18):
      - no_hubcap:      open bare wheel (r = 0.0)
      - full_diameter:  full wheel diameter (11.9-12.2 mm, tiny rim & T3.7 clearance), flush aero cover
      - small_boss:     compact center-hub cap (3.8-6.8 mm)
      - dished_aero:    recessed concave aero dish (9.5-12.1 mm)
      - domed_spinner:  organic convex aero dome/spinner (8.5-12.1 mm)
    """
    archetypes = HUBCAP_ARCHETYPES
    idx = int(rng.integers(len(archetypes))) if hasattr(rng, "integers") else rng.randrange(len(archetypes))
    kind = archetype or archetypes[idx]
    if kind == "free_radius":
        return {f"{prefix}_r": round(float(rng.uniform(2.8, 12.2)), 4),
                f"{prefix}_recess": round(float(rng.uniform(0.0, 2.5)), 4),
                f"{prefix}_dome": round(float(rng.uniform(-1.5, 1.5)), 4),
                f"{prefix}_edge_r": round(float(rng.uniform(0.0, 2.5)), 4),
                f"{prefix}_p": round(float(rng.uniform(1.2, 4.0)), 4)}
    if kind == "no_hubcap":
        return {f"{prefix}_r": 0.0, f"{prefix}_recess": 0.0, f"{prefix}_dome": 0.0,
                f"{prefix}_edge_r": 0.0, f"{prefix}_p": 2.0}
    if kind == "full_diameter":
        return {f"{prefix}_r": round(float(rng.uniform(11.9, 12.2)), 4),
                f"{prefix}_recess": round(float(rng.uniform(0.0, 0.3)), 4),
                f"{prefix}_dome": round(float(rng.uniform(0.0, 0.4)), 4),
                f"{prefix}_edge_r": round(float(rng.uniform(0.0, 0.8)), 4),
                f"{prefix}_p": round(float(rng.uniform(2.0, 3.8)), 4)}
    if kind == "small_boss":
        return {f"{prefix}_r": round(float(rng.uniform(3.8, 6.8)), 4),
                f"{prefix}_recess": round(float(rng.uniform(0.0, 1.0)), 4),
                f"{prefix}_dome": round(float(rng.uniform(-0.3, 0.9)), 4),
                f"{prefix}_edge_r": round(float(rng.uniform(0.3, 1.5)), 4),
                f"{prefix}_p": round(float(rng.uniform(1.4, 2.6)), 4)}
    if kind == "dished_aero":
        return {f"{prefix}_r": round(float(rng.uniform(9.5, 12.1)), 4),
                f"{prefix}_recess": round(float(rng.uniform(0.5, 1.8)), 4),
                f"{prefix}_dome": round(float(rng.uniform(-1.3, -0.4)), 4),
                f"{prefix}_edge_r": round(float(rng.uniform(0.4, 1.6)), 4),
                f"{prefix}_p": round(float(rng.uniform(1.8, 3.2)), 4)}
    return {f"{prefix}_r": round(float(rng.uniform(8.5, 12.1)), 4),
            f"{prefix}_recess": round(float(rng.uniform(0.4, 1.5)), 4),
            f"{prefix}_dome": round(float(rng.uniform(0.5, 1.4)), 4),
            f"{prefix}_edge_r": round(float(rng.uniform(0.8, 2.2)), 4),
            f"{prefix}_p": round(float(rng.uniform(1.2, 2.4)), 4)}


HUBCAP_ARCHETYPES = ("no_hubcap", "full_diameter", "small_boss", "dished_aero", "domed_spinner", "free_radius")
AIRFOIL_ARCHETYPES = ("0015", "0018", "0021", "0024", "0028", "0032", "free_00xx")


def seed_airfoil(rng, prefix="fw", archetype=None):
    """Diverse legal symmetric NACA 00xx wing airfoil archetypes (>= 0015, camber=0, thickness clamped to 2-6 mm at build; owner 2026-12-16)."""
    idx = int(rng.integers(len(AIRFOIL_ARCHETYPES))) if hasattr(rng, "integers") else rng.randrange(len(AIRFOIL_ARCHETYPES))
    kind = archetype or AIRFOIL_ARCHETYPES[idx]
    presets = {
        "0015": 0.15,
        "0018": 0.18,
        "0021": 0.21,
        "0024": 0.24,
        "0028": 0.28,
        "0032": 0.32,
    }
    tf = presets[kind] if kind in presets else round(float(rng.uniform(0.15, 0.35)), 4)
    return {f"{prefix}_t_frac": tf}


def seed_shape(gen, rng, evo=None):
    """A seed's shape numbers: the team seed keeps the team's values; every other seed draws diverse front/rear
    hubcap archetypes, symmetric NACA 00xx airfoils (biasing aero starter seeds to NACA 0015 FW), and both
    cargo forward/rear placements."""
    S = shape_params(evo)
    if gen == "team":
        return {k: v for k, (lo, hi, v) in S.items()}
    out = {k: round(float(rng.uniform(lo, hi)), 6) for k, (lo, hi, v) in S.items()}
    if "sup_hubcap_r" in S:
        out.update(seed_hubcap(rng, prefix="sup_hubcap"))
    if "sup_rear_hubcap_r" in S:
        out.update(seed_hubcap(rng, prefix="sup_rear_hubcap"))
    if "fw_t_frac" in S:
        out.update(seed_airfoil(rng, "fw", archetype=("0015" if gen in AERO_THIN_FW_SEEDS else None)))
    if "rw_t_frac" in S:
        out.update(seed_airfoil(rng, "rw"))
    if "cargo_flip" in S:
        out["cargo_flip"] = 1.0 if (gen == "rearpods" or rng.random() < 0.5) else 0.0
    if "cargo_x" in S:
        out["cargo_x"] = round(float(rng.uniform(0.15, 0.85)), 4)
    return out


def seed_support_field(evo=None):
    """The wings' support fields (car/parts/support_field.py), all zero: the strut engines' own supports. Evolution's
    support moves grow, cut and reshape them from there (owner 2026-11-29: supports with their own geometry)."""
    builder(evo)
    import support_field as SF
    return {"rear": [0.0] * SF.N_REAR, "front": [0.0] * SF.N_FRONT}


def _body_top(g, x, y, evo=None):
    """The body's top (mm) at (x, y) from the genome's own field; None where there is no body."""
    import freeform as fr
    zs = np.arange(0.0, 64.0, 0.5)
    X, Y, Z = np.full_like(zs, x), np.full_like(zs, y), zs
    f = np.asarray(fr.field(body_of(g, evo), X[:, None, None], Y[:, None, None], Z[:, None, None],
                            g["body"]["x_tip_mm"], g["body"]["x_rear_mm"])).ravel()
    inside = zs[f < 0]
    return float(inside.max()) if len(inside) else None


def _support_move(c, rng, evo=None):
    """One move on a wing's support field: grow a leg (wing to a landing point on the body or nose), cut one, or
    reshape locally (support_field.mutate). Rear or front at random."""
    builder(evo)
    import support_field as SF
    import component_contract as cc
    d = decode(c["genes"], evo)
    sfd = c.setdefault("support_field", seed_support_field(evo))
    anc = c.get("support_anchor") or {}
    which = "rear" if rng.random() < 0.6 else "front"
    a_ = anc.get(which) or {}
    if a_.get("wing") and a_.get("land"):
        # the car as built (genome.fitback): a leg from a point on the built wing to a point on the built body or nose
        # inside the rule zone, half a millimetre into it
        W, L = np.asarray(a_["wing"], float), np.asarray(a_["land"], float)

        def land(r):
            p = L[r.integers(len(L))].copy(); p[2] -= 0.5
            return tuple(p)
        if which == "rear":
            ref = cc.ref_plane_B(d["x_front"], d["W"]); axes = SF.REAR_LATTICE
        else:
            ref = cc.ref_plane_A(d["x_front"]); axes = SF.FRONT_LATTICE
        a0 = W[rng.integers(len(W))]
        box = (tuple(a0), tuple(a0))                                 # a point on the wing itself
        sfd[which] = [round(float(v), 4) for v in SF.mutate(sfd[which], rng, axes, ref, box, land)]
        return f"support:{which}"
    if which == "rear":                                          # not built yet: the wing's place from its numbers
        ref = cc.ref_plane_B(d["x_front"], d["W"])
        rw = d["rwing"]
        x0 = ref + float(rw["x_le_mm"]); x1 = x0 + float(rw["chord_mm"])
        top = _body_top(c, 0.5 * (x0 + x1), 3.0, evo) or 30.0
        zw = top + 5.0 + float(rw.get("lift_mm", 0.0))           # T9.6's 5 mm of clear air above the body, roughly
        hs = float(rw["half_span_mm"])                       # legs start at the tip's end only (owner 2026-11-29)
        box = ((x0, hs - SF.TIP_BAND_MM, zw - 2.0), (x1, hs + 0.5, zw + 5.0))

        def land(r):
            x = r.uniform(ref + 1.0, min(ref + 38.0, c["body"]["x_rear_mm"] - 1.0)); y = r.uniform(3.0, 20.0)
            return (x, y, (_body_top(c, x, y, evo) or zw - 8.0) - 0.5)
        sfd["rear"] = [round(float(v), 4) for v in SF.mutate(sfd["rear"], rng, SF.REAR_LATTICE, ref, box, land)]
        return "support:rear"
    ref = cc.ref_plane_A(d["x_front"])
    fw = d["fwing"]
    x1 = ref - float(fw["te_gap_mm"]); x0 = x1 - float(fw["chord_mm"])
    z = float(fw["z_mm"])
    box = ((x0, float(fw.get("root_y_mm", 2.0)), z - 1.0), (x1, 14.0, z + 3.0))

    def land(r):
        x = r.uniform(ref - 12.0, ref - 1.0); y = r.uniform(0.5, 6.0)
        return (x, y, (_body_top(c, x, y, evo) or 15.0) - 0.5)
    sfd["front"] = [round(float(v), 4) for v in SF.mutate(sfd["front"], rng, SF.FRONT_LATTICE, ref, box, land)]
    return "support:front"


def body_of(g, evo=None):
    builder(evo)
    import freeform as fr
    return fr.Freeform.from_dict(g["body"])


# ------------------------------------------------------------------ viability: what the body alone decides before a build
# Calibrated on GitHub (geo_evo_diag run 47547886747) against built verdicts: evo_v1 g0's S0003 (6 mm3 of nose; built:
# "no nose ahead of Ref A"), S0004 (0.5 mm2 face, nose off the body; built: no glued face) and L0009 (53 mm2, 4.6 MPa;
# the referee's 3.2 MPa) fail; every other evo_v1 seed and 17 of the 18 org seeds pass (smallest legal nose: OL1,
# 1868 mm3). The stress estimate tracks the referee's: S0006 0.303 here, 0.305 MPa built.
NOSE_MIN_MM3 = 800.0          # drawn nose (both halves) ahead of Ref A, in one piece with the section at Ref A
NOSE_UTIL_MAX_MPA = 0.5       # the foam side of that section under the front wing's load case (nose_split.joint_stress):
                              # the referee's own limit (nose_split.FOAM_BOND_MPA; org OS6 reads 0.37 as asked, 0.50 after
                              # rule CSG and was built legal, so no tighter margin)
VIABLE_H_MM = 0.5             # the grid the checks sample the field on
SEED_TRIES = 12               # draws of one generator before the team's own nose is blended in
CHILD_TRIES = 4               # variations of one parent before the child slot goes to another tournament


def viability(g, evo=None):
    """Cheap checks (no build: ~1 s) of what makes a car fail before the CFD from its body alone, measured as the
    builder measures it (the drawn nose of nose_split.drawn_phi: the body's field inside T8.5.1's box, T3.7, T8.2 and
    out of T6.1's corridor; nose_split.joint_stress on the section at Ref A):
      (1) a nose ahead of Ref A (assembly.build refuses a body without one: S0003 of evo_v1 generation 0), in one piece
          with the body's section at Ref A, and that piece the nose's largest (build_nose keeps the largest piece:
          S0004, its nose 2 mm off the body, no glued face);
      (2) the section at Ref A carries the front wing's load case under NOSE_UTIL_MAX_MPA (L0009: 66 mm2, 3.2 MPa).
    Returns (ok, info)."""
    builder(evo)
    import component_contract as cc
    import layout_genes as LG
    d = LG.decode(np.asarray(g["genes"], float), g.get("shape") or None)
    try:
        nose_material_of(g, evo)
    except (TypeError, ValueError) as exc:
        return False, {"legal_layout": bool(d["legal_layout"]), "nose_material": False,
                       "why": f"invalid nose material genome: {exc}"}
    if not d["legal_layout"]:
        available = float(d["nose_layout_reserve_available_mm"])
        required = float(d["nose_layout_reserve_required_mm"])
        why = (f"spatial nose layout has {available:.3f} mm ahead of Ref A inside the design block; "
               f"{required:.2f} mm required")
        return False, {"legal_layout": False,
                       "legacy_layout_legal": bool(d["legacy_layout_legal"]),
                       "nose_layout_reserve_available_mm": available,
                       "nose_layout_reserve_required_mm": required,
                       "ref_a_mm": round(float(d["x_front"]) - 16.0, 2), "why": [why]}
    import nose_split as nsx
    from scipy import ndimage
    ff = body_of(g, evo)
    ref_a = float(cc.ref_plane_A(d["x_front"]))
    h = VIABLE_H_MM
    x_tip = g["body"].get("x_tip_mm")
    if x_tip is None:
        x_tip = frame(d)[0]
    x0 = max(float(x_tip), ref_a - nsx.NOSE_OVERHANG_MM) - 1.0
    xs, ys, zs = nsx._grid(x0, ref_a + 1.0, h)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    S_all = nsx.drawn_phi(ff, ref_a, X, Y, Z) < 0
    foam = nsx._foam_ok(Y, Z) < 0
    del X, Y, Z
    k = int(np.argmin(np.abs(xs - ref_a)))
    ahead = (xs < ref_a)[:, None, None]
    lab, _n = ndimage.label(S_all)
    on_face = np.unique(lab[k][S_all[k]])
    vol = h ** 3
    nose_all = float((S_all & ahead).sum() * vol)
    nose_face = float((np.isin(lab, on_face) & ahead).sum() * vol) if len(on_face) else 0.0
    sizes = ndimage.sum(S_all & ahead, lab, index=np.arange(1, _n + 1)) * vol if _n else np.zeros(0)
    biggest = int(np.argmax(sizes)) + 1 if len(sizes) and sizes.max() > 0 else 0
    info = {"ref_a_mm": round(ref_a, 2), "nose_mm3": round(nose_all, 1), "nose_on_face_mm3": round(nose_face, 1),
            "nose_largest_on_face": bool(biggest and biggest in on_face)}
    sec = nsx._sections((S_all & foam)[k:k + 1], ys, zs, h)[0] or nsx._sections(S_all[k:k + 1], ys, zs, h)[0]
    fw = d["fwing"]
    x1 = ref_a - float(fw["te_gap_mm"])
    load_at = (x1 - 0.5 * float(fw["chord_mm"]), float(fw["z_mm"]))
    if sec is None:
        util = float("inf")
        info["face_mm2"] = 0.0
    else:
        b = nsx.joint_stress(sec, ref_a, load_at)
        util = float(b["util_mpa"])
        info["face_mm2"] = round(float(b["area_mm2"]), 1)
    info["face_util_mpa"] = round(util, 4) if np.isfinite(util) else None
    why = []
    if nose_face < NOSE_MIN_MM3:
        why.append(f"nose ahead of Ref A on the body's face {nose_face:.0f} mm3 (< {NOSE_MIN_MM3:.0f})")
    elif not info["nose_largest_on_face"]:
        why.append("the nose's largest piece is not on the body's face at Ref A")
    if util > NOSE_UTIL_MAX_MPA:
        why.append(f"face at Ref A {info['face_mm2']:.0f} mm2 carries the wing at {util:.2f} MPa (> {NOSE_UTIL_MAX_MPA})")
    info["why"] = why
    return not why, info


def _team_nose(d, ref_a, behind_mm=15.0):
    """The team car's own body ahead of Ref A + behind_mm (the layout's seed Freeform, gen_team): a nose the builder
    and the referee are known to accept, blended into a seed that drew none after SEED_TRIES draws."""
    team = gen_team(None, d)
    return lambda X, Y, Z: np.maximum(team(X, Y, Z), X - (ref_a + behind_mm))


def seed(kind, gen, rng, genes=None, evo=None, gid=None, tries=SEED_TRIES):
    """One organic seed genome (not yet projected onto the rules): the generator drawn until the body passes
    viability() (at most `tries` draws), else its last draw with the team's nose blended in (smooth union, 3 mm).
    The draws and the checks are recorded in the genome ("seed_check")."""
    builder(evo)
    import component_contract as cc
    import layout_genes as LG
    import nose_material_genes as NMG
    genes = np.asarray(LG.x_default() if genes is None else genes, float)
    d = decode(genes, evo)
    shape = seed_shape(gen, rng, evo)

    def make(fn):
        body = to_surfaces(fn, d) if kind == "surfaces" else to_levelset(fn, d)
        return {"id": gid, "kind": kind, "genes": [round(float(v), 6) for v in genes], "wing": {},
                "shape": shape, "support_field": seed_support_field(evo),
                "nose_material": list(NMG.DEFAULT_VALUES), "nose_version": 2,
                "body": body.as_dict(), "op": f"seed:{gen}", "parents": []}
    fails = []
    for t in range(max(int(tries), 1)):
        fn = GENERATORS[gen](rng, d)
        g = make(fn)
        ok, info = viability(g, evo)
        if ok:
            g["seed_check"] = dict(info, draws=t + 1, failed_draws=fails)
            return g
        fails.append(info["why"])
    nose = _team_nose(d, float(cc.ref_plane_A(d["x_front"])))
    g = make(lambda X, Y, Z, f0=fn: _smin(f0(X, Y, Z), nose(X, Y, Z), 3.0))
    ok, info = viability(g, evo)
    g["seed_check"] = dict(info, draws=len(fails), failed_draws=fails, team_nose=True, viable=ok)
    return g


# ------------------------------------------------------------------ variation
def _reframe(g, d):
    """After a layout change: the body runs from the new nose tip to the new rear face."""
    x_tip, x_rear = frame(d)
    g["body"]["x_tip_mm"], g["body"]["x_rear_mm"] = x_tip, x_rear


def mutate(g, rng, evo=None, p_layout=0.3, p_wing=0.3, strength=1.0, body_moves=None,
           p_support=0.3, p_nose_material=0.35):
    """A child of g: 1-3 body moves (a bump in or out at a random scale, a smooth whole-body ripple, a grow / shrink),
    and with some probability the layout numbers (+-0.05 in the unit cube, the switches flipped with p 0.1) and the
    wing. Nothing in it names a feature: no shape is proposed because a person thinks it is good (owner, 2026-11-29)."""
    builder(evo)
    import layout_genes as LG
    import race
    c = copy.deepcopy(g)
    for k in ("support_anchor", "fitted_from_build", "fitback", "viability", "seed_check"):
        c.pop(k, None)                                     # facts of the parent's own build, not the child's
    ops = []
    if rng.random() < p_layout:
        x = np.asarray(c["genes"], float)
        x = np.clip(x + rng.normal(0, 0.05 * strength, len(x)) * (rng.random(len(x)) < 0.35), 0, 1)
        for s in [q for q in race.SWITCHES if q in LG.NAMES]:  # cargo_flip is fixed (not a gene) on this builder
            k = LG.NAMES.index(s)
            if rng.random() < 0.1:
                x[k] = 1.0 - x[k]
            x[k] = float(x[k] >= 0.5)
        c["genes"] = [round(float(v), 6) for v in x]
        _reframe(c, decode(x, evo))
        ops.append("layout")
    if c.get("shape") and rng.random() < p_wing:
        # the wings' and supports' shape numbers: each with p 0.3, an additive step of 10 % of its range (x strength),
        # clipped to the range (a multiplicative step could never move a number that starts at 0: rw_sweep, rw_rise)
        S = shape_params(evo)
        for k, (lo, hi, default_val) in S.items():
            if k not in c["shape"]:
                c["shape"][k] = default_val
        for k in list(c["shape"]):
            if k in S and rng.random() < 0.3:
                lo, hi, _ = S[k]
                if k == "cargo_flip":
                    c["shape"][k] = 0.0 if float(c["shape"][k]) >= 0.5 else 1.0
                else:
                    c["shape"][k] = round(float(np.clip(float(c["shape"][k]) + rng.normal(0, 0.1 * strength * (hi - lo)),
                                                        lo, hi)), 6)
        if "sup_hubcap_r" in S and rng.random() < 0.15:
            c["shape"].update(seed_hubcap(rng, prefix="sup_hubcap"))
        if "sup_rear_hubcap_r" in S and rng.random() < 0.15:
            c["shape"].update(seed_hubcap(rng, prefix="sup_rear_hubcap"))
        if "fw_t_frac" in S and rng.random() < 0.15:
            c["shape"].update(seed_airfoil(rng, "fw"))
        if "rw_t_frac" in S and rng.random() < 0.15:
            c["shape"].update(seed_airfoil(rng, "rw"))
        ops.append("shape")
    if int(c.get("nose_version", 2)) == 2 and rng.random() < p_nose_material:
        import nose_material_genes as NMG
        c["nose_material"] = NMG.mutate(c.get("nose_material"), rng, strength).tolist()
        c["nose_version"] = 2
        ops.append("nose_material")
    if rng.random() < p_support:                               # the wings' supports as fields
        ops.append(_support_move(c, rng, evo))
    for _ in range(int(rng.integers(1, 4)) if body_moves is None else int(body_moves)):
        op = rng.choice(["bump", "bump", "ripple", "offset"])
        _body_move(c, op, rng, strength)
        ops.append(op)
    c["op"], c["parents"] = "mutate:" + "+".join(ops), [g["id"]]
    return c


BUMP_MM = 2.0      # a bump's amplitude (mm, s.d.) at one control spacing; it grows as the square root of its size
                   # (geometric mean of its widths): ~1.8 mm for the smallest bump, ~8 mm for one spanning most of the body


def _scale(rng, n):
    """A bump's width along one axis, in control spacings: log-uniform from 0.8 spacings to the whole axis, drawn
    separately per axis. A draw long along one axis and narrow across another is a groove or a ridge, so channels,
    pods or waists can arise without any being named. (Before 2026-11-29: widths of 0.8-5 spacings, plus a hand-named
    motif vocabulary of tunnels and catamarans: removed, DECISIONS X12.)"""
    return float(np.exp(rng.uniform(np.log(0.8), np.log(max(n, 1.0)))))


def _body_move(c, op, rng, strength):
    b = c["body"]
    if c["kind"] == "surfaces":
        nu, nv, nw = b["nu"], b["nv"], b["nw"]
        T = np.asarray(b["top"], float).reshape(nu, nv); B = np.asarray(b["bottom"], float).reshape(nu, nv)
        S = np.asarray(b["side"], float).reshape(nu, nw)
        if op == "bump":
            which = rng.integers(3)
            G = (T, B, S)[which]
            a0, a1 = np.meshgrid(np.arange(G.shape[0]), np.arange(G.shape[1]), indexing="ij")
            ci, cj = rng.uniform(0, G.shape[0] - 1), rng.uniform(0, G.shape[1] - 1)
            si, sj = _scale(rng, G.shape[0]), _scale(rng, G.shape[1])
            amp = rng.normal(0, BUMP_MM * strength * (si * sj) ** 0.25)
            bump = amp * np.exp(-0.5 * (((a0 - ci) / si) ** 2 + ((a1 - cj) / sj) ** 2))
            G += -bump if which == 1 else bump               # + is outward on every surface
        elif op == "ripple":
            for G, sgn in ((T, 1), (B, -1), (S, 1)):
                from scipy import ndimage
                G += sgn * ndimage.gaussian_filter(rng.normal(0, 1.0 * strength, G.shape), 1.5) * 2.0
        else:
            dlt = rng.normal(0, 0.8 * strength)
            T += dlt; B -= dlt; S += dlt
        S_out = S if b.get("bspline") else np.maximum(S, 0)
        b["top"], b["bottom"], b["side"] = T.ravel().tolist(), B.ravel().tolist(), S_out.ravel().tolist()
    else:
        import levelset_body as lsb
        L = lsb.LevelSetBody.from_dict(b)
        C = L.c()
        I, J, K = np.meshgrid(*[np.arange(n) for n in C.shape], indexing="ij")
        if op == "bump":
            # a node near the surface: a bump grows or shrinks the body there
            near = np.argwhere(np.abs(C) < 2.5 * LS_H)
            ci = near[rng.integers(len(near))] if len(near) else np.array(C.shape) // 2
            s3 = [_scale(rng, n) for n in C.shape]
            amp = rng.normal(0, BUMP_MM * strength * float(np.prod(s3)) ** (1 / 6))
            C -= amp * np.exp(-0.5 * (((I - ci[0]) / s3[0]) ** 2 + ((J - ci[1]) / s3[1]) ** 2 + ((K - ci[2]) / s3[2]) ** 2))
        elif op == "ripple":
            from scipy import ndimage
            C += ndimage.gaussian_filter(rng.normal(0, 1.0 * strength, C.shape), 1.2) * 3.0
        else:
            C -= rng.normal(0, 0.8 * strength)
        c["body"] = L.with_coef(C).as_dict()


def crossover(a, b, rng, evo=None):
    """A child of two genomes of one kind: the bodies blended across a random plane (mostly across the car: front of
    one, back of the other) with a smooth 10-40 mm transition; the layout numbers each from either parent."""
    assert a["kind"] == b["kind"]
    builder(evo)
    version_a, version_b = int(a.get("nose_version", 2)), int(b.get("nose_version", 2))
    if version_a not in (1, 2) or version_b not in (1, 2):
        raise ValueError("cannot crossover an unsupported nose plan version")
    if version_a != version_b:
        raise ValueError("cannot crossover different nose plan versions without losing material genes")
    c = copy.deepcopy(a)
    for k in ("support_anchor", "fitted_from_build", "fitback", "viability", "seed_check"):
        c.pop(k, None)                                     # facts of the parent's own build, not the child's
    x = np.where(rng.random(len(a["genes"])) < 0.5, a["genes"], b["genes"])
    c["genes"] = [float(v) for v in x]
    if a.get("support_field") and b.get("support_field"):   # each wing's support field from either parent
        c["support_field"] = {k: copy.deepcopy((a if rng.random() < 0.5 else b)["support_field"].get(k))
                              for k in ("rear", "front")}
    if a.get("shape") and b.get("shape"):                   # each shape number from either parent
        c["shape"] = {k: (a["shape"][k] if (rng.random() < 0.5 or k not in b["shape"]) else b["shape"][k])
                      for k in a["shape"]}
    material_mixed = False
    if version_a == 2 and ("nose_material" in a or "nose_material" in b):
        import nose_material_genes as NMG
        c["nose_material"] = NMG.crossover(a.get("nose_material"), b.get("nose_material"), rng).tolist()
        c["nose_version"] = 2
        material_mixed = True
    d = decode(x, evo)
    x_tip, x_rear = frame(d)
    t0 = rng.uniform(0.25, 0.75)
    width = rng.uniform(0.04, 0.15)
    axis = rng.choice(["x", "x", "x", "z"])
    sm = lambda t: np.clip((t - t0) / width + 0.5, 0, 1) ** 2 * (3 - 2 * np.clip((t - t0) / width + 0.5, 0, 1))
    if a["kind"] == "surfaces":
        nu, nv, nw = a["body"]["nu"], a["body"]["nv"], a["body"]["nw"]
        # a plane across z: the body's z range from both parents' bottoms to their tops (heights, mm)
        hs = [np.asarray(p["body"][k], float) for p in (a, b) for k in ("top", "bottom")]
        z_lo, z_hi = min(float(h.min()) for h in hs), max(float(h.max()) for h in hs)
        for k, shp in (("top", (nu, nv)), ("bottom", (nu, nv)), ("side", (nu, nw))):
            A_ = np.asarray(a["body"][k], float).reshape(shp); B_ = np.asarray(b["body"][k], float).reshape(shp)
            if axis == "x":
                t = np.linspace(0, 1, shp[0])[:, None]
            elif k == "side":
                t = np.linspace(0, 1, shp[1])[None, :]       # the side grid's axis 1 runs up z
            else:
                # top / bottom are heights over (x, y) (their axis 1 is y, not z): each control point is above or
                # below the plane by its own height, so it comes from the parent on that side (B above, A below)
                t = (0.5 * (A_ + B_) - z_lo) / max(z_hi - z_lo, 1e-9)
            w = sm(t)
            c["body"][k] = ((1 - w) * A_ + w * B_).ravel().tolist()
    else:
        import levelset_body as lsb
        LA, LB = lsb.LevelSetBody.from_dict(a["body"]), lsb.LevelSetBody.from_dict(b["body"])
        CA, CB = LA.c(), LB.c()
        n = CA.shape
        t = (np.arange(n[0])[:, None, None] / (n[0] - 1)) if axis == "x" else (np.arange(n[2])[None, None, :] / (n[2] - 1))
        w = sm(t)
        c["body"] = LA.with_coef((1 - w) * CA + w * CB).as_dict()
    _reframe(c, d)
    op = f"cross:{axis}" + ("+nose_material" if material_mixed else "")
    c["op"], c["parents"] = op, [a["id"], b["id"]]
    return c


# ------------------------------------------------------------------ the rules
def project(g, evo=None, masks=None):
    """g moved to the nearest body that meets every rule row its representation can meet. Returns (g, info)."""
    builder(evo)
    import constraints as CN
    t0 = time.time()
    d = decode(g["genes"], evo)
    masks = masks or CN.masks_of(d, MASK_MM)
    g = copy.deepcopy(g)
    if g["kind"] == "surfaces":
        import freeform as fr
        ff = fr.Freeform.from_dict(g["body"])
        g4 = (ff.nu, ff.nv, ff.nw, ff.nv)
        C = CN.build_for(d, ff, g4, (1.0, 1.0, 1.0), box=60.0, masks=masks)
        u, info = CN.project_l1(C, S=_second_differences(ff))
        g["body"] = fr.from_unit(ff, u, (1.0, 1.0, 1.0), *g4).as_dict()
        info.update(moved_rms_mm=float(np.sqrt(np.mean(u ** 2))), moved_max_mm=float(np.abs(u).max()), rows=int(len(C.b)))
    else:
        g["body"], info = _project_levelset(g["body"], masks)
    info["s"] = round(time.time() - t0, 1)
    return g, info


def _second_differences(ff):
    """Second differences of the Freeform's top, bottom and side grids along both axes (sparse, rows x 720)."""
    import scipy.sparse as sp
    rows, off = [], 0
    for shp in ((ff.nu, ff.nv), (ff.nu, ff.nv), (ff.nu, ff.nw)):
        idx = np.arange(shp[0] * shp[1]).reshape(shp) + off
        for ax in (0, 1):
            a = np.moveaxis(idx, ax, 0)
            for i in range(1, a.shape[0] - 1):
                for j in range(a.shape[1]):
                    rows.append((a[i - 1, j], a[i, j], a[i + 1, j]))
        off += shp[0] * shp[1]
    r = np.repeat(np.arange(len(rows)), 3)
    c = np.asarray(rows).ravel()
    v = np.tile([1.0, -2.0, 1.0], len(rows))
    n = 2 * ff.nu * ff.nv + ff.nu * ff.nw
    return sp.csr_matrix((v, (r, c)), shape=(len(rows), n))


def _project_levelset(body, masks, iters=60):
    """Required solid inside (phi <= -SOLID_M), rule air outside (phi >= AIR_M), no enclosed void: each round, the
    minimum-norm coefficient change (damped least squares) that meets every violated point, until none is; enclosed
    voids of the body (on the masks' grid) become required solid."""
    import levelset_body as lsb
    import scipy.sparse as sp
    from scipy import ndimage
    xs, ys, zs, solid, clip, fixed, _g, h = masks
    L = lsb.LevelSetBody.from_dict(body)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    inx = (X >= L.x_tip_mm) & (X <= L.x_rear_mm)
    f = L.phi(X, Y, Z)
    inside = (f < 0) & inx
    # enclosed voids: air cells not connected to the outside (y = 0 is the symmetry plane: mirror before filling)
    full = np.concatenate([inside[:, ::-1, :], inside], axis=1)
    filled = ndimage.binary_fill_holes(full)[:, inside.shape[1]:, :]
    voids = filled & ~inside
    need_in = (solid | voids) & inx
    # only the boundary layer of each region needs a point (its interior follows): 1-cell erosion's complement
    bnd = lambda m: m & ~ndimage.binary_erosion(m)
    Ps = np.c_[X[bnd(need_in)], Y[bnd(need_in)], Z[bnd(need_in)]]
    Pa = np.c_[X[bnd(clip & inx)], Y[bnd(clip & inx)], Z[bnd(clip & inx)]]
    Pa = Pa[L.phi(Pa[:, 0], Pa[:, 1], Pa[:, 2]) < AIR_M + 2.0] if len(Pa) else Pa   # only air the body comes near
    c = L.c().ravel().copy()
    n = c.size

    def mat(P):
        r, cc, v = L.basis(P)
        return sp.csr_matrix((v, (r, cc)), shape=(len(P), n))
    Bs, Ba = mat(Ps), mat(Pa)
    from scipy.sparse.linalg import lsqr
    c0 = c.copy()
    for it in range(iters):
        fs, fa = Bs @ c, Ba @ c
        vs = np.maximum(fs + SOLID_M, 0.0)                  # want fs <= -SOLID_M
        va = np.maximum(AIR_M - fa, 0.0)                    # want fa >= AIR_M
        if vs.max(initial=0) < 0.05 and va.max(initial=0) < 0.05:
            break
        # the smallest coefficient change that meets every violated point (damped least squares: lsqr's minimum-norm
        # solution), a little past it so the active set settles in a few rounds
        rs, ra = np.flatnonzero(vs > 0), np.flatnonzero(va > 0)
        Bv = sp.vstack([Bs[rs], Ba[ra]]).tocsr()
        tgt = np.r_[-(vs[rs] + 0.05), va[ra] + 0.05]
        dc = lsqr(Bv, tgt, damp=1e-3, atol=1e-8, btol=1e-8, iter_lim=2000)[0]
        c += dc
    info = {"solid_points": int(len(Ps)), "air_points": int(len(Pa)), "voids_filled_mm3": int(voids.sum()),
            "iterations": it + 1, "solid_violation_mm": float(np.maximum(Bs @ c + SOLID_M, 0).max(initial=0)),
            "air_violation_mm": float(np.maximum(AIR_M - Ba @ c, 0).max(initial=0)),
            "moved_max_mm": float(np.abs(c - c0).max()),
            "moved_rms_near_surface_mm": float(np.sqrt(np.mean(((c - c0)[np.abs(c0) < 3 * LS_H]) ** 2)))}
    return L.with_coef(c.reshape(L.shape)).as_dict(), info


# ------------------------------------------------------------------ the rules as field operations (CSG)
CSG_BLEND_MM = 2.0


def rule_csg(g, evo=None, masks=None):
    """The genome combined with the rule masks as fields: rule air cut out (max with the air's distance), then required
    solid blended in (smooth union: the halo joint, cargo, T5.5 zone, marking room, stubs become part of the body
    instead of islands; required solid wins over air, as T5.5 demands). Nothing else is touched, so a legal feature
    the genome carries survives (DECISIONS G6: the coefficient projection erased them). Returns (genome, info)."""
    builder(evo)
    import constraints as CN
    import freeform as fr
    from scipy import ndimage
    d = decode(g["genes"], evo)
    xs, ys, zs, solid, clip, fixed, _g, h = masks or CN.masks_of(d, MASK_MM)
    sdist = lambda m: (ndimage.distance_transform_edt(~m) - ndimage.distance_transform_edt(m)) * h   # - inside
    D_s, D_a = sdist(solid), sdist(clip)
    o = np.array([xs[0], ys[0], zs[0]])

    def at(D, X, Y, Z):
        q = [(np.asarray(X, float) - o[0]) / h, (np.abs(np.asarray(Y, float)) - o[1]) / h, (np.asarray(Z, float) - o[2]) / h]
        return ndimage.map_coordinates(D, [a.ravel() for a in q], order=1, mode="nearest").reshape(np.shape(X))

    ff = fr.Freeform.from_dict(g["body"])

    def fn(X, Y, Z, base=None):
        f = fr.field(ff, X, Y, Z, ff.x_tip_mm, ff.x_rear_mm) if base is None else base
        ds = at(D_s, X, Y, Z)
        da = at(D_a, X, Y, Z) - AIR_M
        f = _smin(f, ds - SOLID_M, CSG_BLEND_MM)                            # required solid in
        # Cut rule air AFTER the smooth solid blend so CSG_BLEND_MM cannot bleed solid back into
        # forbidden air zones (while keeping true required-solid cells ds <= 0 intact).
        return np.where(ds <= 0.0, f, np.maximum(f, -da))
    g = copy.deepcopy(g)
    if g["kind"] == "surfaces":
        g["body"] = to_surfaces(fn, d).as_dict()
    else:
        import levelset_body as lsb
        L = lsb.LevelSetBody.from_dict(g["body"])
        # the CSG on the field's VALUES at the nodes, then coefficients through them (it ran on the coefficients
        # themselves: up to 8.2 mm off on the team seed, audit 2026-11-29)
        g["body"] = L.with_coef(lsb.fit_coef(fn, L.origin, L.h, L.shape)).as_dict()
    return g, {"mode": "csg", "solid_cells": int(solid.sum()), "air_cells": int(clip.sum())}


# ------------------------------------------------------------------ the built car back into the genome (Lamarckian)
def fitback(g, car_dir):
    """The genome rewritten as the car that was BUILT (car_dir = make_car's <out>/evo: body_half.stl and the nose):
    what the rule masks and the milling added or cut is now part of the genome, and nothing legal it carried is lost.
    surfaces: freeform.fit's rays (the highest and lowest solid per column, the widest per row) on the genome's grid;
    levelset: the built solid's signed distance at the lattice nodes, interpolated by the B-spline. DECISIONS G6."""
    import trimesh
    builder()
    import freeform as fr
    car_dir = Path(car_dir)
    meshes = []
    # Prefer parts/nose_bare.stl (before front-wing pylon union) so fitback never bakes pylons into the body.
    nose_file = "parts/nose_bare.stl" if (car_dir / "parts/nose_bare.stl").exists() else "parts/nose.stl"
    for f in ("body_half.stl", nose_file):
        if (car_dir / f).exists():
            m = trimesh.load(car_dir / f, force="mesh")
            if m.bounds[1][0] < 1.0:
                m.apply_scale(1e3)
            meshes.append(m)
    if not meshes:
        raise FileNotFoundError(f"no built body in {car_dir}")
    g = copy.deepcopy(g)
    b = g["body"]
    info = {"kind": g["kind"]}
    if g["kind"] == "surfaces":
        ff = fr.fit(meshes, b["x_tip_mm"], b["x_rear_mm"], b["nu"], b["nv"], b["nw"])
        T, B, S = (fr.coef_of(v) for v in ff.grids())               # fit's values -> coefficients through them
        g["body"] = dict(ff.as_dict(), top=list(T.ravel()), bottom=list(B.ravel()), side=list(S.ravel()), bspline=True)
    else:
        import levelset_body as lsb
        L = lsb.LevelSetBody.from_dict(b)
        if len(meshes) > 1:
            try:
                # Union overlapping body + nose (0.3 mm overlap) so signed_distance never flips in the overlap.
                m = trimesh.boolean.union(meshes, engine="manifold")
                if m is None or m.is_empty:
                    m = trimesh.util.concatenate(meshes)
                    info["body_nose_union"] = "empty: concatenated"
            except Exception as e:  # noqa: BLE001
                m = trimesh.util.concatenate(meshes)
                info["body_nose_union"] = f"failed ({e!r:.200}): concatenated"
        else:
            m = meshes[0]
        n = L.shape
        X, Y, Z = np.meshgrid(*[L.origin[a] + L.h * np.arange(n[a]) for a in range(3)], indexing="ij")
        P = np.c_[X.ravel(), np.abs(Y.ravel()), Z.ravel()]
        lo, hi = m.bounds[0] - 3 * L.h, m.bounds[1] + 3 * L.h
        near = np.all((P >= lo) & (P <= hi), axis=1)
        f = np.full(len(P), 3.0 * L.h)                       # far from the car: air, capped
        sd, how = _signed_distance_whole(m, P[near], info) if near.any() else (np.zeros(0), "none")
        info["mirror"] = how
        f[near] = np.clip(-sd, -3.0 * L.h, 3.0 * L.h)       # trimesh: + inside; the field: - inside
        from scipy import ndimage
        f3 = f.reshape(n)
        if abs(L.origin[1] + L.h) < 1e-6 and n[1] >= 3:
            # Mirror j = 0 from j = 2 before spline_filter so C[:, 0, :] == C[:, 2, :] holds naturally.
            f3[:, 0, :] = f3[:, 2, :]
        C = ndimage.spline_filter(f3, order=3, mode="nearest")
        if abs(L.origin[1] + L.h) < 1e-6 and C.shape[1] >= 3:
            C[:, 0, :] = C[:, 2, :]
        g["body"] = L.with_coef(C).as_dict()
        info["centre_plane"] = _centre_plane_check(lsb.LevelSetBody.from_dict(g["body"]), m)
        if info["centre_plane"].get("frac_air", 0.0) > CENTRE_AIR_MAX:
            print(f"WARNING fitback: {info['centre_plane']['frac_air']:.1%} of the centre plane inside the car reads air "
                  f"(phi >= 0) in the fitted level set (mirror: {how})", file=sys.stderr)
    try:
        info["fit"] = _fit_error(g, meshes)
    except Exception as e:  # noqa: BLE001  (a measurement never fails the write-back)
        info["fit"] = {"error": repr(e)[:200]}
    g["fitted_from_build"] = True
    g["fitback"] = info
    try:                                                     # the built wings and the surfaces their legs can land on
        asm = json.loads((car_dir / "parts" / "assembly.json").read_text()).get("info", {})
        anc = {k: asm[f"{k}_support_field"].get("anchors") for k in ("rear", "front")
               if (asm.get(f"{k}_support_field") or {}).get("anchors")}
        if anc:
            g["support_anchor"] = anc
    except (OSError, ValueError, KeyError):
        pass
    return g


CENTRE_AIR_MAX = 0.01          # fitback: share of the centre plane deep inside the car allowed to read air (warning)


def _shell(m, tol=1e-3):
    """The half mesh without its y = 0 cap (faces with every vertex on the plane): the car's own outer surface."""
    import trimesh
    keep = ~(np.abs(m.vertices[:, 1]) < tol)[m.faces].all(1)
    return trimesh.Trimesh(m.vertices.copy(), m.faces[keep].copy(), process=False)


def _signed_distance_whole(m, P, info, chunk=4000):
    """Signed distance (trimesh's sign: + inside, mm) of points P (y >= 0) to the WHOLE car whose closed right half is
    m, without any Boolean mirror union: inside is tested on the closed right half (nudged 1e-3 mm off y = 0 so points
    on the centre plane are strictly inside the half, not on its cap), and distance is to the half's cap-free outer
    shell _shell(m). A point on y = 0 inside the car therefore reads as deep as its distance to the outer surface.
    Why not manifold union + trimesh.proximity.signed_distance(union): on real built bodies (fitdiag_OL4, run
    47549064453, 2026-12-05), union.contains / signed_distance(union) still misclassified 13.5 % (1,594 / 11,776) of
    deep y = 0 interior points as air (max +1.37 mm) and 13.8 % at y = 2 mm, whereas half + cap-free shell achieved
    0.0 % air (0 / 11,776, max -0.298 mm) and better surface fit (0.1072 vs 0.1089 mm median) with no Boolean risk.
    Returns (sd, how)."""
    import trimesh
    shell = _shell(m)
    Q = np.asarray(P, float).copy()
    Q[:, 1] = np.maximum(np.abs(Q[:, 1]), 1e-3)
    inside = np.concatenate([m.contains(Q[i:i + chunk]) for i in range(0, len(Q), chunk)])
    dist = np.concatenate([trimesh.proximity.closest_point(shell, Q[i:i + chunk])[1] for i in range(0, len(Q), chunk)])
    return np.where(inside, dist, -dist), "half + cap-free shell"


def _centre_plane_check(L, m, deep_mm=1.0, chunk=4000):
    """The fitted level set on the centre plane: at the middle of every lattice cell on y = 0 that is genuinely
    >= deep_mm inside the built half mesh m (tested directly against m and its cap-free shell, never self-referentially
    from the fitted field), phi must be < 0 (solid). Returns {n, frac_air, median_phi, max_phi}."""
    import trimesh
    xs = L.origin[0] + L.h * (np.arange(L.shape[0] - 1) + 0.5)
    zs = L.origin[2] + L.h * (np.arange(L.shape[2] - 1) + 0.5)
    lo, hi = m.bounds[0], m.bounds[1]
    xs = xs[(xs >= lo[0]) & (xs <= hi[0])]
    zs = zs[(zs >= lo[2]) & (zs <= hi[2])]
    if not (len(xs) and len(zs)):
        return {"n": 0}
    X, Z = np.meshgrid(xs, zs, indexing="ij")
    Q = np.c_[X.ravel(), np.full(X.size, 1e-3), Z.ravel()]
    inside = np.concatenate([m.contains(Q[i:i + chunk]) for i in range(0, len(Q), chunk)])
    if not inside.any():
        return {"n": 0}
    Qi = Q[inside]
    shell = _shell(m)
    dist = np.concatenate([trimesh.proximity.closest_point(shell, Qi[i:i + chunk])[1] for i in range(0, len(Qi), chunk)])
    deep = dist >= deep_mm
    if not deep.any():
        return {"n": 0}
    Qd = Qi[deep]
    p = L.phi(Qd[:, 0], np.zeros(len(Qd)), Qd[:, 2])
    return {"n": int(len(p)), "frac_air": float(np.mean(p >= 0)), "median_phi": round(float(np.median(p)), 4),
            "max_phi": round(float(p.max()), 4)}


def _fit_error(g, meshes, n=4000):
    """How far the written-back genome is from the car that was built: |phi| of the genome at points on the built
    surface (the half meshes without their y = 0 cap; a point of one part inside another, the body / nose lap, is not
    on the car's surface and is dropped). {median_mm, p90_mm, n}."""
    import trimesh
    import freeform as fr
    pts = []
    for i, m in enumerate(meshes):
        p, _ = trimesh.sample.sample_surface(_shell(m), n, seed=i)
        for j, o in enumerate(meshes):
            if j != i and o.is_watertight and len(p):
                p = p[~o.contains(p)]
        pts.append(p)
    P = np.vstack(pts)
    ff = body_of(g)
    a = np.abs(np.asarray(fr.field(ff, P[:, 0], P[:, 1], P[:, 2], g["body"]["x_tip_mm"], g["body"]["x_rear_mm"]), float))
    return {"n": int(len(a)), "median_mm": round(float(np.median(a)), 4), "p90_mm": round(float(np.percentile(a, 90)), 4)}


# ------------------------------------------------------------------ files
def save(g, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    t = Path(path).with_name(Path(path).name + ".tmp")
    t.write_text(json.dumps(g) + "\n")
    t.replace(path)


def load(path):
    return json.loads(Path(path).read_text())


def channel_mm(g, evo=None):
    """The underbody channel (X4): between the axles, how far the body's bottom near the centre line (|y| 4-7 mm, beside
    the block's own 6 mm slot) stands above the lowest bottom further out (|y| >= 8), averaged along x (mm; 0 for a
    flat or convex underbody)."""
    builder(evo)
    import freeform as fr
    d = decode(g["genes"], evo)
    ff = fr.Freeform.from_dict(g["body"])
    xs = np.linspace(d["x_front"], d["x_front"] + d["W"], 25)
    ys = np.arange(0, 31, 1.0)
    zs = np.arange(0, 45, 0.5)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    ins = fr.field(ff, X, Y, Z, ff.x_tip_mm, ff.x_rear_mm) < 0
    bot = np.where(ins.any(2), np.where(ins, Z, np.inf).min(2), np.nan)
    with np.errstate(invalid="ignore"):
        # beside the block's own 6 x 6 mm slot (Appendix ii, |y| <= 3): a channel is wider than the slot
        ch = np.nanmean(bot[:, 4:8], 1) - np.nanmin(bot[:, 8:], 1)
    ch = ch[np.isfinite(ch)]
    return float(np.mean(np.maximum(ch, 0))) if len(ch) else 0.0


def frontal_area_mm2(stl_path, h=0.25):
    """Whole-car frontal area (mm^2) of a car's closed CFD solid (body_full.stl, metres): its y-z shadow on an h grid."""
    import trimesh
    m = trimesh.load(stl_path, force="mesh")
    m.apply_scale(1e3)
    from PIL import Image, ImageDraw
    lo, hi = m.bounds[0], m.bounds[1]
    W, H = int((hi[1] - lo[1]) / h) + 3, int((hi[2] - lo[2]) / h) + 3
    im = Image.new("1", (W, H), 0)
    dr = ImageDraw.Draw(im)
    for t in m.triangles[:, :, 1:]:
        dr.polygon([((p[0] - lo[1]) / h + 1, (p[1] - lo[2]) / h + 1) for p in t], fill=1)
    return float(np.asarray(im).sum() * h * h)


def main(argv):
    """In a workflow job:  project <genome in> <genome out> [<project.json>]  |  fitback <genome> <car evo folder> <out>
    |  descr <car folder> <descr.json> [<genome>]"""
    if argv[0] == "project":
        g, info = project(load(argv[1]))
        save(g, argv[2])
        if len(argv) > 3:
            Path(argv[3]).write_text(json.dumps(info, indent=1))
        print(json.dumps(info))
        return 0
    if argv[0] == "csg":
        g, info = rule_csg(load(argv[1]))
        save(g, argv[2])
        print(json.dumps(info))
        return 0
    if argv[0] == "fitback":
        save(fitback(load(argv[1]), argv[2]), argv[3])
        print(f"fitback: {argv[3]}")
        return 0
    if argv[0] == "descr":
        car = Path(argv[1])
        out = {"frontal_mm2": frontal_area_mm2(car / "body_full.stl") if (car / "body_full.stl").exists() else None}
        if len(argv) > 3:                                    # the genome: its structural descriptors (X4)
            out["channel_mm"] = channel_mm(load(argv[3]))
        Path(argv[2]).write_text(json.dumps(out))
        print(json.dumps(out))
        return 0
    print(main.__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
