"""Parallel against one-core meshing (batch fz_mesh, owner 2026-12-01; DECISIONS Z20, criteria fixed before any result).

    python carhybrid/mesh_parallel_test.py carhybrid/results/fz_mesh [out.json]

Each car (team, OL4; frozen fixtures, frame 0, the 2.12 M production mesh) is meshed and scored 6 times: snappyHexMesh
on one core twice ("serial"), on 4 cores with the fixed geometric split twice ("par4h", hierarchical: the tested
parallel mode) and on 4 cores with scotch twice ("par4s", reported only). The solve is the protocol's in every case
(4 ranks, 1000 iterations), so only the meshing differs. par4h became the tested mode before any GitHub result: in the
local coarse trial (team, 130 k cells) two scotch meshes differed (129,997 / 129,962 cells) while two hierarchical
meshes and two one-core meshes were each identical.

Criteria (fixed 2026-12-01, before any result):
  R  repeatable: the two runs of a mode give the identical mesh (polymesh_sha256). Reported for every mode; the
     verdict needs it for par4h.
  E  equivalent: per car, |mean drag(par4h) - mean drag(serial)| <= that car's frame-to-frame drag SD, and the same for
     lift, from fz_noise (frames 0-3, 2.12 M): team drag 0.742 / lift 6.663 mN, OL4 drag 4.403 / lift 8.580 mN.
  Q  same quality: the same checkMesh verdict in all runs; cells within 1 %; wall-layer coverage within 2 percentage
     points (coverage = face-weighted mean layers reached / target, snappy's final layer table).
Verdict: PASS if R (parallel), E and Q hold on both cars: a parallel mesh is as good a mesh as a one-core one, and
parallel meshing may be adopted (the owner's decision; never mixed with one-core meshes in one comparison, and the
archive bridged by rescoring). R failing alone: usable but adds meshing noise (report how much). E or Q failing: stay
on one core. Also reported: snappyHexMesh wall time per mode (the gain), and the solve-only repeat scatter (serial_a
vs serial_b: the same mesh solved twice).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

FRAME_SD = {"team": {"drag": 0.742, "lift": 6.663}, "OL4": {"drag": 4.403, "lift": 8.580}}   # fz_noise, fixed


def load(root):
    runs = {}
    for d in sorted(Path(root).iterdir()):
        f = d / "result.json"
        if not f.exists() or not d.name.startswith("fz_mesh_"):
            continue
        r = json.loads(f.read_text())
        _, _, car, mode, rep = d.name.split("_")
        runs.setdefault(car, {}).setdefault(mode, {})[rep] = r
    return runs


def compare(ser, par, sd, allr_ref):
    m = lambda R, k: sum(r[k] for r in R.values()) / len(R)
    h = lambda R: {r.get("mesh", {}).get("polymesh_sha256") for r in R.values()}
    g = lambda r, k: r.get("mesh", {}).get(k)
    dd, dl = m(par, "drag_mN") - m(ser, "drag_mN"), m(par, "lift_mN") - m(ser, "lift_mN")
    allr = list(ser.values()) + list(par.values())
    cells, cov = [g(r, "cells") for r in allr], [g(r, "layer_coverage_pct") for r in allr]
    q = {"same_checkmesh_verdict": len({g(r, "mesh_ok") for r in allr}) == 1,
         "cells_within_1pct": None not in cells and (max(cells) - min(cells)) / min(cells) <= 0.01,
         "layer_coverage_within_2pp": None not in cov and max(cov) - min(cov) <= 2.0}
    rep = {"R_identical": len(h(par)) == 1 and None not in h(par), "d_drag_mN": round(dd, 3), "d_lift_mN": round(dl, 3),
           "E": abs(dd) <= sd["drag"] and abs(dl) <= sd["lift"], "Q": all(q.values()), "Q_parts": q,
           "drag_mN": [round(r["drag_mN"], 3) for r in par.values()], "cells": [g(r, "cells") for r in par.values()],
           "layer_coverage_pct": [g(r, "layer_coverage_pct") for r in par.values()],
           "snappy_s": [g(r, "snappy_s") for r in par.values()]}
    rep["pass"] = bool(rep["R_identical"] and rep["E"] and rep["Q"])
    return rep


def judge(runs):
    out, ok_all = {}, True
    for car, modes in runs.items():
        ser = modes.get("serial", {})
        need = [ser, modes.get("par4h", {})]
        if any(len(R) < 2 for R in need) or any("drag_mN" not in r for R in need for r in R.values()):
            out[car] = {"error": "missing runs or scores"}; ok_all = False
            continue
        g = lambda r, k: r.get("mesh", {}).get(k)
        rep = {"serial": {"R_identical": len({g(r, "polymesh_sha256") for r in ser.values()}) == 1,
                          "drag_mN": [round(r["drag_mN"], 3) for r in ser.values()], "cells": [g(r, "cells") for r in ser.values()],
                          "layer_coverage_pct": [g(r, "layer_coverage_pct") for r in ser.values()],
                          "snappy_s": [g(r, "snappy_s") for r in ser.values()],
                          "solve_repeat_drag_mN": round(abs(ser["a"]["drag_mN"] - ser["b"]["drag_mN"]), 3)},
               "frame_sd": FRAME_SD[car]}
        for mode in ("par4h", "par4s"):
            R = modes.get(mode, {})
            if len(R) == 2 and all("drag_mN" in r for r in R.values()):
                rep[mode] = compare(ser, R, FRAME_SD[car], None)
        rep["pass"] = bool(rep.get("par4h", {}).get("pass"))
        ok_all &= rep["pass"]
        out[car] = rep
    return {"cars": out, "verdict": "PASS" if ok_all and len(out) == 2 else "FAIL or incomplete",
            "tested_mode": "par4h (hierarchical, 4 cores); par4s (scotch) reported only",
            "criteria": "DECISIONS Z20 (fixed 2026-12-01 before any GitHub result)"}


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    res = judge(load(sys.argv[1]))
    print(json.dumps(res, indent=1))
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(res, indent=1))
