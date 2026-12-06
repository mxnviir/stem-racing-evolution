"""The adjoint trust-region loop on the body (and optionally rear-wing) numbers: a stage machine driven by the
GitHub workflow's collect step (or by hand after an AWS batch). Method and the reasons for every rule: LOOP.md.

    python carhybrid/loop.py init <layout> <grid> [--arm NAME] [--kind adjoint|random] [--radius-mm 0.5]
                                  [--max-iter 20] [--grad-backend github|aws] [--grad-state coarse|score]
                                  [--grad-bg-div B] [--line-bg-div B]
                                  [--np N] [--seed S] [--wing default|rw_chord,...] [--evo <evolution checkout>] [--force]
    python carhybrid/loop.py advance <results dir> <run id> [--evo <evolution checkout>] [--arm NAME]
    python carhybrid/loop.py reissue <arm>
    python carhybrid/loop.py status

<layout>: as make_car.py ("team", genes json, a named layout), or "genome:<path>": an evolved car (carhybrid/genome.py,
surfaces kind) refined in place; its numbers are its own control grid (init it with grid 24,9,12,9).

Files: carhybrid/loop/<arm>.json (one state file per arm: two arms never edit the same file) and
carhybrid/loop/batches/<batch>.json (the cases of each stage; the workflow and aws/launch.sh read batches there as
well as in request.json). advance prints NEXT_BATCH=<name> and exits 0 (dispatch it on GitHub), 4 (the next batch is
an AWS grad stage: launch it on AWS), 3 (the arm stopped) or 2 (refused / error; nothing saved).

One iteration at the current numbers x = [u; s]:
  grad   (adjoint kind) one fine_adjoint case on frame k -> grad.json (dT/du), grad_metric.npz (the body's
         surface-displacement metric M_u), wing_grad.json (dT/ds and M_s) with --wing. On GitHub (default) the
         adjoint is taken on the coarse steady upwind state ("state": "coarse", carhybrid/coarse_state.py); on AWS on
         the score's own state. Fail fast: a car that is not built legal, DAFoam killed for memory, or GMRES stalled
         (residual above GMRES_STALL of its start) stops the arm at once (another frame can not change them); a
         missed gate F1 / F3, a missing product or a lost job is re-run on the next frame, up to GATE_RETRIES times;
         then the arm goes on with the gradients it already has at x, or stops if it has none.
  line   direction delta = -(M + lam I)^-1 g (the steepest descent per mm of surface motion; g = mean of the
         gradients taken at x), box faces handled as an active set, scaled to 1 mm RMS of surface motion per unit;
         the shortest step (0.5 r) is kept inside the box from the current x (direction(step_mm=...): damping, then
         bounds; never a uniform rescale). Each step's clipped numbers and surface motion are logged ("box").
         Candidates x + a r delta, a = 0.5, 1, 2 (r = the trust radius in mm RMS), clipped to the box, each scored on
         a frame pair (0, 1 and 2, 3 in turn, one pair per direction); the base x is scored only on frames it has no score on
         (every score is cached by the numbers it was taken at).
  judge  Delta_k = T(candidate, k) - T(base, k); Delta = mean over the pair. SE = max(block SE, s / sqrt(K)), s the
         POOLED per-frame scatter of paired differences (prior P1: 0.46 ms, 6 dof, plus every pair the loop has
         measured). Accept the best candidate if Delta <= -3 SE and Delta <= -0.1 ms.
  radius accepted a: r <- a r (the step that won sets the next scale), then a new gradient at the new x.
         Rejected: "too small" (improving with step length, the largest step best) -> r doubles, the same direction
         is tried again (at most RELINES times); "too big" (even the shortest step worse or illegal) -> r halves and a
         new gradient on another frame is averaged in; otherwise r stays and a new gradient is averaged in.
  stop   r < R_MIN_MM, MAX_ITER line stages, gates failing with no gradient at x, or no feasible direction.
"""
from __future__ import annotations

import hashlib, json, os, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LOOP = Path(os.environ.get("CARHYBRID_LOOP_DIR", HERE / "loop"))

STEPS = (("a05", 0.5), ("a1", 1.0), ("a2", 2.0))
FRAMESETS = ((0, 1), (2, 3))
N_SE, FLOOR_S = 3.0, 0.1e-3
RADIUS0_MM, R_MIN_MM, R_MAX_MM = 0.5, 0.1, 4.0
MAX_ITER, SEED, RELINES, GATE_RETRIES = 20, 20261128, 2, 1
GMRES_STALL = 0.01                               # F3 missed with the residual still above 1 % of its start: stalled
NOISE_PRIOR_S, NOISE_PRIOR_DOF = 0.46e-3, 6      # P1 (results/p1/p1_analysis.json): per-frame sd of paired Delta_k
LAM = 1e-3                                       # metric regularisation, x mean diagonal (numbers moving no surface)
BG_DIV_PROD, BG_DIV_HOSTED = 12.889, 4.2     # the score state's adjoint: hosted only a plumbing test (DECISIONS O11)
# hosted gradients (DECISIONS §6h): the coarse steady upwind state (carhybrid/coarse_state.py, the P0 / P1 route) at
# this background divisor; its own mesh size, not the score's
BG_DIV_HOSTED_COARSE, COARSE_ITERS = 10.0, 3000
EXIT_NEXT, EXIT_REFUSED, EXIT_STOP, EXIT_AWS = 0, 2, 3, 4
DEFAULT_WING = ("rw_chord", "rw_half_span", "rw_x_le", "rw_lift", "rw_rise", "rw_rise_p", "rw_sweep", "rw_sweep_p",
                "rw_tip_chord_ratio",
                "rwsup_out", "rwsup_fwd", "rwsup_leave", "rwsup_arrive", "rwsup_chord", "rwsup_thick", "rwsup_flare",
                "rwsup_round", "rwsup_mid_x", "rwsup_mid_y", "rwsup_mid_z", "rwsup_swell")   # = wing_grad.DEFAULT_NAMES


# ------------------------------------------------------------------ files
def load(p, default=None):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else default


