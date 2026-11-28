"""Whole-car genomes for evolution + adjoint (carhybrid/EVOLUTION.md). Two body representations, compared head to
head (owner 2026-11-28: "try both and see which one turns out better"):

  surfaces  the millable-surface body: freeform.Freeform's top(x, |y|), bottom(x, |y|) and side(x, z) control grids
            (24 x 9 x 12) as ABSOLUTE numbers (mm) - no fixed team seed, no +-6 mm box. Exactly the bodies a ball
            mill working from the top, the bottom and the sides can cut; no closed tunnels, no internal voids.
  levelset  a 3-D level-set body: a cubic B-spline field on one fixed lattice (4 mm, car_box below) for every car, so
            any two genomes cross over node by node. Any topology the field draws; the milling closes what the ball
            cannot reach, as for any body.

A genome is a dict (JSON): {"id", "kind", "genes" (the 12 layout numbers in [0, 1]), "wing" (rear-wing / strut
numbers by layout_params name, or {}), "body" (Freeform.as_dict or LevelSetBody.as_dict), "op", "parents"}.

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


def gen_team(rng, d):
    """The team car's own body (the layout's seed Freeform): the incumbent, as one seed among the organic ones."""
    import freeform as fr
    ff = fr.Freeform.from_dict(d["freeform"])
    return lambda X, Y, Z: fr.field(ff, X, Y, Z, ff.x_tip_mm, ff.x_rear_mm)


def _smooth_box(t, a, b, e):
    """1 inside [a, b], 0 outside, smooth over e (any units)."""
    s = lambda u: np.clip(u, 0, 1) ** 2 * (3 - 2 * np.clip(u, 0, 1))
    return s((t - a) / e + 0.5) * s((b - t) / e + 0.5)


def motif_params(rng, kind=None):
    """One structural motif with random size and place (docs/DECISIONS.md X3). Fractions of the car's length for x."""
    kinds = ["tunnel", "catamaran", "side_channel"] + (["duct"] if kind == "levelset" else [])
    m = str(rng.choice(kinds))
    x0 = rng.uniform(0.15, 0.6)
    return {"motif": m, "x0": x0, "x1": min(0.98, x0 + rng.uniform(0.2, 0.6)), "w": rng.uniform(3, 18),
            "h": rng.uniform(2, 14) * (1.6 if m == "catamaran" else 1.0), "z0": rng.uniform(4, 30), "e": rng.uniform(3, 12)}


def motif_field(fn, d, mp):
    """An implicit body with a motif carved into it (air where the motif is): smooth maximum with the motif's
    negative-inside air region."""
    x_tip, x_rear = frame(d)
    L = x_rear - x_tip
    m = mp["motif"]

    def f(X, Y, Z):
        base = fn(X, Y, Z)
        t = (X - x_tip) / L
        inx = _smooth_box(t, mp["x0"], mp["x1"], mp["e"] / L)
        ay = np.abs(Y)
        if m in ("tunnel", "catamaran"):
            # a channel open below: air under z = (lowest body point) + h, |y| < w
            air = np.maximum(ay - mp["w"], Z - (2.0 + mp["h"]))
        elif m == "side_channel":
            air = np.maximum(np.abs(Z - mp["z0"]) - 0.5 * mp["h"], mp["w"] + 8.0 - ay)
        else:                                               # duct: a closed tube along x, mirrored
            air = np.hypot(ay - mp["w"], Z - mp["z0"]) - 0.5 * mp["h"]
        air = np.where(inx > 0.5, air, np.maximum(air, 5.0))
        return np.maximum(base, -air)
    return f


def gen_tunnel(rng, d):
    """A streamlined body with an underbody tunnel or catamaran channel (the motif vocabulary, X3)."""
    mp = motif_params(rng)
    mp["motif"] = str(rng.choice(["tunnel", "catamaran"]))
    return motif_field(gen_streamline(rng, d), d, mp)


def gen_catamaran(rng, d):
    """Twin hulls: a fuselage with side pods and a deep channel open below between them."""
    mp = motif_params(rng)
    mp.update(motif="catamaran", w=rng.uniform(6, 16), h=rng.uniform(8, 20))
    return motif_field(gen_pods(rng, d), d, mp)


GENERATORS = {"streamline": gen_streamline, "blobs": gen_blobs, "pods": gen_pods, "cppn": gen_cppn, "team": gen_team,
              "tunnel": gen_tunnel, "catamaran": gen_catamaran}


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
    return fr.Freeform(nu=nu, nv=nv, nw=nw, top=tuple(top.ravel()), bottom=tuple(bot.ravel()), side=tuple(side.ravel()),
                       x_tip_mm=x_tip, x_rear_mm=x_rear, bspline=True)


