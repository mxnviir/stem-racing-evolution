"""Why exact_zones.cut_boxes refuses the team body (docs/VERIFY_2026-12-05.md). Runs on GitHub only.

    python verify/cut_diag.py <case> <out>      case: team | B011 (bo_1's fastest refused car)

Builds the car with run_car.main in-process (the search build's arguments), with exact_zones.cut_boxes wrapped: at its
first call the original runs as is, then every (tol, e) try is replayed outside it with each step's outcome recorded
(boolean exception / not a volume / pieces after the STL round trip, with their volumes and bounds), in variants:
  as_is:          the code as written
  seat_e:         the seat cut grown by e as before db1ea4c5 (no min(e, 5e-4) clamp, F13)
and for each try the manifold's own component count before the STL (decompose), so a real severance shows apart from
a float32 artefact. The body mesh going in is saved. The build stops there (SystemExit 0)."""
from __future__ import annotations

import io
import json
import os
import sys
import time
import traceback
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "car/build"))
sys.path.insert(0, str(ROOT / "search/layout"))
sys.path.insert(0, str(ROOT / "car/parts"))
os.chdir(ROOT / "car/build")
import paths  # noqa: E402,F401
import exact_zones as ez  # noqa: E402

LAYOUTS = {"B011": [0.368582, 0.38425, 0.645082, 0.62689, 0.0, 0.328589, 0.367332, 0.83923, 0.102955, 0.400711,
                    0.431209, 0.231301]}


def piece_info(m):
    return {"volume_mm3": round(float(abs(m.volume)) * 1e9, 4), "faces": int(len(m.faces)),
            "watertight": bool(m.is_watertight),
            "bounds_mm": np.round(np.asarray(m.bounds) * 1e3, 3).tolist()}


def attempt(g, body0, tol, e, new_zones, seat_e):
    import halo_pocket as hp
    import manifold3d as m3
    import trimesh
    r = {"tol": tol, "e": e, "new_zones": new_zones}
    t0 = time.time()
    try:
        cut = None
        for box in ez._air_boxes(g, t851=new_zones):
            lo = [(b[0] - e) if b[0] is not None else (-1.0 if a == 1 else -500.0) for a, b in enumerate(box)]
            hi = [(b[1] + e) if b[1] is not None else 500.0 for b in box]
            c = m3.Manifold.cube([(h - l) / 1e3 for l, h in zip(lo, hi)]).translate([l / 1e3 for l in lo])
            cut = c if cut is None else cut + c
        if new_zones:
            for w_sol in ez._t79_wedges_m(g, e):
                cut = cut + w_sol
            bore = ez._bore_manifold_m(g, e)
            if bore is not None:
                cut = cut + bore
        cap = hp.ballast_capsule_mesh_m(g.landmarks["ref_plane_A_m"], g.d_halo_mm, grow_mm=e)
        body = body0
        cf = ez.cargo_faces(g)
        if cf is not None:
            N, c = cf
            x0, x1, zb, zt = -c[0], c[1], -c[4], c[5] - 5e-4
            k, s_ = -N[2, 0] / N[2, 1], 1.0 / N[2, 1]
            w = lambda x: c[2] * s_ + k * x                   # noqa: E731
            pts = [(x, y, z) for x in (x0, x1) for y in (2e-4, None) for z in (zb, zt)]
            pts = [(x, w(x) if y is None else y, z) for x, y, z in pts]
            body = body + m3.Manifold.hull_points(np.asarray(pts) / 1e3)
        cut = cut + m3.Manifold(m3.Mesh(vert_properties=np.asarray(cap.vertices, np.float32),
                                        tri_verts=np.asarray(cap.faces, np.uint32)))
        cut = cut + ez._seat_cut(g, e if seat_e else min(e, 5e-4))
        lf = ez._loft_join(g)
        o = ((body + lf) if lf is not None else body)
        o = o + ez._ring(g)
        om = (o - cut).simplify(tol)
        comps = om.decompose()
        r["manifold_components"] = len(comps)
        r["manifold_component_vol_mm3"] = sorted((round(float(cc.volume()) * 1e9, 4) for cc in comps), reverse=True)[:8]
        r["manifold_genus"] = int(om.genus())
        o = om.to_mesh()
    except Exception as ex:                                     # noqa: BLE001
        r.update(stage="exception", error=repr(ex)[:300], s=round(time.time() - t0, 1))
        return r, None
    raw = trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3].astype(np.float64), np.asarray(o.tri_verts), process=False)
    out = trimesh.load(io.BytesIO(raw.export(file_type="stl")), file_type="stl", force="mesh")
    r["is_volume"] = bool(out.is_volume)
    r["watertight"] = bool(out.is_watertight)
    r["winding_consistent"] = bool(out.is_winding_consistent)
    parts = out.split(only_watertight=False)
    r["pieces"] = len(parts)
    r["piece_info"] = sorted((piece_info(p) for p in parts), key=lambda d: -d["volume_mm3"])[:6]
    r["stage"] = "not_volume" if not out.is_volume else ("split" if len(parts) != 1 else "ok")
    r["s"] = round(time.time() - t0, 1)
    return r, out


