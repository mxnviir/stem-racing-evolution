"""Where should the layout search (Bayesian optimisation) sit? docs/DECISIONS.md B8 and "X12 redone" (2026-11-30),
carhybrid/ARCHITECTURES.md §4b.

The six placements on the toy problem of test_interaction.py (the owner's "catamaran" structure: the best layout
without a tunnel is the wrong layout with one; nothing in any search knows where the tunnel is), each with the same
budget (400 evaluations), 20 seeds. The searches are the real code run on the toy (test_interaction.toy):

  BO-0 none:      evolve.py as built (init, next_batch: archive, tournament, genome.mutate / crossover)
  BO-1 freeze:    bo.py's search on the plain body (Sobol 16, then bo_model.propose in batches of 8 to 48 cars; its
                  confirm stage: the 3 best by posterior mean on frames 0-3, 12 more; `bo.py layouts`: by the confirm
                  mean), then evolve.py --layouts <them> --freeze-layout for the remaining 340
  BO-2 warm:      the same BO stage, then evolve.py --layouts <them> (seeds on the BO's layouts, not frozen)
  BO-3 champion:  evolve.py --bo-children 2 --bo-mode champion (evolve.bo_children, unchanged)
  BO-4 operator:  evolve.py --bo-children 2 (evolve.bo_children: MapGP over the layout numbers + the body's learned
                  descriptors, posterior-mean incumbent, kriging believer, legal candidates from bo.base_candidates)
  BO-5 bilevel:   not built in the code (ARCHITECTURES §4b). Here: an outer BO over layouts (3 random legal layouts,
                  then bo_model.propose, one at a time) where each layout is valued by a short evolve.py campaign with
                  it frozen (40 evaluations, 4 seeds from the best body so far); the value is that campaign's best mean

BO-0, BO-3 and BO-4 run from both start conditions evolve.py has: every seed on the team layout (gA0, gA3, gA4) and
each seed on its own random legal layout (gAL). BO-1, BO-2 and BO-5 choose their own layouts.
Where the toy cannot run the code as is: bo.py models drag, lift and mass separately (bo_model.Model); the toy has one
output, so its BO stage and BO-5 use bo_model.propose with a one-GP model of T (ToyModel: Model's interface, MapGP on T,
as bo_children models T). bo.py's confirm stage also re-runs two reference layouts (P3's mark), left out here.

The first version (WITHDRAWN, DECISIONS "X12 result: WITHDRAWN") ran its own copies: a whole-genome archive, its own
layout per seed, sklearn's GP with EI on noisy predictions and a noisy incumbent, BO-4 picking two layouts 0.005
apart (no MIN_SEP, no believer), a uniform grid on one layout number (now the 12 real numbers and bo.py's legal
candidates), BO-3 alternating frozen evolution with BO (evolve.py's BO-3 is an operator every generation), and
40 BO evaluations without a confirm stage for BO-1 / BO-2.
Asserted: only that freezing a layout chosen on the plain body cannot find the combined optimum (the owner's question,
2026-11-29). The rest is evidence for B8, logged in DECISIONS ("X12 redone").
Result 2026-11-30 (found / 20, Wilson 95 %), team layout | random legal layouts: BO-0 30 % [15, 52] | 0 %; BO-1 0 %;
BO-2 0 %; BO-3 5 % [1, 24] | 0 %; BO-4 0 % [0, 16] | 0 %; BO-5 5 %. BO-0 against BO-1, BO-2, BO-4: Fisher p 0.02 each
(nominal; many comparisons). B8 stays OPEN for the real-car test L.
"""
import test_interaction as TI  # first: it sets one BLAS thread per worker before numpy loads
from test_interaction import BM, BO, LG

import numpy as np  # noqa: E402

BUDGET, SEEDS = TI.BUDGET, TI.SEEDS
BO_BUDGET, BO_BATCH, BO_INITIAL = 48, 8, 16                # bo.py init defaults
CONFIRM_TOP, CONFIRM_FRAMES = BO.CONFIRM_TOP, BO.CONFIRM_FRAMES


class ToyModel:
    """bo_model.Model's interface (what bo_model.propose and bo.py's confirm stage call) on the toy's one output: a
    MapGP on the race time (Model decomposes it into drag, lift, mass and a residual; the toy has none of them).
    EI: Monte-Carlo over the latent prediction with the common normals Z[0], as Model.ei; P(usable car) = 1."""

    def __init__(self, X, y, seed=0):
        self.X = np.asarray(X, float)
        self.g = BM.MapGP().fit(self.X, np.asarray(y, float), seed=seed)

    def mean_T(self, C):
        return self.g.predict(np.asarray(C, float))[0]

    def best(self):
        return float(np.min(self.mean_T(self.X)))

    def ei(self, C, Z, best):
        out = []
        for i in range(0, len(C), 20000):                    # in chunks: 200 000 candidates x 256 normals
            m, s = self.g.predict(C[i:i + 20000])
            out.append(np.maximum(best - (m[:, None] + s[:, None] * Z[0]), 0.0).mean(1))
        return np.concatenate(out)

    def predict_parts(self, C):
        m, s = self.g.predict(np.asarray(C, float))
        return {"D": (m, s), "M": (np.full(len(m), BM.FLOOR_G), np.zeros(len(m))), "pF": np.ones(len(m))}

    def believe(self, x):
        x = np.asarray(x, float)[None]
        self.g.condition(np.vstack([self.g.X, x]), np.r_[self.g.y, self.g.predict(x)[0]])


