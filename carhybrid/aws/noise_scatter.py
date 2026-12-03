"""fz_noise frame scatter (docs/AWS_RESULTS.md §4): per car, the frame-to-frame SD, range and SE of a 2-frame mean of
drag, lift and race time, from carhybrid/results/fz_noise/*/{result,rec}.json.

Race time uses the race model of the FROZEN tree (the commit the fixtures were built at, carhybrid/fixtures/manifest.json
frozen_sha), so it matches the code the cars were scored with; it reads search/layout/race.py and car/race/ but does not
change them. Needs jax, numpy, scipy, pandas.

    git worktree add --detach /tmp/frozen 011b7d9
    python carhybrid/aws/noise_scatter.py /tmp/frozen carhybrid/results/fz_noise carhybrid/results/fz_noise/noise_summary.json
"""
import json, sys, glob, os, re, statistics as st, math
frozen, resdir, out = sys.argv[1:4]
sys.path.insert(0, os.path.join(frozen, "search", "layout")); sys.path.insert(0, frozen)
import race as R
rows = {}
models = {}
for d in sorted(glob.glob(os.path.join(resdir, "fz_noise_*"))):
    m = re.match(r"fz_noise_(\w+?)_bg([\d.]+)_k(\d)$", os.path.basename(d))
    if not m: continue
    car, bg, k = m.group(1), m.group(2), int(m.group(3))
    res = json.load(open(d + "/result.json")); rec = json.load(open(d + "/rec.json"))
    D20 = 2 * res["drag_mN"] / 1e3; L20 = 2 * res["lift_mN"] / 1e3   # half car mN -> whole car N (grad.py convention)
    key = (car, bg)
    if key not in models:
        M = R.race_model(rec["decoded"]); mm = rec["mass"]
        base = {"race_mass_g": mm["race_mass_g"], "com_z_mm": mm["com_z_mm"], "com_x_car_mm": mm["com_x_car_mm"]}
        models[key] = (M, base, rec["mass"]["race_mass_g"], rec.get("genome_id"))
    M, base, mass, gid = models[key]
    T = float(M(D20, L20, base)[0])
    rows.setdefault(key, []).append({"k": k, "cells": res.get("cells"), "drag_mN": res["drag_mN"], "lift_mN": res["lift_mN"],
        "drag_block_se_mN": res.get("drag_block_se_mN"), "T_s": T, "converged": res.get("converged"),
        "F2_span_mN": (res.get("steady_drag") or {}).get("span_mN"), "mass_g": mass})
summary = {}
for (car, bg), L in rows.items():
    L.sort(key=lambda r: r["k"]); s = {"car": car, "bg_div": float(bg), "frames": [r["k"] for r in L], "cells": [r["cells"] for r in L],
         "mass_g": L[0]["mass_g"], "per_frame": L}
    for q in ("drag_mN", "lift_mN", "T_s"):
        v = [r[q] for r in L]; sd = st.stdev(v) if len(v) > 1 else float("nan")
        s[q] = {"mean": st.mean(v), "sd": sd, "range": max(v) - min(v), "se_2frame_mean": sd / math.sqrt(2),
                "k1_minus_k0": (v[1] - v[0]) if len(v) > 1 else None}
    s["within_frame_drag_block_se_mN_mean"] = st.mean([r["drag_block_se_mN"] for r in L])
    s["F2_span_mN"] = [r["F2_span_mN"] for r in L]
    summary[f"{car}_bg{bg}"] = s
json.dump(summary, open(out, "w"), indent=1)
print(f"{'car':22s} {'n':>2s} {'drag mean':>9s} {'SD':>6s} {'rng':>6s} {'SE2':>6s} | {'lift mean':>9s} {'SD':>6s} {'rng':>6s} {'SE2':>6s} | {'T mean s':>9s} {'SD ms':>6s} {'rng ms':>6s} {'SE2 ms':>6s} | blkSE  F2 spans")
for k, s in summary.items():
    d, l, t = s["drag_mN"], s["lift_mN"], s["T_s"]
    print(f"{k:22s} {len(s['frames']):2d} {d['mean']:9.2f} {d['sd']:6.2f} {d['range']:6.2f} {d['se_2frame_mean']:6.2f} | {l['mean']:9.2f} {l['sd']:6.2f} {l['range']:6.2f} {l['se_2frame_mean']:6.2f} | "
          f"{t['mean']:9.5f} {1e3*t['sd']:6.3f} {1e3*t['range']:6.3f} {1e3*t['se_2frame_mean']:6.3f} | {s['within_frame_drag_block_se_mN_mean']:.2f}  {[round(x,2) for x in s['F2_span_mN']]}")
