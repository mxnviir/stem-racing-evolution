"""docs/DECISIONS.md X7(a), X12 ("X12 redone", 2026-11-30): the owner's "catamaran" concern on a synthetic problem
with exactly its structure, searched by the REAL evolve.py. Nothing in any search knows where the tunnel is.

The first version of this test (results withdrawn by the 2026-11-29 audit, DECISIONS "X12 result: WITHDRAWN") ran its
own copy of the search, and the copy differed from evolve.py: its archive took principal components of the whole
genome (layout included), every seed had its own layout, its elites needed one evaluation (evolve.py: two frames),
it kept 6 elites (12), picked parents uniformly (a tournament of 3), had no crossover (p 0.4), its layout step was
+-0.1 with p 0.3 on one number (genome.mutate: +-0.05 on each of the 12 numbers with p 0.35, the whole step with
p 0.3), its bump a flat run with an amplitude growing as sqrt(width) (genome._body_move: a Gaussian bump, amplitude
~ (width_u x width_v)^(1/4), one of 1-3 moves among bump / bump / ripple / offset), its re-tuning +-0.3 on the wing,
twice (genome.mutate with p_layout 1, strength 1.5, no body move), and it answered with the luckiest single
evaluation (evolve.py: the best mean over >= 2 frames).

Now the search IS evolve.py: init, next_batch, archive, latent, tournament, bo_children and add_design run unchanged,
and genome.mutate / genome.crossover / genome._body_move / genome._scale run unchanged on a toy genome. What is
replaced (monkeypatched, inside `toy()` only):
  - the CFD and ingest: a scored case's frame gets T(genome) + N(0, NOISE) (score_frames: frames and status only, as
    evolve.ingest records them; the toy has no illegal cars and no gradients);
  - the body's shape (evolve.shape_vector): the toy body's own numbers (top, bottom, side, mm), not a signed field;
  - genome.seed: the toy body (below) instead of the organic generators; genome.decode (a stub frame: the toy body
    has no x_tip / x_rear), genome._support_move (the toy has no wing supports), genome.save / load (a dict, not
    files), evolve.save (no state or batch files);
  - bo_model.matern52 by the same function through scipy's cdist (equal to 2e-16) and bo_model's minimize by the same
    L-BFGS-B with the exact gradient of MapGP's own objective (checked against it at every start) instead of finite
    differences: the run time (a 400-car fit took 158 s; the same MAP, the same starts and bounds).

The toy problem (fixed before the redone runs; lower is better):
  w = the layout number fw_tip_y (the front wing's tip, 0 inboard, 1 outboard): one of the 12 real layout numbers; the
      other 11 do not enter T (the search does not know that). b = the body's top surface, 8 control points along
      the car (a surfaces body 8 x 1 x 1: top, bottom and side, mm; b = top / UNIT_MM, UNIT_MM = BUMP_MM / 0.12 so
      that one bump moves b by the old test's 0.12). Bottom and side do not enter T.
  The tunnel exists only as a COORDINATED change: s = clip(min(b[0:6]), 0, 1) (six numbers high together).
  T = (1 - s)(w - 0.15)^2 + s (w - 0.85)^2 - 0.3 s w + 0.3 s (1 - w) + 0.02 |b[6:8] - 0.5|
  Without a tunnel the best wing is inboard (T 0 at w 0.15, b[6:8] 0.5); a tunnel with an inboard wing is much worse
  (+0.7); a tunnel with the wing outboard is the best car (T -0.21 at s 1, w 0.85, b[6:8] 0.5). The tunnel pays from any w > 0.5: the
  team layout's w is 0.656.
  Seeds (evolve.init, 8): the plain body (b = 0) for the "team" generator, else the plain body after 3 random body
  moves of genome._body_move; on the team layout (campaigns gA0, gA3, gA4, ...) or each on its own random legal layout
  (gAL: --layouts of draws from bo.base_candidates, the switches snapped).
  A campaign as gA0 runs it, per representation: one representation, --jobs 8 per generation (gA0's 16 over two),
  --seeds 8, --arch A (no adjoint: the toy has no gradient), re-tuning off, one frame per new car. Budget 400
  evaluations (frames) per search, every arm; 20 seeds. Found: the true T of the search's answer (the best mean over
  >= 2 frames, as evolve.py ranks) < -0.1.

Arms here (test_bo_placement.py has the six BO placements): evolve.py as built (BO-0); with --retune; ablations of the
two generic mechanisms (the archive off: tournaments on the 8 fastest, evolve.tournament's own fallback; the bumps
single-scale: genome._scale = 1 control spacing); both off; and a staged search (40 random legal layouts on the plain
body, the fastest frozen: evolve.py --layouts --freeze-layout for the rest).
Asserted: the staged search rarely finds the tunnelled car. The rates are printed with Wilson 95 % intervals and Fisher
exact tests, and logged in DECISIONS ("X12 redone").
Result 2026-11-30 (found / 20, Wilson 95 %), team layout | random legal layouts: as built 30 % [15, 52] | 0 %;
--retune 15 % | 0 %; archive off 65 % [43, 82] | 0 %; single-scale bumps 0 % | 0 %; both off 40 % [22, 61] | 0 %;
staged 0 % [0, 16]. Clear (p 0.003): with single-scale bumps the archive hurts; team against random starts for the
archive-off arms. The rest is nominal (p ~0.02) or not significant at 20 seeds.
"""
import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")                     # one BLAS thread per worker process (the runs go in parallel)

