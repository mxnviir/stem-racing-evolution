"""The layout search's model and acquisition (carhybrid/bo.py; owner's audit 2026-11-28, BO.md "Model").

Race time is NOT modelled directly. T jumps ~7.5-17 ms per gram once a car runs out of lead (the 48.2 g floor: the
race mass is max(car, 48.2 g) + the cartridge), a deterministic kink that a stationary GP on T can only smear.
Instead:
  - D20 and L20 (whole-car drag and lift, N) each get a GP with a noise term (the frame-to-frame scatter);
  - the car's own mass without lead, car_g, gets a near-noise-free GP (it is exact: the build's bookkeeping);
  - build success (legal, built, scored) gets a GP classifier-by-regression (probability of a usable car);
  - the COM's height, com_z, gets a near-noise-free GP too (exact bookkeeping; owner 2026-11-29: the COM-to-thrust
    factor, ~15 ms per mm, wired in - before, it fell into r(x), which is meant to be small);
  - T = T_ref + aD (D - D_ref) + aL (L - L_ref) + am (m_race - m_ref) + az (com_z - z_ref) + r(x): the race model's
    partials at a reference car, the EXACT mass kink m_race = max(car_g, FLOOR_G) + CART_G, and r(x) a GP on the race
    model's own residual at the timed cars (the layout's effect on the race model beyond D, L, m, com_z).
Each GP: Matern 5/2 with one length scale per number, hyper-parameters by MAP under a log-normal length-scale prior
(Hvarfner et al. 2024: mean sqrt(2) + log(d) / 2, sd sqrt(3)) - not a free 14-parameter MLE on 16-24 points.
Acquisition: Monte-Carlo expected improvement over the LATENT (noise-free) predictions (common random numbers), with
"best" = the lowest posterior mean of T among the cars already timed (not the luckiest single frame), times the
probability of a usable car. Candidates: every legal layout on the 1 mm grid with random other numbers, plus
neighbourhoods of the five best posterior cars (two radii, the switches flipped with probability 0.25), then a
coordinate hill-climb of the acquisition from the 8 best. Batches by the kriging believer on the latent means, with
no two picks closer than MIN_SEP (with a fitted noise of a few mN the believer alone hardly lowers the variance at a
pick, and the batch collapsed onto one point in the first test on bo_1's data).
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import minimize
from scipy.stats import norm

FLOOR_G = 48.2            # layout_car.FLOOR_G (T3.6 48.0 + 0.2 margin): lead fills a lighter car up to this
MIN_SEP = 0.15            # unit-cube distance between two picks of one batch (the believer alone let them collapse)
CART_G = 21.15            # layout_car.CARTRIDGE_SHELL_G: the race mass includes the empty cartridge


def matern52(A, B, ls):
    d = np.sqrt(np.maximum(((A[:, None, :] - B[None, :, :]) / ls) ** 2, 0).sum(-1))
    s5 = np.sqrt(5.0) * d
    return (1 + s5 + 5.0 / 3.0 * d ** 2) * np.exp(-s5)


class MapGP:
    """GP regression, Matern 5/2 ARD, MAP hyper-parameters. y is standardised inside."""

    def __init__(self, noise_prior=(np.log(0.05), 1.0), noise_floor=1e-6, fixed_noise=None):
        self.noise_prior, self.noise_floor, self.fixed_noise = noise_prior, noise_floor, fixed_noise

    def _unpack(self, th, d):
        ls = np.exp(th[:d]); s2 = np.exp(th[d])
        n2 = self.fixed_noise if self.fixed_noise is not None else np.exp(th[d + 1]) + self.noise_floor
        return ls, s2, n2

    def _nlp(self, th, X, y):
        d = X.shape[1]
        ls, s2, n2 = self._unpack(th, d)
        K = s2 * matern52(X, X, ls) + (n2 + 1e-9) * np.eye(len(X))
        try:
            L = np.linalg.cholesky(K)
        except np.linalg.LinAlgError:
            return 1e10
        a = np.linalg.solve(L.T, np.linalg.solve(L, y))
        nll = 0.5 * y @ a + np.log(np.diag(L)).sum()
        mu_l, sd_l = np.sqrt(2) + 0.5 * np.log(d), np.sqrt(3)
        lp = ((th[:d] - mu_l) ** 2).sum() / (2 * sd_l ** 2) + th[d] ** 2 / 2.0
        if self.fixed_noise is None:
            lp += (th[d + 1] - self.noise_prior[0]) ** 2 / (2 * self.noise_prior[1] ** 2)
        return nll + lp

    def fit(self, X, y, restarts=4, seed=0):
        X, y = np.asarray(X, float), np.asarray(y, float)
        self.mu, self.sd = float(y.mean()), float(y.std() + 1e-12)
        ys = (y - self.mu) / self.sd
        d = X.shape[1]
        k = d + 1 + (self.fixed_noise is None)
        rng = np.random.default_rng(seed)
        nz = [self.noise_prior[0]] if self.fixed_noise is None else []
        # bounded (exp() overflowed / 0/0 in matern52 at the extremes; audit 2026-11-29). Starts stay near the prior's
        # long length scales ON PURPOSE: starts from short ones reach a lower NLP (11.0 against 15.6 on
        # test_bo_model's 20 cars in 12-D) that interpolates the noise (noise 1.3 mN against the true 4; correlation
        # with the truth 0.23 against 0.47): with few cars the deeper optimum is the overfit one
        bounds = [(np.log(1e-2), np.log(1e2))] * d + [(-6.0, 6.0)] + ([(-18.0, 2.0)] if self.fixed_noise is None else [])
        starts = [np.r_[np.full(d, np.sqrt(2) + 0.5 * np.log(d)), 0.0, nz]]
        starts += [starts[0] + rng.normal(0, 0.7, k) for _ in range(restarts)]
        best = min((minimize(self._nlp, np.clip(s, [b[0] for b in bounds], [b[1] for b in bounds]), args=(X, ys),
                             method="L-BFGS-B", bounds=bounds) for s in starts), key=lambda r: r.fun)
        self.th = best.x
        self.ls, self.s2, self.n2 = self._unpack(self.th, d)
        self.condition(X, y)
        return self

    def condition(self, X, y):
        """New data with the hyper-parameters kept (the kriging believer)."""
        self.X, self.y = np.asarray(X, float), np.asarray(y, float)
        ys = (self.y - self.mu) / self.sd
        K = self.s2 * matern52(self.X, self.X, self.ls) + (self.n2 + 1e-9) * np.eye(len(self.X))
        self.L = np.linalg.cholesky(K)
        self.alpha = np.linalg.solve(self.L.T, np.linalg.solve(self.L, ys))
        return self

    def predict(self, C):
        """Latent (noise-free) mean and sd at C, in y's units."""
        Ks = self.s2 * matern52(np.asarray(C, float), self.X, self.ls)
        m = Ks @ self.alpha
        v = np.linalg.solve(self.L, Ks.T)
        var = np.maximum(self.s2 - (v ** 2).sum(0), 1e-12)
        return self.mu + self.sd * m, self.sd * np.sqrt(var)

    def noise_sd(self):
        return float(np.sqrt(self.n2) * self.sd)


