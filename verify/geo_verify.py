"""Geometry-engine verification of 2026-12-05 (docs/VERIFY_2026-12-05.md). Builds and renders a car from every
optimisation path on the merged engine (claude/geo-engine-merged @ 2f6d0288) and measures what the audit fixes
(docs/AUDIT_FIXES_2026-12-05.md) claim. GitHub runners only (.github/workflows/geo_verify.yml): nothing local.

    python verify/geo_verify.py finalist <out>                team car WITH joints (run_car.py --support engine)
    python verify/geo_verify.py search <out> [--twice]         team layout, u = 0, make_car.py (--no-joints)
    python verify/geo_verify.py organic <id> <out> [--twice]   carhybrid/evolve/org/genomes/<id>.json: rule CSG ->
                                                               make_car --genome -> fitback (carhybrid.yml's evo case)
    python verify/geo_verify.py loopdir <out>                  loop.direction on stored gradients + the coarse grid
    python verify/geo_verify.py sheet <data dir> <renders dir> contact sheets of everything rendered

Each command writes <out>/verify.json and its PNGs; errors are recorded there, never hidden.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import repo_paths  # noqa: E402,F401

sys.path.append(str(ROOT / "carhybrid"))        # last: the builder's own modules win any name clash
PY = sys.executable
KEYS = ("T4.1", "T5.5", "T5.6", "T6.1", "machined_min_wall", "fit_printed_parts_clear_of_foam", "P4.printed_min_wall",
        "block_body_inside_official_block", "T3.6", "T7.9", "T7.12", "T7.13", "nose_has_tenon", "mesh_",
        "manufactured_files", "T1.22", "T4.2", "T4.4", "T4.6", "T4.7", "T8.7", "T9.6", "T8.6", "T9.5")


# ------------------------------------------------------------------ small helpers
def _plain(o):
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    return str(o)


def dump(p, d):
    Path(p).write_text(json.dumps(d, indent=1, default=_plain) + "\n")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]


def load_mm(p):
    import trimesh
    m = trimesh.load(str(p), force="mesh")
    if float(np.ptp(m.bounds, axis=0).max()) < 2.0:      # metres (a car is ~260 mm long)
        m.apply_scale(1e3)
    return m


def err(R, where, e=None):
    R.setdefault("errors", []).append(f"{where}: {e!r}\n{traceback.format_exc()[-1500:]}" if e else where)
    print(f"ERROR {where}: {e!r}", flush=True)


def pct(a):
    a = np.asarray(a, float)
    a = a[np.isfinite(a)]
    if not len(a):
        return None
    return {"n": int(len(a)), "median": float(np.median(a)), "p90": float(np.percentile(a, 90)),
            "p99": float(np.percentile(a, 99)), "max": float(a.max()), "mean": float(a.mean())}


def find_key(obj, key, path=""):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == key:
                out.append((f"{path}/{k}", v))
            out += find_key(v, key, f"{path}/{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += find_key(v, key, f"{path}[{i}]")
    return out


def picked(checks):
    return {k: v for k, v in checks.items() if k.startswith(KEYS)}


def thumb(src, dst, box=(1600, 1800)):
    from PIL import Image
    im = Image.open(src)
    im.thumbnail(box)
    im.convert("RGB").save(dst, optimize=True)
    return str(dst)


# ------------------------------------------------------------------ renders
def render_car(evo, out, tag, R):
    """layout_render's 7 views + sections (render.png) and support_render's close-ups (supports.png)."""
    evo, out = Path(evo), Path(out)
    R.setdefault("png", {})
    try:
        import layout_render as LR
        p = LR.render(evo, Path("/tmp") / f"{tag}_render_full.png")
        R["png"]["render"] = thumb(p, out / f"{tag}_render.png")
    except Exception as e:                                         # noqa: BLE001
        err(R, f"render {tag}", e)
    sup = evo / "supports.png"
    if not sup.exists():
        try:
            import support_render
            support_render.render(evo, sup)
        except Exception as e:                                     # noqa: BLE001
            err(R, f"support_render {tag}", e)
    if sup.exists():
        R["png"]["supports"] = thumb(sup, out / f"{tag}_supports.png", (1600, 1600))


VIEWS = None


def _views():
    X, Y, Z = np.eye(3)
    iso = np.array([[0.80, -0.60, 0.0], [0.26, 0.35, 0.90], [-0.54, -0.72, 0.44]])
    iso_r = np.array([[-0.80, -0.60, 0.0], [-0.26, 0.35, 0.90], [0.54, -0.72, 0.44]])
    return [("side", np.array([X, Z, -Y])), ("top", np.array([X, -Y, Z])), ("front", np.array([Y, Z, -X])),
            ("underside", np.array([X, Y, -Z])), ("front three-quarter", iso), ("rear three-quarter (from below)",
                                                                                np.array([iso_r[0], -iso_r[1], -iso_r[2]]))]


def colour_of(name):
    n = name.lower()
    for k, c in (("support", "#d0862f"), ("tether", "#6b8e23"), ("halo", "#c03a2b"), ("nose", "#7f5aa2"),
                 ("wing", "#2b6cb0"), ("wheel", "#2a2a2a"), ("machined", "#9aa7b4"), ("body", "#9aa7b4")):
        if k in n:
            return c
    return "#888888"


def views_png(meshes, png, title, clip=None, n_per_mm2=40):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import layout_render as LR
    old = dict(LR.COLOURS)
    LR.COLOURS.update({k: colour_of(k) for k in meshes})
    try:
        fig, axs = plt.subplots(3, 2, figsize=(18, 15))
        for ax, (name, Rm) in zip(axs.ravel(), _views()):
            img, ext = LR.shaded(meshes, Rm, clip=clip, n_per_mm2=n_per_mm2)
            ax.imshow(img, extent=ext)
            ax.set_title(name, fontsize=11)
            ax.axis("off")
        fig.suptitle(title + "\n" + ", ".join(f"{k} ({colour_of(k)})" for k in meshes), fontsize=10)
        fig.tight_layout()
        fig.savefig(png, dpi=75)
        plt.close(fig)
    finally:
        LR.COLOURS.clear()
        LR.COLOURS.update(old)
    return str(png)


# ------------------------------------------------------------------ comparisons
def car_facts(evo):
    """What a determinism check compares: masses, the rear wing's height and wheel clearance, every check's margin,
    the hashes of the files that were built."""
    evo = Path(evo)
    f = {}
    rec = json.loads((evo.parent / "rec.json").read_text()) if (evo.parent / "rec.json").exists() else {}
    f["legal"], f["failed"] = rec.get("legal"), rec.get("failed")
    f["mass"] = {k: v for k, v in (rec.get("mass") or {}).items() if isinstance(v, (int, float))}
    asm = json.loads((evo / "parts" / "assembly.json").read_text()) if (evo / "parts" / "assembly.json").exists() else {}
    rw = (asm.get("info") or {}).get("rear_wing_engine") or {}
    f["wing_z_chord_mm"] = rw.get("z_chord_mm")
    f["rw_support_wheel_clear"] = [v for _p, v in find_key(asm, "rw_support_wheel_clear")]
    S = json.loads((evo / "summary.json").read_text()) if (evo / "summary.json").exists() else {}
    f["checks"] = {k: v.get("margin") for k, v in ((S.get("legality") or {}).get("checks") or {}).items()}
    f["summary_mass"] = {k: v for k, v in (S.get("mass") or {}).items() if isinstance(v, (int, float))}
    f["hashes"] = {str(p.relative_to(evo)): sha(p) for p in sorted(list(evo.glob("*.stl")) + list(evo.glob("parts/*.stl")))}
    return f


def compare(a, b):
    out = {"legal": [a["legal"], b["legal"]], "failed_equal": a["failed"] == b["failed"]}
    dm = {}
    for src in ("mass", "summary_mass"):
        for k in set(a[src]) & set(b[src]):
            if k.endswith("_g") or k in ("total_g", "competition_mass_g", "manufactured_mass_g"):
                dm[f"{src}.{k}"] = round(abs(a[src][k] - b[src][k]) * 1e3, 6)          # mg
    out["mass_diff_mg"] = dm
    out["mass_diff_mg_max"] = max(dm.values()) if dm else None
    out["com_diff_mm"] = {f"{src}.{k}": abs(a[src][k] - b[src][k]) for src in ("mass", "summary_mass")
                          for k in set(a[src]) & set(b[src]) if "com" in k}
    za, zb = a["wing_z_chord_mm"], b["wing_z_chord_mm"]
    out["wing_z_chord_mm"] = [za, zb]
    out["wing_z_diff_mm"] = abs(za - zb) if za is not None and zb is not None else None
    ca, cb = a["rw_support_wheel_clear"], b["rw_support_wheel_clear"]
    out["rw_support_wheel_clear"] = [ca, cb]
    out["rw_support_wheel_clear_diff_mm"] = (max(abs(x - y) for x, y in zip(ca, cb)) if ca and cb and len(ca) == len(cb)
                                             else None)
    dc = {k: abs(a["checks"][k] - b["checks"][k]) for k in set(a["checks"]) & set(b["checks"])
          if a["checks"][k] is not None and b["checks"][k] is not None}
    out["check_margin_diff_max"] = max(dc.values()) if dc else None
    out["check_margins_that_differ"] = {k: v for k, v in sorted(dc.items(), key=lambda t: -t[1]) if v > 0}
    out["checks_only_in_one"] = sorted(set(a["checks"]) ^ set(b["checks"]))
    out["files_identical"] = {k: a["hashes"].get(k) == b["hashes"].get(k) for k in sorted(set(a["hashes"]) | set(b["hashes"]))}
    out["all_files_identical"] = all(out["files_identical"].values())
    return out


# ------------------------------------------------------------------ builds
def make_car(args, car, R, tag):
    car = Path(car)
    if car.exists():
        shutil.rmtree(car)
    car.mkdir(parents=True)
    t0 = time.time()
    p = subprocess.run([PY, "-W", "ignore", str(ROOT / "carhybrid/make_car.py"), str(ROOT)] + list(args) + [str(car)],
                       capture_output=True, text=True, timeout=3 * 3600)
    (car / "make_car.log").write_text(p.stdout + "\n--- stderr\n" + p.stderr)
    b = {"rc": p.returncode, "build_s": round(time.time() - t0)}
    rec = json.loads((car / "rec.json").read_text()) if (car / "rec.json").exists() else None
    if rec is None:
        b["log_tail"] = (p.stdout + p.stderr)[-2500:]
    else:
        b.update(legal=rec.get("legal"), failed=rec.get("failed"), failed_all=rec.get("failed_all"),
                 why=str(rec.get("why"))[:1500] if rec.get("why") else None, mass=rec.get("mass"),
                 cfd={k: v for k, v in (rec.get("cfd") or {}).items() if not isinstance(v, (list, dict))},
                 support=rec.get("support"))
    S = car / "evo" / "summary.json"
    if S.exists():
        S = json.loads(S.read_text())
        b["summary"] = (S.get("legality") or {}).get("summary")
        b["checks"] = picked((S.get("legality") or {}).get("checks") or {})
        b["body_build"] = {k: v for k, v in ((S.get("body") or {}).get("build") or {}).items()
                           if not isinstance(v, (list, dict))}
        b["field_bodies"] = (S.get("body") or {}).get("field_bodies")
    asm = car / "evo" / "parts" / "assembly.json"
    if asm.exists():
        A = json.loads(asm.read_text())
        info = A.get("info") or {}
        rw = info.get("rear_wing_engine") or {}
        b["rear_wing"] = {k: rw.get(k) for k in ("z_chord_mm", "x_le_mm", "half_span_mm", "chord_mm", "supported",
                                                 "narrowed_for_supports_mm", "moved_forward_for_supports_mm")}
        b["rw_support_wheel_clear"] = [v for _p, v in find_key(A, "rw_support_wheel_clear")]
        b["front_wing"] = {k: v for k, v in (info.get("front_wing_engine") or {}).items() if not isinstance(v, (list, dict))}
    R[tag] = b
    return rec


def finalist(out):
    out = Path(out).resolve()
    evo = out / "evo"
    evo.mkdir(parents=True, exist_ok=True)
    R = {"case": "team_finalist", "what": "team car, run_car.py WITHOUT --no-joints, --support engine"}
    import layout_car as LC
    import layout_genes as LG
    x = LG.x_default()
    d = LG.decode(x, None)
    args = LC.run_car_args(d, evo)
    R["search_args_had_no_joints"] = "--no-joints" in args
    args = [a for a in args if a != "--no-joints"]
    R["support"] = args[args.index("--support") + 1]
    R["cmd"] = " ".join(a if len(a) < 80 else a[:77] + "..." for a in args)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / "car/parts"), os.environ.get("PYTHONPATH", "")]))
    t0 = time.time()
    with open(evo / "run_car.log", "w") as log:
        try:
            p = subprocess.run(args, cwd=LC.P5, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=int(4.3 * 3600))
            rc = p.returncode
        except subprocess.TimeoutExpired:
            rc = "timeout"
    R["build_s"], R["rc"] = round(time.time() - t0), rc
    R["run_car_log_tail"] = (evo / "run_car.log").read_text()[-3000:]
    rec = {"genes": [float(v) for v in x], "layout": {k: d[k] for k in ("W", "rear", "halo_rear", "x_front", "d_halo")},
           "decoded": d, "legal": False}
    try:
        rec = LC.judge(evo, rec, d, rc if rc != "timeout" else 1)
    except Exception as e:                                          # noqa: BLE001
        err(R, "layout_car.judge", e)
    R["legal_layout_car_judge"] = rec.get("legal")
    R["failed"] = rec.get("failed")
    R["rec_mass"] = rec.get("mass")
    sp = evo / "summary.json"
    if not sp.exists():
        err(R, "no summary.json: the finalist build did not finish")
        dump(out / "verify.json", R)
        return 1
    S = json.loads(sp.read_text())
    if "legality" not in S:                     # refused before the referee (run_car.py: uncut body, joints, ...)
        R["refused"] = S.get("refused")
        R["body_build"] = {k: v for k, v in ((S.get("body") or {}).get("build") or {}).items()
                           if not isinstance(v, (list, dict))}
        err(R, f"refused before judging: {(S.get('refused') or {}).get('reason')}")
        render_car(evo, out, "team_finalist", R)
        dump(out / "verify.json", R)
        return 1
    c = S["legality"]["checks"]
    R["summary"] = S["legality"]["summary"]
    R["failed_all"] = S["legality"]["summary"].get("failed")
    R["checks"] = picked(c)
    R["mass"] = S.get("mass")
    man = S.get("manufactured") or {}
    R["manufactured"] = {k: {kk: v.get(kk) for kk in ("file", "g", "max_edge_mm", "faces_under_5deg_pct") if kk in v}
                         for k, v in man.items()}
    files = sorted(p.name for p in (evo / "manufacture").glob("*")) if (evo / "manufacture").exists() else []
    R["manufacture_dir"] = files
    for s in ("printed_support_front", "printed_support_rear"):
        R.setdefault("support_files", {})[s] = {
            "stl_in_manufacture": any(f.startswith(s) and f.endswith(".stl") for f in files),
            "in_summary_manufactured": s in man and "file" in man[s],
            "in_mass_report": None, "judged_by_manufactured_checks": s in man and "file" in man[s]}
    mr_p = evo / "mass_report.json"
    if mr_p.exists():
        mr = json.loads(mr_p.read_text())
        R["mass_report"] = mr
        txt = json.dumps(mr)
        for s in R["support_files"]:
            R["support_files"][s]["in_mass_report"] = s in txt
    else:
        err(R, "no mass_report.json")
    # the referee's notes that name the solids it measured
    R["notes_naming_supports"] = {k: v.get("note") for k, v in c.items() if "support" in str(v.get("note", ""))}
    # independent measures on the files themselves
    try:
        import trimesh
        body = load_mm(man["machined_body"]["file"])
        R["machined_body"] = {"volume_mm3": float(abs(body.volume)), "watertight": bool(body.is_watertight),
                              "pieces": len(body.split(only_watertight=False)), "bounds_mm": body.bounds}
        ov, meshes = {}, {"machined_body": body}
        for k, v in man.items():
            if k == "machined_body" or "file" not in v or not os.path.exists(v["file"]):
                continue
            m = load_mm(v["file"])
            meshes[k] = m
            try:
                i = trimesh.boolean.intersection([body, m], engine="manifold")
                vol = float(abs(i.volume)) if i is not None and not i.is_empty else 0.0
            except Exception as e:                                  # noqa: BLE001
                vol = f"failed: {e!r}"
            ov[k] = {"overlap_with_foam_mm3": vol, "volume_mm3": float(abs(m.volume)), "watertight": bool(m.is_watertight),
                     "pieces": len(m.split(only_watertight=False)), "bounds_mm": m.bounds, "g": v.get("g")}
        R["printed_vs_foam_independent"] = ov
        R["png"] = {}
        R["png"]["manufacture"] = views_png(meshes, out / "team_finalist_manufacture.png",
                                            "team finalist: the manufactured files (manufacture/*.stl)")
        sup = {k: m for k, m in meshes.items() if "support" in k}
        if sup:
            xa = [float(np.mean(m.bounds[:, 0])) for m in sup.values()]
            for k, m in sup.items():
                x0 = float(np.mean(m.bounds[:, 0]))
                ms = {"machined_body": body, k: m}
                R["png"][f"closeup_{k}"] = views_png(
                    ms, out / f"team_finalist_{k}.png", f"team finalist: {k} in its milled pocket (x {x0:.1f} +- 28 mm)",
                    clip=lambda P, x0=x0: np.abs(P[:, 0] - x0) < 28.0, n_per_mm2=120)
            R["support_x_mm"] = xa
    except Exception as e:                                          # noqa: BLE001
        err(R, "manufactured files", e)
    render_car(evo, out, "team_finalist", R)
    dump(out / "verify.json", R)
    return 0


def search(out, twice=False):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    R = {"case": "team_search", "what": "make_car.py . team zero (u = 0, surfaces, --no-joints, --support engine)"}
    make_car(["team", "zero"], out / "car", R, "build")
    render_car(out / "car" / "evo", out, "team_search", R)
    if twice:
        a = car_facts(out / "car" / "evo")
        make_car(["team", "zero"], out / "car2", R, "build2")
        b = car_facts(out / "car2" / "evo")
        R["determinism"] = compare(a, b)
    dump(out / "verify.json", R)
    return 0


def build(name, out, src, twice=False):
    """Any car as the campaigns build it: src = "team" | a JSON list of 12 genes (make_car <layout> zero, as BO) |
    "genome:<path>" (make_car --genome, as an evolution case). Verdict, mass, cut report, renders; twice: determinism."""
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    args = ["--genome", src.split(":", 1)[1]] if src.startswith("genome:") else [src, "zero"]
    R = {"case": name, "what": "make_car.py . " + " ".join(args)}
    make_car(args, out / "car", R, "build")
    render_car(out / "car" / "evo", out, name, R)
    if twice:
        a = car_facts(out / "car" / "evo")
        make_car(args, out / "car2", R, "build2")
        R["determinism"] = compare(a, car_facts(out / "car2" / "evo"))
    dump(out / "verify.json", R)
    return 0


# ------------------------------------------------------------------ fields, fitback, freedom
def field_fn(g):
    import freeform as fr
    ff = fr.Freeform.from_dict(g["body"])
    if g["kind"] == "levelset":
        return lambda X, Y, Z: ff.phi(np.asarray(X, float), np.asarray(Y, float), np.asarray(Z, float))
    return lambda X, Y, Z: fr.field(ff, np.asarray(X, float), np.asarray(Y, float), np.asarray(Z, float),
                                    ff.x_tip_mm, ff.x_rear_mm)


def built_halves(evo):
    evo = Path(evo)
    nose = "parts/nose_bare.stl" if (evo / "parts/nose_bare.stl").exists() else "parts/nose.stl"
    out = {}
    for name, f in (("body", "body_half.stl"), ("nose", nose)):
        if (evo / f).exists():
            out[name] = load_mm(evo / f)
    return out


def strip_cap(m, tol=1e-3):
    import trimesh
    on = np.abs(m.vertices[:, 1]) < tol
    keep = ~on[m.faces].all(1)
    return trimesh.Trimesh(m.vertices.copy(), m.faces[keep].copy(), process=False)


def open_full(halves):
    """Both halves without their y = 0 caps: the car's outer surface for distances (a cap would hide a centre sheet)."""
    import trimesh
    parts = []
    for m in halves.values():
        s = strip_cap(m)
        mir = s.copy()
        mir.vertices[:, 1] *= -1                      # vertex edit: trimesh does not re-wind, so invert() is right
        mir.invert()
        parts += [s, mir]
    return trimesh.util.concatenate(parts)


