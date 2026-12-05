"""Build one car the way the campaigns do and record what the exact cut did (2026-12-05). GitHub runners only
(.github/workflows/geo_fix_cut.yml).

    python verify/sweep.py layout <team | B000..B011> <out>     make_car.py . <layout> zero (BO / team search build)
    python verify/sweep.py evo <S0001 | L0007 | ...> <out>       verify/genomes/<id>.json, carhybrid.yml's evo case:
                                                                genome.py csg -> make_car.py --genome -> fitback
    python verify/sweep.py org <OS0 | OL1 | ...> <out>           the same from carhybrid/evolve/org/genomes/<id>.json

Writes <out>/sweep.json: refused, the cut's build-report keys, legal, failed checks, car mass, build seconds, peak RSS
of the build, and the written body_half.stl read back (one watertight volume?)."""
from __future__ import annotations

import json
import resource
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable


def run(cmd, log, timeout=3 * 3600):
    t0 = time.time()
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    Path(log).write_text(p.stdout + "\n--- stderr\n" + p.stderr)
    return p.returncode, round(time.time() - t0, 1)


def main():
    kind, cid, out = sys.argv[1], sys.argv[2], Path(sys.argv[3]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    car = out / "car"
    if car.exists():
        shutil.rmtree(car)
    R = {"kind": kind, "id": cid}
    if kind == "layout":
        lay = "team" if cid == "team" else json.dumps(json.loads((ROOT / "verify/bo_1_layouts.json").read_text())[cid])
        R["rc"], R["build_s"] = run([PY, "-W", "ignore", "carhybrid/make_car.py", ".", lay, "zero", str(car)],
                                    out / "make_car.log")
    else:
        src = ROOT / ("verify/genomes" if kind == "evo" else "carhybrid/evolve/org/genomes") / f"{cid}.json"
        gin = out / "genome_in.json"
        rc, s = run([PY, "-W", "ignore", "carhybrid/genome.py", "csg", str(src), str(gin)], out / "csg.log")
        R["csg"] = {"rc": rc, "s": s}
        if rc != 0 or not gin.exists():
            shutil.copy(src, gin)
        R["rc"], R["build_s"] = run([PY, "-W", "ignore", "carhybrid/make_car.py", ".", "--genome", str(gin), str(car)],
                                    out / "make_car.log")
        if (car / "evo/body_half.stl").exists():
            rc, s = run([PY, "-W", "ignore", "carhybrid/genome.py", "fitback", str(gin), str(car / "evo"),
                         str(out / "genome.json")], out / "fitback.log")
            R["fitback"] = {"rc": rc, "s": s}
    R["peak_rss_gb"] = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024 ** 2, 2)
    rec = json.loads((car / "rec.json").read_text()) if (car / "rec.json").exists() else {}
    R["legal"] = rec.get("legal")
    R["failed"] = rec.get("failed")
    R["why"] = str(rec.get("why"))[:600] if rec.get("why") else None
    m = rec.get("mass") or {}
    R["mass"] = {k: v for k, v in m.items() if isinstance(v, (int, float))}
    sp = car / "evo/summary.json"
    S = json.loads(sp.read_text()) if sp.exists() else {}
    R["refused"] = S.get("refused")
    br = (S.get("body") or {}).get("build") or {}
    R["cut"] = {k: v for k, v in br.items() if "cut" in k or "sliver" in k}
    chk = (S.get("legality") or {}).get("checks") or {}
    R["failed_checks"] = {k: {"margin": v.get("margin"), "note": str(v.get("note"))[:300]}
                          for k, v in chk.items() if not v.get("pass")}
    R["checks_of_interest"] = {k: {"pass": v.get("pass"), "margin": v.get("margin"), "note": str(v.get("note"))[:300]}
                               for k, v in chk.items() if k.startswith(("T1.22", "T4.1", "T4.2", "T4.4", "T5.1", "T5.5",
                                                                         "block_body", "machined_min_wall"))}
    R["mass_summary"] = {k: v for k, v in (S.get("mass") or {}).items() if isinstance(v, (int, float))}
    bh = car / "evo/body_half.stl"
    if bh.exists():
        try:
            import trimesh
            b = trimesh.load(str(bh), force="mesh")
            R["body_half_stl"] = {"is_volume": bool(b.is_volume), "watertight": bool(b.is_watertight),
                                  "pieces": len(b.split(only_watertight=False)),
                                  "volume_mm3": round(float(abs(b.volume)) * 1e9, 2),
                                  "degenerate_faces": int((b.area_faces * 1e6 < 1e-10).sum())}
        except Exception as e:                              # noqa: BLE001
            R["body_half_stl"] = repr(e)
    if not rec:
        R["log_tail"] = (out / "make_car.log").read_text()[-2500:]
    (out / "sweep.json").write_text(json.dumps(R, indent=1, default=str))
    print("[sweep]", json.dumps({k: R.get(k) for k in ("kind", "id", "rc", "legal", "refused", "cut", "failed",
                                                        "build_s", "peak_rss_gb", "body_half_stl")}, default=str))
    print("[sweep] mass", json.dumps(R["mass"]))
    print("[sweep] failed_checks", json.dumps(R["failed_checks"])[:4000])


if __name__ == "__main__":
    main()
