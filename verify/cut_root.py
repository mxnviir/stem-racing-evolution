"""Root cause of the zero-area "pillow" exact_zones.cut_boxes leaves on the team car and bo_1's B011 (2026-12-05).
GitHub runners only (.github/workflows/geo_fix_cut.yml).

    python verify/cut_root.py <case> <out>        case: team | B011 | B001 | ... (bo_1's genes below)

Builds the car with run_car.main in-process (the BO/team search build's arguments) up to its first cut_boxes call,
saves the body mesh going in, then:
  * replays the as-is attempt at (2e-7, 2e-4) and dumps the raw (pre-STL) triangles round the pillow, the raw vertices
    that share a float32 position, the degenerate faces, the body mesh's own triangles and its section at y = 1e-4
    there, and every input solid's extent near the centre plane;
  * runs every (tol, e) try under variants of the centre-plane strip (ring and cargo hull from y = 2e-4 as now, from
    y = 0, or full width and the union clipped at y = 0) and of the seat's offset (F13's clamp, a floor-only clamp,
    none), recording the stage, the pieces, the T4.2 cargo's exact volume missing from the result (as cut, before the
    STL), the body left in the seat air, and the first try that works.
The build stops there (SystemExit 0)."""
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
CWD0 = Path.cwd()
sys.path.insert(0, str(ROOT / "car/build"))
sys.path.insert(0, str(ROOT / "search/layout"))
sys.path.insert(0, str(ROOT / "car/parts"))
os.chdir(ROOT / "car/build")
import paths  # noqa: E402,F401
import exact_zones as ez  # noqa: E402

LAYOUTS = json.loads((ROOT / "verify/bo_1_layouts.json").read_text())


def run_car_args_of(case, out):
    sys.path.append(str(ROOT / "carhybrid"))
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
    return got["args"][4:]


def r6(a):
    return np.round(np.asarray(a, float), 6).tolist()


def solids(g, body0, e, ystrip, seat):
    """body side (o) and cut side as cut_boxes builds them, under a variant."""
    import halo_pocket as hp
    import halo_seat as hs
    import manifold3d as m3
    half = m3.Manifold.cube([1.0, 0.5, 1.0]).translate([-0.5, 0.0, -0.5])        # y >= 0, metres
    cut = None
    for box in ez._air_boxes(g, t851=True):
        lo = [(b[0] - e) if b[0] is not None else (-1.0 if a == 1 else -500.0) for a, b in enumerate(box)]
        hi = [(b[1] + e) if b[1] is not None else 500.0 for b in box]
        c = m3.Manifold.cube([(h - l) / 1e3 for l, h in zip(lo, hi)]).translate([l / 1e3 for l in lo])
        cut = c if cut is None else cut + c
    for w_sol in ez._t79_wedges_m(g, e):
        cut = cut + w_sol
    bore = ez._bore_manifold_m(g, e)
    if bore is not None:
        cut = cut + bore
    cap = hp.ballast_capsule_mesh_m(g.landmarks["ref_plane_A_m"], g.d_halo_mm, grow_mm=e)
    cut = cut + m3.Manifold(m3.Mesh(vert_properties=np.asarray(cap.vertices, np.float32),
                                    tri_verts=np.asarray(cap.faces, np.uint32)))
    x0 = hp.compute_halo_pocket_box_m(g.landmarks["ref_plane_A_m"], g.d_halo_mm)["x_min_m"] * 1e3
    if seat == "clamp5":
        sc = ez._seat_cut_at(round(x0, 6), min(e, 5e-4))
    elif seat == "none":
        sc = ez._seat_cut_at(round(x0, 6), e)
    else:                                                    # "floorN": walls grown e, floor min(e, N e-4)
        fmax = float(seat[5:]) * 1e-4
        sc = hs.seat_manifold_m(round(x0, 6), grow_mm=e + ez.SEAT_FACET_MM, floor_grow_mm=min(e, fmax))
        for v in hs.view_manifolds_m(round(x0, 6), grow_mm=ez.MARGIN_MM + e):
            sc = sc + v
    cut = cut + sc
    body = body0
    hull = None
    cf = ez.cargo_faces(g)
    if cf is not None:
        N, c = cf
        x0c, x1c, zb, zt = -c[0], c[1], -c[4], c[5] - 5e-4
        k, s_ = -N[2, 0] / N[2, 1], 1.0 / N[2, 1]
        w = lambda x: c[2] * s_ + k * x                     # noqa: E731
        ylo = {"2e-4": lambda x: 2e-4, "0": lambda x: 0.0, "clip": lambda x: -w(x)}[ystrip]
        pts = [(x, yy, z) for x in (x0c, x1c) for yy in (ylo(x), w(x)) for z in (zb, zt)]
        hull = m3.Manifold.hull_points(np.asarray(pts) / 1e3)
        body = body + hull
    lf = ez._loft_join(g)
    o = (body + lf) if lf is not None else body
    if ystrip == "2e-4":
        ring = ez._ring(g)
    else:
        ring = ez._ring(g, full_sym=True)
        if ystrip == "0":
            ring = ring ^ half
    o = o + ring
    if ystrip == "clip":
        o = o ^ half
    return o, cut, hull


