"""Evolution + adjoint over whole cars, two body representations side by side (carhybrid/EVOLUTION.md).

    python carhybrid/evolve.py init <campaign> [--kinds surfaces,levelset] [--seeds 8] [--gens 12] [--jobs 20]
                                    [--seed 20261128] [--gens-adjoint-from 1] [--retune]
                                    [--layouts <bo.py layouts json>] [--freeze-layout]
                                    [--bo-children N] [--bo-mode operator|champion]
        where the layout search sits (ARCHITECTURES §4b): none (default; BO-0), --layouts warm start (BO-2),
        --layouts + --freeze-layout (BO-1), --bo-children N (BO-4, operator) or with --bo-mode champion (BO-3)
                                    [--grad-backend github|aws] [--inheritance lamarck|baldwin] [--frames 1|2]
    python carhybrid/evolve.py advance <results dir> <run id>      (exit 0 next generation written: NEXT_BATCH= and,
                                    with the aws backend, NEXT_AWS_BATCH=; 5 waiting for the generation's other half;
                                    3 campaign done)
    python carhybrid/evolve.py status <campaign>
    python carhybrid/evolve.py share <results dir of a generation> <campaign>   (the same seeds' scores, copied)
    python carhybrid/evolve.py polish <campaign> [--top 2] [--grad-backend aws] [--max-iter 10]   (architecture A)
    init --arch A | B | D (carhybrid/ARCHITECTURES.md; default B)
    python carhybrid/evolve.py screen <rec.json> <case json> <out result.json>   (in the job; a no-op unless a case
                                    carries "screen", which no batch writes any more: DECISIONS X12)

State: carhybrid/evolve/<campaign>/state.json; genomes in carhybrid/evolve/<campaign>/genomes/<id>.json (written back
after the job's projection: Lamarckian); batches in carhybrid/evolve/batches/<batch>.json (the workflow reads them).
A case: {"name", "type": "evo", "mode": "score" | "grad", "genome": <path>, "kind", "k", "bg_div" (grad)}.

Per generation and representation (its share of the jobs): more frames for the most promising single-frame cars, two
adjoint children of the best elite along its last gradient (LOOP.md's metric direction, its own trust radius), one
gradient for the elite that steps next, and new children (crossover p 0.4, else mutation) of tournament parents.
A car's value: its mean race time over its frames (the CFD and the race model: nothing else judges a car), SE from
the pooled frame scatter (prior 0.69 ms on 20 dof, DECISIONS E15). Archive: quality-diversity on LEARNED descriptors
(DECISIONS X12): each scored body's own shape (its signed field on a fixed grid) projected onto the principal
components of the representation's scored bodies; the fastest car, then every car farther than d in that space from
every faster elite, d set so the archive holds N_ELITES. No descriptor is chosen by a person; an elite needs >= 2
frames.
"""
from __future__ import annotations

import copy, json, os, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EVO = HERE / "evolve"
sys.path.insert(0, str(HERE))
import genome as GN  # noqa: E402

# One design's frame-to-frame race-time scatter (unpaired), production mesh. Pooled from two measurements:
# seedevo's team-derived seeds, 0.78 ms on 6 dof, and gate G4 on organic seeds (org_noise, GitHub run 46190219907:
# 5 seeds x 3-4 frames), 0.65 ms on 14 dof. The pooled value is 0.69 ms on 20 dof (DECISIONS E15).
# 2026-11-29 (DECISIONS M1): both measurements used the old frames (k x 0.37 mm), where frames 0/2 and 1/3 were nearly the
# same mesh, so each counted about twice the independent information it had: 20 dof -> 10. The size is kept; it is
# re-measured on the new frames (run_case.frame_shift_mm) by the next noise batch.
NOISE_PRIOR_S, NOISE_PRIOR_DOF = 0.69e-3, 10
GENERATORS = tuple(GN.GENERATORS.keys())
N_ELITES = 12                                       # archive size per representation (the search's own diversity)
LATENT_DIM = 2                                      # learned descriptor dimensions (AURORA-style)
SHAPE_GRID_MM = 7.0                                 # the fixed grid each body's field is sampled on (car frame)
BG_DIV_GRAD = 10.0                                  # github backend: coarse unlayered upwind adjoint (locked C3 / G3)
BG_DIV_PROD = 12.889                                # aws backend: the production mesh
EXIT_NEXT, EXIT_REFUSED, EXIT_DONE, EXIT_WAIT = 0, 2, 3, 5
RESULTS = HERE / "results"                                   # where share() writes a copied generation


def load(p, default=None):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else default


def save(p, d):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp"); t.write_text(json.dumps(d, indent=1) + "\n"); t.replace(p)


def camp_dir(c):
    return EVO / c


def rel(p):
    """A path relative to the repository (results are committed there); absolute when outside it (tests)."""
    p = Path(p).resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


# ------------------------------------------------------------------ the noise model and the archive
def noise_s(S):
    N = S["noise"]
    return float(np.sqrt((N["prior_dof"] * N["prior_s"] ** 2 + N["ss"]) / (N["prior_dof"] + N["dof"])))


def value(S, r):
    """(mean race time, SE) of a design from its frames (None if it has none)."""
    T = [f["T"] for f in r["frames"].values() if f.get("T") is not None]
    if not T:
        return None, None
    return float(np.mean(T)), noise_s(S) / np.sqrt(len(T))


def shape_vector(S, gid):
    """The body's own shape: its signed field (mm, clipped to +-4) on a fixed grid in the car frame, cached per design.
    The same grid for both representations and every layout, so shapes are comparable."""
    p = camp_dir(S["campaign"]) / "shapes" / f"{gid}.npy"
    if p.exists():
        return np.load(p)
    GN.builder()
    import freeform as fr
    g = GN.load(ROOT / S["designs"][gid]["genome"])
    ff = GN.body_of(g)
    xs = np.arange(0.0, 290.0, SHAPE_GRID_MM)
    ys = np.arange(0.0, 42.0, SHAPE_GRID_MM)
    zs = np.arange(0.0, 63.0, SHAPE_GRID_MM)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    f = fr.field(ff, X, Y, Z, g["body"]["x_tip_mm"], g["body"]["x_rear_mm"])
    v = np.clip(np.nan_to_num(np.asarray(f, float), nan=4.0, posinf=4.0, neginf=-4.0), -4.0, 4.0).ravel().astype(np.float32)
    p.parent.mkdir(parents=True, exist_ok=True)
    np.save(p, v)
    return v


