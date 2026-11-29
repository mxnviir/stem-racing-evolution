"""docs/DECISIONS.md X7(a), X12: the owner's "catamaran" concern on a synthetic problem with exactly its structure, and
the GENERIC mechanisms of evolve.py / genome.py (one genome, multi-scale mutations, a quality-diversity archive on
learned descriptors, context re-tuning) against a staged search. Nothing in the searches knows where the tunnel is.

The problem (lower is better; small measurement noise):
  w in [0, 1]: the front wing's position (0 inboard, 1 outboard); b in [0, 1]^8: the body.
  The tunnel exists only as a COORDINATED change: s = clip(min(b[0:6]), 0, 1) (six numbers high together).
  T = (1 - s)(w - 0.15)^2 + s (w - 0.85)^2 - 0.3 s w + 0.3 s (1 - w) + 0.02 |b[6:8] - 0.5|
  Without a tunnel the best wing is inboard (T = 0 at w 0.15); a tunnel with an inboard wing is much worse (+0.7);
  a tunnel with the wing outboard is the best car (T = -0.21 at s 1, w 0.85).

Three searches, the same budget (400 evaluations), 20 seeds each:
  staged:    the wing on the plain body (b = 0) first, then the body with that wing (as a layout search, then shape)
  joint:     one genome, Gaussian mutations, (mu + lambda) on T: no motifs, no niches, no re-tuning
  joint+X:   one genome + multi-scale mutations (a bump: a shared offset over a run of neighbouring body numbers of
             random width, as genome._scale) + an unstructured archive on the principal components of the evaluated
             genomes (as evolve.archive) + re-tuning of the non-body number w for each new elite
Asserted: staged rarely finds the tunnelled car; the rates of the three are printed and logged (DECISIONS X12).
"""
import numpy as np

BUDGET, SEEDS, NOISE = 400, 20, 0.01


def T(x, rng):
    w, b = x[0], x[1:]
    s = float(np.clip(b[:6].min(), 0, 1))
    return (1 - s) * (w - 0.15) ** 2 + s * (w - 0.85) ** 2 - 0.3 * s * w + 0.3 * s * (1 - w) \
        + 0.02 * float(np.abs(b[6:] - 0.5).sum()) + rng.normal(0, NOISE)


def true_T(x):
    return T(x, np.random.default_rng(0)) - np.random.default_rng(0).normal(0, NOISE)


def staged(rng):
    n = 0
    best_w, best = None, np.inf
    for w in np.linspace(0, 1, 41):                       # stage 1: the wing on the plain body
        v = T(np.r_[w, np.zeros(8)], rng); n += 1
        if v < best:
            best, best_w = v, w
    x = np.r_[best_w, np.zeros(8)]
    fx = T(x, rng)
    while n < BUDGET:                                      # stage 2: the body, wing frozen (hill climbing)
        y = x.copy(); y[1:] = np.clip(y[1:] + rng.normal(0, 0.1, 8), 0, 1)
        fy = T(y, rng); n += 1
        if fy < fx:
            x, fx = y, fy
    return x


N_ELITES = 6


def _archive(pop, vals):
    """evolve.archive on this problem: learned descriptors (2 principal components of the evaluated genomes), the
    fastest first, then any farther than d from every faster elite, d the smallest keeping N_ELITES."""
    X = np.asarray(pop)
    if len(X) <= N_ELITES:
        return list(range(len(X)))
    Xc = X - X.mean(0)
    U, sv, _ = np.linalg.svd(Xc, full_matrices=False)
    Z = U[:, :2] * sv[:2]
    order = list(np.argsort(vals))

    def greedy(d):
        keep = []
        for j in order:
            if all(np.linalg.norm(Z[j] - Z[k]) >= d for k in keep):
                keep.append(j)
        return keep
    lo, hi = 0.0, float(np.max(np.linalg.norm(Z[:, None] - Z[None], axis=-1))) + 1e-9
    for _ in range(30):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if len(greedy(mid)) > N_ELITES else (lo, mid)
    return greedy(hi)


def _bump(x, rng):
    """genome's multi-scale bump on this problem: a shared offset over a run of neighbouring body numbers, its width
    log-uniform from 1 to all 8, its amplitude growing as the square root of the width."""
    y = x.copy()
    w = int(round(np.exp(rng.uniform(0, np.log(8)))))
    i = int(rng.integers(0, 8 - w + 1))
    y[1 + i:1 + i + w] += rng.normal(0, 0.12 * np.sqrt(w))
    return np.clip(y, 0, 1)


def joint(rng, mechanisms):
    pop = [np.r_[rng.random(), np.zeros(8)] for _ in range(8)]
    vals = [T(x, rng) for x in pop]
    n = len(pop)
    retuned = set()
    while n < BUDGET:
        if mechanisms:
            elites = _archive(pop, vals)
            cands = [pop[i] for i in elites]
            kids = []
            for i in elites:                               # context re-tuning: a new elite gets w re-tried
                if i not in retuned:
                    retuned.add(i)
                    for _ in range(2):
                        y = pop[i].copy(); y[0] = np.clip(y[0] + rng.normal(0, 0.3), 0, 1); kids.append(y)
        else:
            order = np.argsort(vals)[:4]
            cands = [pop[i] for i in order]
            kids = []
        while len(kids) < 6:
            x = cands[rng.integers(len(cands))].copy()
            if mechanisms:
                x = _bump(x, rng)
                if rng.random() < 0.3:
                    x[0] = np.clip(x[0] + rng.normal(0, 0.1), 0, 1)
            else:
                x = np.clip(x + rng.normal(0, 0.1, 9), 0, 1)
            kids.append(x)
        for y in kids:
            if n >= BUDGET:
                break
            pop.append(y); vals.append(T(y, rng)); n += 1
        if not mechanisms:                                 # (mu + lambda): keep the best 8
            keep = np.argsort(vals)[:8]
            pop, vals = [pop[i] for i in keep], [vals[i] for i in keep]
    return pop[int(np.argmin(vals))]


def rate(search, **kw):
    ok = 0
    for s in range(SEEDS):
        x = search(np.random.default_rng(s), **kw)
        ok += true_T(x) < -0.1                              # found the tunnelled car with the outboard wing
    return ok / SEEDS


def test_mechanisms_find_the_combination():
    r_staged, r_joint, r_x = rate(staged), rate(joint, mechanisms=False), rate(joint, mechanisms=True)
    print(f"\nfound the tunnelled car: staged {r_staged:.0%}, joint {r_joint:.0%}, "
          f"joint + multi-scale bumps / learned archive / re-tuning {r_x:.0%}")
    assert r_staged <= 0.1