def save(p, d):
    """Atomic: a reader (or a job killed mid-write) never sees half a file."""
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp")
    t.write_text(json.dumps(d, indent=1) + "\n")
    t.replace(p)


def arm_path(arm):
    return LOOP / f"{arm}.json"


def batch_path(batch):
    return LOOP / "batches" / f"{batch}.json"


def arms():
    return sorted(p.stem for p in LOOP.glob("*.json"))


def grid_n(grid):
    g = [int(v) for v in str(grid).split(",")]
    gu, gv, gw = g[:3]
    gb = g[3] if len(g) > 3 else gv
    return gu * gv + gu * gb + gu * gw          # freeform.n_genes: top gu x gv, bottom gu x gb, side gu x gw


def u_str(u):
    u = np.asarray(u, float)
    return "zero" if not np.any(u) else json.dumps([round(float(v), 6) for v in u])


def xkey(A, x):
    """The cache key of a design: layout, grid, wing names and the numbers (rounded as the cases carry them)."""
    s = json.dumps([A["layout"], A["grid"], A.get("wing_names"), [round(float(v), 6) for v in x]])
    return hashlib.sha1(s.encode()).hexdigest()[:16]


# ------------------------------------------------------------------ rear-wing numbers (optional)
def nw(A):
    return len(A.get("wing_names") or [])


def xvec(A):
    return np.asarray([float(v) for v in A["u"]] + [float(v) for v in (A.get("s") or [])], float)


def split_x(A, x):
    x = [float(v) for v in x]
    return x[:A["n"]], x[A["n"]:]


def wing_json(A, s):
    out = {}
    for nm, v in zip(A["wing_names"], s):
        lo, hi = A["wing_ranges"][nm]
        out[nm] = round(0.5 * (lo + hi) + float(v) * 0.5 * (hi - lo), 6)
    return json.dumps(out)


def wing_start(evo, layout, names):
    """(ranges, s0) of the named numbers on this layout: layout_params.json's lo..hi, the decoded layout's own values."""
    sys.path.insert(0, str(HERE))
    import make_car as MC
    evo = Path(evo).resolve()
    if str(evo) not in sys.path:
        sys.path.insert(0, str(evo))
    import repo_paths; repo_paths.add()
    import layout_genes as LG
    P = {q["name"]: q for q in json.loads((evo / "search" / "layout" / "layout_params.json").read_text())["params"]}
    gen = MC.genome_of(layout)
    d = LG.decode(MC.genes_of(evo, layout), gen.get("shape") if gen else None)
    rw = MC.rear_wing_of(d, gen["wing"]) if gen and gen.get("wing") else d["rwing"]
    ranges, s0 = {}, []
    for nm in names:
        lo, hi = float(P[nm]["lo"]), float(P[nm]["hi"])
        if hi <= lo:
            raise SystemExit(f"loop: {nm} has a range of zero width (mode {P[nm]['mode']})")
        th = rw[MC.RW_KEYS[nm]] if nm in MC.RW_KEYS else rw.get("support", {}).get(MC.SUP_KEYS[nm[6:]], P[nm]["value"])
        ranges[nm] = (lo, hi)
        s0.append(round(float(np.clip((float(th) - 0.5 * (lo + hi)) / (0.5 * (hi - lo)), -1.0, 1.0)), 6))
    return ranges, s0


# ------------------------------------------------------------------ race time (the evolution race model)
_SL = None


def race_eval(rec, D20, L20, evo):
    """(race time s, dT/dD20 s per N) of a built car (its own mass and layout) at whole-car D20, L20 (N, lift + up).
    Replaced in the tests by a stand-in."""
    global _SL
    if _SL is None:
        sys.path.insert(0, str(HERE))
        from grad import evo_import
        _SL = evo_import(evo)[1]
    from grad import race_fn
    RT = race_fn(_SL, rec)
    h = 1e-3
    return RT(D20, L20), (RT(D20 + h, L20) - RT(D20 - h, L20)) / (2 * h)


_race_eval_evo = race_eval