def occupancy(halves, xs, ys, zs):
    """inside[ix, iy, iz] of the built half meshes (either of them): one ray per (x, y) column cast upward, a point is
    inside where an odd number of the column's crossings lie below it (columns jittered off the mesh's edges)."""
    X2, Y2 = np.meshgrid(np.asarray(xs) + 1.37e-3, np.asarray(ys) + 2.71e-3, indexing="ij")
    O = np.c_[X2.ravel(), Y2.ravel(), np.full(X2.size, float(np.min(zs)) - 20.0)]
    Dv = np.tile([0.0, 0.0, 1.0], (len(O), 1))
    occ = np.zeros((len(O), len(zs)), bool)
    zs = np.asarray(zs, float)
    for m in halves.values():
        for i0 in range(0, len(O), 4000):
            loc, ri, _ = m.ray.intersects_location(O[i0:i0 + 4000], Dv[i0:i0 + 4000], multiple_hits=True)
            if not len(loc):
                continue
            for r in np.unique(ri):
                zh = np.unique(np.round(np.sort(loc[ri == r, 2]), 5))
                occ[i0 + r] |= (np.searchsorted(zh, zs) % 2) == 1
    return occ.reshape(len(xs), len(ys), len(zs))


def inside_plane(halves, xs, y, zs):
    """inside[ix, iz] on the plane at y (> 0)."""
    return occupancy(halves, xs, [y], zs)[:, 0, :]