import contextlib, copy, io, multiprocessing, sys  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
from scipy.linalg import cho_factor, cho_solve  # noqa: E402
from scipy.optimize import minimize as _sp_minimize  # noqa: E402
from scipy.spatial.distance import cdist  # noqa: E402
from scipy.stats import fisher_exact, norm  # noqa: E402

CH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CH))
import evolve as EV  # noqa: E402
import genome as GN  # noqa: E402

GN.builder()
import layout_genes as LG  # noqa: E402
import race as RACE  # noqa: E402
import bo as BO  # noqa: E402
import bo_model as BM  # noqa: E402

BUDGET, SEEDS, NOISE = 400, 20, 0.01
JOBS, N_SEEDS = 8, 8                                    # per generation (gA0: --jobs 16 over two representations); seeds
KIND = "surfaces"
I_W = LG.NAMES.index("fw_tip_y")
NU = 8
UNIT_MM = GN.BUMP_MM / 0.12
SWITCHES = [q for q in RACE.SWITCHES if q in LG.NAMES]
STARTS = ("team", "random")                             # gA0..: every seed on the team layout; gAL: random legal layouts
FOUND = -0.1


# ------------------------------------------------------------------ the toy car
def T_of(w, b):
    s = float(np.clip(np.min(b[:6]), 0, 1))
    return (1 - s) * (w - 0.15) ** 2 + s * (w - 0.85) ** 2 - 0.3 * s * w + 0.3 * s * (1 - w) \
        + 0.02 * float(np.abs(b[6:8] - 0.5).sum())


def true_T(g):
    return T_of(float(g["genes"][I_W]), np.asarray(g["body"]["top"], float) / UNIT_MM)


def plain_body():
    return {"nu": NU, "nv": 1, "nw": 1, "top": [0.0] * NU, "bottom": [0.0] * NU, "side": [0.0] * NU}


def toy_genome(genes, body=None):
    return {"id": None, "kind": KIND, "genes": [round(float(v), 6) for v in genes], "wing": {},
            "body": copy.deepcopy(body or plain_body()), "op": "toy", "parents": []}


def random_legal_layouts(rng, n):
    """gAL's seeds: legal layouts as bo_children draws them (bo.base_candidates: a legal W / rear / halo_rear, the other
    numbers uniform), the switches snapped."""
    C = BO.base_candidates(LG, rng, per=1)
    return BM.snap(C[rng.choice(len(C), n, replace=False)], list(LG.NAMES), SWITCHES).tolist()


# ------------------------------------------------------------------ bo_model, faster but the same
def _matern52(A, B, ls):
    """bo_model.matern52 through cdist (the same numbers, 2e-16)."""
    d = np.sqrt(cdist(np.asarray(A, float) / ls, np.asarray(B, float) / ls, "sqeuclidean"))
    s5 = np.sqrt(5.0) * d
    return (1 + s5 + 5.0 / 3.0 * d ** 2) * np.exp(-s5)