# ------------------------------------------------------------------ the direction (metric steepest descent)
def direction(g, M, area, x, lam=LAM, fixed=(), faces=None, step_mm=None, max_inf=None, info=None):
    """delta: the steepest descent of g per unit of surface motion, -(M + lam I)^-1 g, scaled to 1 mm RMS of surface
    motion (sqrt(delta' M delta / area) = 1), inside the box. None if no direction moves the surface.
    Held (delta_j = 0): `fixed`; numbers that move no surface (zero metric diagonal: dividing their gradient noise by
    the regularisation blew them to +-1, DECISIONS §7); numbers at a face (x_j = +-1, or `faces`) pushed outward.
    faces: {index: +1 | -1}, numbers the builder clips on that side (wing_grad's "clipped"): moving them further that
    way changes nothing, so they are active faces like x_j = +-1.
    step_mm: the line's shortest step (a_min r, mm RMS). Every number must then stay in the box for that step FROM THIS
    x: x_j + step_mm delta_j in [-1, 1] (a number 0.2 from its face has room 0.2, not 1). First the metric is damped
    (Levenberg-Marquardt: lam x3, at most to 1e3, towards the Euclidean steepest descent: the fine grid's checkerboard
    modes move little surface and are what overshoots, AUDIT_FIXES D01); a number still overshooting is then bounded
    at the face it would reach (delta_j = its room / step_mm) and the free rest re-solved with that bound in place
    (the descent per mm with those components given), at 1 mm RMS again. Never a uniform rescale: a unit of delta is
    1 mm RMS of surface motion, so the step a r moves the surface a r mm RMS (longer steps can still meet a face, where
    the line clips them; line_cases counts them).
    max_inf: a scalar cap |delta_j| <= max_inf on top (whatever x).
    info: a dict, filled with what was done (lam used, numbers bounded / held, mm RMS per unit: below 1 only when
    every number that moves is bounded, i.e. the box itself does not allow 1 mm)."""
    g, M, x = np.asarray(g, float), np.asarray(M, float), np.asarray(x, float)
    n = len(g)
    gmax = float(np.abs(g).max()) if n else 0.0
    if not np.isfinite(gmax) or gmax <= 0.0:
        return None
    g = g / gmax                                             # only g's direction matters: tolerances below are scale-free
    free0 = np.ones(n, bool)
    free0[list(fixed)] = False
    diag = np.diag(M)
    mean_d = float(np.mean(diag[free0])) if free0.any() else 0.0
    if mean_d > 0.0:
        free0 &= diag > 1e-9 * mean_d
    up, down = np.zeros(n, bool), np.zeros(n, bool)
    for j, sd_ in (faces or {}).items():
        (up if sd_ > 0 else down)[int(j)] = True
    up |= x >= 1 - 1e-9
    down |= x <= -1 + 1e-9
    # room for delta_j on each side (in units of the 1 mm RMS direction); 0 at an active face
    hi, lo = np.full(n, np.inf), np.full(n, np.inf)
    if step_mm:
        hi = np.maximum(1.0 - x, 0.0) / float(step_mm)
        lo = np.maximum(1.0 + x, 0.0) / float(step_mm)
    if max_inf is not None:
        hi, lo = np.minimum(hi, max_inf), np.minimum(lo, max_inf)
    hi[up], lo[down] = 0.0, 0.0
    tol = 1e-9
    if info is not None:
        info.update(lam=lam, n_bounded=0, n_held=0)

    def _solve(lam_val, bound):
        """The 1 mm RMS descent with the components in `bound` ({j: value}) given; numbers at an active face pushed
        outward are held (re-solved until none is). None if nothing can move the surface."""
        free = free0.copy()
        bnd = dict(bound)
        free[list(bnd)] = False
        reg = lam_val * max(mean_d, 1e-12)
        A_ = M + reg * np.eye(n)
        for _ in range(n + 1):
            db = np.zeros(n)
            for j, v in bnd.items():
                db[j] = v
            if free.any():
                Af = A_[np.ix_(free, free)]
                p = np.zeros(n)
                p[free] = -np.linalg.solve(Af, g[free])
                q = db.copy()
                if bnd:
                    q[free] = -np.linalg.solve(Af, A_[np.ix_(free, ~free)] @ db[~free])
            else:
                p, q = np.zeros(n), db
            a2, b2, c2 = float(p @ M @ p), 2.0 * float(p @ M @ q), float(q @ M @ q) - area
            if a2 <= 1e-14 * float(np.abs(M).max()) * float(p @ p):   # p moves no surface (or p = 0)
                if not bnd or c2 > 0:
                    return None
                al = 0.0
            else:
                disc = b2 * b2 - 4 * a2 * c2
                if disc < 0:
                    return None
                al = (-b2 + np.sqrt(disc)) / (2 * a2)
                if al <= 0:
                    return None                              # the bounded part alone is already 1 mm RMS or more
            d = al * p + q
            out = free & ((up & (d > tol)) | (down & (d < -tol)))
            if not out.any():
                qd = float(d @ M @ d)
                return d if np.isfinite(qd) and qd > 1e-18 * max(1.0, float(np.abs(M).max())) else None
            free &= ~out
            for j in np.flatnonzero(out):
                bnd[int(j)] = 0.0
        return None

    def over(d):
        return (d > hi * (1 + 1e-9) + tol) | (d < -lo * (1 + 1e-9) - tol)

    d = _solve(lam, {})
    if d is None or not (step_mm or max_inf is not None):
        return d
    lam_try = lam
    while over(d).any() and 0 < lam_try < 1e3:              # Levenberg-Marquardt damping first
        lam_try *= 3.0
        d2 = _solve(lam_try, {})
        if d2 is None:
            break
        d = d2
    bound = {}
    for _ in range(n + 1):                                   # then bound the numbers that still overshoot
        o = over(d)
        if not o.any():
            break
        for j in np.flatnonzero(o):
            bound[int(j)] = float(hi[j]) if d[j] > 0 else -float(lo[j])
        d2 = _solve(lam_try, bound)
        if d2 is None:                                       # the bounded numbers alone exceed 1 mm RMS: hold them
            bound = {j: 0.0 for j in bound}
            d2 = _solve(lam_try, bound)
            if d2 is None:
                return None
        d = d2
    if info is not None:                                     # rms < 1 only if every moving number is bounded
        info.update(lam=lam_try, n_bounded=sum(1 for v in bound.values() if v != 0.0),
                    n_held=sum(1 for v in bound.values() if v == 0.0),
                    rms_mm_per_unit=float(np.sqrt(max(float(d @ M @ d), 0.0) / area)))
    return d


def box_report(x, d, a, r, M=None, area=None):
    """What the box did to the step x + a r d: how many numbers it clipped, and the surface motion actually made (mm
    RMS, if the metric is given) against the a r intended."""
    x, d = np.asarray(x, float), np.asarray(d, float)
    raw = x + a * r * d
    xc = np.clip(raw, -1.0, 1.0)
    out = {"a": a, "intended_mm": a * r, "n_clipped": int(np.sum(np.abs(raw - xc) > 1e-9)),
           "n_at_face": int(np.sum(np.abs(xc) >= 1 - 1e-9))}
    if M is not None and area:
        s = xc - x
        out["moved_mm"] = float(np.sqrt(max(s @ M @ s, 0.0) / area))
    return out


def blockdiag(*Ms):
    n = sum(m.shape[0] for m in Ms)
    out, i = np.zeros((n, n)), 0
    for m in Ms:
        k = m.shape[0]
        out[i:i + k, i:i + k] = m
        i += k
    return out


# ------------------------------------------------------------------ stages
def new_batch(A, stage):
    A["batch_seq"] = A.get("batch_seq", 0) + 1
    return f"loop_{A['arm']}_{A['i']}_{stage}_{A['batch_seq']}"


def grad_cases(A, batch):
    b = A["grad"]
    c = {"name": f"{batch}_g", "type": "fine_adjoint", "layout": A["layout"], "u": u_str(A["u"]), "k": A["grad_k"],
         "bg_div": b["bg_div"], "grid": A["grid"], "runner": "aws" if b["backend"] == "aws" else "hosted"}
    if b.get("state") == "coarse":
        c["state"], c["state_iters"] = "coarse", int(b.get("state_iters") or COARSE_ITERS)
    if b.get("np"):
        c["np"] = int(b["np"])
    if nw(A):
        c["wing"], c["wing_grad"] = wing_json(A, A["s"]), ",".join(A["wing_names"])
    return [c]