def mc_surface(fn, lo, hi, h=0.5):
    """The zero surface of a field over a box (mm), by marching cubes."""
    import trimesh
    from skimage import measure
    xs, ys, zs = (np.arange(lo[a], hi[a] + h, h) for a in range(3))
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    F = fn(X, Y, Z).reshape(X.shape)
    if not (F.min() < 0 < F.max()):
        return None, F, (xs, ys, zs)
    v, f, _n, _ = measure.marching_cubes(F, 0.0, spacing=(h, h, h))
    v += np.array([xs[0], ys[0], zs[0]])
    return trimesh.Trimesh(v, f, process=False), F, (xs, ys, zs)


def closest_dist(mesh, P, chunk=4000):
    import trimesh
    return np.concatenate([trimesh.proximity.closest_point(mesh, P[i:i + chunk])[1] for i in range(0, len(P), chunk)])


def regions(d):
    xf, W = float(d["x_front"]), float(d["W"])
    ra = xf - 16.0
    return [("nose (ahead of Ref A)", -1e9, ra), ("front axle +-15", xf - 15, xf + 15), ("Ref A..front axle", ra, xf - 15),
            ("between axles", xf + 15, xf + W - 15), ("rear axle +-15", xf + W - 15, xf + W + 15),
            ("tail (behind rear axle)", xf + W + 15, 1e9)]


