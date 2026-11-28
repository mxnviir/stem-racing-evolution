"""docs/DECISIONS.md X7(a): the owner's "catamaran" concern on a synthetic problem with exactly its structure, and the
mechanisms of section 6b (one genome, motifs, structural niches, context re-tuning) against a staged search.

The problem (lower is better; small measurement noise):
  w in [0, 1]: the front wing's position (0 inboard, 1 outboard); b in [0, 1]^8: the body.
  The tunnel exists only as a COORDINATED change: s = clip(min(b[0:6]), 0, 1) (six numbers high together).
  T = (1 - s)(w - 0.15)^2 + s (w - 0.85)^2 - 0.3 s w + 0.3 s (1 - w) + 0.02 |b[6:8] - 0.5|
  Without a tunnel the best wing is inboard (T = 0 at w 0.15); a tunnel with an inboard wing is much worse (+0.7);
  a tunnel with the wing outboard is the best car (T = -0.21 at s 1, w 0.85).

Three searches, the same budget (400 evaluations), 20 seeds each:
  staged:    the wing on the plain body (b = 0) first, then the body with that wing (as a layout search, then shape)
  joint:     one genome, Gaussian mutations, (mu + lambda) on T: no motifs, no niches, no re-tuning
  joint+X:   one genome + the motif operator (p 0.15: b[0:6] set high together) + niches on s + re-tuning of w for a
             niche's new elite (the mechanisms of evolve.py / genome.py)
Expected (asserted): staged and joint rarely find the tunnelled car; joint+X nearly always does.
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


def joint(rng, mechanisms):
    pop = [np.r_[rng.random(), np.zeros(8)] for _ in range(8)]
    vals = [T(x, rng) for x in pop]
    n = len(pop)
    elite_seen = {}
    niche = lambda x: int(np.digitize(np.clip(x[1:7].min(), 0, 1), (0.33, 0.66)))
    while n < BUDGET:
        # parents: by tournament, from the archive's niche elites (joint+X) or the whole population (joint)
        if mechanisms:
            arch = {}
            for x, v in zip(pop, vals):
                k = niche(x)
                if k not in arch or v < arch[k][1]:
                    arch[k] = (x, v)
            cands = [a[0] for a in arch.values()]
            kids = []
            for k, (x, v) in arch.items():                 # context re-tuning: a niche's new elite gets w re-tried
                if elite_seen.get(k) is not x:
                    elite_seen[k] = x
                    for _ in range(2):
                        y = x.copy(); y[0] = np.clip(y[0] + rng.normal(0, 0.3), 0, 1); kids.append(y)
        else:
            order = np.argsort(vals)[:4]
            cands = [pop[i] for i in order]
            kids = []
        while len(kids) < 6:
            x = cands[rng.integers(len(cands))].copy()
            if mechanisms and rng.random() < 0.15:          # the motif: a coordinated structural change
                x[1:7] = rng.uniform(0.3, 1.0)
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
    print(f"\nfound the tunnelled car: staged {r_staged:.0%}, joint {r_joint:.0%}, joint + motifs/niches/re-tuning {r_x:.0%}")
    assert r_staged <= 0.1
    assert r_joint <= 0.3
    assert r_x >= 0.8