def cargo_exact_m(g):
    """The T4.2 cargo wedge (y >= 0), metres, exact: top on its own top (the pocket floor)."""
    import manifold3d as m3
    cf = ez.cargo_faces(g)
    if cf is None:
        return None
    N, c = cf
    x0c, x1c, zb, zt = -c[0], c[1], -c[4], c[5]
    k, s_ = -N[2, 0] / N[2, 1], 1.0 / N[2, 1]
    w = lambda x: c[2] * s_ + k * x                         # noqa: E731
    pts = [(x, yy, z) for x in (x0c, x1c) for yy in (0.0, w(x)) for z in (zb, zt)]
    return m3.Manifold.hull_points(np.asarray(pts) / 1e3), (x0c, x1c, zb, zt)


def mbounds(m):
    if m is None:
        return None
    P = np.asarray(m.to_mesh().vert_properties)[:, :3] * 1e3
    return [r6(P.min(0)), r6(P.max(0))]


def piece_info(m):
    d = {"volume_mm3": round(float(abs(m.volume)) * 1e9, 5), "faces": int(len(m.faces)),
         "area_mm2": round(float(m.area) * 1e6, 6), "bounds_mm": r6(np.asarray(m.bounds) * 1e3)}
    if len(m.faces) <= 20:
        d["V_mm"] = [[repr(float(v)) for v in p] for p in np.asarray(m.vertices) * 1e3]
        d["F"] = np.asarray(m.faces).tolist()
    return d


def one(g, body0, tol, e, ystrip, seat, measure=False):
    import manifold3d as m3
    import trimesh
    r = {"tol": tol, "e": e, "ystrip": ystrip, "seat": seat}
    t0 = time.time()
    try:
        o, cut, hull = solids(g, body0, e, ystrip, seat)
        res = o - cut
        om = res.simplify(tol)
        r["manifold_components"] = len(om.decompose())
        if measure:
            ce = cargo_exact_m(g)
            if ce is not None:
                cm, (x0c, x1c, zb, zt) = ce
                r["cargo_missing_mm3"] = round(float((cm - res).volume()) * 1e9, 5)
                top = cm ^ m3.Manifold.cube([1.0, 1.0, 1e-4]).translate([-0.5, -0.5, (zt - 0.1) / 1e3])
                r["cargo_top_0.1mm_missing_mm3"] = round(float((top - res).volume()) * 1e9, 6)
            r["volume_mm3"] = round(float(res.volume()) * 1e9, 4)
        mg = om.to_mesh()
    except Exception as ex:                                 # noqa: BLE001
        r.update(stage="exception", error=repr(ex)[:300], s=round(time.time() - t0, 2))
        return r, None, None
    raw = trimesh.Trimesh(np.asarray(mg.vert_properties)[:, :3].astype(np.float64), np.asarray(mg.tri_verts),
                          process=False)
    out = trimesh.load(io.BytesIO(raw.export(file_type="stl")), file_type="stl", force="mesh")
    parts = out.split(only_watertight=False)
    r["pieces"] = len(parts)
    r["small"] = [piece_info(p) for p in sorted(parts, key=lambda p: abs(p.volume))[:-1]][:4]
    r["is_volume"] = bool(out.is_volume)
    kept = ez._without_slivers(out) if hasattr(ez, "_without_slivers") else None
    r["stage"] = ("ok" if out.is_volume and len(parts) == 1 else
                  "ok_after_sliver_filter" if kept is not None and kept.is_volume and len(kept.split(only_watertight=False)) == 1
                  else "not_volume" if not out.is_volume else "split")
    r["s"] = round(time.time() - t0, 2)
    return r, raw, out