def fitback_error(genomes, halves, d, R, h=0.5, n=24000):
    """Round-trip error of each genome (seed as asked, after rule CSG, written back) against the BUILT car:
    (1) |phi| at points sampled on the built surface (DECISIONS Q4's measure); (2) geometric distances both ways
    between the built surface and the genome's own zero surface (marching cubes at h)."""
    import trimesh
    surf = open_full(halves)
    pts, fi = trimesh.sample.sample_surface(surf, n, seed=0)
    nrm = surf.face_normals[fi]
    lo = surf.bounds[0] - 3.0
    hi = surf.bounds[1] + 3.0
    lo[1] = -1.0
    reg = regions(d)
    res = {}
    for name, g in genomes.items():
        if g is None:
            continue
        fn = field_fn(g)
        r = {}
        phi = fn(pts[:, 0], pts[:, 1], pts[:, 2])
        a = np.abs(phi)
        r["abs_phi_on_built_mm"] = pct(a)
        try:
            mc, _F, _ax = mc_surface(fn, lo, hi, h)
            if mc is None:
                r["mc"] = "field has no zero surface in the box"
            else:
                fwd = closest_dist(mc, pts)                     # built -> genome surface
                q = mc.vertices[np.random.default_rng(1).choice(len(mc.vertices), min(n, len(mc.vertices)), replace=False)]
                bwd = closest_dist(surf, q)                     # genome surface -> built
                r["built_to_genome_mm"] = pct(fwd)
                r["genome_to_built_mm"] = pct(bwd)
                sheet = (np.abs(q[:, 1]) < 0.5) & (bwd > 0.5)
                r["genome_surface_points_on_centre_plane_inside_car"] = int(sheet.sum())
                r["genome_surface_points_sampled"] = int(len(q))
                by = {}
                for lab, x0, x1 in reg:
                    sel = (pts[:, 0] >= x0) & (pts[:, 0] < x1)
                    if sel.sum() > 20:
                        by[lab] = {"abs_phi": pct(a[sel]), "dist": pct(fwd[sel])}
                for lab, sel in (("top (nz > 0.7)", nrm[:, 2] > 0.7), ("bottom (nz < -0.7)", nrm[:, 2] < -0.7),
                                 ("side", np.abs(nrm[:, 2]) <= 0.7)):
                    if sel.sum() > 20:
                        by[lab] = {"abs_phi": pct(a[sel]), "dist": pct(fwd[sel])}
                r["by_region"] = by
                worst = np.argsort(-fwd)[:12]
                r["worst_built_points_mm"] = [[*np.round(pts[i], 1).tolist(), round(float(fwd[i]), 2)] for i in worst]
        except Exception as e:                                       # noqa: BLE001
            err(R, f"fitback_error {name} marching cubes", e)
        res[name] = r
    R["fitback_error"] = res
    return res


