"""Is the adjoint's gradient right? A check that needs NO geometry engine (owner 2026-11-30: the AWS tests must test the
adjoint chain, not the builder).

The car's CFD surface (the frozen fixture's cfd/car_half.stl, the very surface DAFoam differentiated) is moved directly
along the drag gradient, by +a and -a, and each moved car is scored by the same pipeline (audit/run_case.py, same frame,
same mesh settings). The measured drag change is compared with the adjoint's first-order prediction
dD = sum_i dD/dXs_i . dX_i.

The move: dX(x) = -c * sum_j K(x, X_j) g_j, a Gaussian kernel (sigma SIGMA_MM) over the surface sensitivities g_j
(DAFoam's dD/dXs at its surface points X_j), with
  - no y component (the half car keeps its symmetry plane; the check is of the same directional derivative either way),
  - zero within WHEEL_CLEAR_MM of a wheel, full beyond 2x that (the rotating wheels are not moved, the body never enters
    them), the same taper at the X_j,
  - only DAFoam points on the body ("car" patch, nearer the body than a wheel) carry g_j.
With a positive-definite kernel the predicted change is -c g'Kg < 0: a descent direction by construction. Both faces of a
thin part (wing, strut) move together (sigma > thickness), so nothing is thinned through.
The amplitude c is set so the predicted drag change is TARGET_FRAC of the drag, with the longest move kept between
MIN_MM (0.25 mm: smaller is below what remeshing resolves) and MAX_MM (1 mm); a second pair at half that checks
linearity.

    python carhybrid/fd_check.py make <car cfd folder> <dafoam_sens.npz> <out dir> [--target 0.015] [--sigma-mm 4]
        writes <out>/{p1,m1,p05,m05}/ (moved cfd folders: car_half.stl moved, wheels and json copied) and
        <out>/fd_plan.json (amplitudes, peak and RMS moves, predicted dD and dL per folder)
    python carhybrid/fd_check.py judge <out dir> <base result.json>
        reads <out>/<folder>/result.json of each score, writes <out>/fd_check.json: measured central differences
        against predicted, ratio, and the pre-registered verdict (sign right and 0.5 <= ratio <= 2 at both amplitudes)
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np

SIGMA_MM = 4.0
WHEEL_CLEAR_MM = 1.5
TARGET_FRAC = 0.015
MAX_MM = 1.0
MIN_MM = 0.25           # a smaller move is below what remeshing resolves (pre-registered 2026-11-30, before any result)
STEPS = {"p1": 1.0, "m1": -1.0, "p05": 0.5, "m05": -0.5}


def _ascii(m, name):
    out = [f"solid {name}"]
    for n, t in zip(m.face_normals, m.triangles):
        out.append(f"  facet normal {n[0]:.9e} {n[1]:.9e} {n[2]:.9e}\n    outer loop")
        out += [f"      vertex {v[0]:.9e} {v[1]:.9e} {v[2]:.9e}" for v in t]
        out.append("    endloop\n  endfacet")
    out.append(f"endsolid {name}")
    return "\n".join(out) + "\n"


def _kernel_field(P, X, G, sigma, chunk=2000):
    """sum_j K(P, X_j) G_j, Gaussian K, cut at 4 sigma (metres).

    In chunks of query points (AWS deploy, 2026-11-30): all neighbour lists at once held ~114 GB of Python ints on the
    team fixture's 242 k vertices (13 k neighbours each within 4 sigma) and grow with the square of the surface's point
    density; a chunk holds ~1 GB. Same sum, vectorised per chunk (bincount instead of a per-point Python loop)."""
    from scipy.spatial import cKDTree
    T = cKDTree(X)
    out = np.zeros((len(P), 3))
    for a in range(0, len(P), chunk):
        Q = P[a:a + chunk]
        nb = T.query_ball_point(Q, 4.0 * sigma)
        cnt = np.fromiter((len(l) for l in nb), dtype=np.int64, count=len(nb))
        if not cnt.any():
            continue
        col = np.fromiter((j for l in nb for j in l), dtype=np.int64, count=int(cnt.sum()))
        row = np.repeat(np.arange(len(Q)), cnt)
        w = np.exp(-0.5 * ((X[col] - Q[row]) ** 2).sum(1) / sigma ** 2)
        for k in range(3):
            out[a:a + len(Q), k] = np.bincount(row, weights=w * G[col, k], minlength=len(Q))
    return out


def _dist(mesh, P, chunk=20000):
    """Unsigned distance (m) from points to a surface: trimesh's closest point, in chunks. (signed_distance also runs
    a ray-cast containment test: ~7-25 MB and 30-100 ms per point without embree, out of memory on a real surface:
    review 2026-11-30. Only the absolute value was ever used.)"""
    import trimesh
    out = np.empty(len(P))
    for i in range(0, len(P), chunk):
        out[i:i + chunk] = trimesh.proximity.closest_point(mesh, P[i:i + chunk])[1]
    return out


def _wheel_taper(P, wheels, clear):
    """0 within clear of a wheel's surface, 1 beyond 2 x clear, smooth between (metres)."""
    import trimesh
    t = np.ones(len(P))
    for w in wheels:
        lo, hi = w.bounds[0] - 2.5 * clear, w.bounds[1] + 2.5 * clear
        near = np.all((P >= lo) & (P <= hi), axis=1)                   # only points near the wheel need the distance
        if not near.any():
            continue
        d = _dist(w, P[near])
        s = np.clip((d - clear) / clear, 0.0, 1.0)
        t[near] = np.minimum(t[near], s * s * (3 - 2 * s))
    return t