def frames_now(A):
    """The frame pair of the current direction: it alternates with each new direction (a reline keeps its pair, so
    the steps it shares with the line before are not scored again)."""
    return FRAMESETS[(A.get("dir_seq", 1) - 1) % len(FRAMESETS)]


def line_cases(A, batch):
    x, d, r = xvec(A), np.asarray(A["direction"], float), A["radius_mm"]
    cands = {"base": x}
    for tag, a in STEPS:
        cands[tag] = np.clip(x + a * r * d, -1.0, 1.0)
    A["candidates"] = {tag: [round(float(v), 6) for v in xc] for tag, xc in cands.items()}
    try:                                                     # what the box does to each step (counts, mm moved)
        M, area = metric_of(A)
    except Exception:                                        # noqa: BLE001  counts only
        M, area = None, None
    A["box"] = {tag: box_report(x, d, a, r, M, area) for tag, a in STEPS}
    A["frames"] = list(frames_now(A))
    cases = []
    for tag, xc in A["candidates"].items():
        key = xkey(A, xc)
        for k in A["frames"]:
            if str(k) in A["meas"].get(key, {}):
                continue                                     # this design already has a score on this frame
            uc, sc = split_x(A, xc)
            c = {"name": f"{batch}_{tag}_k{k}", "type": "score", "layout": A["layout"], "k": k, "u": u_str(uc),
                 "grid": A["grid"]}
            if A.get("line_bg_div"):
                c["bg_div"] = A["line_bg_div"]
            if nw(A):
                c["wing"] = wing_json(A, sc)
            cases.append(c)
    return cases


def write_stage(A, stage):
    batch = new_batch(A, stage)
    cases = grad_cases(A, batch) if stage == "grad" else line_cases(A, batch)
    save(batch_path(batch), cases)
    A["stage"], A["pending"], A["pending_cases"] = stage, batch, [c["name"] for c in cases]
    A["next_is_aws"] = stage == "grad" and A["grad"]["backend"] == "aws"
    return batch, cases


def shortest_step_mm(A):
    """The line's shortest step (mm RMS): the box must hold it from the current x (direction's step_mm)."""
    return STEPS[0][1] * float(A.get("radius_mm") or A.get("radius0_mm") or RADIUS0_MM)


def random_direction(A, M, area, info=None):
    rng = np.random.default_rng([int(A["seed"]), int(A["i"]), int(A.get("batch_seq", 0))])
    return direction(rng.standard_normal(len(xvec(A))), M, area, xvec(A), step_mm=shortest_step_mm(A), info=info)


def after_line(A, action):
    """The next stage after a line verdict: 'grad' (new gradient), 'reline' (same direction)."""
    if A["i"] >= A["max_iter"]:
        return stop(A, f"{A['max_iter']} iterations")
    if A["radius_mm"] < R_MIN_MM:
        return stop(A, f"trust radius {A['radius_mm']:.3g} mm < {R_MIN_MM} mm")
    if action == "reline":
        return write_stage(A, "line")
    if A["kind"] == "adjoint":
        A["grad_k"] = A["i"] % 4 if not A.get("grads_at_x") else (A["grad_k"] + 1) % 4
        A["gate_failures"] = 0
        return write_stage(A, "grad")
    M, area = metric_of(A)
    box = {}
    d = random_direction(A, M, area, info=box)
    if d is None:
        return stop(A, "no feasible direction (every component at a face of the box)")
    A["direction"], A["direction_info"] = d.tolist(), {"kind": "random", "box": box}
    A["dir_seq"] = A.get("dir_seq", 0) + 1
    A["relines"] = 0
    return write_stage(A, "line")


def stop(A, why, failed=False):
    """failed: the arm stopped on a failure (an engine or adjoint problem), not by its own rules: advance says so
    loudly (::error::) so it is not mistaken for a finished arm."""
    A["stage"], A["status"], A["stop_reason"], A["pending"], A["pending_cases"] = "stopped", "stopped", why, None, []
    A["next_is_aws"] = False
    A["stopped_on_failure"] = bool(failed)
    return None, []


# ------------------------------------------------------------------ metric
def metric_of(A):
    """(M, area) of the current x: the body's from the latest grad stage's grad_metric.npz (or the random kind's own),
    the wing's from its wing_grad.json, block-diagonal (the body numbers do not move the wing, nor the wing the body)."""
    mb = A.get("metric") or {}
    if not mb.get("body"):
        raise RuntimeError("no body metric for this arm yet")
    Z = np.load(ROOT / mb["body"])
    M, area = np.asarray(Z["M"], float), float(Z["area_mm2"])
    if nw(A):
        W = load(ROOT / mb["wing"])
        M = blockdiag(M, np.asarray(W["metric_mm2"], float))
        area += float(W["surface_area_mm2"])
    return M, area


def body_metric_now(A, evo):
    """The random kind has no grad stage: its body metric is computed here from the field (grad.py's FieldMap)."""
    sys.path.insert(0, str(HERE))
    import grad as G
    fr, SL, SS = G.evo_import(evo)
    import make_car as MC
    import layout_genes as LG
    d = LG.decode(MC.genes_of(Path(evo).resolve(), A["layout"]))
    gen = MC.genome_of(A["layout"])
    if gen is not None:
        d["freeform"] = gen["body"]
    seed = fr.Freeform.from_dict(d["freeform"])
    grid = G.parse_grid(A["grid"], SS)
    ref_a = d["x_front"] - 16.0
    hk = {"halo": fr.halo_span(ref_a, d["d_halo"])} if hasattr(fr, "halo_span") else {}
    F = G.FieldMap(fr, seed, np.asarray(A["u"], float), SS.AMP_MM, grid, None, hk)
    F.held = G.HeldMasks(d)
    M, area, _ = F.metric()
    p = LOOP / "metric" / f"{A['arm']}_{xkey(A, xvec(A))}.npz"
    p.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(p, M=M.astype(np.float32), area_mm2=area)
    return str(p.resolve().relative_to(ROOT))


