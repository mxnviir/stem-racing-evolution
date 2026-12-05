"""Why exact_zones.cut_boxes refuses the team body (docs/VERIFY_2026-12-05.md). Runs on GitHub only.

    python verify/cut_diag.py <case> <out> [--referee]      case: team | B011 (bo_1's fastest refused car) | B001

--referee: the whole build instead, with the referee's T8.8 / T5.6 measures recorded in detail (referee_diag).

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
CWD0 = Path.cwd()                       # the output folder is relative to where it was called from, not car/build
sys.path.insert(0, str(ROOT / "car/build"))
sys.path.insert(0, str(ROOT / "search/layout"))
sys.path.insert(0, str(ROOT / "car/parts"))
os.chdir(ROOT / "car/build")
import paths  # noqa: E402,F401
import exact_zones as ez  # noqa: E402

LAYOUTS = {"B001": [0.578209, 0.470991, 0.413903, 0.506909, 0.0, 0.709395, 0.465773, 0.945207, 0.237127, 0.577289,
                    0.043933, 0.775342],
           "B011": [0.368582, 0.38425, 0.645082, 0.62689, 0.0, 0.328589, 0.367332, 0.83923, 0.102955, 0.400711,
                    0.431209, 0.231301]}


def run_car_args_of(case, out):
    """run_car's arguments exactly as carhybrid/make_car.py <layout> zero builds the car (BO / team search): its
    layout_car.build call, with the subprocess caught instead of run."""
    sys.path.append(str(ROOT / "carhybrid"))            # last: the builder's own modules win any name clash
    import layout_car as LC
    import layout_genes as LG
    import make_car as MC
    x = LG.x_default() if case == "team" else np.asarray(LAYOUTS[case], float)
    d = LG.decode(x, None)
    rw, fw = MC.genome_parts(d, None, None)
    got = {}

    class Caught(Exception):
        pass

    def fake_run(a, **_k):
        got["args"] = list(a)
        raise Caught()

    real = LC.subprocess.run
    LC.subprocess.run = fake_run
    try:
        LC.build(x, out, rwing=rw, fwing=fw)
    except Caught:
        pass
    finally:
        LC.subprocess.run = real
    a = got["args"]
    assert a[3].endswith("run_car.py"), a[:5]
    return a[4:]


def referee_diag(R, args, out):
    """The whole build, with the referee's T8.8 (_hidden_from_front) and T5.6 (_volume_in on the +-150 mm slab)
    measures recorded in detail: which solid blocks which wing points and where; which body pieces sit round the
    cartridge and where; and what chamber_measures found."""
    import legality as L
    import trimesh
    D = R.setdefault("referee", {"hidden": [], "slab": [], "chamber": []})
    h0, v0, c0 = L._hidden_from_front, L._volume_in, L.chamber_measures

    def hidden(pts, ahead, what):
        res = h0(pts, ahead, what)
        dirs = np.tile([-1.0, 0.0, 0.0], (len(pts), 1))
        rec = {"what": what, "n_pts": int(len(pts)), "note": res.get("note"), "by": {}}
        anyb = np.zeros(len(pts), bool)
        for n, m in ahead.items():
            b = m.ray.intersects_any(pts + dirs * 1e-3, dirs)
            anyb |= b
            if b.any():
                P = pts[b]
                loc, ri, _ = m.ray.intersects_location(P + dirs[:len(P)] * 1e-3, dirs[:len(P)], multiple_hits=False)
                gap = (P[ri, 0] - loc[:, 0]) if len(loc) else np.zeros(0)
                try:
                    sd = trimesh.proximity.signed_distance(m, P[:400])
                except Exception:                           # noqa: BLE001
                    sd = np.zeros(0)
                rec["by"][n] = {"n": int(b.sum()), "pts_bounds": np.round([P.min(0), P.max(0)], 2).tolist(),
                                "pts_sample": np.round(P[:12], 2).tolist(),
                                "hit_gap_mm": [round(float(q), 3) for q in np.percentile(gap, [0, 50, 100])] if len(gap) else None,
                                "signed_dist_to_blocker_mm": [round(float(q), 3) for q in np.percentile(sd, [0, 50, 100])] if len(sd) else None,
                                "blocker_bounds": np.round(m.bounds, 2).tolist()}
        rec["pts_bounds"] = np.round([pts.min(0), pts.max(0)], 2).tolist() if len(pts) else None
        rec["n_blocked"] = int(anyb.sum())
        D["hidden"].append(rec)
        return res

    def volume_in(mesh, region):
        v = v0(mesh, region)
        try:
            ext = region.extents
            if ext[1] >= 299.0 and v > 1e-3:
                i = trimesh.boolean.intersection([mesh, region], engine="manifold")
                ps = sorted(i.split(only_watertight=False), key=lambda p: -abs(p.volume))[:6]
                D["slab"].append({"v_mm3": round(v, 3), "region_x": np.round(region.bounds[:, 0], 3).tolist(),
                                  "mesh_bounds": np.round(mesh.bounds, 3).tolist(),
                                  "pieces": [{"v": round(abs(p.volume), 3), "bounds": np.round(p.bounds, 3).tolist()} for p in ps]})
        except Exception as e:                              # noqa: BLE001
            D["slab"].append({"error": repr(e)[:300]})
        return v

    def chamber(body_mm):
        ch = c0(body_mm)
        D["chamber"].append({"ch": ch, "body_x_max": float(body_mm.bounds[1, 0])})
        return ch

    L._hidden_from_front, L._volume_in, L.chamber_measures = hidden, volume_in, chamber
    import run_car
    t0 = time.time()
    try:
        run_car.main(args)
    except SystemExit as ex:
        R["exit"] = str(ex.code)
    except Exception:                                           # noqa: BLE001
        R["error"] = traceback.format_exc()[-3000:]
    R["s"] = round(time.time() - t0)
    sp = out / "evo" / "summary.json"
    if sp.exists():
        S = json.loads(sp.read_text())
        c = (S.get("legality") or {}).get("checks") or {}
        R["checks"] = {k: v for k, v in c.items() if k.startswith(("T5.", "T8.8", "T9.7"))}
        R["failed"] = ((S.get("legality") or {}).get("summary") or {}).get("failed")
        R["refused"] = S.get("refused")
    (out / "cut_diag.json").write_text(json.dumps(R, indent=1, default=str))
    print("[cut_diag] referee", json.dumps({"failed": R.get("failed"), "hidden": [(h["what"], h["note"], {k: v["n"] for k, v in h["by"].items()}) for h in D["hidden"]],
                                            "slab": [(s.get("v_mm3"), [p["bounds"] for p in s.get("pieces", [])][:2]) for s in D["slab"]]}, default=str))
    return 0


def piece_info(m):
    d = {"volume_mm3": round(float(abs(m.volume)) * 1e9, 4), "faces": int(len(m.faces)),
         "watertight": bool(m.is_watertight), "area_mm2": round(float(m.area) * 1e6, 5),
         "bounds_mm": np.round(np.asarray(m.bounds) * 1e3, 4).tolist()}
    if len(m.faces) <= 400:
        V = np.asarray(m.vertices)
        d["faces_on_y0"] = int(np.all(np.abs(V[m.faces][:, :, 1]) < 1e-9, axis=1).sum())
        d["vertices_mm"] = np.round(V[:12] * 1e3, 4).tolist()
    return d


def mesh_facts(mesh):
    V, F = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    on0 = np.all(np.abs(V[F][:, :, 1]) < 1e-9, axis=1)
    area = mesh.area_faces
    n = mesh.face_normals
    return {"faces": int(len(F)), "faces_on_y0": int(on0.sum()),
            "faces_on_y0_normal_y": [int((n[on0, 1] < -0.5).sum()), int((n[on0, 1] > 0.5).sum())],
            "faces_on_y0_area_mm2": round(float(area[on0].sum()) * 1e6, 3),
            "zero_area_faces": int((area < 1e-14).sum()), "verts_y0": int((np.abs(V[:, 1]) < 1e-9).sum()),
            "verts_y_lt0": int((V[:, 1] < -1e-12).sum()), "is_volume": bool(mesh.is_volume),
            "watertight": bool(mesh.is_watertight), "winding": bool(mesh.is_winding_consistent),
            "euler": int(mesh.euler_number), "bodies": len(mesh.split(only_watertight=False))}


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
    r["out_facts"] = mesh_facts(out)
    r["stage"] = "not_volume" if not out.is_volume else ("split" if len(parts) != 1 else "ok")
    r["s"] = round(time.time() - t0, 1)
    return r, out


def main():
    case, out = sys.argv[1], (CWD0 / sys.argv[2]).resolve()
    referee = "--referee" in sys.argv
    out.mkdir(parents=True, exist_ok=True)
    args = run_car_args_of(case, out / "evo")
    R = {"case": case, "args": [a if len(a) < 200 else a[:197] + "..." for a in args], "calls": []}
    if referee:
        return referee_diag(R, args, out)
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
                         "facts": mesh_facts(mesh)},
             "landmarks": {k: v for k, v in (getattr(g, "landmarks", {}) or {}).items() if np.isscalar(v)},
             "d_halo_mm": getattr(g, "d_halo_mm", None)}
        np.savez_compressed(out / "mesh_in.npz", v=np.asarray(mesh.vertices), f=np.asarray(mesh.faces))
        R["calls"].append(C)
        print("[cut_diag] mesh_in", json.dumps(C["mesh_in"]), flush=True)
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
                          f"vols={[p['volume_mm3'] for p in r.get('piece_info', [])][:4]} {r.get('error', '')} "
                          f"small={[(p['faces'], p['area_mm2'], p['bounds_mm'], p.get('faces_on_y0')) for p in r.get('piece_info', [])[1:3]]}",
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
