"""The DAFoam drag (and lift) gradient -> the race-time gradient in the REAR WING's and its STRUTS' numbers
(carhybrid/METHOD.md section 3; owner 2026-11-28: the wing and strut numbers in our hybrid, with a DAFoam-based
gradient).

    python carhybrid/wing_grad.py <evolution checkout> <car folder> <dafoam_sens.npz>[,<frame 2 npz>,...] <out json>
         [--names rw_chord,rw_rise,...] [--delta 0.05] [--d20 N] [--l20 N] [--one-sided]

car folder: make_car.py's <out>: <out>/rec.json and <out>/evo/parts/rwing_ctx.pkl (evo_patches/rear_wing_shape.py
W8: the wing engine's inputs: the design, the body, the parts it keeps clear of).

The numbers s_j in [-1, 1] are each searched parameter's place in its range (search/layout/layout_params.json lo..hi):
theta_j = mid_j + s_j * half_j. Default: every continuous rear-wing and strut number of mode shape or evolve
(DEFAULT_NAMES; rwsup_root is not here: it picks the support's topology, which is evolution's and the layout
search's to change, not a gradient's).

How: for each number the wing and its struts are REBUILT by the engine itself (rear_wing_engine.build, with every rule
it applies: placement, T7.9, T9.4-T9.7, the strict span, the struts' stress sizing) at theta_j +- delta * half_j. Each
DAFoam surface point on the wing or a strut moves along the outward normal at V_ij = d sd_i / d s_j (mm per unit),
V = the motion of the point's own part: its signed distance, or, where the point ends up inside the moved part, the displacement along the point's normal (nd).
  dD/ds_j = 2 sum_i (G_i . n_i) V_ij (whole car, x 1e-3 for mm -> m), dL/ds_j the same from dL_dXs,
  dm/ds_j = d(parts volume x 2 x ABS density)/ds_j,
  dT/ds_j = dT/dD dD/ds_j + dT/dL dL/ds_j + dT/dm dm/ds_j (the race model's partials at this car, as grad.py).
A number whose + or - build changes the wing's topology (a support moved to another root, the wing moved forward for
its supports, supported / unsupported) gets a one-sided derivative from the side that stays on the branch
("one_sided"); with both sides off the branch it is at a topology boundary and gets none (null, listed in
"branch_change"): the adjoint loop then holds it, and evolution's discrete moves are what change it.
Metric: as grad.py's, M_jk = 2 sum V_j V_k dA over an area-weighted sample of the parts' own surface ("metric_mm2",
"surface_area_mm2"), so the loop measures wing and body steps in the same mm of surface motion.
"""
from __future__ import annotations

import dataclasses, json, pickle, sys, time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

DEFAULT_NAMES = ("rw_chord", "rw_half_span", "rw_x_le", "rw_lift", "rw_rise", "rw_rise_p", "rw_sweep", "rw_sweep_p",
                 "rw_tip_chord_ratio",
                 "rwsup_out", "rwsup_fwd", "rwsup_leave", "rwsup_arrive", "rwsup_chord", "rwsup_thick", "rwsup_flare",
                 "rwsup_round", "rwsup_mid_x", "rwsup_mid_y", "rwsup_mid_z", "rwsup_swell")
METRIC_SAMPLES = 3000     # area-weighted sample of the wing's and struts' own surface for the metric
ON_WING_MM = 0.3          # a DAFoam point within this of the wing or a strut (and nearer it than the body) is on it
# A number whose surface motion is not linear over the step: the one-sided motions V+ and V- (on the exposed metric
# sample) differ by more than this share of their mean size. Held like a topology change (the loop's held numbers).
# Why: the support engine redesigns the strut on every build, and some numbers move its foot in jumps. On the team
# car, rw_rise moved the strut's bottom 0.26 mm on one step and 0.98 mm on the next; the one-sided chains read -308
# and +1605 mm^3 per unit against a smooth +966 / +1058 for the volume (2026-11-28). No linear map is right there,
# and the central difference landed at 0.66 of the truth. Smooth numbers read ~0.0-0.2 (to be confirmed per car).
NONSMOOTH_MAX = 0.5
ND_FACING_MIN = 0.5       # a hit counts only on a face whose normal is within 60 degrees of the point's own
ND_MAX_MM = 3.0           # the normal-line search for a part's moved surface reaches this far either way (mm)
CLIP_SHARE = 0.05         # a side moving the surface less than this share of the other side's motion is a clip