# ------------------------------------------------------------------ ingest
def gates_missed(D):
    """F1-F3 (FINE_ADJOINT.md) of a grad case's folder: the reason a gate was missed, or None. Shared with evolve.py
    (its adjoint children took any grad.json, gates missed or not; audit 2026-11-29)."""
    p = gate_problem(D, None)
    return p[1] if p and p[0] == "gate" else None


def gate_problem(D, A):
    """Why this grad case can not be used (None if it can): (kind, why). Kinds: "gate" (F1 / F3 missed, or a product
    missing), "build" (the car at x was refused or illegal: no CFD ran), "memory" (DAFoam killed for memory), "stalled"
    (GMRES made almost no progress: GMRES_STALL), "lost" (the job left no record at all), "fatal" (a wrong gradient).
    A None: the gates only (gates_missed, evolve.py)."""
    g = load(D / "grad.json")
    st, ds = load(D / "steady.json"), load(D / "dafoam_sens.json")
    fa = load(D / "fine_adjoint.json") or {}
    if A is not None:
        rec = load(D / "rec.json")
        if rec is None and not fa and g is None:
            return "lost", "the job left no build record (runner lost or killed before the build finished)"
        if rec is not None and (not rec.get("legal") or rec.get("failed")):
            why = "; ".join(map(str, rec.get("failed") or [rec.get("why")]))[:300]
            return "build", f"the car at x was not built legal, so no CFD ran ({why})"
        log = (D / "dafoam.log").read_text(errors="replace") if (D / "dafoam.log").exists() else ""
        if ds is None and any(w in log for w in ("Killed", "OOMKilled", "exit code 137", "signal 9")):
            peak = ((fa.get("resources") or {}).get("peak_GB_dafoam"))
            return "memory", f"DAFoam was killed for memory (peak {peak} GB): this mesh is too big for the runner"
    if fa.get("F1_pass") is False:
        return "gate", f"F1 (DAFoam's primal vs the state's drag) missed: {fa.get('F1_dafoam_vs_pipeline_drag')}"
    # F2 (steadiness) is diagnostic on production 2.1M meshes (DECISIONS Z25), not a hard gate.
    gm = {f: v.get("converged") for f, v in ((ds or {}).get("gmres") or {}).items() if isinstance(v, dict)}
    # F3 is the drag solve (a lift-only miss is handled in fine_adjoint.sh: lift dropped from the gradient)
    if fa.get("F3_pass") is False or (gm.get("D", True) is False if "D" in gm else any(v is False for v in gm.values())):
        sol = (fa.get("gmres") or {}).get("D") or {}
        drop = sol.get("relative_drop")
        if A is not None and drop is not None and drop > GMRES_STALL:
            return "stalled", (f"F3 missed: the drag adjoint's GMRES stalled (residual down only to {drop:.3g} of its "
                               f"start in {sol.get('iterations')} iterations); another frame of the same mesh "
                               f"does not fix that (DECISIONS O11)")
        return "gate", f"F3 (adjoint convergence) missed: {fa.get('F3_gmres_converged') or gm}"
    if g is None:
        return "gate", "no grad.json (the fine_adjoint job or its map failed)"
    if not g.get("metric_file") or not (D / g["metric_file"]).exists():
        return "gate", "no body metric (grad.py run without its metric)"
    if A is None:
        return None
    dT = np.asarray(g.get("dT_du_s") or [], float)
    if len(dT) != A["n"] or not np.all(np.isfinite(dT)):
        return "fatal", f"unusable gradient (length {len(dT)}, grid {A['n']})"
    if nw(A):
        wg = load(D / "wing_grad.json")
        if wg is None or list(wg.get("names") or []) != list(A["wing_names"]) or "metric_mm2" not in wg:
            return "gate", "no wing_grad.json (with its metric) for this arm's wing numbers"
    return None


def ingest_grad(A, R):
    name = A["pending_cases"][0]
    D = Path(R) / name
    res, fa = load(D / "result.json"), load(D / "fine_adjoint.json") or {}
    rec = {"stage": "grad", "i": A["i"], "batch": A["pending"], "case": name, "k": A["grad_k"],
           "score": {k: (res or {}).get(k) for k in ("drag_mN", "drag_block_se_mN", "lift_mN")} if res else None,
           "gates": {k: fa.get(k) for k in ("F1_dafoam_vs_pipeline_drag", "F1_pass", "F2_span_mN", "F2_pass",
                                            "F3_gmres_converged", "F3_pass")},
           "resources": {k: (fa.get("resources") or {}).get(k) for k in ("cells", "peak_GB_whole_machine",
                                                                         "peak_GB_dafoam", "wall_s", "job_wall_s")}
           if fa.get("resources") else None}
    prob = gate_problem(D, A)
    if prob is not None:
        kind, why = prob
        rec["gate"], rec["gate_kind"] = why, kind
        A["history"].append(rec)
        # fail fast: what another frame can not change stops the arm at once, with the reason; only what a frame (its
        # mesh) or a lost runner can change is tried again, GATE_RETRIES times (L12)
        if kind in ("fatal", "build", "memory", "stalled"):
            return stop(A, f"iteration {A['i']}: grad {kind}: {why}", failed=True)
        A["gate_failures"] = A.get("gate_failures", 0) + 1
        if A["gate_failures"] <= GATE_RETRIES:
            A["grad_k"] = (A["grad_k"] + 1) % 4
            return write_stage(A, "grad")
        if A.get("grads_at_x"):                              # go on with the gradients already taken at x
            return line_from_gradients(A, note=f"grad retries exhausted ({why}); using {len(A['grads_at_x'])} earlier")
        return stop(A, f"iteration {A['i']}: grad {kind}: {why} ({A['gate_failures']} frames)", failed=True)
    g = load(D / "grad.json")
    dT = np.asarray(g["dT_du_s"], float)
    rel = lambda p: str((Path(R) / name / p).resolve().relative_to(ROOT)) if Path(R).resolve().is_relative_to(ROOT) \
        else str(Path(R) / name / p)
    A["metric"] = {"body": rel(g["metric_file"])}
    if nw(A):
        wg = load(D / "wing_grad.json")
        ds_ = np.asarray([0.0 if v is None else float(v) for v in wg["dT_ds_s"]], float)
        rec["wing"] = {"branch_change": wg.get("branch_change"), "norm_dT_ds_s": wg.get("norm_dT_ds_s"),
                       "one_sided": [r["name"] for r in wg.get("rows", []) if r.get("one_sided")]}
        A["metric"]["wing"] = rel("wing_grad.json")
        A["held_numbers"] = [A["n"] + A["wing_names"].index(nm) for nm in (wg.get("branch_change") or [])]
        A["clipped_faces"] = {str(A["n"] + A["wing_names"].index(nm)): (1 if side == "plus" else -1)
                              for nm, side in (wg.get("clipped") or {}).items()}
        dT = np.r_[dT, ds_]
    same = [np.asarray(v, float) for v in A.get("grads_at_x", [])]
    if same:
        rec["cos_with_previous_at_x"] = float(dT @ same[-1] / (np.linalg.norm(dT) * np.linalg.norm(same[-1]) + 1e-300))
    same.append(dT)
    A["grads_at_x"] = [v.tolist() for v in same]
    rec.update(norm_dT_dx_s=float(np.linalg.norm(dT)), n_averaged=len(same),
               **{k: g.get(k) for k in ("D20_N_used", "L20_N_used", "lead_g", "norm_terms_s", "largest_share")})
    A["history"].append(rec)
    return line_from_gradients(A)


