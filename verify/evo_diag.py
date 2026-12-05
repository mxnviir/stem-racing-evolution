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


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "viab":
        sys.exit(viab(a[1]))
    if a[0] == "floating":
        sys.exit(floating(a[1], a[2]))
    sys.exit(2)
