"""DAFoam's surface sensitivity -> the race-time gradient in a LEVEL-SET body's coefficients (carhybrid/EVOLUTION.md
section 6; the surfaces genome uses grad.py on its own grid).

    python carhybrid/genome_grad.py <builder root> <car rec.json> <dafoam_sens.npz> <out grad.json> [--d20 N] [--l20 N]

The body is phi(x) = sum_j c_j B_j(x) (car/body/levelset_body.py, cubic B-spline, no prefilter): exactly linear, so
the normal speed of the surface per coefficient is V_j = -B_j / |grad phi| (mm per mm of c_j; raising c_j pulls the
surface in). As grad.py: points within grad.HOLD_CELLS build cells of a rule mask are made by the rule and carry no
speed; dD/dc_j = 2 sum_i (G_i . n_i) V_ij over DAFoam's points on the body (|phi| < 1 mm), dL/dc likewise, dm/dc_j =
2 rho sum over the field's own surface of V_j dA (counted only without lead), dT/dc by the race model's partials.
Only the ACTIVE coefficients (whose support meets the moving surface) are written: "active" (flat indices), and the
gradient and the metric M_jk = 2 sum V_j V_k dA on them (<out>_metric.npz: M, area_mm2, active).
"""
from __future__ import annotations

import json, sys, time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
PHI_TOL_MM, H_MM, METRIC_MM = 1.0, 0.05, 1.5
RHO_FOAM_G_MM3, RHO_NOSE_G_MM3 = 0.163e-3, 1.04e-3


def speeds(L, P, held):
    """(sparse V: points x coefficients, normals, ok mask): V_ij = -B_j(P_i) / |grad phi(P_i)|, held points dropped."""
    import scipy.sparse as sp
    grad = np.stack([(L.phi(*(P + H_MM * e).T) - L.phi(*(P - H_MM * e).T)) / (2 * H_MM) for e in np.eye(3)], 1)
    gn = np.linalg.norm(grad, axis=1)
    ok = (gn > 1e-6) & ~held(P)
    r, c, v = L.basis(P[ok])
    gk = gn[ok]
    V = sp.csr_matrix((-v / gk[r], (r, c)), shape=(int(ok.sum()), int(np.prod(L.shape))))
    return V, grad[ok] / gk[:, None], ok


def main(evo, rec_p, sens_p, out_p, d20=None, l20=None):
    t0 = time.time()
    import grad as G
    fr, SL, _ = G.evo_import(evo)
    import levelset_body as lsb
    from skimage import measure
    rec = json.loads(Path(rec_p).read_text())
    d = rec["decoded"]
    L = lsb.LevelSetBody.from_dict(d["freeform"])
    held = G.HeldMasks(d)
    n = int(np.prod(L.shape))
    S = np.load(sens_p)
    X = S["Xs"] * 1e3
    on = np.abs(L.phi(X[:, 0], X[:, 1], X[:, 2])) < PHI_TOL_MM
    V, nrm, ok = speeds(L, X[on], held)
    idx = np.flatnonzero(on)[ok]
    out_g = {}
    for f in ("D", "L"):
        key = f"d{f}_dXs"
        if key in S.files:
            Wn = (S[key][idx] * nrm).sum(1)                       # N per m along the outward normal
            out_g[f] = 2.0 * (V.T @ Wn) * 1e-3                     # whole car, N per mm of c
    # the field's own surface (marching cubes, both halves) for the mass and the metric
    h = METRIC_MM
    xs = np.arange(L.x_tip_mm - 2 * h, L.x_rear_mm + 2 * h, h); ys = np.arange(0, 42, h); zs = np.arange(-2, 60, h)
    XX, YY, ZZ = np.meshgrid(xs, ys, zs, indexing="ij")
    f = L.phi(XX, YY, ZZ)
    vt, fc, _, _ = measure.marching_cubes(f, 0.0, spacing=(h, h, h))
    vt += np.array([xs[0], ys[0], zs[0]])
    tri = vt[fc]
    cen = tri.mean(1)
    A = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    keep = (A > 0) & (cen[:, 1] > 0.5 * h)
    cen, A = cen[keep], A[keep]
    area = 2.0 * float(A.sum())
    Vs, _, oks = speeds(L, cen, held)
    As = A[oks]
    ref_a = d["x_front"] - 16.0
    x_foam = ref_a
    ns_p = Path(rec_p).parent / "evo" / "nose_split.json"
    if ns_p.exists():
        try:
            x_foam = float(json.loads(ns_p.read_text()).get("x_cut_mm", ref_a))
        except Exception:  # noqa: BLE001
            pass
    rho = np.where(cen[oks][:, 0] >= x_foam, RHO_FOAM_G_MM3, RHO_NOSE_G_MM3)
    dm = 2.0 * (Vs.T @ (As * rho))
    dmz = 2.0 * (Vs.T @ (As * rho * cen[oks][:, 2]))                # its first moment in z (g mm): the COM's height
    active = np.unique(np.r_[Vs.nonzero()[1], V.nonzero()[1]])
    Va = Vs[:, active]
    M = 2.0 * (Va.T @ Va.multiply(As[:, None])).toarray()
    m = rec["mass"]
    lead = float(m.get("lead_g", 0.0) or 0.0)
    D20 = float(d20) if d20 is not None else 2.0 * float(S["D_N"])
    L20 = float(l20) if l20 is not None else (2.0 * float(S["L_N"]) if "L_N" in S.files else 0.0)
    RT = G.race_fn(SL, rec)
    T0, hh = RT(D20, L20), 1e-3
    dT_dD = (RT(D20 + hh, L20) - RT(D20 - hh, L20)) / (2 * hh)
    dT_dL = (RT(D20, L20 + hh) - RT(D20, L20 - hh)) / (2 * hh) if "L" in out_g else 0.0
    import com_grad as CG                                            # mass and the COM's height (owner 2026-11-29)
    _T0c, dT_dm, dT_dz = CG.partials(SL, rec, D20, L20)
    tm, dzc = CG.mass_com_term(dm, dmz, rec, dT_dm, dT_dz)
    if lead > 0:
        dT_dm = 0.0
    dD, dL = out_g.get("D", np.zeros(n)), out_g.get("L", np.zeros(n))
    dT = dT_dD * dD + dT_dL * dL + tm
    mp = Path(out_p).with_name(Path(out_p).stem + "_metric.npz")
    np.savez_compressed(mp, M=M.astype(np.float32), area_mm2=area, active=active)
    out = {"kind": "levelset", "n_coef": n, "active": active.tolist(), "n_points_on_body": int(len(idx)),
           "D20_N_used": D20, "L20_N_used": L20, "T0_s": T0, "dT_dD_s_per_N": dT_dD, "dT_dL_s_per_N": dT_dL,
           "dT_dm_s_per_g": dT_dm, "lead_g": lead, "dT_dzcom_s_per_mm": dT_dz, "dzcom_dc_mm": dzc[active].tolist(),
           "dT_dc_s": dT[active].tolist(), "dD_dc_N": dD[active].tolist(), "dm_dc_g": dm[active].tolist(),
           "norm_dT_dc_s": float(np.linalg.norm(dT[active])), "metric_file": mp.name, "surface_area_mm2": area,
           "run_s": round(time.time() - t0, 1)}
    Path(out_p).write_text(json.dumps(out))
    print(json.dumps({k: out[k] for k in ("n_coef", "n_points_on_body", "norm_dT_dc_s", "run_s")}))
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) < 4:
        print(__doc__); sys.exit(0)
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    main(*a[:4], d20=opt("--d20"), l20=opt("--l20"))