def latent(S, ids):
    """The learned descriptors of these designs: their shapes projected onto the leading principal components of the
    same designs' shapes (refitted every time: the space follows what the search has produced)."""
    X = np.stack([shape_vector(S, i) for i in ids]).astype(float)
    Xc = X - X.mean(0)
    if len(ids) < 2 or not np.any(Xc):
        return np.zeros((len(ids), LATENT_DIM))
    U, sv, Vt = np.linalg.svd(Xc, full_matrices=False)
    # F15: canonicalize SVD column signs so latent coordinates are deterministic across BLAS/LAPACK builds.
    for col in range(min(LATENT_DIM, U.shape[1])):
        k = int(np.argmax(np.abs(Vt[col])))
        if Vt[col, k] < 0:
            U[:, col] *= -1.0
    Z = U[:, :LATENT_DIM] * sv[:LATENT_DIM]
    return np.pad(Z, ((0, 0), (0, LATENT_DIM - Z.shape[1])))


def _greedy(Z, order, d):
    keep = []
    for j in order:
        if all(np.linalg.norm(Z[j] - Z[k]) >= d for k in keep):
            keep.append(j)
    return keep


def archive(S, kind):
    """{design id: design id} of the elites of one representation: unstructured quality-diversity on learned
    descriptors. Fastest first; a car joins if it is at least d from every faster elite in the learned shape space,
    d the smallest that keeps the archive to N_ELITES (bisection). Eligible: scored on >= 2 frames."""
    ids = [i for i, r in S["designs"].items()
           if r["kind"] == kind and r.get("status") == "scored" and len(r["frames"]) >= 2 and value(S, r)[0] is not None]
    if len(ids) <= N_ELITES:
        return {i: i for i in ids}
    Z = latent(S, ids)
    order = sorted(range(len(ids)), key=lambda j: value(S, S["designs"][ids[j]])[0])
    lo, hi = 0.0, float(np.max(np.linalg.norm(Z[:, None] - Z[None], axis=-1))) + 1e-9
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if len(_greedy(Z, order, mid)) > N_ELITES:
            lo = mid
        else:
            hi = mid
    return {ids[j]: ids[j] for j in _greedy(Z, order, hi)}


def ranked(S, kind, min_frames=1):
    rs = [(value(S, r)[0], i) for i, r in S["designs"].items()
          if r["kind"] == kind and r.get("status") == "scored" and len(r["frames"]) >= min_frames]
    return [i for v, i in sorted(rs) if v is not None]


# ------------------------------------------------------------------ batches
def new_id(S, kind):
    S["n_designs"] = S.get("n_designs", 0) + 1
    return f"{'S' if kind == 'surfaces' else 'L'}{S['n_designs']:04d}"


def add_design(S, g, gen, kind):
    if S.get("freeze_layout") and S.get("layouts"):          # BO-1: the layout is the BO's, for every car
        fixed = [round(float(v), 6) for v in S["layouts"][0]]
        if list(g.get("genes") or []) != fixed:
            g["genes"] = fixed
            GN._reframe(g, GN.decode(fixed))
    gid = g["id"] or new_id(S, kind)
    g["id"] = gid
    p = camp_dir(S["campaign"]) / "genomes" / f"{gid}.json"
    GN.save(g, p)
    S["designs"][gid] = {"id": gid, "kind": kind, "op": g.get("op"), "parents": g.get("parents", []), "gen": gen,
                         "genome": rel(p), "frames": {}, "status": "pending"}
    return gid


def score_case(S, batch, gid, k, screen=True):
    r = S["designs"][gid]
    # every frame of a design builds the genome that was built first (genome_given), so its frames score one car
    c = {"name": f"{batch}_{gid}_k{k}", "type": "evo", "mode": "score", "kind": r["kind"],
         "genome": r.get("genome_given") or r["genome"], "k": int(k), "id": gid}
    # (no mass screen any more: it skipped the CFD of a heavier car by assuming its drag and lift were the best car's,
    # a judgement the CFD should make; DECISIONS X12)
    return c


def grad_case(S, batch, gid):
    r = S["designs"][gid]
    aws = S.get("grad_backend") == "aws"
    c = {"name": f"{batch}_{gid}_g", "type": "evo", "mode": "grad", "kind": r["kind"], "genome": r["genome"],
         "k": int(S["gen"] % 4), "bg_div": BG_DIV_PROD if aws else BG_DIV_GRAD, "id": gid,
         "runner": "aws" if aws else "hosted",
         "grid": "24,9,12,9" if r["kind"] == "surfaces" else ""}
    if not aws:
        c["state"], c["state_iters"] = "coarse", 5000
    return c


BUILD_ABORT_VIOLATION = 99      # the builder refused the body as illegal ("illegal car: ...", e.g. no nose ahead of
                                # Ref A): never judged by the referee, so ranked behind every judged car
ERROR_HALT_SHARE = 0.5          # a generation with at least this share of its cases lost to errors halts the campaign
RETRY_ERRORS = ("no_record", "cfd")   # errors that may be transient (runner lost, CFD): such a design is re-run once
MAX_RETRIES_PER_KIND = 2


def outcome(rec):
    """(status, why, violation, error kind) of one built case from its record (rec.json):
      "legal"    the referee passed it (and it was exported for the CFD);
      "illegal"  a verdict on the DESIGN: the referee's failed checks (violation = their count), or the builder's own
                 refusal of the body as illegal ("illegal car: ...": violation BUILD_ABORT_VIOLATION);
      "error"    nothing about the design: no record (the runner died, timed out or was cancelled), a builder crash or
                 refusal (exact_zones.cut_boxes, an exception, a timeout), a failed adaptation or CFD export.
    Errors never rank, breed or count as fitness (Deb's rule ranks only what the referee judged)."""
    import re
    if rec is None:
        return "error", "no build record (the runner died, timed out or was cancelled)", None, "no_record"
    failed = rec.get("failed")
    if rec.get("adapt_failed"):
        return "error", "; ".join(failed or [])[-300:] or "adapt.py failed", None, "adapt"
    if isinstance(failed, list) and failed:
        return "illegal", list(failed), len(failed), None
    why = rec.get("why")
    if isinstance(why, str) and why:
        m = re.search(r"illegal car: [^\n\"']*", why)
        if m:
            return "illegal", [m.group(0).strip()], BUILD_ABORT_VIOLATION, None
        return "error", why[-400:], None, "engine"
    if rec.get("cfd_error"):
        return "error", str(rec["cfd_error"])[-300:], None, "cfd_export"
    if not rec.get("legal"):
        return "error", "not legal, and no failed check or reason recorded", None, "engine"
    return "legal", None, None, None


def violation(r):
    """How illegal a built car is: the number of rules it failed (Deb's feasibility rule ranks infeasible designs by
    their constraint violation; the referee's checks are pass/fail, so their count). None: not judged (not built,
    or an error that says nothing about the design)."""
    w = r.get("why")
    if r.get("status") != "illegal":
        return None
    if r.get("violation") is not None:
        return int(r["violation"])
    return len(w) if isinstance(w, list) else 1


def illegal_ranked(S, kind):
    """Built-but-illegal designs of one representation, least violation first (only used while no car is legal)."""
    rs = [(violation(r), i) for i, r in S["designs"].items() if r["kind"] == kind and violation(r) is not None]
    return [i for v, i in sorted(rs)]