def bo_stage(world, seed):
    """bo.py on the toy, the plain body on every car: init (budget 48, batch 8, initial 16, --seed = the toy seed),
    ask_next for each batch, then confirm_cases (the CONFIRM_TOP best by posterior mean, frames 0-3) and export_layouts
    (by the confirm mean). Returns the layouts evolve.py init --layouts gets."""
    from scipy.stats import qmc
    sob = qmc.Sobol(LG.DIM, seed=seed).random(128)
    X, y = [], []
    used = n_batches = 0
    while len(X) < BO_BUDGET:
        n = min(BO_BATCH, BO_BUDGET - len(X))
        if used < BO_INITIAL or len(X) < BO.MIN_FIT:            # ask_next: Sobol first
            k = n if used >= BO_INITIAL else min(n, BO_INITIAL - used)
            picks = list(BM.snap(sob[used:used + k], list(LG.NAMES), TI.RACE.SWITCHES))
            used += k
        else:
            M = ToyModel(X, y, seed=seed + n_batches)
            rng = np.random.default_rng(seed + 1000 * n_batches)
            picks, _ = BM.propose(M, BO.base_candidates(LG, rng), LG.NAMES, TI.RACE.SWITCHES, n, seed=seed + n_batches)
        n_batches += 1
        for x in picks:
            X.append(np.asarray(x, float)); y.append(world.frame(TI.toy_genome(x)))
    mt = ToyModel(X, y).mean_T(np.asarray(X))                    # confirm_cases: BM.Model(...) at its default seed
    top = np.argsort(mt)[:CONFIRM_TOP]
    conf = [(float(np.mean([world.frame(TI.toy_genome(X[j])) for _ in CONFIRM_FRAMES])), X[j]) for j in top]
    return [x.tolist() for _, x in sorted(conf, key=lambda t: t[0])[:4]]


def p0_none(seed, start="team"):
    return TI.joint(seed, start=start)


def _after_bo(seed, freeze):
    world = TI.World(seed)
    with TI.toy(world):
        lays = bo_stage(world, seed)
        S = TI.campaign(world, f"toy{seed}", BUDGET - world.n, seed, layouts=lays, freeze_layout=freeze)
        return TI.answer(world, S)[0]


def p1_freeze(seed):
    return _after_bo(seed, True)


def p2_warm(seed):
    return _after_bo(seed, False)


def _bo_children(seed, start, mode):
    world = TI.World(seed)
    with TI.toy(world):
        S = TI.campaign(world, f"toy{seed}", BUDGET, seed, layouts=TI.start_layouts(start, seed), bo_children=2,
                        bo_mode=mode)
        return TI.answer(world, S)[0]


def p3_champion(seed, start="team"):
    return _bo_children(seed, start, "champion")


def p4_operator(seed, start="team"):
    return _bo_children(seed, start, "operator")


def p5_bilevel(seed, inner=40, n0=3):
    world = TI.World(seed)
    rng = np.random.default_rng([seed, 5])
    W, V, best = [], [], None
    with TI.toy(world):
        i = 0
        while world.n < BUDGET:
            if len(W) < n0:
                lay = TI.random_legal_layouts(rng, 1)[0]
            else:
                M = ToyModel(W, V, seed=seed + i)
                picks, _ = BM.propose(M, BO.base_candidates(LG, np.random.default_rng([seed, 6, i])), LG.NAMES,
                                      TI.RACE.SWITCHES, 1, seed=seed + i)
                lay = list(picks[0])
            world.seed_body = None if best is None else best[0]["body"]
            S = TI.campaign(world, f"b5_{seed}_{i}", min(inner, BUDGET - world.n), 1000 * seed + i, seeds=4,
                            layouts=[lay], freeze_layout=True)
            g, v, nf = TI.answer(world, S)
            W.append(np.asarray(lay, float)); V.append(v)
            if best is None or (nf >= 2, -v) > (best[2] >= 2, -best[1]):
                best = (g, v, nf)
            i += 1
    return best[0]


PLACEMENTS = {"BO-0 none": (p0_none, {}, True), "BO-1 freeze": (p1_freeze, {}, False),
              "BO-2 warm": (p2_warm, {}, False), "BO-3 champion": (p3_champion, {}, True),
              "BO-4 operator": (p4_operator, {}, True), "BO-5 bilevel": (p5_bilevel, {}, False)}


def test_bo_placements():
    res = TI.run_arms(PLACEMENTS)
    rates = TI.report(res, "BO-0 none")
    assert rates[("BO-1 freeze", None)] <= 0.1      # a layout fixed on the plain body cannot meet the tunnel's need