def ranges(evo):
    P = json.loads((Path(evo) / "search" / "layout" / "layout_params.json").read_text())["params"]
    return {q["name"]: (float(q["lo"]), float(q["hi"])) for q in P if q.get("lo") is not None and q.get("hi") is not None}


def field_of(name):
    """(where, field) on the RearWingDesign for a layout_params name: ("rw", field) or ("sup", field)."""
    from make_car import RW_KEYS, SUP_KEYS
    if name in RW_KEYS:
        return "rw", RW_KEYS[name]
    if name.startswith("rwsup_") and name[6:] in SUP_KEYS:
        return "sup", SUP_KEYS[name[6:]]
    raise SystemExit(f"wing_grad: unknown number {name!r}")


def get_theta(design, name):
    w, f = field_of(name)
    return float(getattr(design.support if w == "sup" else design, f))


def with_theta(design, name, value):
    w, f = field_of(name)
    if w == "sup":
        return dataclasses.replace(design, support=dataclasses.replace(design.support, **{f: float(value)}))
    return dataclasses.replace(design, **{f: float(value)})


def topology(info):
    st = info.get("struts") or []
    return (bool(info.get("supported")), tuple(round(float(p.get("root", 1.0)), 2) for p in st),
            round(float(info.get("moved_forward_for_supports_mm", 0.0)), 3),
            round(float(info.get("narrowed_for_supports_mm", 0.0)), 3))


CHUNK = 1500              # points per proximity query (trimesh's candidate-face memory limit on the dense struts)


def closest(mesh, P):
    """trimesh.proximity.closest_point in chunks: (points, distances, triangle ids)."""
    import trimesh
    out = [trimesh.proximity.closest_point(mesh, P[i:i + CHUNK]) for i in range(0, len(P), CHUNK)]
    if not out:
        return np.zeros((0, 3)), np.zeros(0), np.zeros(0, int)
    return np.concatenate([o[0] for o in out]), np.concatenate([o[1] for o in out]), np.concatenate([o[2] for o in out])


def signed(mesh, P):
    """trimesh.proximity.signed_distance in chunks (positive inside)."""
    import trimesh
    if not len(P):
        return np.zeros(0)
    return np.concatenate([trimesh.proximity.signed_distance(mesh, P[i:i + CHUNK]) for i in range(0, len(P), CHUNK)])


