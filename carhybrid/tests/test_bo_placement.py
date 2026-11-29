"""Where should the layout search (Bayesian optimisation) sit? docs/DECISIONS.md B8, carhybrid/ARCHITECTURES.md §4b.

The six placements, each with the same budget (400 evaluations), on the synthetic problem of test_interaction.py (the
owner's "catamaran" structure: the best layout without a tunnel is the wrong layout with one; w = the layout, b = the
body; nothing in any search knows where the tunnel is):

  BO-0 none:      the layout evolves inside the genome with the body (bumps + learned archive, evolve.py as built)
  BO-1 freeze:    BO on the layout with the plain body first (40 evaluations), the layout FROZEN, then the body evolves
  BO-2 warm:      the same BO first, its best layout seeds evolution, which keeps mutating it
  BO-3 champion:  alternating: the body evolves with the layout held (60), then BO on the layout with the champion
                  body (20), repeated
  BO-4 operator:  evolution as BO-0, plus 2 children per generation whose layout is chosen by EI of a GP over
                  (layout, learned body descriptors) trained on every evaluated car, for the best elite's body
  BO-5 bilevel:   BO on the layout where each layout is valued after a short evolution of the body (40 each)

Prints the share of 20 seeds that found the tunnelled car with the outboard wing, and the mean true race time of each
search's best car. Asserted: only that freezing a layout chosen on the plain body cannot find the combined optimum
(the owner's question, 2026-11-29). The rest is evidence for B8, logged in DECISIONS.
"""
import warnings

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
from scipy.stats import norm

import test_interaction as TI

BUDGET, SEEDS = TI.BUDGET, TI.SEEDS
W_GRID = np.linspace(0, 1, 201)


def _gp(X, y):
    k = ConstantKernel(1.0, (1e-3, 1e3)) * Matern(length_scale=np.full(X.shape[1], 0.3), length_scale_bounds=(1e-2, 10),
                                                  nu=2.5) + WhiteKernel(1e-4, (1e-6, 1e-1))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        return GaussianProcessRegressor(k, normalize_y=True, n_restarts_optimizer=1, random_state=0).fit(X, y)


def _ei(gp, C, best):
    m, s = gp.predict(C, return_std=True)
    s = np.maximum(s, 1e-9)
    z = (best - m) / s
    return (best - m) * norm.cdf(z) + s * norm.pdf(z)


class Run:
    """The evaluation counter and history of one search."""

    def __init__(self, rng):
        self.rng, self.X, self.y = rng, [], []

    def f(self, x):
        v = TI.T(x, self.rng)
        self.X.append(np.asarray(x, float).copy()); self.y.append(v)
        return v

    @property
    def left(self):
        return BUDGET - len(self.y)

    def best(self):
        return self.X[int(np.argmin(self.y))]


def bo_layout(run, body, n, w0=()):
    """n BO evaluations of the layout w with the body held (EI on a GP over w)."""
    W, Y = [float(w) for w in w0], []
    for w in W:
        Y.append(run.f(np.r_[w, body]))
    for _ in range(n):
        if run.left <= 0:
            break
        if len(W) < 4:
            w = float(run.rng.random())
        else:
            gp = _gp(np.array(W)[:, None], np.array(Y))
            w = float(W_GRID[int(np.argmax(_ei(gp, W_GRID[:, None], min(Y))))])
        W.append(w); Y.append(run.f(np.r_[w, body]))
    return W[int(np.argmin(Y))]