def make(cfd, sens, out, target=TARGET_FRAC, sigma_mm=SIGMA_MM, clip_pct=100.0, min_mm=MIN_MM, max_mm=MAX_MM):
    import trimesh
    cfd, out = Path(cfd), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    S = np.load(sens)
    X, gD = np.asarray(S["Xs"], float), np.asarray(S["dD_dXs"], float)
    gL = np.asarray(S["dL_dXs"], float) if "dL_dXs" in S.files else None
    D = float(S["D_N"])
    # merged (an ASCII STL repeats each vertex per facet): the field is a function of position, so the merged and the
    # unmerged surfaces move alike; merged, the closedness check means something
    car = trimesh.load(cfd / "car_half.stl", force="mesh", process=True)
    was_closed = bool(car.is_watertight)
    wheels = [trimesh.load(p, force="mesh") for p in sorted(cfd.glob("wheel*.stl"))]
    # DAFoam points on the body: nearer the body than any wheel
    # only points near a wheel can be a wheel's: elsewhere they are the body's (no distance computed there)
    on_car = np.ones(len(X), bool)
    for w in wheels:
        lo, hi = w.bounds[0] - 0.005, w.bounds[1] + 0.005
        near = np.all((X >= lo) & (X <= hi), axis=1)
        if near.any():
            on_car[near] &= _dist(car, X[near]) < _dist(w, X[near])
    sig, clear = sigma_mm * 1e-3, WHEEL_CLEAR_MM * 1e-3
    tX = _wheel_taper(X, wheels, clear) * on_car
    g_use = gD
    if clip_pct < 100.0:
        gn = np.linalg.norm(gD, axis=1)
        cap = float(np.percentile(gn[on_car], clip_pct))
        g_use = gD * np.minimum(1.0, cap / np.maximum(gn, 1e-30))[:, None]
    g = g_use * tX[:, None]
    g[:, 1] = 0.0
    V = np.asarray(car.vertices, float)
    dV = -_kernel_field(V, X[on_car], g[on_car], sig) * _wheel_taper(V, wheels, clear)[:, None]
    dX = -_kernel_field(X, X[on_car], g[on_car], sig) * tX[:, None]
    dV[:, 1] = dX[:, 1] = 0.0
    pD1 = float((g_use * dX).sum())                           # predicted dD (N) per unit c
    pL1 = float((gL * dX).sum()) if gL is not None else None
    if not pD1 < 0:
        raise SystemExit(f"fd_check: the move is not a descent direction (predicted {pD1:.3e}): sensitivities empty?")
    peak1 = float(np.linalg.norm(dV, axis=1).max())              # the cap is on the move's length (review: was per axis)
    # the amplitude: predicted change = target x drag, but the longest move between min_mm and max_mm
    c = float(np.clip(target * D / -pD1, min_mm * 1e-3 / peak1, max_mm * 1e-3 / peak1))
    plan = {"D_N": D, "sigma_mm": sigma_mm, "min_mm": min_mm, "max_mm": max_mm, "wheel_clear_mm": WHEEL_CLEAR_MM, "target_frac": target,
            "clip_pct": clip_pct,
            "n_points": int(len(X)), "n_points_on_car": int(on_car.sum()), "n_vertices": int(len(V)), "steps": {}}
    for name, s in STEPS.items():
        m = trimesh.Trimesh(V + s * c * dV, car.faces, process=False)
        d = out / name
        if d.exists():
            shutil.rmtree(d)
        shutil.copytree(cfd, d)
        (d / "car_half.stl").write_text(_ascii(m, "car"))
        mv = np.linalg.norm(s * c * dV, axis=1) * 1e3
        plan["steps"][name] = {"scale": s, "pred_dD_mN": s * c * pD1 * 1e3,
                               "pred_dL_mN": (s * c * pL1 * 1e3) if pL1 is not None else None,
                               "peak_move_mm": float(mv.max()), "rms_move_mm": float(np.sqrt((mv ** 2).mean())),
                               "watertight": bool(m.is_watertight), "base_watertight": was_closed, "volume_change_mm3": float((m.volume - car.volume) * 1e9)}
    (out / "fd_plan.json").write_text(json.dumps(plan, indent=1))
    print(json.dumps({k: {kk: round(vv, 4) if isinstance(vv, float) else vv for kk, vv in v.items()}
                      for k, v in plan["steps"].items()}))
    return plan