def _nlp_and_grad(gp, th, X, y, D2):
    """MapGP._nlp (its value, checked) and its exact gradient. D2: the squared coordinate differences, n x n x d."""
    d = X.shape[1]
    ls, s2, n2 = gp._unpack(th, d)
    Dj = D2 / ls ** 2
    r = np.sqrt(Dj.sum(-1))
    e = np.exp(-np.sqrt(5.0) * r)
    Km = (1 + np.sqrt(5.0) * r + 5.0 / 3.0 * r ** 2) * e
    K = s2 * Km + (n2 + 1e-9) * np.eye(len(X))
    try:
        cf = cho_factor(K, lower=True)
    except np.linalg.LinAlgError:
        return 1e10, np.zeros_like(th)
    a = cho_solve(cf, y)
    nll = 0.5 * y @ a + np.log(np.diag(cf[0])).sum()
    mu_l, sd_l = np.sqrt(2) + 0.5 * np.log(d), np.sqrt(3)
    lp = ((th[:d] - mu_l) ** 2).sum() / (2 * sd_l ** 2) + th[d] ** 2 / 2.0
    W = cho_solve(cf, np.eye(len(X))) - np.outer(a, a)
    g = np.empty_like(th)
    g[:d] = 0.5 * np.einsum("ik,ikj->j", W * (s2 * 5.0 / 3.0 * (1 + np.sqrt(5.0) * r) * e), Dj) \
        + (th[:d] - mu_l) / sd_l ** 2
    g[d] = 0.5 * np.sum(W * (s2 * Km)) + th[d]
    if gp.fixed_noise is None:
        lp += (th[d + 1] - gp.noise_prior[0]) ** 2 / (2 * gp.noise_prior[1] ** 2)
        g[d + 1] = 0.5 * np.trace(W) * np.exp(th[d + 1]) + (th[d + 1] - gp.noise_prior[0]) / gp.noise_prior[1] ** 2
    return nll + lp, g


def _minimize(fun, x0, args=(), method=None, bounds=None, **kw):
    """bo_model's L-BFGS-B on MapGP._nlp, with the exact gradient instead of finite differences (the same objective:
    its value is checked against MapGP._nlp at the start)."""
    gp = getattr(fun, "__self__", None)
    if not isinstance(gp, BM.MapGP) or getattr(fun, "__name__", "") != "_nlp":
        return _sp_minimize(fun, x0, args=args, method=method, bounds=bounds, **kw)
    X, y = args
    D2 = (X[:, None, :] - X[None, :, :]) ** 2
    f0 = fun(np.asarray(x0, float), X, y)
    v0 = _nlp_and_grad(gp, np.asarray(x0, float), X, y, D2)[0]
    assert abs(f0 - v0) <= 1e-6 * max(1.0, abs(f0)), (f0, v0)
    return _sp_minimize(lambda th: _nlp_and_grad(gp, th, X, y, D2), x0, jac=True, method=method, bounds=bounds, **kw)


# ------------------------------------------------------------------ one search's world and evolve.py on it
class World:
    """One search: the genome store (genome.save / load), the toy CFD (its noise) and the evaluation count."""

    def __init__(self, seed):
        self.store, self.n, self.state, self.seed_body = {}, 0, None, None
        self.noise = np.random.default_rng([seed, 7])

    @staticmethod
    def _key(p):
        p = Path(p)
        return p.parent.parent.name, p.name

    def save(self, g, p):
        self.store[self._key(p)] = copy.deepcopy(g)

    def load(self, p):
        return copy.deepcopy(self.store[self._key(p)])

    def save_state(self, p, d):                        # evolve.save: keep the campaign state, write nothing
        if Path(p).name == "state.json":
            self.state = d

    def shape(self, S, gid):                           # evolve.shape_vector: the body's own numbers
        b = self.load(EV.ROOT / S["designs"][gid]["genome"])["body"]
        return np.r_[b["top"], b["bottom"], b["side"]].astype(float)

    def seed_genome(self, kind, gen, rng, genes=None, evo=None, gid=None):
        """genome.seed on the toy: the plain body (or the given one) for "team", else after 3 random body moves."""
        g = toy_genome(LG.x_default() if genes is None else genes, self.seed_body)
        g.update(id=gid, op=f"seed:{gen}")
        if gen != "team":
            for _ in range(3):
                GN._body_move(g, rng.choice(["bump", "bump", "ripple", "offset"]), rng, 1.0)
        return g

    def frame(self, g):
        self.n += 1
        return true_T(g) + float(self.noise.normal(0, NOISE))