def evolve(run, pop, budget, freeze_w=None, bo_op=False):
    """BO-0's evolution (multi-scale bumps + the learned archive) for `budget` evaluations from `pop`; freeze_w holds
    the layout; bo_op adds BO-4's two EI-chosen layout children per generation."""
    vals = [run.f(x) for x in pop]
    end = len(run.y) + budget
    while len(run.y) < min(end, BUDGET):
        elites = TI._archive(pop, vals)
        kids = []
        if bo_op and len(run.y) >= 16:
            X = np.asarray(run.X)
            Xc = X[:, 1:] - X[:, 1:].mean(0)
            _, _, Vt = np.linalg.svd(Xc, full_matrices=False)
            Zb = Xc @ Vt[:2].T                                    # learned body descriptors of every evaluated car
            gp = _gp(np.c_[X[:, :1], Zb], np.asarray(run.y))
            e = elites[0]
            ze = (pop[e][1:] - X[:, 1:].mean(0)) @ Vt[:2].T
            a = _ei(gp, np.c_[W_GRID, np.tile(ze, (len(W_GRID), 1))], min(run.y))
            for w in W_GRID[np.argsort(-a)[:2]]:
                y = pop[e].copy(); y[0] = w; kids.append(y)
        while len(kids) < 6:
            x = TI._bump(pop[elites[run.rng.integers(len(elites))]].copy(), run.rng)
            if freeze_w is None and run.rng.random() < 0.3:
                x[0] = np.clip(x[0] + run.rng.normal(0, 0.1), 0, 1)
            if freeze_w is not None:
                x[0] = freeze_w
            kids.append(x)
        for y in kids:
            if len(run.y) >= min(end, BUDGET):
                break
            pop.append(y); vals.append(run.f(y))
    return pop, vals


def p0_none(rng):
    run = Run(rng)
    evolve(run, [np.r_[rng.random(), np.zeros(8)] for _ in range(8)], BUDGET)
    return run.best()


def p1_freeze(rng):
    run = Run(rng)
    w = bo_layout(run, np.zeros(8), 40)
    evolve(run, [np.r_[w, np.zeros(8)] for _ in range(8)], run.left, freeze_w=w)
    return run.best()


def p2_warm(rng):
    run = Run(rng)
    w = bo_layout(run, np.zeros(8), 40)
    evolve(run, [np.r_[np.clip(w + rng.normal(0, 0.05), 0, 1), np.zeros(8)] for _ in range(8)], run.left)
    return run.best()


def p3_champion(rng):
    run = Run(rng)
    w = bo_layout(run, np.zeros(8), 20)
    pop = [np.r_[w, np.zeros(8)] for _ in range(8)]
    while run.left > 0:
        pop, vals = evolve(run, pop, 60, freeze_w=w)
        champ = pop[int(np.argmin(vals))][1:]
        w = bo_layout(run, champ, 20, w0=(w,))
        pop = [np.r_[w, p[1:]] for p in pop]
    return run.best()


def p4_operator(rng):
    run = Run(rng)
    evolve(run, [np.r_[rng.random(), np.zeros(8)] for _ in range(8)], BUDGET, bo_op=True)
    return run.best()


def p5_bilevel(rng):
    run = Run(rng)
    W, Y, body = [], [], np.zeros(8)
    while run.left > 0:
        if len(W) < 3:
            w = float(rng.random())
        else:
            gp = _gp(np.array(W)[:, None], np.array(Y))
            w = float(W_GRID[int(np.argmax(_ei(gp, W_GRID[:, None], min(Y))))])
        pop, vals = evolve(run, [np.r_[w, body] for _ in range(4)], 40, freeze_w=w)
        j = int(np.argmin(vals))
        W.append(w); Y.append(vals[j]); body = pop[j][1:]
    return run.best()


PLACEMENTS = {"BO-0 none": p0_none, "BO-1 freeze": p1_freeze, "BO-2 warm": p2_warm, "BO-3 champion": p3_champion,
              "BO-4 operator": p4_operator, "BO-5 bilevel": p5_bilevel}


def compare(seeds=SEEDS):
    out = {}
    for name, fn in PLACEMENTS.items():
        found, Ts = 0, []
        for s in range(seeds):
            x = fn(np.random.default_rng(s))
            t = TI.true_T(x)
            found += t < -0.1
            Ts.append(t)
        out[name] = (found / seeds, float(np.mean(Ts)))
    return out


def test_bo_placements():
    res = compare()
    print()
    for name, (r, t) in res.items():
        print(f"{name:15s} found the tunnelled car {r:4.0%}   mean true T of the best car {t:+.4f}")
    assert res["BO-1 freeze"][0] <= 0.1          # a layout fixed on the plain body cannot meet the tunnel's need