class Model:
    """The decomposed race-time model of one search state (see the module docstring)."""

    def __init__(self, rows, partials, seed=0):
        """rows: designs.jsonl rows (genes, legal, T, D20_N, L20_N, car_g, lead_cap_g, T_lin_resid...).
        partials: {"T_ref", "D_ref", "L_ref", "m_ref", "aD", "aL", "am"} of the race model at a reference car."""
        self.p = partials
        ok = [r for r in rows if r.get("T") is not None and r.get("D20_N") is not None]
        X = np.array([r["genes"] for r in ok], float)
        self.X = X
        self.gD = MapGP().fit(X, [r["D20_N"] for r in ok], seed=seed)
        self.gL = MapGP().fit(X, [r["L20_N"] for r in ok], seed=seed + 1)
        mrows = [r for r in rows if r.get("car_g") is not None]
        self.gM = MapGP(fixed_noise=1e-4).fit(np.array([r["genes"] for r in mrows], float),
                                             [r["car_g"] for r in mrows], seed=seed + 2) if len(mrows) >= 4 else None
        self.lead_cap = float(np.median([r["lead_cap_g"] for r in mrows if r.get("lead_cap_g") is not None] or [15.8]))
        zrows = [r for r in rows if r.get("com_z_mm") is not None and r.get("genes") is not None]
        self.gZ = MapGP(fixed_noise=1e-4).fit(np.array([r["genes"] for r in zrows], float),
                                             [r["com_z_mm"] for r in zrows], seed=seed + 5) \
            if len(zrows) >= 4 and "az" in partials else None
        res = [self.lin(r["D20_N"], r["L20_N"], self.m_race(r["car_g"]), r.get("com_z_mm"))
               for r in ok if r.get("car_g") is not None]
        rr = [r for r in ok if r.get("car_g") is not None]
        self.gR = MapGP(noise_prior=(np.log(1e-3), 1.0)).fit(np.array([r["genes"] for r in rr], float),
                                                             [r["T"] - l for r, l in zip(rr, res)], seed=seed + 3) \
            if len(rr) >= 4 else None
        # P(usable): a timed car 1, a car the referee judged illegal 0; a job / infrastructure failure (legal None,
        # no T) says nothing about the layout and is left out (audit 2026-11-29), and so is an engine failure (a
        # builder crash or refusal, a failed CFD export or score: bo.py "engine_failure", 2026-12-05) - a bug is not a
        # property of the layout, and fed as 0 it steered the search away from layouts that are fine
        fr_ = [r for r in rows if r.get("genes") is not None and not r.get("engine_failure")
               and (r.get("T") is not None or r.get("legal") is not None)]
        Xf = np.array([r["genes"] for r in fr_], float).reshape(len(fr_), -1)
        yf = np.array([1.0 if r.get("T") is not None else 0.0 for r in fr_])
        self.gF = MapGP(noise_prior=(np.log(0.1), 1.0)).fit(Xf, yf, seed=seed + 4) if 0 < yf.sum() < len(yf) else None
        self.rows = rows

    def m_race(self, car_g):
        return np.maximum(car_g, FLOOR_G) + CART_G

    def lin(self, D, L, m, z=None):
        p = self.p
        t = p["T_ref"] + p["aD"] * (D - p["D_ref"]) + p["aL"] * (L - p["L_ref"]) + p["am"] * (m - p["m_ref"])
        if z is not None and "az" in p:                      # the COM's height (com_thrust_offset, R12)
            t = t + p["az"] * (z - p["z_ref"])
        return t

    def predict_parts(self, C):
        C = np.asarray(C, float)
        out = {"D": self.gD.predict(C), "L": self.gL.predict(C)}
        out["M"] = self.gM.predict(C) if self.gM else (np.full(len(C), FLOOR_G), np.zeros(len(C)))
        out["R"] = self.gR.predict(C) if self.gR else (np.zeros(len(C)), np.zeros(len(C)))
        out["Z"] = self.gZ.predict(C) if self.gZ else None
        if self.gF:
            fm, fs = self.gF.predict(C)
            out["pF"] = np.clip(fm, 0.02, 1.0)                # P(usable car): regression on 0/1, clipped
        else:
            out["pF"] = np.ones(len(C))
        return out

    def samples(self, C, Z):
        """T samples (len(C) x S) from the latent predictions with standard normals Z (4 x S, common numbers)."""
        P = self.predict_parts(C)
        D = P["D"][0][:, None] + P["D"][1][:, None] * Z[0]
        L = P["L"][0][:, None] + P["L"][1][:, None] * Z[1]
        cg = P["M"][0][:, None] + P["M"][1][:, None] * Z[2]
        R = P["R"][0][:, None] + P["R"][1][:, None] * Z[3]
        zc = None if P["Z"] is None else P["Z"][0][:, None] + P["Z"][1][:, None] * (Z[4] if len(Z) > 4 else 0.0)
        T = self.lin(D, L, self.m_race(cg), zc) + R
        lead_ok = (cg >= FLOOR_G - self.lead_cap).mean(1)    # T1.22: the lead must fit its container
        return T, P["pF"] * lead_ok, P

    def mean_T(self, C):
        P = self.predict_parts(C)
        return self.lin(P["D"][0], P["L"][0], self.m_race(P["M"][0]), None if P["Z"] is None else P["Z"][0]) + P["R"][0]

    def best(self):
        """The lowest posterior-mean race time among the cars already timed (noisy EI's plug-in)."""
        return float(np.min(self.mean_T(self.X)))

    def ei(self, C, Z, best):
        T, pf, _ = self.samples(C, Z)
        return np.maximum(best - T, 0.0).mean(1) * pf

    def believe(self, x):
        """Kriging believer: add x at its latent means (hyper-parameters kept)."""
        x = np.asarray(x, float)[None]
        for g in (self.gD, self.gL, self.gM, self.gR, self.gF, self.gZ):
            if g is not None:
                g.condition(np.vstack([g.X, x]), np.r_[g.y, g.predict(x)[0]])