def root(g, body0, mesh, R):
    """The as-is attempt at (2e-7, 2e-4): where the pillow comes from."""
    import halo_pocket as hp
    import halo_seat as hs
    import trimesh
    D = R.setdefault("root", {})
    r, raw, out = one(g, body0, 2e-7, 2e-4, "2e-4", "clamp5")
    D["as_is"] = r
    if out is None:
        return
    parts = sorted(out.split(only_watertight=False), key=lambda p: abs(p.volume))
    if len(parts) > 1:
        b = np.vstack([p.bounds for p in parts[:-1]]) * 1e3
        lo, hi = b.min(0) - [0.3, 0.01, 0.3], b.max(0) + [0.3, 0.01, 0.3]
    else:
        lo, hi = np.array([84.5, -0.01, 22.9]), np.array([86.5, 0.01, 24.3])
    D["box_mm"] = [r6(lo), r6(hi)]
    V = raw.vertices * 1e3
    inb = np.all((V >= lo) & (V <= hi), axis=1)
    fsel = np.where(inb[raw.faces].all(1))[0]
    D["raw_faces_in_box"] = len(fsel)
    vs = sorted(set(raw.faces[fsel].ravel().tolist()))
    D["raw_vertices_in_box"] = {int(i): [repr(float(c)) for c in V[i]] for i in vs[:80]}
    D["raw_faces"] = {int(f): raw.faces[f].tolist() for f in fsel[:120]}
    ar = raw.area_faces * 1e6
    D["raw_degenerate_faces_total"] = int((ar < 1e-10).sum())
    D["raw_degenerate_faces_in_box"] = {int(f): [raw.faces[f].tolist(), float(ar[f])] for f in fsel if ar[f] < 1e-10}
    # raw vertices with the same float32 position but different indices (the STL merges them)
    key = np.ascontiguousarray(np.asarray(raw.vertices, np.float32)).view(np.dtype((np.void, 12))).ravel()
    _u, inv, cnt = np.unique(key, return_inverse=True, return_counts=True)
    dup = np.where(cnt[inv] > 1)[0]
    D["raw_duplicate_position_vertices_total"] = int(len(dup))
    D["raw_duplicate_position_vertices"] = [[int(i), [repr(float(c)) for c in V[i]]] for i in dup[:40]]
    D["raw_is_watertight"] = bool(raw.is_watertight)
    D["raw_edges_over_2_faces"] = int((np.unique(np.sort(raw.edges, axis=1), axis=0, return_counts=True)[1] > 2).sum())
    # the body mesh going in, there
    Vb = np.asarray(mesh.vertices) * 1e3
    lo2, hi2 = lo - [1.0, 0.0, 1.0], hi + [1.0, 0.3, 1.0]
    inb2 = np.all((Vb >= lo2) & (Vb <= hi2), axis=1)
    fb = np.where(inb2[mesh.faces].any(1))[0]
    D["body_faces_near"] = len(fb)
    D["body_triangles_near_mm"] = [r6(Vb[mesh.faces[f]]) for f in fb[:60]]
    for yy in (1e-4, 3e-4, 0.05):
        try:
            s = mesh.section(plane_origin=[0.0, yy / 1e3, 0.0], plane_normal=[0.0, 1.0, 0.0])
            segs = [] if s is None else [r6(np.asarray(L) * 1e3) for L in s.discrete]
            near = []
            for L in segs:
                P = np.asarray(L)
                m = (P[:, 0] > lo[0] - 8) & (P[:, 0] < hi[0] + 8) & (P[:, 2] > 14) & (P[:, 2] < 28)
                if m.any():
                    near.append(P[m][:80, [0, 2]].round(4).tolist())
            D[f"body_section_y{yy}_xz_near"] = near
        except Exception as ex:                             # noqa: BLE001
            D[f"body_section_y{yy}"] = repr(ex)
    # the inputs' extents
    box = hp.compute_halo_pocket_box_m(g.landmarks["ref_plane_A_m"], g.d_halo_mm)
    D["pocket_box_mm"] = {k: v * 1e3 for k, v in box.items() if isinstance(v, float)}
    cap = hp.ballast_capsule_mesh_m(g.landmarks["ref_plane_A_m"], g.d_halo_mm, grow_mm=2e-4)
    D["capsule_bounds_mm"] = r6(cap.bounds * 1e3)
    D["cargo_placement"] = (g.landmarks or {}).get("cargo_placement")
    cf = ez.cargo_faces(g)
    if cf is not None:
        D["cargo_faces"] = {"N": r6(cf[0]), "c": r6(cf[1])}
    D["ring_bounds_mm"] = mbounds(ez._ring(g))
    D["loft_bounds_mm"] = mbounds(ez._loft_join(g))
    D["rim_z_mm"] = hs.RIM_Z_MM


