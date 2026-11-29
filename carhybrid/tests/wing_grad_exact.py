"""wing_grad.py's exact test, no CFD: with DAFoam's dD/dX replaced by the area vectors of points spread over the wing and
its struts (dD/dX_i = A_i n_i), the chain must return d(volume)/ds_j of the rebuilt parts, which the same builds give
directly. Tests the point selection, the normals, the signed distance's sign and the factor 2 / units, number by number.

    python carhybrid/tests/wing_grad_exact.py <evolution checkout> <car folder (make_car.py's out, W8-patched builder)>
                                             [--names rw_chord,rw_rise,...] [--n 20000] [--out result.json]

Two references, both exact for the union of the rebuilt parts (divergence theorem): the volume ('drag' = n dA) and
the z-moment ('lift' = (z - zc) n dA). Mark, for each held-free number and each reference: |predicted - rebuilt| <=
10 % of |rebuilt| or <= 2 % of the largest |rebuilt| over the numbers, and the same sign (as test_link's marks).
"""
from __future__ import annotations

import json, pickle, sys, tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))


GROSS_SHARE = 0.2   # the volume reference counts only if its net is at least this share of the gross motion


def main():
    a = sys.argv[1:]
    opt = lambda k: a[a.index(k) + 1] if k in a else None
    evo, car = a[0], Path(a[1])
    import grad as G
    G.evo_import(evo)
    import wing_grad as WG
    import rear_wing_engine as rwe
    import trimesh
    ctx = pickle.loads((car / "evo" / "parts" / "rwing_ctx.pkl").read_bytes())
    base = WG.Built(rwe, ctx["design"], ctx)
    n = int(opt("--n") or 20000)
    P, A, N, O = [], [], [], []
    for j, q in enumerate(base.parts):                     # area-weighted points on each part, own normals
        k = max(200, int(n * q.area / sum(p.area for p in base.parts)))
        pts, tri = trimesh.sample.sample_surface_even(q, k, seed=1)
        P.append(pts); N.append(q.face_normals[tri]); A.append(np.full(len(pts), q.area / len(pts)))
        O.append(np.full(len(pts), j))
    P, N, A, O = np.concatenate(P), np.concatenate(N), np.concatenate(A), np.concatenate(O)
    # drop points inside ANOTHER part or on it (within 0.05 mm: a strut top flush with the wing's underside): not on
    # the union's surface, which is all the flow (and DAFoam's mesh) has. Before, only points > 0.05 mm inside were
    # dropped, so a flush contact kept both faces, whose motions cancel where the union gains volume.
    inside = np.zeros(len(P), bool)
    for j, q in enumerate(base.parts):
        o = O != j
        inside[o] |= WG.signed(q, P[o]) > -0.05
    P, N, A = P[~inside], N[~inside], A[~inside]
    zc = float(np.average(P[:, 2], weights=A))
    with tempfile.TemporaryDirectory() as td:
        npz = Path(td) / "sens.npz"
        # 'drag' = the volume (n dA); 'lift' = the z-moment ((z - zc) n dA): by the divergence theorem their chains
        # must give d/ds of the union's volume and of its integral of (z - zc). The moment is the check that does not
        # cancel for a move that is mostly a translation (rw_lift: +238 and -224 mm^3 for a net 14, 2026-11-29)
        np.savez(npz, Xs=P * 1e-3, dD_dXs=N * A[:, None], dL_dXs=N * (A * (P[:, 2] - zc))[:, None], D_N=0.18, L_N=0.0)
        names = opt("--names").split(",") if opt("--names") else None
        out = WG.main(evo, car, str(npz), str(Path(td) / "g.json"), names=names, quiet=True, want_union=True,
                      union_zc=zc)
    import component_contract as cc, assembly as AS
    rho = cc.DENSITY_G_CM3[AS.PART_MATERIAL] * 1e-3
    ref = {r["name"]: (r.get("dvol_union_mm3"), r.get("dmom_union_mm4")) for r in out["rows"]}
    nonsm = {r["name"]: (r.get("nonsmooth"), r.get("held")) for r in out["rows"]}
    gross = {r["name"]: (r.get("gross_D_N") or 0.0) * 1e3 for r in out["rows"]}     # 2 x the integral of |V| dA
    rows = []
    for nm, dD, dL, dm in zip(out["names"], out["dD_ds_N"], out["dL_ds_N"], out["dm_ds_g"]):
        if dD is None:
            rows.append({"name": nm, "held": nonsm[nm][1] or "branch change", "nonsmooth": nonsm[nm][0]}); continue
        # whole-car 'N' -> per unit s: 2 x sum A V x 1e-3, so x 1e3 gives 2 x the integral (both halves, as the union's)
        rows.append({"name": nm, "vol_pred": dD * 1e3, "vol_ref": ref[nm][0], "mom_pred": dL * 1e3, "mom_ref": ref[nm][1],
                     "parts_summed_mm3": dm / rho, "nonsmooth": nonsm[nm][0], "gross_mm3": gross[nm]})
    bigV = max([abs(r["vol_ref"]) for r in rows if "vol_ref" in r] or [1.0])
    bigM = max([abs(r["mom_ref"]) for r in rows if "mom_ref" in r] or [1.0])

    def mark(p_, m_, big):
        return bool((np.sign(p_) == np.sign(m_) or abs(m_) < 0.02 * big)
                    and (abs(p_ - m_) <= 0.1 * abs(m_) or abs(p_ - m_) <= 0.02 * big))
    ok_all = True
    for r in rows:
        if "vol_pred" not in r:
            print(f"{r['name']:20s} held: {r['held']}"); continue
        # a volume change under 20 % of the gross surface motion is a small difference of large terms (a move that
        # is mostly a translation): that reference cannot judge the chain, and the z-moment does
        r["volume_conditioned"] = bool(abs(r["vol_ref"]) >= GROSS_SHARE * r["gross_mm3"])
        okV = mark(r["vol_pred"], r["vol_ref"], bigV) if r["volume_conditioned"] else True
        okM = mark(r["mom_pred"], r["mom_ref"], bigM)
        r["pass"] = okV and okM; ok_all &= r["pass"]
        rat = lambda a_, b_: a_ / b_ if b_ else float("nan")
        print(f"{r['name']:20s} volume {r['vol_pred']:9.1f} / {r['vol_ref']:9.1f} ({rat(r['vol_pred'], r['vol_ref']):6.3f}) "
              f"{('ok' if okV else 'FAIL') if r['volume_conditioned'] else 'n/a'} | z-moment {r['mom_pred']:10.1f} / {r['mom_ref']:10.1f} "
              f"({rat(r['mom_pred'], r['mom_ref']):6.3f}) {'ok' if okM else 'FAIL'} | nonsmooth "
              f"{r['nonsmooth'] if r['nonsmooth'] is not None else float('nan'):4.2f}")
    print("PASS" if ok_all else "FAIL")
    if opt("--out"):
        Path(opt("--out")).write_text(json.dumps({"rows": rows, "PASS": bool(ok_all), "wing_grad_rows": out["rows"]},
                                                 indent=1, default=float))


if __name__ == "__main__":
    main()