def snap(X, names, switches):
    X = np.clip(np.asarray(X, float), 0, 1)
    for s in switches:
        if s in names:
            k = names.index(s); X[:, k] = (X[:, k] >= 0.5).astype(float)
    return X


def propose(model, base_candidates, names, switches, n, seed=0, S=256):
    """n picks: EI over the candidates, local hill-climb from the best 8, kriging believer between picks."""
    rng = np.random.default_rng(seed)
    Z = rng.standard_normal((5, S))                           # D, L, mass, residual, COM height
    d = len(names)
    sw = [names.index(s) for s in switches if s in names]
    picks, info = [], []
    for _ in range(n):
        best = model.best()
        top = model.X[np.argsort(model.mean_T(model.X))[:5]]
        near = []
        for x in top:
            for r in (0.05, 0.2):
                P = x[None] + r * rng.standard_normal((400, d))
                if sw:
                    flip = rng.random((400, len(sw))) < 0.25
                    P[:, sw] = np.where(flip, 1 - x[sw], x[sw])
                near.append(P)
        C = snap(np.vstack([base_candidates] + near), names, switches)
        a = model.ei(C, Z, best)
        if picks:                                             # a batch spreads out: no two picks closer than MIN_SEP
            dmin = np.min(np.linalg.norm(C[:, None, :] - np.asarray(picks)[None], axis=2), axis=1)
            a = np.where(dmin < MIN_SEP, -1.0, a)
        order = np.argsort(-a)[:8]
        bestx, besta = C[order[0]], a[order[0]]
        cont = [j for j in range(d) if j not in sw]
        for i0 in order:                                      # coordinate hill-climb on the continuous numbers
            x, ax = C[i0].copy(), a[i0]
            step = np.full(d, 0.05)                           # each coordinate its own step (one failure shrank all)
            for _ in range(5 * max(len(cont), 1)):            # ~5 tries per coordinate; switches never drawn
                j = cont[rng.integers(len(cont))] if cont else None
                if j is None:
                    break
                trial = np.repeat(x[None], 2, 0); trial[0, j] += step[j]; trial[1, j] -= step[j]
                trial = snap(trial, names, switches)
                at = model.ei(trial, Z, best)
                if picks:
                    at = np.where(np.min(np.linalg.norm(trial[:, None, :] - np.asarray(picks)[None], axis=2), 1) < MIN_SEP, -1.0, at)
                k = int(np.argmax(at))
                if at[k] > ax:
                    x, ax = trial[k], at[k]
                else:
                    step[j] = max(step[j] * 0.7, 0.005)
            if ax > besta:
                bestx, besta = x, ax
        mT = float(model.mean_T(bestx[None])[0])
        P = model.predict_parts(bestx[None])
        info.append({"ei_ms": float(besta * 1e3), "mean_T": mT, "D20": float(P["D"][0][0]), "car_g": float(P["M"][0][0]),
                     "p_usable": float(P["pF"][0]), "best_T": best})
        picks.append(bestx)
        model.believe(bestx)
    return picks, info