class Built:
    """One engine build: its parts (mm, right halves) and the signed distance to their union."""

    def __init__(self, rwe, design, ctx):
        res = rwe.build(design, ctx["body"], ctx["x_front_mm"], ctx["W_mm"], ctx["wheel_rear"],
                        clear_of=ctx["clear_of"], forward_parts=ctx["forward_parts"])
        self.info, self.gates = res["info"], res["gates"]
        self.parts = []
        for m in [res["wing"]] + list(res["struts"]):
            q = m.copy(); q.apply_scale(1e3); self.parts.append(q)
        self.volume_mm3 = float(sum(abs(p.volume) for p in self.parts))   # the builder's mass model: parts summed
        self.zmom_mm4 = float(sum(abs(p.volume) * p.center_mass[2] for p in self.parts))   # its first moment in z
        self.topo = topology(self.info)
        self._union = None

    @property
    def union_volume_mm3(self):
        """The volume inside the union of the parts: what the flow (and the surface chain) sees. Differs from
        volume_mm3 by the overlap of the struts with the wing, which a move such as rw_rise changes."""
        if self._union is None:
            import manifold3d as mf
            Ms = [mf.Manifold(mf.Mesh(vert_properties=np.asarray(q.vertices, np.float32),
                                      tri_verts=np.asarray(q.faces, np.uint32))) for q in self.parts]
            self._union = float(abs(mf.Manifold.batch_boolean(Ms, mf.OpType.Add).volume()))
        return self._union

    def union_moment_mm4(self, zc):
        """The integral of (z - zc) over the union's volume (mm^4): the exact test's second reference. Unlike the
        volume, it does not cancel for a move that is mostly a translation (rw_lift moves the strut: +238 and -224 mm^3
        for a net 14, so the volume test asks for a small difference of two large terms)."""
        import manifold3d as mf
        Ms = [mf.Manifold(mf.Mesh(vert_properties=np.asarray(q.vertices, np.float32),
                                  tri_verts=np.asarray(q.faces, np.uint32))) for q in self.parts]
        m = mf.Manifold.batch_boolean(Ms, mf.OpType.Add).to_mesh()
        V = np.asarray(m.vert_properties, float)[:, :3]
        T = V[np.asarray(m.tri_verts, int)]
        vol = np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])) / 6.0      # signed tets from the origin
        zbar = T[:, :, 2].sum(1) / 4.0                                              # tet centroid z (apex at 0)
        return float(np.sum(vol * (zbar - zc)))

    def sd(self, P, own=None):
        """Signed distance (positive inside). own=None: to the union (max over the parts). own = each point's part
        index: to that part alone, so a point moves with its own part. The union's max made strut-side points just
        under the wing read as moving whenever a build moved the wing over them: a band one step wide at every
        junction that biased the central difference (rw_rise: 634 against 1005 mm^3 per unit, 2026-11-28)."""
        if own is None:
            return np.max([signed(p, P) for p in self.parts], axis=0)
        out = np.zeros(len(P))
        for k, q in enumerate(self.parts):
            i = np.flatnonzero(own == k)
            if len(i):
                out[i] = signed(q, P[i])
        return out


    def nd(self, P, Nn, own):
        """The displacement of each point's own part along the point's base normal (mm, + outward): where the line
        x + t n meets that part's surface, the hit nearest to x (|t| <= ND_MAX_MM). Falls back to the signed distance
        where the line misses. Why not the signed distance: from inside a thin part it measures to the nearest wall.
        When a strut lengthens, its old top face lies inside the new strut, and the distance reads the strut's side
        a fraction of a mm away, not the top it moved to: rw_lift read 0.15 of the true volume change, with a
        linear map (2026-11-29)."""
        out = self.sd(P, own)
        for k, q in enumerate(self.parts):
            i = np.flatnonzero(own == k)
            if not len(i):
                continue
            O = P[i] - Nn[i] * ND_MAX_MM
            loc, ri, tri = q.ray.intersects_location(O, Nn[i], multiple_hits=True)
            if not len(ri):
                continue
            t = np.einsum("ij,ij->i", loc - P[i][ri], Nn[i][ri])
            best = np.full(len(i), np.inf)
            # only the surface facing the same way: where a part is thinner than the move (the wing's trailing edge,
            # NACA 0015 thinning to nothing) the line also meets the opposite face, a fraction of a mm away
            # (2026-11-29: rw_lift read -0.50 of the truth, and rwsup_out turned non-smooth, without this)
            facing = np.einsum("ij,ij->i", q.face_normals[tri], Nn[i][ri]) > ND_FACING_MIN
            ok = (np.abs(t) <= ND_MAX_MM) & facing
            np.minimum.at(best, ri[ok], np.abs(t[ok]))
            tb = np.full(len(i), np.nan)
            for r_, t_ in zip(ri[ok], t[ok]):
                if abs(t_) <= best[r_] + 1e-12:
                    tb[r_] = t_
            # only where the point ends up INSIDE the moved part: there the signed distance reaches the nearest wall,
            # not the face that moved. Outside, the signed distance is the normal motion, and on the struts' curved
            # fillets the line could find another patch facing the same way (with nd everywhere, 7 strut numbers
            # that were smooth at 0.03-0.30 read 0.7-1.2, 2026-11-29)
            hit = np.isfinite(tb) & (out[i] > 0)
            out[i[hit]] = tb[hit]
        return out