def line_from_gradients(A, note=None):
    gm = np.mean([np.asarray(v, float) for v in A["grads_at_x"]], 0)
    M, area = metric_of(A)
    # numbers at a wing topology boundary (no derivative either side) are not moved by the line
    box = {}
    d = direction(gm, M, area, xvec(A), fixed=A.get("held_numbers") or [],
                  faces={int(j): v for j, v in (A.get("clipped_faces") or {}).items()},
                  step_mm=shortest_step_mm(A), info=box)
    if d is None:
        return stop(A, f"iteration {A['i']}: no feasible descent direction in the box")
    A["direction"] = d.tolist()
    A["direction_info"] = {"kind": A["kind"], "n_averaged": len(A["grads_at_x"]), "g": gm.tolist(),
                           "predicted_s_per_mm": float(gm @ d), "note": note, "box": box}
    A["relines"] = 0
    A["dir_seq"] = A.get("dir_seq", 0) + 1
    return write_stage(A, "line")


def frame_score(Rd, name, evo):
    """(T s, block SE s, record) of one scored case, or (None, None, why)."""
    D = Path(Rd) / name
    res, rec = load(D / "result.json"), load(D / "rec.json")
    if res is None:
        return None, None, {"why": "no result"}
    if res.get("error") or res.get("drag_mN") is None:
        return None, None, {"why": f"score failed: {str(res.get('error'))[:200]}"}
    if rec is None or not rec.get("legal") or rec.get("failed"):
        return None, None, {"why": "illegal or failed build", "illegal": True}
    D20 = 2.0 * float(res["drag_mN"]) / 1e3
    L20 = 2.0 * float(res.get("lift_mN") or 0.0) / 1e3
    if (Path(evo) / "repo_paths.py").exists() or race_eval is not _race_eval_evo:
        T, dTdD = race_eval(rec, D20, L20, evo)
    elif res.get("race_time_s") is not None and res.get("dT_dD20_s_per_N") is not None:
        T, dTdD = float(res["race_time_s"]), float(res["dT_dD20_s_per_N"])
    else:
        raise RuntimeError(f"no evolution checkout at {evo} (--evo / CARHYBRID_EVO) for the race model, and "
                           f"{name}/result.json carries no race_time_s / dT_dD20_s_per_N")
    se = abs(dTdD) * 2.0 * float(res.get("drag_block_se_mN") or 0.0) / 1e3
    return T, se, {"drag_mN": res["drag_mN"], "lift_mN": res.get("lift_mN"), "se_mN": res.get("drag_block_se_mN"),
                   "mass_g": (rec.get("mass") or {}).get("race_mass_g"), "T_s": T, "se_s": se}


def noise_s(A):
    N = A["noise"]
    return float(np.sqrt((N["prior_dof"] * N["prior_s"] ** 2 + N["ss"]) / (N["prior_dof"] + N["dof"])))


def classify(cands):
    """The pattern of a rejected line: 'too_small', 'too_big' or 'inconclusive' (LOOP.md)."""
    seq = [(c["a"], c.get("delta_s")) for c in cands]        # in order of a
    ok = [(a, dv) for a, dv in seq if dv is not None]
    if not ok or seq[0][1] is None or seq[0][1] >= 0:
        return "too_big"                                     # the shortest step is illegal or already worse
    if len(ok) == len(seq) and all(ok[j + 1][1] <= ok[j][1] for j in range(len(ok) - 1)):
        return "too_small"                                   # better and better with step length
    return "inconclusive"