def tournament(S, kind, rng, k=3):
    pool = list(archive(S, kind).values()) or ranked(S, kind, 1)[:8]
    if pool:
        pick = rng.choice(pool, size=min(k, len(pool)), replace=False)
        return min(pick, key=lambda i: value(S, S["designs"][i])[0])
    # no legal car yet (gAL generation 0: 16 of 16 illegal): feasibility first, i.e. tournaments on the violation, so
    # the search moves toward legality instead of stopping with an empty generation (Deb 2000; DECISIONS X13)
    ill = illegal_ranked(S, kind)[:8]
    if not ill:
        return None
    pick = rng.choice(ill, size=min(k, len(ill)), replace=False)
    return min(pick, key=lambda i: violation(S["designs"][i]))


def make_child(S, kind, rng):
    """A child by crossover (p 0.4) or mutation of tournament parents, drawn again (at most GN.CHILD_TRIES times) while
    genome.viability() finds its body hopeless (no nose ahead of Ref A, or no face there to carry the front wing): such
    a car would only be refused by the builder or failed by the referee after a 5-30 min build. Returns (child, viable)
    or (None, False) when there is no parent."""
    child, ok = None, False
    for t in range(GN.CHILD_TRIES):
        pa = tournament(S, kind, rng)
        if pa is None:
            return None, False
        ga = GN.load(ROOT / S["designs"][pa]["genome"])
        if rng.random() < 0.4:
            pb = tournament(S, kind, rng)
            child = GN.crossover(ga, GN.load(ROOT / S["designs"][pb]["genome"]), rng) if pb and pb != pa else \
                GN.mutate(ga, rng)
        else:
            child = GN.mutate(ga, rng)
        ok, info = GN.viability(child)
        child["viability"] = dict(info, draws=t + 1)
        if ok:
            break
        S["prescreened_out"] = S.get("prescreened_out", 0) + 1
    return child, ok


def adjoint_children(S, kind, rng):
    """Steps of the representation's best elite along its stored gradient: a = 0.5 and 1 x its radius (mm RMS)."""
    import loop as LP
    best = (ranked(S, kind, 2) or [None])[0]
    if best is None:
        return []
    r = S["designs"][best]
    gr = r.get("grad")
    if not gr:
        return []
    g = json.loads((ROOT / gr["grad_json"]).read_text())
    Z = np.load(ROOT / gr["metric"])
    M, area = np.asarray(Z["M"], float), float(Z["area_mm2"])
    parent = GN.load(ROOT / r["genome"])
    out = []
    if kind == "surfaces":
        dT = np.asarray(g["dT_du_s"], float)
        d = LP.direction(dT, M, area, np.zeros(len(dT)))
        if d is None:
            return []
        GN.builder()
        import freeform as fr
        import shape_space as SS
        ff = fr.Freeform.from_dict(parent["body"])
        for a in (0.5, 1.0):
            c = copy.deepcopy(parent)
            c["body"] = fr.from_unit(ff, a * r.get("radius_mm", 0.5) * d, SS.AMP_MM, ff.nu, ff.nv, ff.nw, ff.nv).as_dict()
            c.update(id=None, op=f"adjoint:a{a}", parents=[best])
            out.append(c)
    else:
        GN.builder()
        import levelset_body as lsb
        act = np.asarray(g["active"], int)
        dT = np.asarray(g["dT_dc_s"], float)
        L = lsb.LevelSetBody.from_dict(parent["body"])
        d = LP.levelset_direction(dT, act, L.shape, M, area)
        if d is None:
            return []
        for a in (0.5, 1.0):
            C = L.c().ravel().copy()
            C[act] += a * r.get("radius_mm", 0.5) * d
            c = copy.deepcopy(parent)
            c["body"] = L.with_coef(C.reshape(L.shape)).as_dict()
            c.update(id=None, op=f"adjoint:a{a}", parents=[best])
            out.append(c)
    return out


def predicted_dT(S, parent_id, child):
    """Architecture D: the first-order race-time change of a child relative to its parent, from the parent's stored
    gradient (drag, lift and, without lead, mass: grad.py / genome_grad.py). Body moves only (screened children change
    neither layout nor wing). None if the parent has no gradient."""
    r = S["designs"][parent_id]
    gr = r.get("grad")
    if not gr:
        return None
    g = load(ROOT / gr["grad_json"])
    par = GN.load(ROOT / r["genome"])
    if r["kind"] == "surfaces":
        GN.builder()
        import shape_space as SS
        b0, b1 = par["body"], child["body"]
        nu, nv, nw = b0["nu"], b0["nv"], b0["nw"]
        amp = np.r_[np.full(nu * nv, SS.AMP_MM[0]), np.full(nu * nv, SS.AMP_MM[1]), np.full(nu * nw, SS.AMP_MM[2])]
        dgrid = np.r_[np.subtract(b1["top"], b0["top"]), np.subtract(b1["bottom"], b0["bottom"]),
                      np.subtract(b1["side"], b0["side"])]
        return float(np.dot(np.asarray(g["dT_du_s"], float), dgrid / amp))
    GN.builder()
    import levelset_body as lsb
    act = np.asarray(g["active"], int)
    dc = (lsb.LevelSetBody.from_dict(child["body"]).c().ravel() - lsb.LevelSetBody.from_dict(par["body"]).c().ravel())[act]
    return float(np.dot(np.asarray(g["dT_dc_s"], float), dc))


def screened_children(S, kind, rng, n_pick, n_pool=200, strength=0.6):
    """Architecture D: n_pool local mutations of the best elite that has a gradient, ranked by predicted dT; the best
    n_pick go to CFD. Returns [(child genome, parent id, predicted s)]."""
    cands = [i for i in ranked(S, kind, 2) if S["designs"][i].get("grad")]
    if not cands or n_pick <= 0:
        return []
    pid = cands[0]
    par = GN.load(ROOT / S["designs"][pid]["genome"])
    pool = []
    for _ in range(n_pool):
        c = GN.mutate(par, rng, p_layout=0.0, p_wing=0.0, strength=strength)
        pool.append((c, predicted_dT(S, pid, c)))
    pool.sort(key=lambda t: t[1])
    return [(c, pid, p) for c, p in pool[:n_pick]]