def main(evo, car, sens_p, out_p, names=None, delta=0.05, d20=None, l20=None, one_sided=False, quiet=False,
         want_union=False, union_zc=None):
    t_start = time.time()
    import grad as G
    fr, SL, SS = G.evo_import(evo)
    import rear_wing_engine as rwe
    import trimesh
    import component_contract as cc
    import assembly as AS
    car = Path(car)
    rec = json.loads((car / "rec.json").read_text())
    ctx = pickle.loads((car / "evo" / "parts" / "rwing_ctx.pkl").read_bytes())
    design0 = ctx["design"]
    R = ranges(evo)
    names = list(names or DEFAULT_NAMES)
    rho = cc.DENSITY_G_CM3[AS.PART_MATERIAL] * 1e-3          # g per mm^3

    base = Built(rwe, design0, ctx)
    body = ctx["body"].copy(); body.apply_scale(1e3)
    paths = [p for p in str(sens_p).split(",") if p]
    frames = []
    for p in paths:
        S = np.load(p)
        X = S["Xs"] * 1e3
        Gs = [S["dD_dXs"]] + ([S["dL_dXs"]] if "dL_dXs" in S.files else [])
        # only points near the wing's box can be on it (the body has ~10^5 more): test those
        lo_, hi_ = np.min([q.bounds[0] for q in base.parts], 0) - 1.0, np.max([q.bounds[1] for q in base.parts], 0) + 1.0
        near = np.flatnonzero(np.all((X >= lo_) & (X <= hi_), axis=1))
        dw = np.full(len(X), np.inf); db = np.full(len(X), np.inf)
        dw[near] = np.min([closest(q, X[near])[1] for q in base.parts], axis=0)
        db[near] = closest(body, X[near])[1]
        on = (dw < ON_WING_MM) & (dw < db)
        Q = X[on]
        # outward normals of the parts at the points (the nearest part's face normal)
        best, nrm, own = np.full(len(Q), np.inf), np.zeros((len(Q), 3)), np.zeros(len(Q), int)
        for j, q in enumerate(base.parts):
            _, dist, tri = closest(q, Q)
            k = dist < best
            best[k], nrm[k], own[k] = dist[k], q.face_normals[tri[k]], j
        Wn = np.stack([(g[on] * nrm).sum(1) for g in Gs], 1)       # N/m along the outward normal
        frames.append({"npz": str(p), "Q": Q, "Wn": Wn, "own": own, "nrm": nrm, "n_on_wing": int(on.sum()), "n_total": int(len(X)),
                       "D_N": float(S["D_N"]) if "D_N" in S.files else None,
                       "L_N": float(S["L_N"]) if "L_N" in S.files else None, "has_lift": len(Gs) > 1})
    have_lift = all(f["has_lift"] for f in frames)
    sd0 = [base.nd(f["Q"], f["nrm"], f["own"]) for f in frames]
    # the metric's surface: an area-weighted sample of the parts' own triangles (fixed seed: the same sample per car)
    allc = np.concatenate([q.triangles_center for q in base.parts]); allA = np.concatenate([q.area_faces for q in base.parts])
    rng = np.random.default_rng(20261128)
    pick = rng.choice(len(allc), size=min(METRIC_SAMPLES, len(allc)), replace=False, p=allA / allA.sum())
    Sc = allc[pick]
    Sown = np.concatenate([np.full(len(q.faces), j) for j, q in enumerate(base.parts)])[pick]
    Snrm = np.concatenate([q.face_normals for q in base.parts])[pick]
    Sw = np.full(len(Sc), allA.sum() / len(Sc))               # each sample stands for an equal share of the area
    Ssd0 = base.nd(Sc, Snrm, Sown)
    # the exposed part of the sample, for the smoothness check: not on or in another part, not on the body
    expo = signed(body, Sc) < -0.05
    for j, q in enumerate(base.parts):
        o = Sown != j
        expo[o] &= signed(q, Sc[o]) < -0.05
    Vcols = {}

    rows, dD, dL, dm, dmz, branch, clipped = [], [], [], [], [], [], {}
    for name in names:
        lo, hi = R[name]
        half = 0.5 * (hi - lo)
        th0 = get_theta(design0, name)
        s0 = (th0 - 0.5 * (lo + hi)) / half if half > 0 else 0.0
        hp = min(delta, 1.0 - s0) if not one_sided else min(delta, 1.0 - s0)
        hm = 0.0 if one_sided else min(delta, 1.0 + s0)
        hp, hm = (hp if hp > 1e-6 else 0.0), (hm if hm > 1e-6 else 0.0)    # round-off at a range edge is no step
        if hp <= 1e-6 and hm <= 1e-6:
            rows.append({"name": name, "s": s0, "skipped": "range of zero width"}); dD.append(None); dL.append(None); dm.append(None); dmz.append(None)
            continue
        if hp <= 1e-6:                                      # at the top of its range: one-sided downwards
            hp, hm = 0.0, min(delta, 1.0 + s0)
        t1 = time.time()
        bp = Built(rwe, with_theta(design0, name, th0 + hp * half), ctx) if hp > 0 else base
        bm = Built(rwe, with_theta(design0, name, th0 - hm * half), ctx) if hm > 0 else base
        row = {"name": name, "theta": th0, "s": s0, "h_plus": hp, "h_minus": hm, "build_s": round(time.time() - t1, 1)}
        # a side whose build changes the topology (another support root, the wing moved forward, unsupported) is not
        # on this branch: the derivative is taken one-sided from the other side; with both sides off the branch the
        # number is AT a topology boundary and gets none (evolution's discrete moves own it: carhybrid/EVOLUTION.md)
        offp, offm = bp.topo != base.topo, bm.topo != base.topo
        if offp or offm:
            row["branch_change"] = {"base": base.topo, "plus": bp.topo, "minus": bm.topo}
            if offp and offm or (offp and hm <= 0) or (offm and hp <= 0):
                branch.append(name); dD.append(None); dL.append(None); dm.append(None); dmz.append(None); rows.append(row)
                continue
            row["one_sided"] = "minus" if offp else "plus"
            if offp:
                bp, hp = base, 0.0
            else:
                bm, hm = base, 0.0
        sP = bp.nd(Sc, Snrm, Sown) if hp > 0 else Ssd0
        sM = bm.nd(Sc, Snrm, Sown) if hm > 0 else Ssd0
        w_ = Sw[expo]
        nrm_ = lambda v: float(np.sqrt(np.sum(w_ * v * v)))
        if hp > 0 and hm > 0 and expo.any():
            # a side that does not move the surface is a clip in the builder (the chord against the room behind Ref B,
            # the lift at 0): the number is AT a bound there. Its derivative is the moving side's, and the loop treats
            # the clipped side as a face (loop.direction's faces): before, such numbers read 2.00 and were held
            # (6 of the 8 wing numbers on the team wing, 2026-11-28)
            mp_, mm_ = nrm_((sP - Ssd0)[expo]) / hp, nrm_((Ssd0 - sM)[expo]) / hm
            if min(mp_, mm_) < CLIP_SHARE * max(mp_, mm_):
                side = "plus" if mp_ < mm_ else "minus"
                row["clipped"] = side; clipped[name] = side
                if side == "plus":
                    bp, hp, sP = base, 0.0, Ssd0
                else:
                    bm, hm, sM = base, 0.0, Ssd0
        if hp > 0 and hm > 0 and expo.any():                 # smoothness: the two one-sided motions must agree
            Vp_, Vm_ = (sP - Ssd0)[expo] / hp, (Ssd0 - sM)[expo] / hm
            nl_how = "the plus and minus steps"
        elif expo.any():
            # one-sided (a range edge, a topology change or a clip): one more build at half the step on the moving
            # side, and the two one-sided motions must agree (rw_lift, one-sided at 0, read 0.14 of the truth)
            sg, hh = (1.0, hp) if hp > 0 else (-1.0, hm)
            bh = Built(rwe, with_theta(design0, name, th0 + sg * 0.5 * hh * half), ctx)
            if bh.topo != base.topo:
                Vp_ = Vm_ = None
                row["held"] = "topology changes within half a step"
            else:
                full = sP if hp > 0 else sM
                Vp_, Vm_ = sg * (full - Ssd0)[expo] / hh, sg * (bh.nd(Sc, Snrm, Sown) - Ssd0)[expo] / (0.5 * hh)
            nl_how = "the step and half the step"
        else:
            Vp_ = Vm_ = None
        if Vp_ is not None:
            scale = 0.5 * (nrm_(Vp_) + nrm_(Vm_))
            row["nonsmooth"] = nl = nrm_(Vp_ - Vm_) / scale if scale > 1e-12 else 0.0
            if nl > NONSMOOTH_MAX:
                row["held"] = f"surface motion not linear over the step ({nl:.2f} > {NONSMOOTH_MAX}, {nl_how})"
        if row.get("held"):
            clipped.pop(name, None)
            branch.append(name); dD.append(None); dL.append(None); dm.append(None); dmz.append(None); rows.append(row)
            if not quiet:
                print(json.dumps({"name": name, "held": row["held"]}), flush=True)
            continue
        hs = hp + hm
        Vcols[name] = (sP - sM) / hs                         # mm per unit s on the metric's sample
        rD, rL, gross = 0.0, 0.0, 0.0
        for k, f in enumerate(frames):
            sp_ = bp.nd(f["Q"], f["nrm"], f["own"]) if hp > 0 else sd0[k]
            sm_ = bm.nd(f["Q"], f["nrm"], f["own"]) if hm > 0 else sd0[k]
            V = (sp_ - sm_) / hs                             # mm per unit s, outward
            rD += 2.0 * float(f["Wn"][:, 0] @ V) * 1e-3
            gross += 2.0 * float(np.abs(f["Wn"][:, 0]) @ np.abs(V)) * 1e-3 / len(frames)
            if have_lift:
                rL += 2.0 * float(f["Wn"][:, 1] @ V) * 1e-3
        dD.append(rD / len(frames)); dL.append(rL / len(frames) if have_lift else 0.0)
        dm.append(2.0 * rho * (bp.volume_mm3 - bm.volume_mm3) / hs)
        dmz.append(2.0 * rho * (bp.zmom_mm4 - bm.zmom_mm4) / hs)
        row.update(dD_ds_N=dD[-1], dL_ds_N=dL[-1], dm_ds_g=dm[-1], gross_D_N=gross)
        if want_union:                                       # the exact test's reference (tests/wing_grad_exact.py)
            row["dvol_union_mm3"] = 2.0 * (bp.union_volume_mm3 - bm.union_volume_mm3) / hs
            if union_zc is not None:
                row["dmom_union_mm4"] = 2.0 * (bp.union_moment_mm4(union_zc) - bm.union_moment_mm4(union_zc)) / hs
        rows.append(row)
        if not quiet:
            print(json.dumps({k: (round(v, 6) if isinstance(v, float) else v) for k, v in row.items()}), flush=True)

    # the race model's partials, as grad.py
    m = rec["mass"]
    lead = float(m.get("lead_g", 0.0) or 0.0)
    D20 = float(d20) if d20 is not None else (float(rec["D20_N"]) if rec.get("D20_N") is not None else
          (2.0 * float(np.mean([f["D_N"] for f in frames])) if all(f["D_N"] is not None for f in frames) else 0.36))
    L20 = float(l20) if l20 is not None else (float(rec["L20_N"]) if rec.get("L20_N") is not None else
          (2.0 * float(np.mean([f["L_N"] for f in frames])) if all(f["L_N"] is not None for f in frames) else 0.0))
    RT = G.race_fn(SL, rec)
    T0 = RT(D20, L20)
    h = 1e-3
    dT_dD = (RT(D20 + h, L20) - RT(D20 - h, L20)) / (2 * h)
    dT_dL = (RT(D20, L20 + h) - RT(D20, L20 - h)) / (2 * h) if have_lift else 0.0
    import com_grad as CG                                   # mass and the COM's height (owner 2026-11-29)
    _T0c, dT_dm, dT_dz = CG.partials(SL, rec, D20, L20)
    dzc = [None if c is None else float(CG.mass_com_term([c], [cz], rec, dT_dm, dT_dz)[1][0]) for c, cz in zip(dm, dmz)]
    dT = [None if a is None else dT_dD * a + dT_dL * b + float(CG.mass_com_term([c], [cz], rec, dT_dm, dT_dz)[0][0])
          for a, b, c, cz in zip(dD, dL, dm, dmz)]
    if lead > 0:
        dT_dm = 0.0
    g = np.array([0.0 if v is None else v for v in dT])
    gN = float(np.linalg.norm(g))
    # the wing numbers' surface-displacement metric (as grad.py's for the body; both halves): M_jk = 2 sum V_j V_k dA
    Vm = np.stack([Vcols.get(nm, np.zeros(len(Sc))) for nm in names], 1)
    Mw = 2.0 * Vm.T @ (Vm * Sw[:, None])
    area_w = 2.0 * float(allA.sum())
    out = {"names": names, "s": [r.get("s") for r in rows], "theta": [r.get("theta") for r in rows],
           "ranges": {n: R[n] for n in names}, "delta": delta, "one_sided": one_sided,
           "n_frames": len(frames), "n_points_on_wing": int(np.mean([f["n_on_wing"] for f in frames])),
           "base_topology": base.topo, "branch_change": branch, "clipped": clipped,
           "D20_N_used": D20, "L20_N_used": L20, "T0_s": T0, "dT_dD_s_per_N": dT_dD, "dT_dL_s_per_N": dT_dL,
           "dT_dm_s_per_g": dT_dm, "lead_g": lead, "dT_dzcom_s_per_mm": dT_dz, "dzcom_ds_mm": dzc,
           "dD_ds_N": dD, "dL_ds_N": dL if have_lift else None, "dm_ds_g": dm, "dT_ds_s": dT,
           "norm_dT_ds_s": gN, "direction": (-g / gN).tolist() if gN > 0 else None, "rows": rows,
           "metric_mm2": Mw.tolist(), "surface_area_mm2": area_w, "metric_samples": int(len(Sc)),
           "rms_mm_per_unit": np.sqrt(np.clip(np.diag(Mw), 0, None) / area_w).tolist(),
           "run_s": round(time.time() - t_start, 1)}
    Path(out_p).write_text(json.dumps(out, indent=1, default=float))
    if not quiet:
        print(json.dumps({k: out[k] for k in ("n_points_on_wing", "base_topology", "branch_change", "T0_s",
                                              "norm_dT_ds_s", "run_s")}, default=float))
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 4 or a[0] in ("-h", "--help"):
        print(__doc__); sys.exit(0)
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    main(*a[:4], names=(opt("--names") or "").split(",") if opt("--names") else None,
         delta=float(opt("--delta") or 0.05), d20=opt("--d20"), l20=opt("--l20"), one_sided="--one-sided" in a)