def ingest_line(A, R, evo):
    batch = A["pending"]
    frames = A["frames"]
    # every score this stage produced goes to the cache of the design it was taken at
    failed = {}
    for tag, xc in A["candidates"].items():
        key = xkey(A, xc)
        for k in frames:
            name = f"{batch}_{tag}_k{k}"
            if name not in A["pending_cases"]:
                continue
            T, se, info = frame_score(R, name, evo)
            if T is None:
                failed[(tag, k)] = info
            else:
                A["meas"].setdefault(key, {})[str(k)] = {"T": T, "se": se, "batch": batch, **info}
    rows = {}
    for tag, xc in A["candidates"].items():
        m = A["meas"].get(xkey(A, xc), {})
        fr = {k: m.get(str(k)) for k in frames}
        rows[tag] = {"ok": all(v is not None for v in fr.values()), "frames": fr,
                     "illegal": any(failed.get((tag, k), {}).get("illegal") for k in frames)}
    log = {"stage": "line", "i": A["i"], "batch": batch, "frames": frames, "radius_mm": A["radius_mm"],
           "x": [round(v, 6) for v in xvec(A)],
           "direction_info": {k: v for k, v in (A.get("direction_info") or {}).items() if k != "g"},
           "box": A.get("box"), "candidates": {}, "accepted": None}
    if not rows["base"]["ok"]:
        A["base_retries"] = A.get("base_retries", 0) + 1
        if A["base_retries"] <= 1 and not rows["base"]["illegal"]:
            log["note"] = "the base has no score on a frame: the stage is issued again (only what is missing)"
            A["history"].append(log)
            return write_stage(A, "line")
        if rows["base"]["illegal"]:
            A["history"].append(log)
            return stop(A, f"iteration {A['i']}: the base design no longer builds legal (builder changed?)")
        log["note"] = "the base can not be scored twice: counted as nothing accepted"
        verdict = "inconclusive"
    else:
        A["base_retries"] = 0
        g = (A.get("direction_info") or {}).get("g")
        base = rows["base"]["frames"]
        cl = []
        pool = []                                            # (ss, dof) of each candidate's paired scatter
        for tag, a in STEPS:
            r = rows[tag]
            c = {"a": a, "ok": r["ok"], "illegal": r["illegal"], "x": A["candidates"][tag]}
            if g is not None:
                c["predicted_s"] = float(np.dot(g, np.asarray(A["candidates"][tag]) - xvec(A)))
            if r["ok"]:
                Dk = np.asarray([r["frames"][k]["T"] - base[k]["T"] for k in frames])
                if len(Dk) > 1:
                    pool.append((float(np.sum((Dk - Dk.mean()) ** 2)), len(Dk) - 1))
                c.update(delta_k_s=Dk.tolist(), delta_s=float(Dk.mean()))
            cl.append(c)
        if pool:
            # the pooled frame scatter learns from this stage ONCE: the candidates share the same base frames, so
            # their scatters are correlated (counted three times, the dof were overstated up to 3x; audit)
            A["noise"]["ss"] += float(np.mean([q for q, _ in pool])) * min(f for _, f in pool) / \
                float(np.mean([f for _, f in pool]))
            A["noise"]["dof"] += min(f for _, f in pool)
        s = noise_s(A)
        best = None
        for c, (tag, a) in zip(cl, STEPS):
            if c.get("delta_s") is None:
                continue
            r = rows[tag]
            K = len(frames)
            se_b = float(np.sqrt(sum(r["frames"][k]["se"] ** 2 + base[k]["se"] ** 2 for k in frames)) / K)
            c.update(se_block_s=se_b, se_frames_s=s / np.sqrt(K), se_s=max(se_b, s / np.sqrt(K)))
            if c.get("predicted_s"):
                c["measured_over_predicted"] = c["delta_s"] / c["predicted_s"]
            if best is None or c["delta_s"] < log["candidates"][best]["delta_s"]:
                best = tag
            log["candidates"][tag] = c
        for c, (tag, a) in zip(cl, STEPS):
            log["candidates"].setdefault(tag, c)
        log["base"] = {str(k): base[k] for k in frames}
        log["noise_s"] = s
        if best is not None:
            c = log["candidates"][best]
            log["best"], log["best_delta_s"], log["best_se_s"] = best, c["delta_s"], c["se_s"]
            if c["delta_s"] <= -N_SE * c["se_s"] and c["delta_s"] <= -FLOOR_S:
                log["accepted"] = best
        verdict = None if log["accepted"] else classify([log["candidates"][t] for t, _ in STEPS])
    r0 = A["radius_mm"]
    A["i"] += 1
    if log["accepted"]:
        a = dict(STEPS)[log["accepted"]]
        A["u"], s_new = split_x(A, A["candidates"][log["accepted"]])
        if nw(A):
            A["s"] = s_new
        A["grads_at_x"] = []
        A["radius_mm"] = float(np.clip(a * r0, R_MIN_MM, R_MAX_MM))
        A.setdefault("accepted", []).append({"i": A["i"] - 1, "tag": log["accepted"], "delta_s": log["best_delta_s"],
                                             "se_s": log["best_se_s"], "radius_mm": r0})
        action = "grad"
    elif verdict == "too_small" and r0 < R_MAX_MM and A.get("relines", 0) < RELINES:
        A["radius_mm"] = min(2.0 * r0, R_MAX_MM)
        A["relines"] = A.get("relines", 0) + 1
        action = "reline"
    elif verdict == "too_big":
        A["radius_mm"] = 0.5 * r0
        action = "grad"
    else:
        action = "grad"
    log.update(verdict=verdict, radius_after_mm=A["radius_mm"], next=action)
    A["history"].append(log)
    return after_line(A, action)