def bo_children(S, kind, rng, n):
    """BO inside evolution (ARCHITECTURES §4b). n children of the best elite that keep its body and wing; their layout
    numbers are the n best by expected improvement (bo_model.MapGP on the mean race time; picks >= MIN_SEP apart).
    mode "operator" (BO-4): the GP's inputs are the layout numbers AND the body's learned descriptors, trained on every
    scored car of the representation; candidates carry the elite's descriptors. mode "champion" (BO-3): trained only on
    the elite and the cars that carry its body (earlier BO children of it): a BO over layouts for that body alone."""
    if n <= 0 or S.get("freeze_layout"):
        return []
    best = (ranked(S, kind, 2) or ranked(S, kind, 1) or [None])[0]
    if best is None:
        return []
    GN.builder()
    import bo_model as BM
    import layout_genes as LG
    import race
    if S.get("bo_mode") == "champion":
        own = S["designs"][best].get("body_from") or best          # the body's first owner: its BO children share it
        ids = [i for i, r in S["designs"].items() if (i == own or r.get("body_from") == own) and r.get("status") == "scored"
               and value(S, r)[0] is not None]
    else:
        ids = [i for i, r in S["designs"].items() if r["kind"] == kind and r.get("status") == "scored"
               and value(S, r)[0] is not None]
    if S.get("bo_mode") != "champion" and len(ids) < 8:
        return []
    G = {i: np.asarray(GN.load(ROOT / S["designs"][i]["genome"])["genes"], float) for i in dict.fromkeys(ids + [best])}
    X = np.stack([G[i] for i in ids])
    zb = None
    if S.get("bo_mode") != "champion":
        lid = list(dict.fromkeys(ids + [best]))               # best once (it was listed twice in the PCA; audit)
        Z = latent(S, lid)
        span = np.maximum(Z.max(0) - Z.min(0), 1e-9)
        Z = (Z - Z.min(0)) / span                             # the descriptors on the layout numbers' unit scale
        X, zb = np.c_[X, Z[[lid.index(i) for i in ids]]], Z[lid.index(best)]
    y = np.array([value(S, S["designs"][i])[0] for i in ids])
    d = len(G[best])
    sw = [q for q in race.SWITCHES if q in LG.NAMES]
    # candidates: near the elite, and LEGAL layouts across the space (bo.base_candidates: every legal W / rear /
    # halo_rear; uniform draws were not filtered and EI could pick cars that can not be built; audit)
    import bo as BO
    far = BO.base_candidates(LG, rng, per=1)
    far = far[rng.choice(len(far), min(400, len(far)), replace=False)]
    C = np.vstack([np.clip(G[best][None] + r * rng.standard_normal((400, d)), 0, 1) for r in (0.05, 0.2)] + [far])
    C = BM.snap(C, list(LG.NAMES), sw)
    picks = []
    if len(ids) < 3:                                          # champion mode's initial design: spread-out local layouts
        for j in np.argsort(-rng.random(len(C))):
            if len(picks) >= n:
                break
            if all(np.linalg.norm(C[j] - C[k]) >= BM.MIN_SEP for k in picks):
                picks.append(j)
    else:
        from scipy.stats import norm
        gp = BM.MapGP().fit(X, y, seed=int(S["gen"]))
        Cin = C if zb is None else np.c_[C, np.tile(zb, (len(C), 1))]
        for _ in range(n):
            mu, sd = gp.predict(Cin)
            inc = float(gp.predict(gp.X)[0].min())            # posterior-mean incumbent, not the noisy y.min()
            sd = np.maximum(sd, 1e-12)
            zz = (inc - mu) / sd
            ei = (inc - mu) * norm.cdf(zz) + sd * norm.pdf(zz)
            for k in picks:
                ei[np.linalg.norm(C - C[k], axis=1) < BM.MIN_SEP] = -1.0
            j = int(np.argmax(ei))
            if ei[j] < 0:
                break
            picks.append(j)
            # kriging believer: the pick at its own mean before the next one (one static EI vector before)
            gp.condition(np.vstack([gp.X, Cin[j][None]]), np.r_[gp.y, mu[j]])
    par = GN.load(ROOT / S["designs"][best]["genome"])
    out = []
    for j in picks:
        c = copy.deepcopy(par)
        for k in ("support_anchor", "fitted_from_build", "fitback", "seed_check"):
            c.pop(k, None)
        c["genes"] = [round(float(v), 6) for v in C[j]]
        GN._reframe(c, GN.decode(C[j]))
        # the same prescreen make_child applies: the EI winner's layout can still sit on a broken body
        # (no nose ahead of Ref A / no face to carry the wing) that only a 5-30 min build would expose
        ok, info = GN.viability(c)
        if not ok:
            S["bo_prescreened_out"] = S.get("bo_prescreened_out", 0) + 1
            continue                            # the slot goes back: next_batch's ordinary children fill it
        c["viability"] = dict(info, draws=1)
        c.update(id=None, op=f"bo:{S.get('bo_mode', 'operator')}", parents=[best])
        out.append((c, best))
    return out