def judge(out, base_result):
    out = Path(out)
    plan = json.loads((out / "fd_plan.json").read_text())
    base = json.loads(Path(base_result).read_text())
    R = {}
    for n in STEPS:
        p = out / n / "result.json"
        R[n] = json.loads(p.read_text()) if p.exists() else {}
    rep = {"base_drag_mN": base.get("drag_mN"), "base_lift_mN": base.get("lift_mN"), "pairs": {}}
    ok = True
    for a, b in (("p1", "m1"), ("p05", "m05")):
        Da, Db = R[a].get("drag_mN"), R[b].get("drag_mN")
        pr = plan["steps"][a]["pred_dD_mN"]
        if Da is None or Db is None:
            rep["pairs"][a] = {"error": "a score is missing"}; ok = False; continue
        meas = 0.5 * (Da - Db)
        se = 0.5 * float(np.hypot(R[a].get("drag_block_se_mN") or 0.0, R[b].get("drag_block_se_mN") or 0.0))
        ratio = meas / pr if pr else None
        pair_ok = ratio is not None and 0.5 <= ratio <= 2.0
        ok &= pair_ok
        q = {"pred_dD_mN": pr, "meas_dD_mN": meas, "time_avg_se_mN": se, "ratio": ratio, "pass": pair_ok,
             "D_plus_mN": Da, "D_minus_mN": Db,
             "curvature_mN": (0.5 * (Da + Db) - base["drag_mN"]) if base.get("drag_mN") is not None else None}
        pl = plan["steps"][a].get("pred_dL_mN")
        La, Lb = R[a].get("lift_mN"), R[b].get("lift_mN")
        if pl is not None and La is not None and Lb is not None:
            q.update(pred_dL_mN=pl, meas_dL_mN=0.5 * (La - Lb), ratio_L=(0.5 * (La - Lb) / pl) if pl else None)
        rep["pairs"][a] = q
    rep["pass"] = bool(ok)
    rep["rule"] = "pre-registered: the measured central difference has the predicted sign and 0.5 <= measured/predicted <= 2 at both amplitudes"
    (out / "fd_check.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep)[:1500])
    return 0 if ok else 1


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] not in ("make", "judge"):
        sys.exit(__doc__)
    if a[0] == "make":
        kw = {}
        if "--target" in a:
            i = a.index("--target"); kw["target"] = float(a[i + 1]); del a[i:i + 2]
        if "--sigma-mm" in a:
            i = a.index("--sigma-mm"); kw["sigma_mm"] = float(a[i + 1]); del a[i:i + 2]
        if "--clip-pct" in a:
            i = a.index("--clip-pct"); kw["clip_pct"] = float(a[i + 1]); del a[i:i + 2]
        if "--min-mm" in a:
            i = a.index("--min-mm"); kw["min_mm"] = float(a[i + 1]); del a[i:i + 2]
        if "--max-mm" in a:
            i = a.index("--max-mm"); kw["max_mm"] = float(a[i + 1]); del a[i:i + 2]
        make(a[1], a[2], a[3], **kw)
    else:
        sys.exit(judge(a[1], a[2]))