_STUB = {"freeform": {"x_tip_mm": 0.0, "x_rear_mm": 0.0}}


@contextlib.contextmanager
def toy(world, ablate=()):
    """evolve.py and genome.py on the toy (see the module docstring); `ablate`: "archive" (tournaments on the 8 fastest,
    evolve.tournament's fallback), "scale" (single-scale bumps: genome._scale = 1 control spacing)."""
    saved = []

    def put(mod, name, val):
        saved.append((mod, name, getattr(mod, name)))
        setattr(mod, name, val)
    put(GN, "builder", lambda evo=None: None)           # once is enough (each call grew sys.path)
    put(GN, "decode", lambda genes, evo=None: _STUB)
    put(GN, "_support_move", lambda c, rng, evo=None: "support")
    put(GN, "viability", lambda g, evo=None: (True, {"toy": True}))
    put(GN, "seed", world.seed_genome)
    put(GN, "save", world.save)
    put(GN, "load", world.load)
    put(EV, "save", world.save_state)
    put(EV, "shape_vector", world.shape)
    put(BM, "matern52", _matern52)
    put(BM, "minimize", _minimize)
    if "archive" in ablate:
        put(EV, "archive", lambda S, kind: {})
    if "scale" in ablate:
        put(GN, "_scale", lambda rng, n: 1.0)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            yield
    finally:
        for mod, name, val in reversed(saved):
            setattr(mod, name, val)


def score_frames(world, S, end):
    """The toy CFD and evolve.ingest's bookkeeping: each pending score case's frame, until `end` evaluations."""
    for c in S["pending"]["cases"]:
        if c["mode"] != "score" or world.n >= end:
            continue
        r = S["designs"][c["id"]]
        r["frames"][str(c["k"])] = {"T": world.frame(world.load(EV.ROOT / r["genome"]))}
        r["status"] = "scored"


def campaign(world, name, budget, seed, **init):
    """evolve.py init <name> [init options], then generation after generation (evolve.next_batch) until `budget`
    evaluations of this world are spent. Returns the campaign state."""
    assert EV.init(name, kinds=(KIND,), seeds=init.pop("seeds", N_SEEDS), gens=10 ** 6, jobs=JOBS, seed=seed, arch="A",
                   **init) == EV.EXIT_NEXT
    S = world.state
    end = world.n + budget
    while True:
        score_frames(world, S, end)
        if world.n >= end:
            return S
        EV.update_shares(S)
        _, cases = EV.next_batch(S)
        if not cases:
            return S


def answer(world, S):
    """The campaign's answer as evolve.py ranks it: the best mean over >= 2 frames (else over 1). (genome, mean, frames)"""
    top = (EV.ranked(S, KIND, 2) or EV.ranked(S, KIND, 1))[0]
    r = S["designs"][top]
    return world.load(EV.ROOT / r["genome"]), EV.value(S, r)[0], len(r["frames"])


def start_layouts(start, seed):
    return None if start == "team" else random_legal_layouts(np.random.default_rng([seed, 3]), N_SEEDS)


# ------------------------------------------------------------------ the arms
def joint(seed, start="team", ablate=(), retune=False):
    world = World(seed)
    with toy(world, ablate):
        S = campaign(world, f"toy{seed}", BUDGET, seed, layouts=start_layouts(start, seed), retune=retune)
        return answer(world, S)[0]


def staged(seed, start=None, n_layouts=40):
    """Stage 1: random legal layouts on the plain body, one frame each; the fastest is frozen for stage 2, evolve.py
    --layouts [it] --freeze-layout (the stage-1 search is the test's own: bo.py's is test_bo_placement's BO-1)."""
    world = World(seed)
    with toy(world):
        lays = random_legal_layouts(np.random.default_rng([seed, 4]), n_layouts)
        Ts = [world.frame(toy_genome(x)) for x in lays]
        S = campaign(world, f"toy{seed}", BUDGET - world.n, seed, layouts=[lays[int(np.argmin(Ts))]], freeze_layout=True)
        return answer(world, S)[0]


ARMS = {
    "staged (layout first, frozen)": (staged, {}, False),
    "evolve.py as built (BO-0)": (joint, {}, True),
    "  + re-tuning (--retune)": (joint, {"retune": True}, True),
    "  archive off": (joint, {"ablate": ("archive",)}, True),
    "  single-scale bumps": (joint, {"ablate": ("scale",)}, True),
    "  archive off, single-scale": (joint, {"ablate": ("archive", "scale")}, True),
}