def next_batch(S):
    """The next generation's cases, both representations, by their shares of S['jobs']."""
    rng = np.random.default_rng([S["seed"], S["gen"]])
    S["gen"] += 1
    batch = f"evo_{S['campaign']}_g{S['gen']}"
    cases = []
    for kind in S["kinds"]:
        J = int(round(S["jobs"] * S["share"][kind]))
        mine = []
        # more frames for promising single-frame cars (the best two by mean)
        for gid in [i for i in ranked(S, kind, 1) if len(S["designs"][i]["frames"]) == 1][:2]:
            have = {int(k) for k in S["designs"][gid]["frames"]}
            mine.append(score_case(S, batch, gid, min({0, 1, 2, 3} - have), screen=False))
        # adjoint children of the best elite (its gradient from the last generation), scored on its frames
        best = (ranked(S, kind, 2) or [None])[0]
        for c in adjoint_children(S, kind, rng):
            gid = add_design(S, c, S["gen"], kind)
            for k in sorted(S["designs"][best]["frames"], key=int)[:2]:
                mine.append(score_case(S, batch, gid, int(k), screen=False))
        # context re-tuning (DECISIONS X5): a NEW elite gets 2 children that change only the layout and wing numbers,
        # so the layout is re-judged around the body that earned its place (generic: any new elite, no cells)
        # off by default: on the synthetic interaction problem it did not help (the first test's 70 % against 50 % was
        # withdrawn; redone on this code: 30 % without, 15 % with, from the team layout, not significant at 20 seeds:
        # DECISIONS "X12 redone"); --retune turns it on for the bake-off to measure
        seen = S.setdefault("retuned", [])
        for gid_e in (archive(S, kind).values() if S.get("retune") else []):
            if gid_e not in seen and len(mine) < J - 1:
                seen.append(gid_e)
                ge = GN.load(ROOT / S["designs"][gid_e]["genome"])
                for _ in range(2):
                    ch_ = GN.mutate(ge, rng, p_layout=1.0, p_wing=1.0, strength=1.5, body_moves=0)
                    ch_.update(id=None, op="retune:" + ch_["op"].split(":", 1)[1], parents=[gid_e])
                    gid = add_design(S, ch_, S["gen"], kind)
                    mine.append(score_case(S, batch, gid, int(sorted(S["designs"][gid_e]["frames"], key=int)[0]),
                                          screen=False))
        # a gradient for the best elite, when its genome has none yet (F17: never re-dispatch on grad_refused forever)
        if (best and not S["designs"][best].get("grad") and not S["designs"][best].get("grad_refused")
                and S["gen"] >= S.get("adjoint_from", 1) and S.get("arch") != "A"):
            mine.append(grad_case(S, batch, best))
        # architecture D: most of the new children are the gradient's best-predicted local moves (scored on a frame of
        # their parent: predicted and measured compare pairwise); a quarter stay unscreened (exploration)
        if S.get("arch") == "D":
            n_free = max(1, int(np.ceil(0.25 * max(J - len(mine), 0))))
            for c, pid, pred in screened_children(S, kind, rng, J - len(mine) - n_free):
                c.update(id=None, op="screened", parents=[pid])
                gid = add_design(S, c, S["gen"], kind)
                S["designs"][gid]["screen_pred_s"] = pred
                k = int(sorted(S["designs"][pid]["frames"], key=int)[0])
                mine.append(score_case(S, batch, gid, k, screen=False))
        # BO-3 / BO-4: children of the best elite whose layout numbers are chosen by expected improvement
        for c, pid in bo_children(S, kind, rng, min(S.get("bo_children", 0), max(J - len(mine) - 1, 0))):
            gid = add_design(S, c, S["gen"], kind)
            S["designs"][gid]["body_from"] = S["designs"][pid].get("body_from") or pid
            k = int(sorted(S["designs"][pid]["frames"], key=int)[0])
            mine.append(score_case(S, batch, gid, k, screen=False))
        # designs lost to a transient error (a runner that died, a CFD that failed) before any frame: once more, on
        # the frame they were sent to (an engine error or a crash is not retried: the builder is deterministic)
        nre = 0
        for gid, r in S["designs"].items():
            if len(mine) >= J or nre >= MAX_RETRIES_PER_KIND:
                break
            if (r["kind"] == kind and r.get("status") == "error" and r.get("error") in RETRY_ERRORS and not r["frames"]
                    and r.get("retries", 0) < 1):
                r["retries"] = r.get("retries", 0) + 1
                r["status"] = "pending"
                mine.append(score_case(S, batch, gid, int((r.get("errors") or [{"k": 0}])[-1]["k"]), screen=False))
                nre += 1
        # new children (nothing is registered beyond the cap: a design added but not dispatched stayed "pending"
        # forever; audit). While the representation has no legal car, every other new car is a fresh organic seed
        # (an immigrant): breeding only from cars that all failed the referee narrows the search to their faults
        n_new, draws = 0, 0
        no_legal = not ranked(S, kind, 1)
        no_parent = no_legal and not illegal_ranked(S, kind)   # nothing judged at all: fresh seeds only
        while len(mine) < J and draws < 4 * max(J, 1):
            draws += 1
            if no_legal and (no_parent or n_new % 2 == 1):
                gname = GENERATORS[int(rng.integers(len(GENERATORS)))]
                lays = S.get("layouts") or []
                child = GN.seed(kind, gname, rng, genes=lays[int(rng.integers(len(lays)))] if lays else None)
                child.update(op=f"immigrant:{gname}", parents=[])
                ok = (child.get("seed_check") or {}).get("viable", True)
            else:
                child, ok = make_child(S, kind, rng)
                if child is None:
                    break
            if not ok:
                continue
            child["id"] = None
            n_new += 1
            gid = add_design(S, child, S["gen"], kind)
            k0 = int(rng.integers(4))
            mine.append(score_case(S, batch, gid, k0))
            if S.get("frames", 1) >= 2:                       # Q11: every new car on two frames (k, k + 2)
                mine.append(score_case(S, batch, gid, (k0 + 2) % 4))
        sent = {c.get("id") for c in mine[:max(J, 1)]}
        for c in mine[max(J, 1):]:                            # past the cap: not dispatched, so not left "pending"
            r = S["designs"].get(c.get("id"))
            if r is not None and c.get("id") not in sent and not r.get("frames"):
                r["status"] = "dropped"
        cases += mine[:max(J, 1)]
    # the aws backend: gradients go to their own batch (an EC2 instance), the rest to GitHub; the generation is
    # complete when both are back (advance waits: EXIT_WAIT)
    parts = {batch: [c for c in cases if not (c["mode"] == "grad" and c.get("runner") == "aws")]}
    aws = [c for c in cases if c["mode"] == "grad" and c.get("runner") == "aws"]
    if aws:
        parts[f"{batch}_aws"] = aws
    for b, cs in parts.items():
        save(EVO / "batches" / f"{b}.json", cs)
    S["pending"] = {"batch": batch, "parts": {b: None for b in parts},
                    "cases": [{k: c.get(k) for k in ("name", "id", "mode", "k")} for c in cases]}
    return batch, cases


