"""The hosted runner's adjoint state (fine_adjoint case "state": "coarse"; DECISIONS §6h, LOOP.md "Grad backends").

    python carhybrid/coarse_state.py <adj copy> <case json> <out dir>

case: {"name", "design": "folder:<car cfd folder>", "k", "bg_div", "np", "keep_state", "iters" (default 3000)}

Part 2's coarse mesh (surface levels 2-3, wall functions), steady first-order upwind convection, cold start: the P0 / P1
route. Its DAFoam adjoint converged on a 16 GB runner (P0: 113 k cells, 1753 GMRES iterations, PETSc reason 2) and its
drag direction carried to the production mesh (P1-D met, 10.5 SE). The wall-resolved production scheme on a coarse
background (fine_adjoint's default "score" state at bg_div 3.4 - 4.2) does not: GMRES stalled at a 10 % drop in 6000
iterations on a STEADY flow (plumb4, F2 span 0.08 mN), or the colouring outgrew the runner (plumb3); DECISIONS O11.
The result is written in audit/run_case.py's result.json format (drag_mN / lift_mN = the mean of the last 800
iterations, block SE, F2's steadiness, the kept state), so fine_adjoint.sh's DAFoam case, gates F1-F3 and the maps run
unchanged on it. Its drag is the coarse mesh's, not the score's: the loop judges every step on the production mesh.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIV_U = "bounded Gauss upwind"
ITERS = 3000


def main(adj, case, out):
    adj, out = Path(adj).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    c = json.loads(Path(case).read_text())
    k, bg = int(c.get("k", 0)), float(c.get("bg_div", 12.889))
    iters = int(c.get("iters") or ITERS)
    sys.path.insert(0, str(ROOT / "audit"))
    import run_case as RC
    sp = adj / "research" / "sidepod_opt"
    # gate.py reads GATE_RES at import; openfoam_case.py reads CFD_DIV_U and P2_BG_DIV when it writes the case
    os.environ.update(GATE_RES="coarse", CFD_DIV_U=DIV_U, GATE_RESULTS=str(out / "gate_results"), P2_BG_DIV=f"{bg:g}",
                      GATE_DOMAIN_DX_MM=f"{RC.frame_shift_mm(k, bg):.4f}")
    os.environ.pop("GATE_WALL_RESOLVED", None)
    rec = {"case": c, "converged": False, "state_kind": "coarse",
           "protocol": f"coarse steady adjoint state: Part 2 coarse mesh, wall functions, {DIV_U}, cold, {iters} its, "
                       "drag = mean of the last 800 its (not a production score)"}

    def done(code):
        (out / "result.json").write_text(json.dumps(rec, indent=1, default=float))
        print(json.dumps({q: rec.get(q) for q in ("drag_mN", "drag_block_se_mN", "lift_mN", "cells", "wall_s", "error")},
                         default=float))
        return code

    os.chdir(sp)
    sys.path.insert(0, str(sp))
    import gate
    t = time.time()
    try:
        half, health, _ = gate.solve(Path(c["design"].split(":", 1)[1]), int(c.get("np", 4)), iters,
                                     extra={"stage_timeout_s": int(c.get("timeout_s", 18000))}, keep=True)
    except Exception as e:                                   # noqa: BLE001  the consumer reads the error
        rec["error"] = "solve: " + repr(e)[-400:]
        rec["wall_s"] = round(time.time() - t, 1)
        return done(1)
    rec["wall_s"] = round(time.time() - t, 1)
    run = gate.latest_run_of(os.getpid())
    st = Path(run) if run else None
    fs = sorted((st / "postProcessing" / "forces").glob("*/force.dat")) if st else []
    if not fs:
        rec["error"] = f"no force history in the run folder {run}"
        return done(1)
    F = RC.forces(fs[-1])
    rec["iterations_run"] = int(len(F))
    if len(F) < 1000:
        rec["error"] = f"only {len(F)} of {iters} iterations"
        return done(1)
    m, se, blocks = RC.score(F[:, 1] * 1e3, 800)
    rec.update(drag_mN=m, drag_block_se_mN=se, drag_blocks_mN=blocks,
               lift_mN=float(F[-800:, 3].mean() * 1e3) if F.shape[1] > 3 else None, converged=True,
               solver_converged=bool(health.converged), residual_final=health.residual_final,
               D20_half_N_wrapper=float(half.D20), L_half_N_wrapper=float(half.L))
    rec["steady_drag"] = RC.steadiness(F[:, 1] * 1e3)
    if F.shape[1] > 3:
        rec["steady_lift"] = RC.steadiness(F[:, 3] * 1e3)
    rec["mesh"] = RC.mesh_fingerprint(st, st / "logs", c)
    rec["cells"] = rec["mesh"].get("cells")
    if (st / "logs").exists():
        shutil.copytree(st / "logs", out / "logs", dirs_exist_ok=True)
    if c.get("keep_state"):
        try:
            rec["kept_state"] = RC.keep_state(st, c["keep_state"])
        except Exception as e:                               # noqa: BLE001  the consumer sees the missing state
            rec["kept_state"] = {"error": repr(e)[:400]}
    shutil.rmtree(st, ignore_errors=True)
    return done(0)


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:4]))