# ------------------------------------------------------------------ commands
def init(layout, grid, arm=None, kind="adjoint", radius_mm=RADIUS0_MM, seed=SEED, max_iter=MAX_ITER,
         grad_backend="github", grad_bg_div=None, line_bg_div=None, np_=None, force=False, wing=None, evo=None,
         grad_state=None):
    evo = evo or str(Path(__file__).resolve().parents[1])   # the builder is vendored: the repo root
    assert kind in ("adjoint", "random"), kind
    assert grad_backend in ("github", "aws"), grad_backend
    grad_state = grad_state or ("coarse" if grad_backend == "github" else "score")
    assert grad_state in ("coarse", "score"), grad_state
    arm = arm or kind
    if arm_path(arm).exists() and not force:
        print(f"arm {arm} exists ({load(arm_path(arm))['status']}); --force to start it again", file=sys.stderr)
        return EXIT_REFUSED
    n = grid_n(grid)
    A = {"arm": arm, "kind": kind, "layout": layout, "grid": str(grid), "n": n, "u": [0.0] * n,
         "radius_mm": float(radius_mm), "radius0_mm": float(radius_mm), "i": 0, "seed": int(seed),
         "max_iter": int(max_iter), "line_bg_div": float(line_bg_div) if line_bg_div else None,
         "grad": {"backend": grad_backend, "state": grad_state,
                  "bg_div": float(grad_bg_div or (BG_DIV_PROD if grad_backend == "aws" else
                                                  BG_DIV_HOSTED_COARSE if grad_state == "coarse" else BG_DIV_HOSTED)),
                  "np": np_},
         "grad_k": 0, "status": "active", "stage": None, "pending": None, "pending_cases": [], "grads_at_x": [],
         "noise": {"prior_s": NOISE_PRIOR_S, "prior_dof": NOISE_PRIOR_DOF, "ss": 0.0, "dof": 0},
         "meas": {}, "history": [], "runs": [], "accepted": []}
    if A["grad"]["backend"] == "github" and grad_state == "score" and A["grad"]["bg_div"] > 6:
        raise SystemExit("a hosted runner has 16 GB: the github grad backend's score state needs --grad-bg-div <= 6")
    if wing:
        if kind == "random":
            raise SystemExit("the random kind has no wing metric: run it on the body numbers only")
        names = list(DEFAULT_WING) if wing == "default" else [w for w in wing.split(",") if w]
        A["wing_names"] = names
        A["wing_ranges"], A["s"] = wing_start(evo, layout, names)
    if kind == "adjoint":
        batch, cases = write_stage(A, "grad")
    else:
        A["metric"] = {"body": body_metric_now(A, evo)}
        batch, cases = after_line(A, "grad")
    save(arm_path(arm), A)
    print(f"{arm}: {A['stage']} -> {batch} ({len(cases)} cases)")
    print(f"NEXT_BATCH={batch}")
    return (EXIT_AWS if A["next_is_aws"] else EXIT_NEXT) if batch else EXIT_STOP


def find_arm(results, arm=None):
    if arm:
        return arm if arm_path(arm).exists() else None
    b = Path(results).name
    hit = [a for a in arms() if load(arm_path(a)).get("pending") == b]
    return hit[0] if hit else None


def advance(results, run_id, evo=None, arm=None):
    evo = evo or str(Path(__file__).resolve().parents[1])   # the builder is vendored: the repo root
    a = find_arm(results, arm)
    if a is None:
        print(f"no arm is waiting on {results}", file=sys.stderr)
        return EXIT_REFUSED
    A = load(arm_path(a))
    if A["status"] != "active" or not A.get("pending"):
        print(f"arm {a} is {A['status']}", file=sys.stderr)
        return EXIT_STOP
    A["runs"].append({"batch": A["pending"], "run": str(run_id)})
    try:
        if A["stage"] == "grad":
            batch, cases = ingest_grad(A, results)
        else:
            batch, cases = ingest_line(A, results, evo)
        while batch and not cases and A["stage"] == "line":  # every candidate already scored: judge at once
            save(batch_path(batch), [])
            batch, cases = ingest_line(A, results, evo)
    except Exception as e:                                   # noqa: BLE001  nothing saved: advance can run again
        import traceback
        print(f"{a}: advance failed, state unchanged: {e!r}\n{traceback.format_exc()}"[-3000:], file=sys.stderr)
        return EXIT_REFUSED
    save(arm_path(a), A)
    if batch:
        print(f"{a}: iteration {A['i']} {A['stage']} -> {batch} ({len(cases)} cases); radius {A['radius_mm']:.3g} mm")
        if A["stage"] == "line" and A.get("box"):
            print(f"{a}: box: " + ", ".join(f"{tag} ({v['intended_mm']:.3g} mm) {v['n_clipped']} clipped"
                                            + (f", moves {v['moved_mm']:.3g} mm" if v.get("moved_mm") is not None else "")
                                            for tag, v in A["box"].items()))
        print(f"NEXT_BATCH={batch}")
        return EXIT_AWS if A["next_is_aws"] else EXIT_NEXT
    print(f"{a}: stopped ({A['stop_reason']}); accepted {len(A['accepted'])}")
    if A.get("stopped_on_failure"):
        print(f"::error::loop arm {a} stopped on a failure, not by its rules: {A['stop_reason']}"[:900])
    return EXIT_STOP


def reissue(arm):
    A = load(arm_path(arm))
    if not A or A["status"] != "active" or not A.get("pending"):
        print(f"arm {arm} has no pending stage", file=sys.stderr)
        return EXIT_REFUSED
    batch, cases = write_stage(A, A["stage"])
    save(arm_path(arm), A)
    print(f"{arm}: {A['stage']} reissued -> {batch} ({len(cases)} cases)")
    print(f"NEXT_BATCH={batch}")
    return EXIT_AWS if A["next_is_aws"] else EXIT_NEXT


def status():
    for a in arms():
        A = load(arm_path(a))
        print(json.dumps({"arm": a, "kind": A["kind"], "status": A["status"], "stage": A["stage"], "i": A["i"],
                          "radius_mm": A["radius_mm"], "pending": A["pending"], "accepted": len(A["accepted"]),
                          "noise_ms": round(noise_s(A) * 1e3, 3), "stop_reason": A.get("stop_reason")}))
    return 0


def main(argv):
    opt = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d
    cmd = argv[0] if argv else ""
    evo = opt("--evo", os.environ.get("CARHYBRID_EVO", str(Path(__file__).resolve().parents[1])))
    if cmd == "init":
        return init(argv[1], argv[2], arm=opt("--arm"), kind=opt("--kind", "adjoint"),
                    radius_mm=float(opt("--radius-mm", RADIUS0_MM)), seed=int(opt("--seed", SEED)),
                    max_iter=int(opt("--max-iter", MAX_ITER)), grad_backend=opt("--grad-backend", "github"),
                    grad_bg_div=opt("--grad-bg-div"), line_bg_div=opt("--line-bg-div"),
                    np_=int(opt("--np")) if opt("--np") else None, force="--force" in argv, wing=opt("--wing"), evo=evo,
                    grad_state=opt("--grad-state"))
    if cmd == "advance":
        return advance(argv[1], argv[2], evo=evo, arm=opt("--arm"))
    if cmd == "reissue":
        return reissue(argv[1])
    if cmd == "status":
        return status()
    print(__doc__, file=sys.stderr)
    return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