# ------------------------------------------------------------------ ingest
def ingest(S, Rs, evo):
    """Rs: the results folders of the generation's parts (GitHub, and AWS with the aws backend)."""
    import loop as LP
    P = S["pending"]
    Rs = [Rs] if isinstance(Rs, (str, Path)) else list(Rs)
    for cs in P["cases"]:
        name, gid = cs["name"], cs["id"]
        R = next((r for r in Rs if (Path(r) / name).is_dir()), Rs[0])
        D = Path(R) / name
        r = S["designs"].get(gid)
        if r is None:
            continue
        rec = load(D / "rec.json")
        pg = D / "genome.json"
        if pg.exists() and rec is not None and cs["mode"] != "grad" and (rec.get("legal") or rec.get("failed")):
            gb = GN.load(pg)                                  # (a car the referee judged: its body was built)
            # what the write-back did on the runner (genome.fitback: the mirror, the centre plane, the fit's error),
            # and LOUDLY when it did not run (the job keeps the rule-CSG input as genome.json then)
            r["fitback"] = (gb.get("fitback") or {}) if gb.get("fitted_from_build") else \
                {"failed": "no write-back: the CSG input kept"}
            fb = r["fitback"]
            if fb.get("failed") or str(fb.get("mirror", "union")) not in ("union", "half + cap-free shell") or \
                    (fb.get("centre_plane") or {}).get("frac_air", 0.0) > GN.CENTRE_AIR_MAX:
                print(f"WARNING {gid}: fitback {json.dumps(fb)[:300]}")
        if pg.exists() and S.get("inheritance", "lamarck") == "baldwin":
            # Q5 Baldwinian: the genome is kept as given (the car is still scored as built); the built one is kept apart
            r["built_genome"] = rel(D / "genome.json")
        elif pg.exists() and rec is not None and not r["frames"] and not r.get("genome_given") and cs["mode"] != "grad":
            # F18: only write back projected genome on the car's initial build, not on 2nd-frame / grad re-runs.
            # The genome that was BUILT is kept (genome_given): every later frame of this design builds it again, so
            # all its frames score the same car (the builder is deterministic; a surfaces write-back is not exact:
            # DECISIONS §7), while children inherit the written-back one (Lamarck)
            given = camp_dir(S["campaign"]) / "genomes" / f"{gid}.given.json"
            GN.save(GN.load(ROOT / r["genome"]), given)
            r["genome_given"] = rel(given)
            GN.save(GN.load(pg), ROOT / r["genome"])
            (camp_dir(S["campaign"]) / "shapes" / f"{gid}.npy").unlink(missing_ok=True)   # its cached shape is stale
        if rec is not None and not r["frames"]:               # (a later frame's job does not rewrite a scored car)
            m = rec.get("mass") or {}
            r.update(legal=bool(rec.get("legal")) and not rec.get("failed"), car_g=m.get("car_g"),
                     race_mass_g=m.get("race_mass_g"), why=(rec.get("failed") or rec.get("why")))
        ds = load(D / "descr.json")
        if ds:                                                # recorded for analysis only: nothing selects on them
            r["frontal_mm2"] = ds.get("frontal_mm2")
            if ds.get("channel_mm") is not None:
                r["channel_mm"] = ds["channel_mm"]
        if cs["mode"] == "grad":
            g = load(D / "grad.json")
            miss = LP.gates_missed(D)                         # F1-F3: a gradient that missed a gate is not used
            if miss:
                r["grad_refused"] = {"why": miss, "gen": S["gen"]}
            elif g and g.get("metric_file") and (D / g["metric_file"]).exists():
                r["grad"] = {"grad_json": rel(D / "grad.json"), "metric": rel(D / g["metric_file"]),
                             "gen": S["gen"]}
            continue
        k = str(cs["k"])
        res = load(D / "result.json") or {}
        if res.get("screened"):
            r["status"] = "screened"; r["screen"] = res
            continue
        st, why, viol, err = outcome(rec)
        T, se, info = LP.frame_score(R, name, evo) if st == "legal" else (None, None, {})
        if st == "legal" and T is None:
            st, why, err = "error", f"CFD: {info.get('why')}", "cfd"
        if st != "legal":
            if r["frames"]:
                # F18: a car already scored on another frame keeps its place when a later frame's job fails (its
                # frames build the same genome: genome_given)
                r.setdefault("frame_errors", []).append({"k": k, "batch": P["batch"], "status": st,
                                                         "why": why if isinstance(why, str) else list(why)[:6]})
                continue
            r.update(status=st, why=why, violation=viol, error=err)
            if st == "error":
                r.setdefault("errors", []).append({"batch": P["batch"], "k": k, "kind": err, "why": str(why)[-300:]})
            continue
        r.pop("error", None)
        r["frames"][k] = {"T": T, "se": se, "D20": 2 * info["drag_mN"] / 1e3, "L20": 2 * (info["lift_mN"] or 0) / 1e3,
                          "batch": P["batch"]}
        r["status"] = "scored"
    # recompute the pooled scatter from every design with >= 2 frames (idempotent)
    ss, dof = 0.0, 0
    for r in S["designs"].values():
        Ts = [f["T"] for f in r["frames"].values()]
        if len(Ts) >= 2:
            ss += float(np.sum((np.asarray(Ts) - np.mean(Ts)) ** 2)); dof += len(Ts) - 1
    S["noise"]["ss"], S["noise"]["dof"] = ss, dof
    # adjoint children: did the step beat its parent (paired by frame, >= 3 SE)? the parent's radius follows, ONCE
    # per generation: grown if any of its children won, shrunk if all lost (it moved once per child: two losses
    # gave 0.56; audit)
    wins_of = {}
    for gid, r in S["designs"].items():
        if r.get("op", "").startswith("adjoint") and not r.get("judged"):
            if r.get("status") == "illegal":
                # F18: illegal adjoint steps count as losses so trust-region radius shrinks
                r["judged"] = {"delta_s": None, "se_s": None, "won": False, "illegal": True}
                wins_of.setdefault(r["parents"][0], []).append(False)
                continue
            if r.get("status") != "scored":
                continue
            p = S["designs"][r["parents"][0]]
            ks = sorted(set(r["frames"]) & set(p["frames"]))
            if not ks:
                continue
            dlt = np.array([r["frames"][k]["T"] - p["frames"][k]["T"] for k in ks])
            se = noise_s(S) / np.sqrt(len(ks))
            r["judged"] = {"delta_s": float(dlt.mean()), "se_s": se, "won": bool(dlt.mean() <= -3 * se)}
            wins_of.setdefault(r["parents"][0], []).append(r["judged"]["won"])
    for pid, wins in wins_of.items():
        p = S["designs"][pid]
        p["radius_mm"] = float(np.clip(p.get("radius_mm", 0.5) * (1.5 if any(wins) else 0.75), 0.1, 4.0))
    # architecture D's calibration: predicted against measured (paired with the parent on the same frame)
    cal = []
    for r in S["designs"].values():
        if r.get("op") == "screened" and r.get("status") == "scored" and r.get("screen_pred_s") is not None:
            p = S["designs"][r["parents"][0]]
            ks = sorted(set(r["frames"]) & set(p["frames"]))
            if ks:
                cal.append((r["screen_pred_s"], float(np.mean([r["frames"][k]["T"] - p["frames"][k]["T"] for k in ks]))))
    if len(cal) >= 3:
        from scipy.stats import spearmanr
        P_, M_ = np.array(cal).T
        S["screen_calibration"] = {"n": len(cal), "spearman": float(spearmanr(P_, M_).correlation),
                                   "median_measured_over_predicted": float(np.median(M_ / np.where(P_ == 0, np.nan, P_)))}
    for kind in S["kinds"]:                                   # a new best elite needs a new gradient
        for gid in ranked(S, kind, 2)[:1]:
            S["designs"][gid].setdefault("radius_mm", 0.5)


def update_shares(S):
    """50/50 for 4 generations; then by each representation's improvement of its best mean over the last 3, floor 30 %."""
    hist = S.setdefault("best_history", [])
    hist.append({k: (value(S, S["designs"][ranked(S, k, 2)[0]])[0] if ranked(S, k, 2) else None) for k in S["kinds"]})
    if len(S["kinds"]) < 2 or S["gen"] < 4 or len(hist) < 4:
        return
    gain = {}
    for k in S["kinds"]:
        a, b = hist[-4].get(k), hist[-1].get(k)
        gain[k] = max(0.0, (a - b)) if a is not None and b is not None else 0.0
    tot = sum(gain.values())
    if tot <= 0:
        return
    for k in S["kinds"]:
        S["share"][k] = float(np.clip(gain[k] / tot, 0.3, 0.7))
    z = sum(S["share"].values())
    S["share"] = {k: v / z for k, v in S["share"].items()}


