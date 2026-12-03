"""Does the production score settle with more iterations? (batch fz_long, owner 2026-12-01)

    python carhybrid/long_run.py carhybrid/results/fz_long [out.json]

The audit protocol runs 1000 iterations from a cold start and scores the mean of iterations 200-1000; gate F2 asks
the 100-iteration block means of the last 500 to span <= 0.10 mN (half car). Every production score failed F2
(0.46-13.7 mN). fz_long runs the same cases (same mesh, frame 0) for 2000 (2.12 M) or 4000 (1.24 M) iterations and
keeps the whole force history. Per case this prints, for windows ending every 250 iterations:
  - F2's drag and lift spans over the 500 iterations before that point;
  - the drag trend over that window (mN per 1000 iterations, least squares);
and the shift of the protocol's score (mean 200-1000) against the mean of the last 800 iterations.
Reading: spans that shrink towards 0.10 mN with more iterations mean the 1000-iteration state was still converging
(more iterations fix F2); spans that stay put mean an unsteady flow (an oscillation no iteration count removes).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np


def spans(x, end, n=500, block=100):
    b = np.asarray(x[end - n:end]).reshape(n // block, block).mean(1)
    return float(b.max() - b.min())


def trend(x, end, n=500):
    y = np.asarray(x[end - n:end]); t = np.arange(n)
    return float(np.polyfit(t, y, 1)[0] * 1000)


def case(d):
    h = json.loads((d / "force_history.json").read_text())
    D, L = np.asarray(h["drag_mN"]), np.asarray(h["lift_mN"]) if h.get("lift_mN") else None
    n = len(D)
    rows = []
    for end in range(1000, n + 1, 250):
        rows.append({"to_iteration": end, "F2_drag_span_mN": round(spans(D, end), 3),
                     "F2_lift_span_mN": round(spans(L, end), 3) if L is not None else None,
                     "drag_trend_mN_per_1000": round(trend(D, end), 3), "F2_pass": spans(D, end) <= 0.10})
    out = {"case": d.name, "iterations": n, "windows": rows,
           "score_protocol_mN": round(float(D[200:1000].mean()), 3),
           "mean_last_800_mN": round(float(D[-800:].mean()), 3)}
    out["score_shift_mN"] = round(out["mean_last_800_mN"] - out["score_protocol_mN"], 3)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    res = [case(d) for d in sorted(Path(sys.argv[1]).iterdir()) if (d / "force_history.json").exists()]
    for r in res:
        print(f"\n{r['case']}: {r['iterations']} iterations; score 200-1000 {r['score_protocol_mN']} mN, last 800 "
              f"{r['mean_last_800_mN']} mN (shift {r['score_shift_mN']:+})")
        for w in r["windows"]:
            print(f"  to {w['to_iteration']:5d}: F2 drag span {w['F2_drag_span_mN']:7.3f}  lift span {w['F2_lift_span_mN']}"
                  f"  drag trend {w['drag_trend_mN_per_1000']:+.2f} mN/1000 it  {'PASS' if w['F2_pass'] else ''}")
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(res, indent=1))