def to_levelset(fn, d):
    import levelset_body as lsb
    x_tip, x_rear = frame(d)
    c = lsb.fit_coef(fn, LS_ORIGIN, LS_H, LS_SHAPE)
    return lsb.LevelSetBody.from_coef(LS_ORIGIN, LS_H, c, x_tip, x_rear)


def body_of(g, evo=None):
    builder(evo)
    import freeform as fr
    return fr.Freeform.from_dict(g["body"])


def seed(kind, gen, rng, genes=None, evo=None, gid=None):
    """One organic seed genome (not yet projected onto the rules)."""
    builder(evo)
    import layout_genes as LG
    genes = np.asarray(LG.x_default() if genes is None else genes, float)
    d = decode(genes, evo)
    # the motif seeds: a plain body in the genome's own representation, then the motif as the mutation operator
    # inserts it (relative to the body's own underside: an implicit carve at a fixed height missed bodies that do not
    # reach the ground: the first tunnel seed came out with a 0.03 mm channel)
    base_gen = {"tunnel": "streamline", "catamaran": "pods"}.get(gen, gen)
    fn = GENERATORS[base_gen](rng, d)
    body = to_surfaces(fn, d) if kind == "surfaces" else to_levelset(fn, d)
    g = {"id": gid, "kind": kind, "genes": [round(float(v), 6) for v in genes], "wing": {},
         "body": body.as_dict(), "op": f"seed:{gen}", "parents": []}
    if gen in ("tunnel", "catamaran"):
        mp = motif_params(rng, kind)
        mp["motif"] = gen
        if gen == "catamaran":
            mp.update(w=rng.uniform(6, 16), h=rng.uniform(8, 20))
        _motif_move(g, mp, evo)
    return g


# ------------------------------------------------------------------ variation
def _reframe(g, d):
    """After a layout change: the body runs from the new nose tip to the new rear face."""
    x_tip, x_rear = frame(d)
    g["body"]["x_tip_mm"], g["body"]["x_rear_mm"] = x_tip, x_rear


def mutate(g, rng, evo=None, p_layout=0.3, p_wing=0.3, strength=1.0, body_moves=None, p_motif=0.15):
    """A child of g: 1-3 body moves (a local bump in or out, a smooth whole-body ripple, a grow / shrink), and with
    some probability the layout numbers (+-0.05 in the unit cube, the switches flipped with p 0.1) and the wing."""
    builder(evo)
    import layout_genes as LG
    import race
    c = copy.deepcopy(g)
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
    if c.get("wing") and rng.random() < p_wing:
        for k in list(c["wing"]):
            if rng.random() < 0.3:
                c["wing"][k] = float(c["wing"][k]) * float(1 + rng.normal(0, 0.1 * strength))
        ops.append("wing")
    if body_moves is None and rng.random() < p_motif:      # a structural motif (X3) instead of the small moves
        mp = motif_params(rng, c["kind"])
        _motif_move(c, mp, evo)
        ops.append("motif:" + mp["motif"])
    else:
        for _ in range(int(rng.integers(1, 4)) if body_moves is None else int(body_moves)):
            op = rng.choice(["bump", "bump", "ripple", "offset"])
            _body_move(c, op, rng, strength)
            ops.append(op)
    c["op"], c["parents"] = "mutate:" + "+".join(ops), [g["id"]]
    return c


AXLE_KEEP_MM = 15.0      # channel motifs fade out within this of each load station: axles, Ref A (DECISIONS X11, X11b)


def _axle_fade(x, genes, evo=None):
    """1 away from the body's load stations, 0 at them (smooth). The stations are where the builder lands a load path
    on the body:
    - the two axles: the wheel supports (support_engine);
    - Ref A: the printed nose is glued to the foam there, and that face carries the front wing's loads
      (nose_split; legality.nose_joint_checks). The joint cannot move behind Ref A: the body behind it is the
      block's foam.
    Measured: catamarans at half strength at Ref A left glued faces of 113 and 131 mm2, at 0.58 and 0.63 MPa
    against the foam's 0.5 (team car 259 mm2, 0.17 MPa) (DECISIONS X11b, 2026-11-28)."""
    import component_contract as cc
    d = decode(genes, evo)
    f = np.ones(np.shape(x))
    for xa in (d["x_front"], d["x_front"] + d["W"], cc.ref_plane_A(d["x_front"])):
        f = f * (1.0 - _smooth_box(np.asarray(x, float), xa - AXLE_KEEP_MM, xa + AXLE_KEEP_MM, 8.0))
    return f