# ------------------------------------------------------------------ commands
def init(campaign, kinds=("surfaces", "levelset"), seeds=8, gens=12, jobs=20, seed=20261128, adjoint_from=1,
         grad_backend="github", arch="B", retune=False, layouts=None, freeze_layout=False, bo_children=0,
         bo_mode="operator", inheritance="lamarck", frames=1):
    """arch (carhybrid/ARCHITECTURES.md): A = evolution without the adjoint (then `polish`), B = memetic, D = memetic
    with the adjoint screening most new children. C runs as loop arms per individual (`bilevel`)."""
    assert arch in ("A", "B", "D"), arch
    p = camp_dir(campaign) / "state.json"
    if p.exists():
        print(f"campaign {campaign} exists", file=sys.stderr)
        return EXIT_REFUSED
    S = {"campaign": campaign, "kinds": list(kinds), "seeds": seeds, "gens": gens, "jobs": jobs, "seed": seed,
         "adjoint_from": adjoint_from, "grad_backend": grad_backend, "arch": arch, "retune": bool(retune),
         "layouts": [list(map(float, x)) for x in (layouts or [])], "freeze_layout": bool(freeze_layout and layouts),
         "bo_children": int(bo_children), "bo_mode": bo_mode, "inheritance": inheritance, "frames": int(frames),
         "gen": 0, "designs": {}, "share": {k: 1.0 / len(kinds) for k in kinds},
         "noise": {"prior_s": NOISE_PRIOR_S, "prior_dof": NOISE_PRIOR_DOF, "ss": 0.0, "dof": 0}, "runs": []}
    rng = np.random.default_rng(seed)
    batch = f"evo_{campaign}_g0"
    cases = []
    for kind in kinds:
        for j in range(seeds):
            gen = GENERATORS[j % len(GENERATORS)]
            lays = S.get("layouts") or []
            if lays:
                base_lay = np.asarray(lays[j % len(lays)], float)
                # Keep first round of BO layouts exact; diversify positioning/layouts on extra seeds (owner 2026-12-16)
                if j >= len(lays) and not S["freeze_layout"]:
                    base_lay = np.clip(base_lay + rng.normal(0.0, 0.15, len(base_lay)), 0.0, 1.0)
                g_genes = [round(float(v), 6) for v in base_lay]
            else:
                g_genes = None
            g = GN.seed(kind, gen, rng, genes=g_genes)
            # Stratify front & rear hubcaps, NACA 00xx wings, and cargo placement across g0 (keep first team seed as pure anchor)
            if g.get("shape") and gen != "team":
                g["shape"].update(GN.seed_hubcap(rng, archetype=GN.HUBCAP_ARCHETYPES[j % len(GN.HUBCAP_ARCHETYPES)], prefix="sup_hubcap"))
                g["shape"].update(GN.seed_hubcap(rng, archetype=GN.HUBCAP_ARCHETYPES[(j + 2) % len(GN.HUBCAP_ARCHETYPES)], prefix="sup_rear_hubcap"))
                fw_arch = "0015" if (gen in GN.AERO_THIN_FW_SEEDS or j % 2 == 0) else GN.AIRFOIL_ARCHETYPES[j % len(GN.AIRFOIL_ARCHETYPES)]
                g["shape"].update(GN.seed_airfoil(rng, "fw", archetype=fw_arch))
                g["shape"].update(GN.seed_airfoil(rng, "rw", archetype=GN.AIRFOIL_ARCHETYPES[(j + 3) % len(GN.AIRFOIL_ARCHETYPES)]))
                if "cargo_flip" in g["shape"]:
                    g["shape"]["cargo_flip"] = 1.0 if (gen == "rearpods" or (j % 2 == 1)) else 0.0
                if "cargo_x" in g["shape"]:
                    g["shape"]["cargo_x"] = round(float(rng.uniform(0.15, 0.85)), 4)
            gid = add_design(S, g, 0, kind)
            cases.append(score_case(S, batch, gid, j % 4, screen=False))
            if int(frames) >= 2:
                cases.append(score_case(S, batch, gid, (j + 2) % 4, screen=False))
    save(EVO / "batches" / f"{batch}.json", cases)
    S["pending"] = {"batch": batch, "parts": {batch: None},
                    "cases": [{k: c.get(k) for k in ("name", "id", "mode", "k")} for c in cases]}
    save(p, S)
    print(f"{campaign}: {len(cases)} seeds -> {batch}")
    print(f"NEXT_BATCH={batch}")
    return EXIT_NEXT


def find_campaign(results):
    b = Path(results).name
    for p in sorted(EVO.glob("*/state.json")):
        S = load(p)
        P = S.get("pending") or {}
        if P.get("batch") == b or b in (P.get("parts") or {}):
            return S
    return None


def print_next(S):
    P = S["pending"]
    for b in P.get("parts") or {P["batch"]: None}:
        print(f"NEXT_AWS_BATCH={b}" if b.endswith("_aws") else f"NEXT_BATCH={b}")


def advance(results, run_id, evo=None):
    evo = evo or str(ROOT)
    S = find_campaign(results)
    if S is None:
        print(f"no campaign waits on {results}", file=sys.stderr)
        return EXIT_REFUSED
    P = S["pending"]
    S["runs"].append({"batch": Path(results).name, "run": str(run_id)})
    parts = P.setdefault("parts", {P["batch"]: None})
    parts[Path(results).name] = str(results)
    if any(v is None for v in parts.values()):              # the other half (GitHub or AWS) is still running
        save(camp_dir(S["campaign"]) / "state.json", S)
        print(f"{S['campaign']}: {Path(results).name} in; waiting for " + ", ".join(b for b, v in parts.items() if v is None))
        return EXIT_WAIT
    ingest(S, list(parts.values()), evo)
    update_shares(S)
    summ = generation_summary(S, P)
    S.setdefault("history", []).append(summ)
    print(f"{S['campaign']}: generation {summ['gen']} ({summ['batch']}): " + json.dumps({k: summ[k] for k in
          ("designs", "legal_scored", "illegal", "error", "best_T_s")}))
    if S["gen"] >= S["gens"]:
        S["pending"], S["status"] = None, "done"
        save(camp_dir(S["campaign"]) / "state.json", S)
        print(f"{S['campaign']}: done after {S['gen']} generations")
        return EXIT_DONE
    batch, cases = next_batch(S)
    if not cases:                                             # nothing to breed from (every car failed to build):
        S["pending"], S["status"] = None, "stalled"           # never dispatch an empty batch (evo_gAL_g1, 2026-11-30)
        save(camp_dir(S["campaign"]) / "state.json", S)
        print(f"::error::{S['campaign']}: stalled at generation {S['gen']}: no car was built, nothing to breed from")
        return EXIT_DONE                                      # committed, nothing dispatched
    if summ["error"] >= max(2, ERROR_HALT_SHARE * max(summ["designs"], 1)):
        # half the generation said nothing about its designs (builder refusals or crashes, lost runners, failed CFD):
        # an engine problem, not a search result. The next generation is written but HELD (not dispatched): fix the
        # engine, then dispatch it by hand (gh workflow run carhybrid.yml -f batch=<it>); advance resumes from it
        S["status"] = "halted"
        save(camp_dir(S["campaign"]) / "state.json", S)
        print(f"::error::{S['campaign']}: halted after generation {summ['gen']}: {summ['error']} of {summ['designs']} "
              f"designs ended in errors {summ['errors_by_kind']}; held {batch} (not dispatched)")
        print(f"HELD_BATCH={batch}")
        return EXIT_DONE
    S["status"] = "running"
    save(camp_dir(S["campaign"]) / "state.json", S)
    print(f"{S['campaign']}: generation {S['gen']} -> {batch} ({len(cases)} cases)")
    print_next(S)
    return EXIT_NEXT


