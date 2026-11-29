"""carhybrid/bo_model.py on a synthetic search with the lead/mass kink: the decomposed model must rank designs as the
truth does, recover the noise, and its picks must be near the true optimum and spread out (no evolution checkout)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bo_model as BM  # noqa: E402

P = {"T_ref": 0.77, "D_ref": 0.46, "L_ref": 0.19, "m_ref": 69.35, "aD": 0.185, "aL": -0.002, "am": 0.0075}


def truth(x):
    return 0.45 + 0.05 * (x[:, 0] - 0.3) ** 2 + 0.02 * x[:, 1], 0.18 + 0.02 * x[:, 2], 45 + 8 * x[:, 3] + 2 * x[:, 4]


def T_of(D, L, car):
    return P["T_ref"] + P["aD"] * (D - P["D_ref"]) + P["aL"] * (L - P["L_ref"]) + \
        P["am"] * (np.maximum(car, BM.FLOOR_G) + BM.CART_G - P["m_ref"])


def test_model_and_picks():
    rng = np.random.default_rng(0)
    d = 12
    X = rng.random((20, d))
    D, L, car = truth(X)
    Dn = D + rng.normal(0, 0.004, len(X))
    rows = [{"genes": x.tolist(), "T": float(T_of(a, b, c)), "D20_N": float(a), "L20_N": float(b), "car_g": float(c),
             "lead_cap_g": 15.8, "legal": True} for x, a, b, c in zip(X, Dn, L, car)]
    rows.append({"genes": rng.random(d).tolist(), "legal": False})
    M = BM.Model(rows, P)
    C = rng.random((3000, d))
    Tt = T_of(*truth(C))
    assert np.corrcoef(M.mean_T(C), Tt)[0, 1] > 0.98
    assert 0.002 < M.gD.noise_sd() < 0.012
    picks, info = BM.propose(M, C, [f"g{i}" for i in range(d)], (), 3, seed=1, S=128)
    Tp = T_of(*truth(np.array(picks)))
    assert Tp.min() < min(r["T"] for r in rows if "T" in r)            # better than the best car seen
    assert Tp.min() - Tt.min() < 1e-3
    pk = np.array(picks)
    assert min(np.linalg.norm(pk[i] - pk[j]) for i in range(3) for j in range(i)) >= BM.MIN_SEP - 1e-9


def test_com_height_enters_the_model():
    """The COM-to-thrust factor (R12, wired in 2026-11-29): T depends on com_z at ~15 ms per mm, here through a layout
    number the drag, lift and mass do not see. With com_z in the rows the model ranks cars as the truth does; without
    it the effect would fall into the small residual GP."""
    rng = np.random.default_rng(1)
    d = 12
    Pz = dict(P, az=-0.0149, z_ref=23.5)
    zc = lambda x: 20.0 + 6.0 * x[:, 6]                       # noqa: E731  COM height set by a seventh number

    def Tz(x):
        D, L, car = truth(x)
        return T_of(D, L, car) + Pz["az"] * (zc(x) - Pz["z_ref"])
    X = rng.random((24, d))
    D, L, car = truth(X)
    rows = [{"genes": x.tolist(), "T": float(t), "D20_N": float(a), "L20_N": float(b), "car_g": float(c),
             "com_z_mm": float(z), "lead_cap_g": 15.8, "legal": True}
            for x, t, a, b, c, z in zip(X, Tz(X), D, L, car, zc(X))]
    M = BM.Model(rows, Pz)
    C = rng.random((3000, d))
    assert M.gZ is not None
    assert np.corrcoef(M.mean_T(C), Tz(C))[0, 1] > 0.98