def _motif_move(c, mp, evo=None):
    """Insert a motif into a genome's own numbers: on the surfaces' grids (raise the bottom for a channel open below,
    pull the side in for a side channel) or on the level set's coefficients (carve the motif's air)."""
    b = c["body"]
    if c["kind"] == "surfaces":
        import freeform as fr
        nu, nv, nw = b["nu"], b["nv"], b["nw"]
        t = np.linspace(0, 1, nu)[:, None]
        inx = _smooth_box(t, mp["x0"], mp["x1"], mp["e"] / (b["x_rear_mm"] - b["x_tip_mm"]))
        if mp["motif"] in ("tunnel", "catamaran"):
            inx = inx * _axle_fade(b["x_tip_mm"] + t * (b["x_rear_mm"] - b["x_tip_mm"]), c["genes"], evo)
        B = np.asarray(b["bottom"], float).reshape(nu, nv)
        S = np.asarray(b["side"], float).reshape(nu, nw)
        if mp["motif"] in ("tunnel", "catamaran"):
            y = np.linspace(0, fr.Y_MAX_MM, nv)[None, :]
            B += mp["h"] * inx * _smooth_box(y, -1.0, mp["w"], mp["e"])
        elif mp["motif"] == "side_channel":
            z = np.linspace(0, fr.Z_MAX_MM, nw)[None, :]
            S -= min(mp["w"], 10.0) * inx * _smooth_box(z, mp["z0"] - 0.5 * mp["h"], mp["z0"] + 0.5 * mp["h"], mp["e"])
        b["bottom"], b["side"] = B.ravel().tolist(), np.maximum(S, 0).ravel().tolist()
    else:
        import levelset_body as lsb
        L = lsb.LevelSetBody.from_dict(b)
        n = L.shape
        X, Y, Z = np.meshgrid(*[L.origin[a] + L.h * np.arange(n[a]) for a in range(3)], indexing="ij")
        C = L.c()
        if mp["motif"] in ("tunnel", "catamaran"):
            # a channel open below, cut up from the body's own underside at each station (the lowest inside node of
            # that x slice), not from a fixed height: a body that does not reach the ground still gets its channel
            inside = C < 0
            zb = np.where(inside.any((1, 2)), np.where(inside, Z, np.inf).min((1, 2)), np.inf)[:, None, None]
            t = (X - L.x_tip_mm) / (L.x_rear_mm - L.x_tip_mm)
            inx = _smooth_box(t, mp["x0"], mp["x1"], mp["e"] / (L.x_rear_mm - L.x_tip_mm)) * _axle_fade(X, c["genes"], evo)
            air = np.minimum(mp["w"] - np.abs(Y), zb + mp["h"] - Z)           # > 0 inside the channel
            C = np.where(inx > 0.5, np.maximum(C, air), C)
        else:
            body = lambda X_, Y_, Z_: C                          # carve on the node values (the coefficients)
            d = {"freeform": {"x_tip_mm": L.x_tip_mm, "x_rear_mm": L.x_rear_mm}}
            C = motif_field(body, d, mp)(X, Y, Z)
        c["body"] = L.with_coef(C).as_dict()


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
            si, sj = rng.uniform(0.8, 5.0), rng.uniform(0.8, 3.0)
            amp = rng.normal(0, 2.5 * strength)
            bump = amp * np.exp(-0.5 * (((a0 - ci) / si) ** 2 + ((a1 - cj) / sj) ** 2))
            G += -bump if which == 1 else bump               # + is outward on every surface
        elif op == "ripple":
            for G, sgn in ((T, 1), (B, -1), (S, 1)):
                from scipy import ndimage
                G += sgn * ndimage.gaussian_filter(rng.normal(0, 1.0 * strength, G.shape), 1.5) * 2.0
        else:
            dlt = rng.normal(0, 0.8 * strength)
            T += dlt; B -= dlt; S += dlt
        b["top"], b["bottom"], b["side"] = T.ravel().tolist(), B.ravel().tolist(), np.maximum(S, 0).ravel().tolist()
    else:
        import levelset_body as lsb
        L = lsb.LevelSetBody.from_dict(b)
        C = L.c()
        I, J, K = np.meshgrid(*[np.arange(n) for n in C.shape], indexing="ij")
        if op == "bump":
            # a node near the surface: a bump grows or shrinks the body there
            near = np.argwhere(np.abs(C) < 2.5 * LS_H)
            ci = near[rng.integers(len(near))] if len(near) else np.array(C.shape) // 2
            s = rng.uniform(1.0, 5.0)
            amp = rng.normal(0, 2.5 * strength)
            C -= amp * np.exp(-0.5 * ((I - ci[0]) ** 2 + (J - ci[1]) ** 2 + (K - ci[2]) ** 2) / s ** 2)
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
    c = copy.deepcopy(a)
    x = np.where(rng.random(len(a["genes"])) < 0.5, a["genes"], b["genes"])
    c["genes"] = [float(v) for v in x]
    d = decode(x, evo)
    x_tip, x_rear = frame(d)
    t0 = rng.uniform(0.25, 0.75)
    width = rng.uniform(0.04, 0.15)
    axis = rng.choice(["x", "x", "x", "z"])
    sm = lambda t: np.clip((t - t0) / width + 0.5, 0, 1) ** 2 * (3 - 2 * np.clip((t - t0) / width + 0.5, 0, 1))
    if a["kind"] == "surfaces":
        nu, nv, nw = a["body"]["nu"], a["body"]["nv"], a["body"]["nw"]
        for k, shp in (("top", (nu, nv)), ("bottom", (nu, nv)), ("side", (nu, nw))):
            A_ = np.asarray(a["body"][k], float).reshape(shp); B_ = np.asarray(b["body"][k], float).reshape(shp)
            t = np.linspace(0, 1, shp[0])[:, None] if axis == "x" else np.linspace(0, 1, shp[1])[None, :]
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
    c["op"], c["parents"] = f"cross:{axis}", [a["id"], b["id"]]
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
        f = np.maximum(f, -(at(D_a, X, Y, Z) - AIR_M))                     # out of rule air
        return _smin(f, at(D_s, X, Y, Z) - SOLID_M, CSG_BLEND_MM)           # required solid in
    g = copy.deepcopy(g)
    if g["kind"] == "surfaces":
        g["body"] = to_surfaces(fn, d).as_dict()
    else:
        import levelset_body as lsb
        L = lsb.LevelSetBody.from_dict(g["body"])
        n = L.shape
        X, Y, Z = np.meshgrid(*[L.origin[a] + L.h * np.arange(n[a]) for a in range(3)], indexing="ij")
        g["body"] = L.with_coef(fn(X, Y, Z, base=L.c())).as_dict()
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
    for f in ("body_half.stl", "parts/nose.stl"):
        if (car_dir / f).exists():
            m = trimesh.load(car_dir / f, force="mesh")
            if m.bounds[1][0] < 1.0:
                m.apply_scale(1e3)
            meshes.append(m)
    if not meshes:
        raise FileNotFoundError(f"no built body in {car_dir}")
    g = copy.deepcopy(g)
    b = g["body"]
    if g["kind"] == "surfaces":
        ff = fr.fit(meshes, b["x_tip_mm"], b["x_rear_mm"], b["nu"], b["nv"], b["nw"])
        g["body"] = dict(ff.as_dict(), bspline=True)
    else:
        import levelset_body as lsb
        L = lsb.LevelSetBody.from_dict(b)
        m = trimesh.util.concatenate(meshes)
        n = L.shape
        X, Y, Z = np.meshgrid(*[L.origin[a] + L.h * np.arange(n[a]) for a in range(3)], indexing="ij")
        P = np.c_[X.ravel(), np.abs(Y.ravel()), Z.ravel()]
        lo, hi = m.bounds[0] - 3 * L.h, m.bounds[1] + 3 * L.h
        near = np.all((P >= lo) & (P <= hi), axis=1)
        f = np.full(len(P), 3.0 * L.h)                       # far from the car: air, capped
        sd = np.concatenate([trimesh.proximity.signed_distance(m, P[near][i:i + 4000])
                             for i in range(0, int(near.sum()), 4000)]) if near.any() else np.zeros(0)
        f[near] = np.clip(-sd, -3.0 * L.h, 3.0 * L.h)       # trimesh: + inside; the field: - inside
        from scipy import ndimage
        C = ndimage.spline_filter(f.reshape(n), order=3, mode="nearest")
        g["body"] = L.with_coef(C).as_dict()
    g["fitted_from_build"] = True
    return g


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