def centre_plane(genomes, halves, R, step=0.5):
    """F07: on the centre plane (y = 0), inside the built car's solid by >= 1 mm, the written-back field must be
    negative (solid). Also the same points at y = 2 mm as a control."""
    surf = open_full(halves)
    b = surf.bounds
    xs = np.arange(b[0, 0], b[1, 0], step)
    zs = np.arange(max(b[0, 2], 0.0), b[1, 2], step)
    X, Z = np.meshgrid(xs, zs, indexing="ij")
    P = np.c_[X.ravel(), np.full(X.size, 0.25), Z.ravel()]
    ins = inside_plane(halves, xs, 0.25, zs).ravel()
    P0 = P[ins].copy()
    P0[:, 1] = 0.0
    depth = closest_dist(surf, P0) if len(P0) else np.zeros(0)
    deep = depth >= 1.0
    out = {"interior_points_y0": int(ins.sum()), "deep_points_y0 (>= 1 mm inside)": int(deep.sum())}
    Q = P0[deep]
    for name, g in genomes.items():
        if g is None or not len(Q):
            continue
        fn = field_fn(g)
        p0 = fn(Q[:, 0], np.zeros(len(Q)), Q[:, 2])
        p2 = fn(Q[:, 0], np.full(len(Q), 2.0), Q[:, 2])
        out[name] = {"phi_y0": pct(p0), "frac_phi_y0_ge_0": float(np.mean(p0 >= 0)), "n_phi_y0_ge_0": int((p0 >= 0).sum()),
                     "phi_y2": pct(p2), "frac_phi_y2_ge_0": float(np.mean(p2 >= 0)),
                     "where_phi_y0_ge_0_x_range": [float(Q[p0 >= 0, 0].min()), float(Q[p0 >= 0, 0].max())] if (p0 >= 0).any() else None}
    R["centre_plane_y0"] = out
    return out, (xs, zs, ins.reshape(X.shape))


def fitback_union_diag(halves, R):
    """Replays genome.fitback's level-set mirror (carhybrid/genome.py:643-664) and the variant without invert()."""
    import trimesh
    ms = list(halves.values())
    out = {}
    try:
        if len(ms) > 1:
            try:
                m = trimesh.boolean.union(ms, engine="manifold")
                if m is None or m.is_empty:
                    m = trimesh.util.concatenate(ms)
                    out["body_nose_union"] = "empty -> concatenated"
                else:
                    out["body_nose_union"] = "ok"
            except Exception as e:                                   # noqa: BLE001
                m = trimesh.util.concatenate(ms)
                out["body_nose_union"] = f"raised {e!r} -> concatenated"
        else:
            m = ms[0]
        out["m_volume_mm3"] = float(m.volume)
        for variant, do_invert in (("as_in_fitback (apply_scale + invert)", True), ("apply_scale only", False)):
            ml = m.copy()
            ml.apply_scale([1.0, -1.0, 1.0])
            v_scaled = float(ml.volume)
            if do_invert:
                ml.invert()
            r = {"mirror_volume_after_apply_scale_mm3": v_scaled, "mirror_volume_used_mm3": float(ml.volume)}
            try:
                mf = trimesh.boolean.union([m, ml], engine="manifold")
                if mf is None or mf.is_empty:
                    r["union"] = "empty -> fitback falls back to the capped half (m_full = m)"
                    r["m_full_volume_mm3"] = float(m.volume)
                else:
                    r["union"] = "ok"
                    r["m_full_volume_mm3"] = float(mf.volume)
            except Exception as e:                                   # noqa: BLE001
                r["union"] = f"raised {e!r} -> fitback falls back to the capped half (m_full = m)"
                r["m_full_volume_mm3"] = float(m.volume)
            r["m_full_over_m"] = r["m_full_volume_mm3"] / out["m_volume_mm3"]
            out[variant] = r
        import trimesh as _t
        out["trimesh_version"] = _t.__version__
    except Exception as e:                                           # noqa: BLE001
        err(R, "fitback_union_diag", e)
    R["fitback_mirror_union"] = out
    return out