def generation_summary(S, P):
    """One line of the campaign's history: what the generation's designs became (each counted once)."""
    ids = list(dict.fromkeys(c["id"] for c in P["cases"] if c.get("mode") == "score" and c["id"] in S["designs"]))
    st = {i: S["designs"][i].get("status") for i in ids}
    errs = {}
    for i in ids:
        if st[i] == "error":
            e = S["designs"][i].get("error") or "?"
            errs[e] = errs.get(e, 0) + 1
    best = {}
    for kind in S["kinds"]:
        top = ranked(S, kind, 1)
        best[kind] = round(value(S, S["designs"][top[0]])[0], 6) if top else None
    return {"gen": S["gen"], "batch": P["batch"], "designs": len(ids),
            "legal_scored": sum(v == "scored" for v in st.values()),
            "illegal": sum(v == "illegal" for v in st.values()), "error": sum(v == "error" for v in st.values()),
            "errors_by_kind": errs, "best_T_s": best,
            "illegal_why": {i: (S["designs"][i].get("why") or [])[:6] for i in ids if st[i] == "illegal"}}


def share(src_results, campaign, evo=None):
    """A generation scored once for several campaigns with the same seeds (gA0's generation 0 for gA3, gA4, gAr, gAb,
    gAf): src_results' case folders are copied under the campaign's own case names into
    carhybrid/results/<its pending batch>/, and the campaign advances on them. Only cases the campaign waits on are
    copied; refused if any of them is missing from the source."""
    import shutil
    S = load(camp_dir(campaign) / "state.json")
    P = S["pending"]
    src = Path(src_results)
    sb = src.name
    dst = RESULTS / P["batch"]
    names = [c["name"] for c in P["cases"]]
    have = {d.name for d in src.iterdir() if d.is_dir()}
    want = {n: sb + n[len(P["batch"]):] for n in names}
    missing = [n for n, s_ in want.items() if s_ not in have]
    shared = [n for n in names if n not in missing]
    if not shared:
        print(f"{campaign}: nothing in {src} matches {P['batch']}", file=sys.stderr)
        return EXIT_REFUSED
    dst.mkdir(parents=True, exist_ok=True)
    for n in shared:
        if not (dst / n).exists():
            shutil.copytree(src / want[n], dst / n)
    (dst / "SHARED_FROM.txt").write_text(f"{sb}: {len(shared)} cases copied (same seeds and frames)\n")
    if len(P.get("parts") or {}) <= 1 and missing:
        print(f"{campaign}: {len(missing)} cases not in {sb}: {missing[:4]}", file=sys.stderr)
        return EXIT_REFUSED
    # repo-relative, as the workflow passes it: the other part of a two-part generation is ingested on a runner
    return advance(rel(dst), f"shared:{sb}", evo)


def screen(rec_p, case_p, out_p):
    """In the job, after the build: skip the CFD when the car's mass alone (with the best car's drag and lift) makes it
    slower than the best by more than the margin. Exit 0: score it; 10: screened out (result.json written)."""
    rec, case = load(rec_p), load(case_p)
    sc = (case or {}).get("screen")
    if not sc or not rec or not rec.get("legal"):
        return 0
    import loop as LP
    T, _ = LP.race_eval(rec, sc["D20"], sc["L20"], str(ROOT))
    if T > sc["T_best"] + sc["margin_s"]:
        save(out_p, {"screened": True, "T_mass_only_s": T, "T_best_s": sc["T_best"], "margin_s": sc["margin_s"],
                     "race_mass_g": rec["mass"]["race_mass_g"]})
        print(f"screened: with the best car's drag and lift its mass alone gives {T:.5f} s > {sc['T_best']:.5f} + margin")
        return 10
    return 0


def polish(campaign, top=2, grad_backend="github", max_iter=10, kind=None):
    """Architecture A's second phase: the best `top` cars (by mean over >= 2 frames, or >= 1 if none have 2)
    each become a loop arm (loop.py init "genome:<path>") on the coarse unlayered upwind adjoint (R5: supports both
    levelset and surfaces)."""
    import loop as LP
    S = load(camp_dir(campaign) / "state.json")
    k = kind or (S["kinds"][0] if S.get("kinds") else "levelset")
    ids = ranked(S, k, 2)[:top] or ranked(S, k, 1)[:top]
    out = []
    for gid in ids:
        arm = f"{campaign}_{gid}"
        grid = "24,9,12,9" if k == "surfaces" else "levelset"
        LP.init(f"genome:{S['designs'][gid]['genome']}", grid, arm=arm, grad_backend=grad_backend,
                max_iter=max_iter)
        out.append(arm)
    print(json.dumps({"arms": out}))
    return 0


def status(campaign):
    S = load(camp_dir(campaign) / "state.json")
    print(json.dumps({"gen": S["gen"], "share": S["share"], "noise_ms": round(noise_s(S) * 1e3, 3),
                      "pending": (S.get("pending") or {}).get("batch")}))
    for kind in S["kinds"]:
        top = ranked(S, kind, 1)[:5]
        print(kind, [(i, round(value(S, S["designs"][i])[0], 5), len(S["designs"][i]["frames"])) for i in top])
    return 0


def main(argv):
    opt = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d
    cmd = argv[0] if argv else ""
    if cmd == "init":
        return init(argv[1], tuple(opt("--kinds", "surfaces,levelset").split(",")), int(opt("--seeds", 8)),
                    int(opt("--gens", 12)), int(opt("--jobs", 20)), int(opt("--seed", 20261128)),
                    int(opt("--gens-adjoint-from", 1)), opt("--grad-backend", "github"), opt("--arch", "B"),
                    retune="--retune" in argv,
                    layouts=json.loads(Path(opt("--layouts")).read_text()) if opt("--layouts") else None,
                    freeze_layout="--freeze-layout" in argv, bo_children=int(opt("--bo-children", 0)),
                    bo_mode=opt("--bo-mode", "operator"), inheritance=opt("--inheritance", "lamarck"),
                    frames=int(opt("--frames", 1)))
    if cmd == "advance":
        return advance(argv[1], argv[2], opt("--evo"))
    if cmd == "share":
        return share(argv[1], argv[2], opt("--evo"))
    if cmd == "status":
        return status(argv[1])
    if cmd == "polish":
        return polish(argv[1], int(opt("--top", 2)), opt("--grad-backend", "aws"), int(opt("--max-iter", 10)))
    if cmd == "screen":
        return screen(argv[1], argv[2], argv[3])
    print(__doc__, file=sys.stderr)
    return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
