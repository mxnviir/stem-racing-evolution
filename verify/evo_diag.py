"""Evolution-side diagnostics (claude/geo-fix-evo, 2026-12-05). GitHub runners only (geo_evo_diag.yml).

    python verify/evo_diag.py viab <out>        genome.viability on the evo_v1 g0 seeds (as asked and after rule CSG)
                                                and the 18 org seeds; new seeds drawn as evo_v1's init draws them
    python verify/evo_diag.py floating <genome> <out>   build a genome (make_car --genome), then export_cfd again with
                                                its whole-car union kept: which part each floating piece is
"""
from __future__ import annotations

import inspect
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "carhybrid"))
import genome as GN  # noqa: E402

GN.builder()


def dump(p, d):
    Path(p).write_text(json.dumps(d, indent=1, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)) + "\n")


def viab(out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    R = {"thresholds": {"NOSE_MIN_MM3": GN.NOSE_MIN_MM3, "NOSE_UTIL_MAX_MPA": GN.NOSE_UTIL_MAX_MPA}}
    src = {}
    ev = Path("/tmp/evo_v1/genomes")
    for p in sorted(ev.glob("*.json")):
        src[f"evo_v1/{p.stem}"] = p
    for p in sorted(Path("/tmp/evo_v1/genome_in").glob("*.json")):
        src[f"evo_v1_csg/{p.stem}"] = p
    for p in sorted((ROOT / "carhybrid/evolve/org/genomes").glob("*.json")):
        src[f"org/{p.stem}"] = p
    rows = {}
    for name, p in src.items():
        g = json.loads(p.read_text())
        t0 = time.time()
        try:
            ok, info = GN.viability(g)
            rows[name] = dict(info, ok=ok, s=round(time.time() - t0, 2), op=g.get("op"))
        except Exception as e:  # noqa: BLE001
            rows[name] = {"error": repr(e), "tb": traceback.format_exc()[-1500:]}
        print(name, json.dumps(rows[name])[:400], flush=True)
        if name.startswith("org/") or name.startswith("evo_v1/"):
            try:
                t0 = time.time()
                gc, _ = GN.rule_csg(g)
                ok, info = GN.viability(gc)
                rows[name + "+csg"] = dict(info, ok=ok, s=round(time.time() - t0, 2))
                print(name + "+csg", json.dumps(rows[name + "+csg"])[:400], flush=True)
            except Exception as e:  # noqa: BLE001
                rows[name + "+csg"] = {"error": repr(e)}
    R["genomes"] = rows
    # new seeds, drawn exactly as evolve.init draws evo_v1's (seed 20261128, 6 per kind)
    import evolve as EV
    rng = np.random.default_rng(20261128)
    seeds = {}
    for kind in ("surfaces", "levelset"):
        for j in range(6):
            gen = EV.GENERATORS[j % len(EV.GENERATORS)]
            t0 = time.time()
            try:
                g = GN.seed(kind, gen, rng)
                sc = g["seed_check"]
                seeds[f"{kind}/{j}/{gen}"] = {"draws": sc.get("draws"), "team_nose": sc.get("team_nose", False),
                                              "viable": sc.get("viable", True), "face_mm2": sc.get("face_mm2"),
                                              "face_util_mpa": sc.get("face_util_mpa"),
                                              "nose_on_face_mm3": sc.get("nose_on_face_mm3"),
                                              "failed_draws": sc.get("failed_draws"), "s": round(time.time() - t0, 1)}
                GN.save(g, out / f"seed_{kind}_{j}_{gen}.json")
            except Exception as e:  # noqa: BLE001
                seeds[f"{kind}/{j}/{gen}"] = {"error": repr(e), "tb": traceback.format_exc()[-1500:]}
            print(kind, j, gen, json.dumps(seeds[f"{kind}/{j}/{gen}"])[:500], flush=True)
    R["new_seeds"] = seeds
    dump(out / "viab.json", R)
    return 0


def floating(genome, out):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    R = {"genome": str(genome)}
    car = out / "car"
    t0 = time.time()
    p = subprocess.run([sys.executable, "-W", "ignore", str(ROOT / "carhybrid/make_car.py"), str(ROOT), "--genome",
                        str(genome), str(car)], capture_output=True, text=True, timeout=3 * 3600)
    R["build"] = {"rc": p.returncode, "s": round(time.time() - t0), "tail": (p.stdout + p.stderr)[-2500:]}
    rec = json.loads((car / "rec.json").read_text()) if (car / "rec.json").exists() else {}
    R["rec"] = {k: rec.get(k) for k in ("legal", "failed", "why", "cfd")}
    dump(out / "floating.json", R)
    evo = car / "evo"
    if not (evo / "parts" / "assembly.json").exists():
        return 0
    import layout_car as LC
    src = inspect.getsource(LC.export_cfd)
    key = "    pcs = sorted(whole.decompose(), key=lambda q: -q.volume())"
    assert key in src, "export_cfd changed"
    src = src.replace(key, "    _DIAG.update(locals())\n" + key)
    ns = dict(LC.__dict__)
    ns["_DIAG"] = {}
    exec(compile(src, LC.__file__, "exec"), ns)
    try:
        rep = ns["export_cfd"](evo, rec["decoded"])
    except Exception as e:  # noqa: BLE001
        R["export_error"] = repr(e)
        rep = None
    L = ns["_DIAG"]
    R["export"] = {k: v for k, v in (rep or {}).get("cfd", {}).items()} if rep else None
    whole = L.get("whole")
    if whole is None:
        dump(out / "floating.json", R)
        return 0
    pcs = sorted(whole.decompose(), key=lambda q: -q.volume())
    named = {"body": L.get("body")}
    for n, m in (L.get("parts") or {}).items():
        for i, q in enumerate(sorted(m.decompose(), key=lambda q: -q.volume())):
            named[f"{n}[{i}]"] = q
    if L.get("sup") is not None:
        for i, q in enumerate(sorted(L["sup"].decompose(), key=lambda q: -q.volume())):
            named[f"supports[{i}]"] = q
    named["cartridge"] = ns["cartridge"](rec["decoded"]["x_front"] + rec["decoded"]["W"] + rec["decoded"]["rear"])
    R["pieces"] = []
    for q in pcs[1:]:
        v = q.volume()
        if v <= 0:
            continue
        bb = q.bounding_box()
        hits = {}
        for n, m in named.items():
            try:
                iv = (q ^ m).volume()
            except Exception:  # noqa: BLE001
                iv = None
            if iv and iv > 1e-3:
                hits[n] = round(iv, 3)
        R["pieces"].append({"mm3": round(v, 3), "bbox_mm": [round(float(b), 2) for b in bb], "made_of": hits})
    R["named_volumes"] = {n: round(m.volume(), 2) for n, m in named.items()}
    dump(out / "floating.json", R)
    print(json.dumps(R["pieces"], indent=1))
    return 0


def fitdiag(genome, out):
    """Build a level-set genome, then look at the centre plane: where the written-back field reads air inside the built
    car, what the half, its mirrored union and the two signed-distance routes say at those points."""
    import trimesh
    sys.path.insert(0, str(ROOT / "verify"))
    import geo_verify as GV
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    R = {"genome": str(genome)}
    car = out / "car"
    p = subprocess.run([sys.executable, "-W", "ignore", str(ROOT / "carhybrid/make_car.py"), str(ROOT), "--genome",
                        str(genome), str(car)], capture_output=True, text=True, timeout=3 * 3600)
    R["build_rc"] = p.returncode
    evo = car / "evo"
    halves = GV.built_halves(evo)
    meshes = list(halves.values())
    m = trimesh.boolean.union(meshes, engine="manifold") if len(meshes) > 1 else meshes[0]
    R["half"] = {"volume": float(m.volume), "watertight": bool(m.is_watertight), "bodies": len(m.split(only_watertight=False))}
    info = {}
    u = GN._mirror_whole(m, info)
    R["mirror"] = info
    import manifold3d as mf
    M = mf.Manifold(mf.Mesh(vert_properties=np.asarray(u.vertices, np.float32), tri_verts=np.asarray(u.faces, np.uint32)))
    R["union_pieces_mm3"] = sorted([round(q.volume(), 2) for q in M.decompose()])
    R["union_split"] = len(u.split(only_watertight=False))
    xs, zs = np.arange(60.0, 141.0, 2.0), np.arange(4.0, 24.0, 1.0)
    X, Z = np.meshgrid(xs, zs, indexing="ij")
    rows = {}
    for y in (0.0, 0.25, 1.0, 2.0, 4.0):
        Q = np.c_[X.ravel(), np.full(X.size, y), Z.ravel()]
        occ = GV.inside_plane(halves, xs, max(y, 0.25), zs).ravel()
        cu = u.contains(Q)
        sd = trimesh.proximity.signed_distance(u, Q)
        Qh = Q.copy(); Qh[:, 1] = np.maximum(Qh[:, 1], 1e-3)
        ch = m.contains(Qh)
        rows[str(y)] = {"n": int(len(Q)), "occupancy_inside": int(occ.sum()), "union_contains": int(cu.sum()),
                        "half_contains": int(ch.sum()), "sd_pos": int((sd > 0).sum()),
                        "occ_but_not_union": int((occ & ~cu).sum()), "occ_but_sd_le0": int((occ & (sd <= 0)).sum()),
                        "half_but_not_union": int((ch & ~cu).sum()),
                        "examples_occ_not_union": [[float(a), float(b), float(c)] for a, b, c in Q[occ & ~cu][:8]]}
        print(y, json.dumps(rows[str(y)])[:600], flush=True)
    R["plane"] = rows
    # the cap: which part of the y = 0 plane the half's cap faces cover (area), and its faces near x 100, z 13
    cap = (np.abs(m.vertices[:, 1]) < 1e-3)[m.faces].all(1)
    R["cap_area_mm2"] = float(m.area_faces[cap].sum())
    sl = m.section(plane_origin=[0, 0.0005, 0], plane_normal=[0, 1, 0])
    R["section_y0.0005"] = None if sl is None else {"area": float(sl.to_planar()[0].area), "polys": len(sl.to_planar()[0].polygons_full)}
    # both write-backs and the verify tool's centre-plane measure on each
    g0 = json.loads(Path(genome).read_text())
    gu = GN.fitback(g0, evo)
    orig = GN._mirror_whole
    GN._mirror_whole = lambda mm, inf: (inf.__setitem__("mirror_error", "forced"), None)[1]
    gf = GN.fitback(g0, evo)
    GN._mirror_whole = orig
    R["fitback_union"], R["fitback_fallback"] = gu["fitback"], gf["fitback"]
    cp = {}
    GV.centre_plane({"union": gu, "fallback": gf}, halves, cp)
    R["centre_plane"] = cp["centre_plane_y0"]
    dump(out / "fitdiag.json", R)
    try:
        GV.fitback_png(out / "fitdiag_union.png", {"fitted": gu}, halves, rec_decoded(car), "union")
        GV.fitback_png(out / "fitdiag_fallback.png", {"fitted": gf}, halves, rec_decoded(car), "fallback")
    except Exception as e:  # noqa: BLE001
        R["png_error"] = repr(e)
    dump(out / "fitdiag.json", R)
    return 0


def rec_decoded(car):
    return json.loads((Path(car) / "rec.json").read_text())["decoded"]


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "fitdiag":
        sys.exit(fitdiag(a[1], a[2]))
    if a[0] == "viab":
        sys.exit(viab(a[1]))
    if a[0] == "floating":
        sys.exit(floating(a[1], a[2]))
    sys.exit(2)