def freedom(genomes, halves, d, R, h=1.0):
    """Organic freedom: what each stage added. Voxels (h mm, right half) inside the built car vs inside the genome
    given to the build (after rule CSG), and rule CSG vs the seed. Large, box-like components of 'added' solid would be
    forced bricks (F01: T4.6 / T4.7 room, under-halo block, axle bars)."""
    from scipy import ndimage
    surf = open_full(halves)
    b = surf.bounds
    xs = np.arange(np.floor(b[0, 0]) + h / 2, b[1, 0], h)
    ys = np.arange(h / 2, b[1, 1], h)
    zs = np.arange(max(np.floor(b[0, 2]), 0.0) + h / 2, b[1, 2], h)
    X, Y, Z = np.meshgrid(xs, ys, zs, indexing="ij")
    built = occupancy(halves, xs, ys, zs)
    occ = {"built": built}
    for name in ("seed", "csg_input"):
        if genomes.get(name) is not None:
            occ[name] = (field_fn(genomes[name])(X, Y, Z).reshape(X.shape) < 0)
    cell = h ** 3 * 2.0                                              # both halves
    out = {"grid_mm": h, "built_volume_mm3": float(built.sum() * cell)}

    def comps(mask, label):
        lab, n = ndimage.label(mask)
        if n == 0:
            return {"total_mm3": 0.0, "components": []}
        sizes = ndimage.sum(mask, lab, index=np.arange(1, n + 1))
        order = np.argsort(-sizes)[:6]
        sl = ndimage.find_objects(lab)
        cs = []
        for i in order:
            s = sl[i]
            nb = (s[0].stop - s[0].start) * (s[1].stop - s[1].start) * (s[2].stop - s[2].start)
            cs.append({"mm3": float(sizes[i] * cell),
                       "x_mm": [float(xs[s[0].start] - h / 2), float(xs[s[0].stop - 1] + h / 2)],
                       "y_mm (right half)": [float(ys[s[1].start] - h / 2), float(ys[s[1].stop - 1] + h / 2)],
                       "z_mm": [float(zs[s[2].start] - h / 2), float(zs[s[2].stop - 1] + h / 2)],
                       "fill_of_bbox": float(sizes[i] / nb)})
        return {"total_mm3": float(mask.sum() * cell), "n_components": int(n), "components": cs}

    if "csg_input" in occ:
        out["builder_added (built, not in the CSG genome)"] = comps(built & ~occ["csg_input"], "added")
        out["builder_removed (CSG genome, not built)"] = comps(occ["csg_input"] & ~built, "removed")
    if "seed" in occ and "csg_input" in occ:
        out["rule_csg_added (CSG genome, not in the seed)"] = comps(occ["csg_input"] & ~occ["seed"], "csg+")
        out["rule_csg_removed (seed, not in the CSG genome)"] = comps(occ["seed"] & ~occ["csg_input"], "csg-")
    # the regions F01 says are no longer forced: between Ref A and the halo pocket's front, and under the pocket
    try:
        import halo_pocket as hp
        ra = float(d["x_front"]) - 16.0
        pk = hp.compute_halo_pocket_box_m(ra / 1e3, float(d["d_halo"]))
        x0, x1 = pk["x_min_m"] * 1e3, pk["x_max_m"] * 1e3
        zone = {"Ref A .. halo pocket front (old T4.6/T4.7 marking room)": (X >= ra) & (X < x0),
                "under the halo pocket, z 13..20.5 (old under-halo block, below F01's 3.5 mm floor)":
                    (X >= x0) & (X <= x1) & (Y <= 11.0) & (Z >= 13.0) & (Z < 20.5)}
        if "csg_input" in occ:
            add = built & ~occ["csg_input"]
            out["old_brick_zones"] = {k: {"built_mm3": float((built & z).sum() * cell),
                                          "builder_added_mm3": float((add & z).sum() * cell),
                                          "asked_mm3": float((occ["csg_input"] & z).sum() * cell)} for k, z in zone.items()}
        # the ballast container (App. ix: 6.35 mm deep below the 24 mm floor, i.e. down to z 17.65): foam under it?
        bc = (X >= x0) & (X <= x1) & (Y <= 6.35) & (Z >= 14.0) & (Z < 17.65)
        col = (X >= x0) & (X <= x1) & (Y <= 6.35)
        lowest = np.where(built & col, Z, np.inf).min(axis=2)
        lowest = lowest[np.isfinite(lowest)]
        out["under_ballast_container"] = {"foam_mm3_z14_17.65": float((built & bc).sum() * cell),
                                          "body_bottom_under_pocket_z_mm": pct(lowest - h / 2) if len(lowest) else None,
                                          "pocket_x_mm": [x0, x1]}
    except Exception as e:                                           # noqa: BLE001
        err(R, "freedom zones", e)
    R["freedom"] = out
    return out, (xs, ys, zs, occ)