def main():
    case, out = sys.argv[1], (CWD0 / sys.argv[2]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    args = run_car_args_of(case, out / "evo")
    R = {"case": case}

    def wrapped(g, mesh):
        import manifold3d as m3
        np.savez_compressed(out / "mesh_in.npz", v=np.asarray(mesh.vertices), f=np.asarray(mesh.faces))
        body0 = m3.Manifold(m3.Mesh(vert_properties=np.asarray(mesh.vertices, np.float32),
                                    tri_verts=np.asarray(mesh.faces, np.uint32)))
        try:
            root(g, body0, mesh, R)
        except Exception:                                   # noqa: BLE001
            R["root_error"] = traceback.format_exc()[-3000:]
        (out / "cut_root.json").write_text(json.dumps(R, indent=1, default=str))
        tries = [(t, e) for t in (2e-7, 5e-7, 1e-7) for e in (2e-4, 3e-4, 1e-4, 1.5e-4, 2.5e-4)]
        tries += [(t, e) for t in (2e-7, 5e-7) for e in (5e-4, 1e-3, 2e-3, 5e-3)]
        V = R.setdefault("variants", {})
        for ystrip in ("2e-4", "0", "clip"):
            for seat in ("clamp5", "floor3", "none"):
                name = f"y{ystrip}_{seat}"
                L = V.setdefault(name, [])
                for tol, e in tries:
                    if seat != "clamp5" and e < 5e-4 and not (seat == "floor3" and e > 3e-4):
                        continue                            # identical to clamp5 there
                    r, _raw, _o = one(g, body0, tol, e, ystrip, seat, measure=(tol == 2e-7))
                    L.append(r)
                    print(f"[cut_root] {name} tol={tol} e={e}: {r['stage']} pieces={r.get('pieces')} "
                          f"comps={r.get('manifold_components')} cargo_missing={r.get('cargo_missing_mm3')} "
                          f"top_missing={r.get('cargo_top_0.1mm_missing_mm3')} vol={r.get('volume_mm3')} "
                          f"small={[(p['faces'], p['volume_mm3'], p['area_mm2'], p['bounds_mm']) for p in r.get('small', [])][:2]} "
                          f"{r.get('error', '')}", flush=True)
                (out / "cut_root.json").write_text(json.dumps(R, indent=1, default=str))
        summ = {n: {} for n in V}
        for n, L in V.items():
            for r in L:
                summ[n][r["stage"]] = summ[n].get(r["stage"], 0) + 1
        R["summary"] = summ
        (out / "cut_root.json").write_text(json.dumps(R, indent=1, default=str))
        print("[cut_root] summary", json.dumps(summ), flush=True)
        print("[cut_root] root", json.dumps({k: v for k, v in R.get("root", {}).items()
                                             if not k.startswith(("raw_vertices", "raw_faces", "body_triangles"))},
                                            default=str)[:12000], flush=True)
        raise SystemExit(0)

    ez.cut_boxes = wrapped
    import run_car
    try:
        run_car.main(args)
    except SystemExit as ex:
        R["exit"] = str(ex.code)
    except Exception:                                       # noqa: BLE001
        R["error"] = traceback.format_exc()[-3000:]
        print(R["error"])
    (out / "cut_root.json").write_text(json.dumps(R, indent=1, default=str))


if __name__ == "__main__":
    main()
