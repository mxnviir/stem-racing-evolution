"""Referee diagnostics for claude/geo-fix-referee (2026-12-05). GitHub runners only; nothing local.

    python verify/referee_diag.py <car dir (make_car's out: rec.json, evo/)> <out json> [<old legality.py>]

On a car make_car.py has built (the search build, --no-joints), measures in detail:
  T8.8: the front wing's points, which part hides each, where they are (y against T8.6.1's centre break and the old
        nose-half-width exemption), and the verdict of this branch's referee and of the old one (<old legality.py>,
        db1ea4c5's) on the same files;
  T5.6: the chamber (rims, depth), where its wall ends (_chamber_exit_x), the body's rearmost point per radial band
        round the bore, and the solids round the cartridge from x0 = shallowest rim + 0.1 (db1ea4c5), from the wall's
        end + 0.1 (this branch) and from the body's back + 0.1 (before db1ea4c5);
  CFD:  when rec.json failed on a floating piece, export_cfd re-run with the pieces it sank / left recorded.
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import math
import os
import sys
import time
import traceback
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CWD0 = Path.cwd()
for p in ("car/build", "search/layout", "car/parts", "car/body"):
    sys.path.insert(0, str(ROOT / p))
os.chdir(ROOT / "car/build")
import paths  # noqa: E402,F401
import trimesh  # noqa: E402
import legality as L  # noqa: E402


def rnd(a, n=2):
    return np.round(np.asarray(a, float), n).tolist()


def t88(asm, solids, R):
    stl = {s["name"]: s["stl"] for s in asm["extra_surfaces"]}
    if "fwing" not in stl:
        return

    def half(n):
        m = trimesh.load(stl[n], force="mesh")
        m.apply_scale(1e3)
        return m
    fw = half("fwing")
    el, rest = L._wing_split(fw)
    wing = trimesh.util.concatenate(el) if el else fw
    ahead = dict(solids)
    ahead.pop("printed_front_assembly", None)
    nose = half("nose") if "nose" in stl else None
    if nose is not None:
        ahead["nose"] = nose
    D = {"n_elements": len(el), "rest_bounds": [rnd(p.bounds) for p in rest], "wing_bounds": rnd(wing.bounds),
         "nose_bounds": rnd(nose.bounds) if nose is not None else None}
    mounts = []
    if el:
        tip = min(L._edge_span_y(e) for e in el)
        mounts = [p for p in rest if not (p.bounds[0, 1] > 0.5 and p.bounds[1, 1] >= tip - 0.5)]
        ce, off, y_hi = L._front_breaks(el, list(ahead.values()) + mounts)
        D.update(centre_end=ce, off_centre=off, y_hi=y_hi)
    nose_y_old = max(float(nose.bounds[1, 1]) if nose is not None else 0.0, L._foam_nose_half_width(asm, solids))
    D["old_exempt_nose_y_plus_0.5"] = nose_y_old + 0.5
    pts = trimesh.sample.sample_surface(wing, 3000, seed=2)[0]
    buried = np.zeros(len(pts), bool)
    for k in ("nose", "machined_body"):
        if k in ahead:
            try:
                buried |= trimesh.proximity.signed_distance(ahead[k], pts) > 0.05
            except Exception:                                   # noqa: BLE001
                pass
    blockers = dict(ahead, **{f"fwing_support{i}": p for i, p in enumerate(mounts)})
    dirs = np.tile([-1.0, 0.0, 0.0], (len(pts), 1))
    by = {}
    anyb = np.zeros(len(pts), bool)
    for k, m in blockers.items():
        b = m.ray.intersects_any(pts + dirs * 1e-3, dirs)
        anyb |= b
        if b.any():
            P = pts[b]
            by[k] = {"n": int(b.sum()), "n_not_buried": int((b & ~buried).sum()),
                     "n_outboard_of_break": int((b & ~buried & (pts[:, 1] > (D.get("centre_end") or -1.0))).sum()),
                     "n_outboard_of_old_nose_y": int((b & (pts[:, 1] > nose_y_old + 0.5)).sum()),
                     "y_pct_0_50_100": rnd(np.percentile(P[:, 1], [0, 50, 100])),
                     "x_range": rnd([P[:, 0].min(), P[:, 0].max()]), "z_range": rnd([P[:, 2].min(), P[:, 2].max()]),
                     "sample": rnd(P[np.argsort(-P[:, 1])][:10])}
    D["blocked_by"] = by
    D["n_pts"] = len(pts)
    D["n_buried"] = int(buried.sum())
    D["n_blocked_all"] = int(anyb.sum())
    D["n_blocked_counted_new"] = int((anyb & ~buried & (pts[:, 1] > (D.get("centre_end") if D.get("centre_end") is not None else -1.0))).sum())
    D["n_counted_new"] = int((~buried & (pts[:, 1] > (D.get("centre_end") if D.get("centre_end") is not None else -1.0))).sum())
    R["T8.8"] = D


def t56(asm, R):
    body = trimesh.load(str(Path(asm["_car"]) / "evo" / "body_half.stl"), force="mesh")
    bm = body.copy()
    bm.apply_scale(1e3)
    ch = L.chamber_measures(bm)
    D = {"chamber": ch, "body_x_max": float(bm.bounds[1, 0])}
    if ch is None:
        R["T5.6"] = D
        return
    D["x_exit_new"] = L._chamber_exit_x(bm, ch)
    r_b, z = ch["diameter_area_mm"] / 2.0, ch["axis_z_mm"]
    bands = {}
    for lo, hi in ((r_b, r_b + 1.5), (r_b + 1.5, r_b + 3.0), (r_b + 3.0, r_b + 6.0), (r_b + 6.0, 40.0)):
        x0, x1 = ch["rim_x_mm"] - 10.0, ch["rim_x_mm"] + 40.0
        tube = trimesh.boolean.difference([L._x_cylinder(hi, x0, x1, z), L._x_cylinder(lo, x0 - 1, x1 + 1, z)],
                                          engine="manifold")
        w = trimesh.boolean.intersection([bm, tube], engine="manifold")
        bands[f"r{lo:.2f}-{hi:.2f}"] = float(w.bounds[1, 0]) if w is not None and not w.is_empty else None
    D["body_x_max_by_radius"] = bands
    stl = {s["name"]: s["stl"] for s in asm["extra_surfaces"]}
    parts = {n: trimesh.load(p, force="mesh") for n, p in stl.items()}
    x_cart_rear = ch["rim_x_mm"] + L.CARTRIDGE_LENGTH_MIN_MM - ch["depth_mm"]
    D["x_cart_rear"] = x_cart_rear
    out = {}
    for name, x0 in (("db1ea4c5_rim_min", ch["rim_x_mm"] + 0.1), ("new_wall_end", D["x_exit_new"] + 0.1),
                     ("pre_db1ea4c5_body_back", max(ch["rim_x_mm"], D["body_x_max"]) + 0.1)):
        if x_cart_rear <= x0:
            out[name] = {"x0": x0, "skipped": "x1 <= x0"}
            continue
        slab = trimesh.creation.box(bounds=[[x0, -150.0, -10.0], [x_cart_rear, 150.0, 150.0]])
        cart = L._x_cylinder(ch["diameter_area_mm"] / 2.0, x0 - 1.0, x_cart_rear + 1.0, z)
        ring = trimesh.boolean.difference([slab, cart], engine="manifold")
        hits = {}
        for n, m in {"body": body, **parts}.items():
            mm_ = m.copy()
            mm_.apply_scale(1e3)
            if not mm_.is_volume:
                hits[n] = "not a volume"
                continue
            i = trimesh.boolean.intersection([mm_, ring], engine="manifold")
            if i is not None and not i.is_empty and abs(i.volume) > 1e-3:
                ps = sorted(i.split(only_watertight=False), key=lambda p: -abs(p.volume))[:4]
                hits[n] = {"v_mm3": round(abs(float(i.volume)), 3),
                           "pieces": [{"v": round(abs(float(p.volume)), 3), "bounds": rnd(p.bounds)} for p in ps]}
        out[name] = {"x0": round(x0, 3), "hits": hits}
    D["round_cartridge"] = out
    R["T5.6"] = D


def cfd_floating(car, R):
    import layout_car as LC
    rec = json.loads((car / "evo" / "layout_car.json").read_text())
    src = inspect.getsource(LC.export_cfd)
    src = src.replace('rep.setdefault("sunk_mm", {})[n] = round(float(gap), 2)',
                      'rep.setdefault("sunk_mm", {})[n] = round(float(gap), 2); '
                      'rep.setdefault("_sunk", []).append([n, list(piece.bounding_box()), list(below.bounding_box())])')
    src = src.replace('rep["floating_mm3"] = round(',
                      'rep["_floating"] = [[round(q.volume(), 2), list(q.bounding_box())] for q in pcs[1:] if q.volume() > 0]\n'
                      '    rep["_pieces"] = {n: [[round(q.volume(), 2), list(q.bounding_box())] for q in parts[n].decompose()] '
                      'for n in ("fwing", "rwing", "tethers") if n in parts}\n'
                      '    rep["floating_mm3"] = round(')
    ns = dict(LC.__dict__)
    exec(compile(src, "export_cfd_diag", "exec"), ns)
    tmp = car / "cfd_diag"
    tmp.mkdir(exist_ok=True)
    for f in ("body_half.stl",):
        (tmp / f).write_bytes((car / "evo" / f).read_bytes())
    (tmp / "parts").mkdir(exist_ok=True)
    for f in (car / "evo" / "parts").iterdir():
        if f.is_file():
            (tmp / "parts" / f.name).write_bytes(f.read_bytes())
    rep = ns["export_cfd"](tmp, rec["decoded"])["cfd"]
    R["cfd"] = {k: v for k, v in rep.items() if k.startswith("_") or k in ("floating_mm3", "sunk_mm", "stalks_mm", "one_piece")}


def main():
    car, out = (CWD0 / sys.argv[1]).resolve(), (CWD0 / sys.argv[2]).resolve()
    old_path = sys.argv[3] if len(sys.argv) > 3 else None
    R = {"car": str(car)}
    t0 = time.time()
    try:
        rec = json.loads((car / "rec.json").read_text())
        R["rec"] = {k: rec.get(k) for k in ("legal", "failed", "why")}
        R["car_g"] = (rec.get("mass") or {}).get("car_g")
    except Exception:                                           # noqa: BLE001
        R["rec_error"] = traceback.format_exc()[-800:]
        rec = {}
    evo = car / "evo"
    if not (evo / "summary.json").exists() or not (evo / "parts" / "assembly.json").exists():
        R["skipped"] = "no summary.json / assembly.json"
        out.write_text(json.dumps(R, indent=1, default=str))
        return
    S = json.loads((evo / "summary.json").read_text())
    c = ((S.get("legality") or {}).get("checks") or {})
    R["checks_new"] = {k: v for k, v in c.items() if k.startswith(("T5.", "T8.6.1", "T8.8", "T9.7"))}
    asm = json.loads((evo / "parts" / "assembly.json").read_text())
    asm["_car"] = str(car)
    for name, fn in (("T8.8", lambda: t88(asm, L.as_drawn_solids(asm, str(evo / "body_half.stl")), R)),
                     ("T5.6", lambda: t56(asm, R))):
        try:
            fn()
        except Exception:                                       # noqa: BLE001
            R[name + "_error"] = traceback.format_exc()[-1500:]
    if old_path:
        try:
            spec = importlib.util.spec_from_file_location("legality_old", old_path)
            LO = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(LO)
            vo = LO._visibility_checks(asm, LO.as_drawn_solids(asm, str(evo / "body_half.stl")))
            R["visibility_old"] = {k: v for k, v in vo.items() if k.startswith(("T8.8", "T9.7", "T8.7", "T9.6"))}
        except Exception:                                       # noqa: BLE001
            R["old_error"] = traceback.format_exc()[-1500:]
    if any("floating" in str(f) for f in (rec.get("failed") or [])):
        try:
            cfd_floating(car, R)
        except Exception:                                       # noqa: BLE001
            R["cfd_error"] = traceback.format_exc()[-1500:]
    R["s"] = round(time.time() - t0)
    out.write_text(json.dumps(R, indent=1, default=str))
    brief = {"legal": R.get("rec", {}).get("legal"), "failed": R.get("rec", {}).get("failed"), "car_g": R.get("car_g"),
             "T8.8_new": (R["checks_new"].get("T8.8_front_wing_seen_from_front") or {}).get("note"),
             "T8.8_old": ((R.get("visibility_old") or {}).get("T8.8_front_wing_seen_from_front") or {}).get("note"),
             "T5.6_new": (R["checks_new"].get("T5.6_cartridge_seen_all_round") or {}).get("note"),
             "T8.8_blocked": {k: (v["n"], v["n_outboard_of_break"]) for k, v in (R.get("T8.8") or {}).get("blocked_by", {}).items()},
             "centre_end": (R.get("T8.8") or {}).get("centre_end"),
             "T5.6_round": {k: (v.get("hits") or v.get("skipped")) and {n: (h["v_mm3"] if isinstance(h, dict) else h)
                                                                      for n, h in (v.get("hits") or {}).items()}
                            for k, v in ((R.get("T5.6") or {}).get("round_cartridge") or {}).items()},
             "x_exit": (R.get("T5.6") or {}).get("x_exit_new"), "body_x_max": (R.get("T5.6") or {}).get("body_x_max"),
             "errors": [k for k in R if k.endswith("_error")]}
    print("[referee_diag]", json.dumps(brief, default=str))


if __name__ == "__main__":
    main()