def fitback_png(png, genomes, halves, d, title, cp=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    surf = open_full(halves)
    b = surf.bounds
    h = 0.5
    xs = np.arange(b[0, 0] - 2, b[1, 0] + 2, h)
    zs = np.arange(-1.0, b[1, 2] + 3, h)
    X, Z = np.meshgrid(xs, zs, indexing="ij")
    fig, axs = plt.subplots(3, 1, figsize=(18, 16))
    cols = {"seed": ("tab:green", "--"), "csg_input": ("tab:blue", ":"), "fitted": ("tab:red", "-")}
    ins = inside_plane(halves, xs, 0.25, zs)
    for ax, yv in ((axs[0], 0.0), (axs[1], 8.0)):
        insq = ins if yv == 0.0 else inside_plane(halves, xs, yv, zs)
        ax.imshow(insq.T, origin="lower", extent=(xs[0], xs[-1], zs[0], zs[-1]), cmap="Greys", alpha=0.35, aspect="equal")
        for name, g in genomes.items():
            if g is None:
                continue
            F = field_fn(g)(X, np.full(X.shape, yv), Z).reshape(X.shape)
            c, ls = cols.get(name, ("k", "-"))
            ax.contour(xs, zs, F.T, levels=[0.0], colors=[c], linestyles=[ls], linewidths=1.0)
            ax.plot([], [], color=c, ls=ls, label=f"{name}: phi = 0")
        ax.set_title(f"section y = {yv} mm: built car grey; genome zero lines", fontsize=10)
        ax.legend(fontsize=8, loc="upper right")
    g = genomes.get("fitted")
    if g is not None:
        F = field_fn(g)(X, np.zeros(X.shape), Z).reshape(X.shape)
        Fm = np.where(ins, F, np.nan)
        im = axs[2].imshow(Fm.T, origin="lower", extent=(xs[0], xs[-1], zs[0], zs[-1]), cmap="coolwarm", vmin=-3, vmax=3,
                           aspect="equal")
        pos = ins & (F >= 0)
        if pos.any():
            ii, kk = np.nonzero(pos)
            axs[2].scatter(xs[ii], zs[kk], s=2, c="k", label=f"phi >= 0 inside the built car ({int(pos.sum())} px)")
            axs[2].legend(fontsize=8)
        fig.colorbar(im, ax=axs[2], fraction=0.02, label="fitted phi at y = 0 (mm; < 0 solid)")
        axs[2].set_title("written-back field ON the centre plane, inside the built car (F07: must be < 0)", fontsize=10)
    fig.suptitle(title, fontsize=12)
    fig.tight_layout()
    fig.savefig(png, dpi=70)
    plt.close(fig)
    return str(png)


def organic(gid, out, twice=False):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    src = ROOT / "carhybrid/evolve/org/genomes" / f"{gid}.json"
    R = {"case": gid, "what": "rule CSG -> make_car.py --genome (--no-joints) -> genome.py fitback (carhybrid.yml evo)"}
    g_seed = json.loads(src.read_text())
    R["kind"] = g_seed["kind"]
    gin = out / "genome_in.json"
    p = subprocess.run([PY, "-W", "ignore", str(ROOT / "carhybrid/genome.py"), "csg", str(src), str(gin)],
                       capture_output=True, text=True, timeout=3600)
    R["csg"] = {"rc": p.returncode, "out": (p.stdout + p.stderr)[-1500:]}
    if p.returncode != 0 or not gin.exists():
        shutil.copy(src, gin)
    car = out / "car"
    make_car(["--genome", str(gin)], car, R, "build")
    evo = car / "evo"
    gfit = out / "genome.json"
    if (evo / "body_half.stl").exists():
        t0 = time.time()
        p = subprocess.run([PY, "-W", "ignore", str(ROOT / "carhybrid/genome.py"), "fitback", str(gin), str(evo), str(gfit)],
                           capture_output=True, text=True, timeout=3600)
        R["fitback"] = {"rc": p.returncode, "s": round(time.time() - t0), "out": (p.stdout + p.stderr)[-1500:]}
    genomes = {"seed": g_seed, "csg_input": json.loads(gin.read_text()),
               "fitted": json.loads(gfit.read_text()) if gfit.exists() else None}
    rec = json.loads((car / "rec.json").read_text()) if (car / "rec.json").exists() else {}
    d = rec.get("decoded")
    if d is None:
        import layout_genes as LG
        d = LG.decode(np.asarray(g_seed["genes"], float), g_seed.get("shape") or None)
    if (evo / "body_half.stl").exists():
        halves = built_halves(evo)
        R["built_halves"] = {k: {"volume_mm3": float(m.volume), "watertight": bool(m.is_watertight),
                                 "pieces": len(m.split(only_watertight=False))} for k, m in halves.items()}
        for step, fnc in (("fitback_union", lambda: fitback_union_diag(halves, R)),
                          ("fitback_error", lambda: fitback_error(genomes, halves, d, R)),
                          ("centre_plane", lambda: centre_plane(genomes, halves, R)),
                          ("freedom", lambda: freedom(genomes, halves, d, R)),
                          ("fitback_png", lambda: R.setdefault("png", {}).__setitem__(
                              "fitback", fitback_png(out / f"{gid}_fitback.png", genomes, halves, d,
                                                     f"{gid} ({g_seed['kind']}): seed, rule-CSG genome, written-back genome vs the built car")))):
            try:
                t0 = time.time()
                fnc()
                R.setdefault("timing_s", {})[step] = round(time.time() - t0)
            except Exception as e:                                   # noqa: BLE001
                err(R, step, e)
            dump(out / "verify.json", R)
    render_car(evo, out, gid, R)
    if twice:
        try:
            a = car_facts(evo)
            make_car(["--genome", str(gin)], out / "car2", R, "build2")
            R["determinism"] = compare(a, car_facts(out / "car2" / "evo"))
        except Exception as e:                                       # noqa: BLE001
            err(R, "determinism", e)
    dump(out / "verify.json", R)
    return 0


# ------------------------------------------------------------------ the loop's direction (D01)
def old_direction(g, M, area, x, lam=1e-3):
    """carhybrid/loop.py direction() before D01 (git show fc95c380^:carhybrid/loop.py), without faces/fixed."""
    n = len(g)
    free = np.ones(n, bool)
    reg = lam * max(float(np.mean(np.diag(M)[free])), 1e-12)
    for _ in range(n + 1):
        d = np.zeros(n)
        Mf = M[np.ix_(free, free)] + reg * np.eye(int(free.sum()))
        d[free] = -np.linalg.solve(Mf, g[free])
        out = free & (((x >= 1 - 1e-9) & (d > 0)) | ((x <= -1 + 1e-9) & (d < 0)))
        if not out.any():
            break
        free &= ~out
    q = float(d @ M @ d)
    return d / np.sqrt(q / area)


def step_stats(g, M, area, x, d, r):
    out = {"peak_abs_d": float(np.abs(d).max()), "rms_mm_per_unit_a_r": float(np.sqrt(d @ M @ d / area)),
           "predicted_dT_per_unit_ms": float(g @ d) * 1e3, "n_numbers": int(len(d)),
           "n_zero_metric": int((np.diag(M) <= 1e-9 * float(np.mean(np.diag(M)))).sum()),
           "n_moved": int((np.abs(d) > 0).sum())}
    for tag, a in (("a05", 0.5), ("a1", 1.0), ("a2", 2.0)):
        xc = np.clip(x + a * r * d, -1.0, 1.0)
        s = xc - x
        sat = int((np.abs(x + a * r * d) > 1.0 + 1e-12).sum())
        rms = float(np.sqrt(s @ M @ s / area))
        dd = float(np.sqrt(d @ M @ d))
        cos = float(s @ M @ d / (np.sqrt(s @ M @ s) * dd + 1e-300))
        out[tag] = {"saturated": sat, "at_box_face": int((np.abs(xc) >= 1 - 1e-9).sum()), "rms_motion_mm": rms,
                    "nominal_a_r_mm": a * r, "cos_metric_step_vs_direction": cos,
                    "predicted_dT_ms": float(g @ s) * 1e3}
    return out


def loopdir(out):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    import loop as LP
    R = {"case": "loop_direction", "what": "carhybrid/loop.py direction() (D01) on stored gradients, r = 0.5 mm, x = 0"}
    r = 0.5
    for gj in sorted((ROOT / "carhybrid/results").glob("*/*/grad.json")):
        D = gj.parent
        try:
            g = json.loads(gj.read_text())
            mf = D / (g.get("metric_file") or "grad_metric.npz")
            if not mf.exists() or mf.stat().st_size > 60e6:       # dense level-set metrics would not fit in memory
                continue
            Z = np.load(mf)
            M, area = np.asarray(Z["M"], float), float(Z["area_mm2"])
            dT = np.asarray(g["dT_du_s"], float)
            if len(dT) != M.shape[0]:
                continue
            x = np.zeros(len(dT))
            fa = json.loads((D / "fine_adjoint.json").read_text()) if (D / "fine_adjoint.json").exists() else {}
            row = {"grid": g.get("grid"), "n": len(dT), "gates": {k: fa.get(k) for k in ("F1_pass", "F2_pass", "F3_pass")}}
            d_new = LP.direction(dT, M, area, x, max_inf=1.0 / (0.5 * r))
            d_old = old_direction(dT, M, area, x)
            row["new (D01)"] = step_stats(dT, M, area, x, d_new, r) if d_new is not None else None
            row["old (before D01)"] = step_stats(dT, M, area, x, d_old, r)
            if d_new is not None:
                row["cos_metric_new_vs_old"] = float(d_new @ M @ d_old / np.sqrt((d_new @ M @ d_new) * (d_old @ M @ d_old)))
                row["descent_new"] = bool(dT @ d_new < 0)
            R[str(D.relative_to(ROOT))] = row
        except Exception as e:                                       # noqa: BLE001
            err(R, f"loopdir {gj}", e)
    # the coarse arm's own grid (team, 5,2,3,4: 45 numbers, 6 mm per unit): its metric from the field, random g
    try:
        A = {"arm": "verify_coarse", "layout": "team", "grid": "5,2,3,4", "n": 45, "u": [0.0] * 45}
        mp = LP.body_metric_now(A, str(ROOT))
        Z = np.load(ROOT / mp)
        M, area = np.asarray(Z["M"], float), float(Z["area_mm2"])
        rng = np.random.default_rng(20261205)
        rows = []
        for i in range(20):
            gr = rng.standard_normal(45) * 1e-4
            d = LP.direction(gr, M, area, np.zeros(45), max_inf=1.0 / (0.5 * r))
            rows.append(step_stats(gr, M, area, np.zeros(45), d, r))
        R["coarse_5_2_3_4_team_random_g"] = {
            "area_mm2": area, "metric_diag": pct(np.diag(M)), "n_zero_metric": rows[0]["n_zero_metric"],
            "peak_abs_d": pct([q["peak_abs_d"] for q in rows]),
            "saturated_a05": pct([q["a05"]["saturated"] for q in rows]), "saturated_a1": pct([q["a1"]["saturated"] for q in rows]),
            "saturated_a2": pct([q["a2"]["saturated"] for q in rows]),
            "rms_a05_mm": pct([q["a05"]["rms_motion_mm"] for q in rows])}
        # what 1 unit of each number moves (mm RMS over the surface): the box's reach on this grid
        R["coarse_5_2_3_4_team_mm_rms_per_unit"] = pct(np.sqrt(np.clip(np.diag(M), 0, None) / area))
    except Exception as e:                                           # noqa: BLE001
        err(R, "coarse grid metric", e)
    dump(out / "verify.json", R)
    return 0


# ------------------------------------------------------------------ contact sheets
def sheet(data, renders):
    from PIL import Image, ImageDraw
    data, renders = Path(data), Path(renders)
    pngs = sorted(p for p in renders.glob("*.png") if not p.name.startswith("contact_sheet"))
    cars = sorted({p.name.split("_render")[0] for p in pngs if "_render" in p.name})
    tiles = []
    for c in cars:
        im = Image.open(renders / f"{c}_render.png").convert("RGB")
        im.thumbnail((700, 800))
        canvas = Image.new("RGB", (720, 840), "white")
        canvas.paste(im, (10, 34))
        v = {}
        vj = data / c / "verify.json"
        if vj.exists():
            v = json.loads(vj.read_text())
        b = v.get("build") or {}
        legal = b.get("legal", v.get("legal_layout_car_judge"))
        fails = b.get("failed", v.get("failed")) or []
        ImageDraw.Draw(canvas).text((10, 8), f"{c}: legal={legal} failed={len(fails)} {', '.join(map(str, fails))[:90]}",
                                    fill="black")
        tiles.append(canvas)
    if tiles:
        cols = 3
        rows = (len(tiles) + cols - 1) // cols
        S = Image.new("RGB", (cols * 720, rows * 840), "white")
        for i, t in enumerate(tiles):
            S.paste(t, ((i % cols) * 720, (i // cols) * 840))
        S.save(renders / "contact_sheet.png", optimize=True)
    # per car: every picture of that car side by side
    for c in sorted(set(cars) | {"team_finalist"}):
        mine = [p for p in pngs if p.name.startswith(c + "_")]
        if len(mine) < 2:
            continue
        ims = []
        for p in mine:
            im = Image.open(p).convert("RGB")
            im.thumbnail((900, 1000))
            ims.append(im)
        W = sum(i.width for i in ims) + 10 * (len(ims) + 1)
        H = max(i.height for i in ims) + 40
        S = Image.new("RGB", (W, H), "white")
        x = 10
        for p, i in zip(mine, ims):
            S.paste(i, (x, 30))
            ImageDraw.Draw(S).text((x, 8), p.name, fill="black")
            x += i.width + 10
        S.save(renders / f"contact_sheet_{c}.png", optimize=True)
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[0] if a else ""
    tw = "--twice" in a
    a = [v for v in a if v != "--twice"]
    if cmd == "finalist":
        sys.exit(finalist(a[1]))
    if cmd == "search":
        sys.exit(search(a[1], tw))
    if cmd == "organic":
        sys.exit(organic(a[1], a[2], tw))
    if cmd == "build":
        sys.exit(build(a[1], a[2], a[3], tw))
    if cmd == "loopdir":
        sys.exit(loopdir(a[1]))
    if cmd == "sheet":
        sys.exit(sheet(a[1], a[2]))
    print(__doc__)
    sys.exit(2)