# ------------------------------------------------------------------ running and reporting
def _one(job):
    fn, kw, seed = job
    g = fn(seed, **kw)
    return true_T(g)


def run_arms(arms, seeds=SEEDS):
    """{(arm, start): [true T of each seed's answer]}; arms: {name: (fn, kwargs, takes a start condition)}. In parallel
    (each run is deterministic in its seed)."""
    keys, jobs = [], []
    for name, (fn, kw, has_start) in arms.items():
        for start in (STARTS if has_start else (None,)):
            keys.append((name, start))
            jobs += [(fn, dict(kw, **({"start": start} if has_start else {})), s) for s in range(seeds)]
    ctx = multiprocessing.get_context("fork")
    out = []
    with ctx.Pool(min(os.cpu_count() or 1, len(jobs))) as pool:
        for t in pool.imap(_one, jobs, chunksize=1):
            out.append(t)
            if len(out) % seeds == 0:                   # progress: one line per arm and start condition
                print(f"  done: {keys[len(out) // seeds - 1]}", file=sys.stderr, flush=True)
    return {k: out[i * seeds:(i + 1) * seeds] for i, k in enumerate(keys)}


def wilson(k, n, z=1.96):
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, c - h), min(1.0, c + h)


def report(res, ref):
    """Prints each arm's rate, its Wilson 95 % interval, the mean true T, and the two-sided Fisher exact p against
    `ref` (the arm with the same start condition, or ref's "team" one for arms without)."""
    lines = []
    for (name, start), Ts in res.items():
        k, n = int(sum(t < FOUND for t in Ts)), len(Ts)
        lo, hi = wilson(k, n)
        r = res.get((ref, start)) or res[(ref, "team")]
        kr = int(sum(t < FOUND for t in r))
        p = fisher_exact([[k, n - k], [kr, len(r) - kr]])[1] if (name, start) != (ref, start) else float("nan")
        lines.append(f"{name:32s} {start or '-':7s} {k:2d}/{n} = {k / n:4.0%}  [{lo:4.0%}, {hi:4.0%}]  "
                     f"mean true T {np.mean(Ts):+.4f}   Fisher p vs {ref.strip()} {p:.3f}")
    for name in {n_ for n_, s in res if s == "team"}:
        if (name, "random") in res:
            a, b = res[(name, "team")], res[(name, "random")]
            ka, kb = int(sum(t < FOUND for t in a)), int(sum(t < FOUND for t in b))
            p = fisher_exact([[ka, len(a) - ka], [kb, len(b) - kb]])[1]
            lines.append(f"{name.strip():32s} team {ka}/{len(a)} against random layouts {kb}/{len(b)}: Fisher p {p:.3f}")
    print("\n" + "\n".join(lines))
    return {k: int(sum(t < FOUND for t in v)) / len(v) for k, v in res.items()}


def test_exact_gradient_is_mapgp_objective():
    """The faster fit used here is the same MAP: the exact gradient matches finite differences of MapGP._nlp."""
    rng = np.random.default_rng(0)
    X, y = rng.random((30, 5)), rng.standard_normal(30)
    gp = BM.MapGP()
    th = np.r_[rng.normal(0, 0.5, 5), 0.3, -2.0]
    D2 = (X[:, None, :] - X[None, :, :]) ** 2
    f, g = _nlp_and_grad(gp, th, X, y, D2)
    assert abs(f - gp._nlp(th, X, y)) < 1e-9
    fd = np.array([(gp._nlp(th + h, X, y) - gp._nlp(th - h, X, y)) / 2e-6 for h in np.eye(len(th)) * 1e-6])
    assert np.allclose(g, fd, rtol=1e-4, atol=1e-5)
    A, B = rng.random((20, 5)), rng.random((25, 5))
    assert np.abs(_matern52(A, B, np.exp(th[:5])) - BM.matern52(A, B, np.exp(th[:5]))).max() < 1e-12


def test_mechanisms_find_the_combination():
    res = run_arms(ARMS)
    rates = report(res, "evolve.py as built (BO-0)")
    assert rates[("staged (layout first, frozen)", None)] <= 0.1
