"""Throwaway (claude/geo-smoke-loop): carhybrid/loop.py direction() against the box, on the stored 720-number
gradients and the coarse 5,2,3,4 grid. Compares cf36a72c (max_inf = 1 / (0.5 r) whatever x, then a uniform rescale)
with the fix (step_mm: room from x, damping, then bounds; 1 mm RMS per unit kept). Prints one JSON."""
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(ROOT / "carhybrid"))
import loop as LP  # noqa: E402

STEPS = (0.5, 1.0, 2.0)


def old_cf36(g, M, area, x, r):
    """cf36a72c: LM damping on |d|_inf <= 1 / (0.5 r), then d scaled down uniformly to that peak."""
    d = LP.direction(g, M, area, x, max_inf=None)          # the plain direction (zero-metric held, faces)
    max_inf = 1.0 / (0.5 * r)
    lam = LP.LAM
    while d is not None and np.abs(d).max() > max_inf and lam < 1e3:
        lam *= 3.0
        d2 = LP.direction(g, M, area, x, lam=lam)
        if d2 is None:
            break
        d = d2
    if d is not None and np.abs(d).max() > max_inf:
        d = d * (max_inf / np.abs(d).max())
    return d


def stats(g, M, area, x, d, r):
    out = {"rms_mm_per_unit": float(np.sqrt(d @ M @ d / area)), "pred_ms_per_unit": float(g @ d) * 1e3}
    for a in STEPS:
        rep = LP.box_report(x, d, a, r, M, area)
        s = np.clip(x + a * r * d, -1, 1) - x
        rep["cos_step_dir"] = float(s @ M @ d / (np.sqrt(max(s @ M @ s, 1e-300)) * np.sqrt(d @ M @ d)))
        rep["pred_ms"] = float(g @ s) * 1e3
        out[f"a{a:g}"] = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in rep.items()}
    return out


def compare(g, M, area, label, R):
    rng = np.random.default_rng(7)
    n = len(g)
    for r in (0.5, 1.0, 2.0):
        x0 = np.zeros(n)
        info = {}
        dn = LP.direction(g, M, area, x0, step_mm=0.5 * r, info=info)
        x1 = np.clip(x0 + 1.0 * r * dn, -1, 1)                # a later x: after an accepted a1 step
        x2 = np.where(np.diag(M) > 1e-9 * np.mean(np.diag(M)), rng.uniform(-0.9, 0.9, n), 0.0)
        for xl, x in (("x0", x0), ("x_after_a1", x1), ("x_random", x2)):
            i2 = {}
            dnew = LP.direction(g, M, area, x, step_mm=0.5 * r, info=i2)
            dold = old_cf36(g, M, area, x, r)
            R.setdefault(label, {})[f"r{r:g}_{xl}"] = {
                "new": dict(stats(g, M, area, x, dnew, r), info={k: (round(v, 4) if isinstance(v, float) else v)
                                                                for k, v in i2.items()}) if dnew is not None else None,
                "cf36a72c": stats(g, M, area, x, dold, r) if dold is not None else None,
                "n_at_face_x": int(np.sum(np.abs(x) >= 1 - 1e-9))}


def main():
    R = {}
    for gj in sorted((ROOT / "carhybrid/results").glob("*/*/grad.json")):
        D = gj.parent
        g = json.loads(gj.read_text())
        mf = D / (g.get("metric_file") or "grad_metric.npz")
        if not mf.exists() or mf.stat().st_size > 60e6:
            continue
        Z = np.load(mf)
        M, area = np.asarray(Z["M"], float), float(Z["area_mm2"])
        dT = np.asarray(g["dT_du_s"], float)
        if len(dT) != M.shape[0]:
            continue
        compare(dT, M, area, str(D.relative_to(ROOT / "carhybrid/results")), R)
    try:
        A = {"arm": "box_coarse", "layout": "team", "grid": "5,2,3,4", "n": 45, "u": [0.0] * 45}
        Z = np.load(ROOT / LP.body_metric_now(A, str(ROOT)))
        M, area = np.asarray(Z["M"], float), float(Z["area_mm2"])
        for i in range(3):
            compare(np.random.default_rng(100 + i).standard_normal(45) * 1e-4, M, area, f"coarse_5234_random_g{i}", R)
    except Exception as e:                                   # noqa: BLE001
        R["coarse_error"] = repr(e)
    print("BOX_CHECK " + json.dumps(R))


if __name__ == "__main__":
    main()
# rerun 1796492226