def main():
    case, out = sys.argv[1], Path(sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    import layout_car as LC
    import layout_genes as LG
    x = LG.x_default() if case == "team" else np.asarray(LAYOUTS[case], float)
    d = LG.decode(x, None)
    args = LC.run_car_args(d, out / "evo")[3:]          # drop python, -W ignore, run_car.py
    R = {"case": case, "args": [a if len(a) < 200 else a[:197] + "..." for a in args], "calls": []}
    orig = ez.cut_boxes

    def wrapped(g, mesh):
        t0 = time.time()
        res = orig(g, mesh)
        br = getattr(g, "build_report", None) or {}
        C = {"orig_cut": res is not mesh, "orig_s": round(time.time() - t0, 1),
             "orig_br": {k: v for k, v in br.items() if "cut" in k},
             "mesh_in": {"faces": int(len(mesh.faces)), "is_volume": bool(mesh.is_volume),
                         "bounds_mm": np.round(np.asarray(mesh.bounds) * 1e3, 3).tolist(),
                         "volume_mm3": round(float(abs(mesh.volume)) * 1e9, 2),
                         "min_y_mm": float(np.min(mesh.vertices[:, 1]) * 1e3),
                         "verts_at_y0": int(np.sum(np.abs(mesh.vertices[:, 1]) < 1e-9))},
             "landmarks": {k: v for k, v in (getattr(g, "landmarks", {}) or {}).items() if np.isscalar(v)},
             "d_halo_mm": getattr(g, "d_halo_mm", None)}
        np.savez_compressed(out / "mesh_in.npz", v=np.asarray(mesh.vertices), f=np.asarray(mesh.faces))
        R["calls"].append(C)
        import manifold3d as m3
        body0 = m3.Manifold(m3.Mesh(vert_properties=np.asarray(mesh.vertices, np.float32),
                                    tri_verts=np.asarray(mesh.faces, np.uint32)))
        C["body0_components"] = len(body0.decompose())
        C["body0_status"] = str(body0.status())
        tries = [(t, e) for t in (2e-7, 5e-7, 1e-7) for e in (2e-4, 3e-4, 1e-4, 1.5e-4, 2.5e-4)]
        tries += [(t, e) for t in (2e-7, 5e-7) for e in (5e-4, 1e-3, 2e-3, 5e-3)]
        for variant, seat_e in (("as_is", False), ("seat_e", True)):
            V = C.setdefault("variants", {}).setdefault(variant, [])
            for new_zones in (True, False):
                for tol, e in tries:
                    if variant == "seat_e" and e <= 5e-4:
                        continue                         # identical to as_is there
                    r, m = attempt(g, body0, tol, e, new_zones, seat_e)
                    V.append(r)
                    print(f"[cut_diag] {variant} nz={new_zones} tol={tol} e={e}: {r['stage']} "
                          f"pieces={r.get('pieces')} comps={r.get('manifold_components')} "
                          f"vols={[p['volume_mm3'] for p in r.get('piece_info', [])][:4]} {r.get('error', '')}",
                          flush=True)
                    if m is not None and r["stage"] == "split" and not (out / "split_example.stl").exists():
                        (m.copy().apply_scale(1e3)).export(out / "split_example.stl")
                        for i, p in enumerate(sorted(m.split(only_watertight=False), key=lambda p: abs(p.volume))[:3]):
                            p.copy().apply_scale(1e3).export(out / f"split_small_piece_{i}.stl")
        (out / "cut_diag.json").write_text(json.dumps(R, indent=1, default=str))
        raise SystemExit(0)

    ez.cut_boxes = wrapped
    import run_car
    t0 = time.time()
    try:
        run_car.main(args)
        R["note"] = "run_car finished without calling cut_boxes"
    except SystemExit as ex:
        R["exit"] = str(ex.code)
    except Exception:                                           # noqa: BLE001
        R["error"] = traceback.format_exc()[-3000:]
    R["s"] = round(time.time() - t0)
    (out / "cut_diag.json").write_text(json.dumps(R, indent=1, default=str))
    summ = {}
    for C in R["calls"]:
        for vn, V in (C.get("variants") or {}).items():
            summ[vn] = {}
            for r in V:
                summ[vn][r["stage"]] = summ[vn].get(r["stage"], 0) + 1
    print("[cut_diag] summary", json.dumps({"orig": [c.get("orig_cut") for c in R["calls"]], "stages": summ}))


if __name__ == "__main__":
    main()
