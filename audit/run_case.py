"""One drag-audit case on a GitHub runner, scored exactly as seed evolution scores (seedevo/campaign_case.py):
fresh wall-resolved snappyHexMesh, meshing frame k (domain shifted frac(0.618 k) of a body cell: frame_shift_mm), production scheme (linearUpwind),
cold start, 1000 iterations, score = mean of iterations 200-1000 (four 200-iteration blocks, SE from the blocks).

    python audit/run_case.py <adjoint repo checkout> <case json> <out dir>

case: {"name", "design": team_rm | hybrid_final | seedevo:<id>, "k", "bg_div" (12 = the scoring mesh), "turb",
       "np" (MPI ranks, default 4 = the protocol), "keep_state" (optional path: the final converged state is copied there instead of deleted: constant/polyMesh,
       constant/*Properties, system, the last time folder's U p k omega nut phi; the base of a DAFoam case)}
The result also carries the steadiness of the last 500 iterations (five 100-iteration block means and their span,
drag and lift, half car; mark A1 / gate F2 of carhybrid/FINE_ADJOINT.md).
- team_rm:       the team pod surface the hybrid loop morphed from (gate/original_rm, rebuilt from gate_results/adjoint_*.npy)
- hybrid_final:  hybrid/final_design/car_half.stl (team_rm + the six accepted chained moves)
- seedevo:<id>:  a design of seedevo/campaign_poc, rebuilt from its stored field by seedevo.campaign build
bg_div sets the background cell (car length / bg_div); every refinement level, wake box and layer stack scales with it,
except the first-layer height (fixed y+ target). It needs the one-line env hook the workflow adds to openfoam_case.py.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np


GOLDEN = 0.6180339887498949
BODY_LEVEL = 5                 # openfoam_case RESOLUTION_REFINEMENT["resolved"]: car surfaces; rotating wheels one finer


def frame_shift_mm(k: int, bg_div: float) -> float:
    """Meshing frame k's shift of the domain along x (mm): frac(k x 0.618) of a body surface cell.
    Body cells are (domain length / bg_div) / 2^5 and wheel cells half that, so the frames sit at body phases 0, 0.62,
    0.24, 0.85 and wheel phases 0, 0.24, 0.47, 0.71 of a cell: four different meshes for both.
    Before (owner-approved fix, 2026-11-29): k x 0.37 mm, about half a body cell (0.70 mm) and one wheel cell
    (0.35 mm), so frames 0 and 2, and 1 and 3, were nearly the same mesh. On 10 committed cars the even/odd contrast was
    3.5x the within-pair difference (F(10, 20) = 12.5): four frames measured two meshes twice. Frame 0 is unchanged."""
    lx = 0.270
    if os.environ.get("GATE_DOMAIN_JSON"):
        d = json.loads(os.environ["GATE_DOMAIN_JSON"])
        lx = float(d[1][0]) - float(d[0][0])
    h_body_mm = lx * 1e3 / float(bg_div) / 2 ** BODY_LEVEL
    return (k * GOLDEN % 1.0) * h_body_mm


def forces(path):
    rows = [[float(x) for x in re.sub(r"[()]", " ", l).split()] for l in open(path) if l.strip() and not l.startswith("#")]
    return np.array(rows)


def score(Fx_mN, n=800):
    b = np.asarray(Fx_mN)[-n:].reshape(4, n // 4).mean(1)
    return float(b.mean()), float(b.std(ddof=1) / 2), [float(x) for x in b]


def steadiness(F_mN, n=500, block=100):
    """Block means of the last n iterations (n / block blocks) and their span (max - min), mN."""
    b = np.asarray(F_mN)[-n:].reshape(n // block, block).mean(1)
    return {"iterations": n, "block": block, "block_means_mN": [float(x) for x in b], "span_mN": float(b.max() - b.min())}


def mesh_fingerprint(st, logs, c):
    """Which mesh this score ran on: a hash of the final polyMesh files (constant/, and a time-0 mesh if snappy's
    layer stage left one), the meshing time, the layer coverage and checkMesh's counts. Two runs with the same hash
    meshed identically (the parallel-meshing test, owner 2026-12-01)."""
    import hashlib
    d = {"mesh_np": int(c.get("mesh_np") or 1), "mesh_decompose": c.get("mesh_decompose") if int(c.get("mesh_np") or 1) > 1 else None}
    h = hashlib.sha256(); files = []
    for sub in ("constant/polyMesh", "0/polyMesh"):
        for f in ("points", "faces", "owner", "neighbour", "boundary", "points.gz", "faces.gz", "owner.gz", "neighbour.gz"):
            q = Path(st) / sub / f
            if q.is_file():
                h.update(f"{sub}/{f}".encode()); h.update(q.read_bytes()); files.append(f"{sub}/{f}")
    d["polymesh_sha256"] = h.hexdigest() if files else None
    d["polymesh_files"] = files
    sn = Path(logs) / "snappyHexMesh.log"
    if sn.exists():
        t = sn.read_text(errors="replace")
        m = re.findall(r"Finished meshing in = ([0-9.eE+-]+) s", t)
        d["snappy_s"] = float(m[-1]) if m else None
        tabs = t.split("patch  faces        layers        overall thickness")
        if len(tabs) > 1:                                      # snappy's final layer table: patch faces target mesh [m] [%]
            rows = re.findall(r"^(\S+)\s+(\d+)\s+(\d+)\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)\s*$", tabs[-1], flags=re.M)
            pat = {r[0]: {"faces": int(r[1]), "target": int(r[2]), "layers": float(r[3]), "thickness_pct": float(r[5])} for r in rows}
            nf = sum(v["faces"] for v in pat.values())
            d["layers"] = pat
            d["layer_coverage_pct"] = round(100 * sum(v["faces"] * v["layers"] / v["target"] for v in pat.values()) / nf, 2) if nf else None
    cm = Path(logs) / "checkMesh.log"
    if cm.exists():
        t = cm.read_text(errors="replace")
        for k, pat in (("cells", r"^\s*cells:\s+(\d+)"), ("points", r"^\s*points:\s+(\d+)"), ("faces", r"^\s*faces:\s+(\d+)")):
            m = re.findall(pat, t, flags=re.M)
            d[k] = int(m[-1]) if m else None
        d["mesh_ok"] = "Mesh OK" in t
        m = re.findall(r"Max skewness = ([0-9.eE+-]+)", t); d["max_skewness"] = float(m[-1]) if m else None
        m = re.findall(r"Mesh non-orthogonality Max: ([0-9.eE+-]+)", t); d["max_nonortho"] = float(m[-1]) if m else None
    return d


# Owner 2026-12-01 (DECISIONS Z15): "3000 iterations, or until the last 500 iterations are drag converged, whichever
# comes first". With SCORE_STOP_STEADY=1 a watcher reads the running solve's force history every 10 s and, once at
# least STEADY_MIN_ITERS iterations are done and the drag's F2 test holds (the last 500 iterations in 100-iteration
# blocks span <= STEADY_SPAN_MN, the same numbers as gate F2), it marks the run folder STEADY_STOP and asks the solver
# to write and stop (controlDict stopAt writeNow; runTimeModifiable). patch_daf.py S1 makes the driver accept that
# stop as a finished solve. Unlike the residualControl removed on 2026-11-09 (it stopped at ~170 iterations while the
# drag still moved), this judges the drag itself, never before 1000 iterations.
STEADY_SPAN_MN = 0.10          # = gate F2's threshold (carhybrid/fine_adjoint.sh), not a new one
STEADY_MIN_ITERS = 1000        # the protocol's own length: the score's last 800 iterations stay past the transient


def steady_stop_watch(adj, pid, done, found, poll_s=10.0):
    """Thread body: watch run_<pid>_* of the solve; set found[...] and stop the solver once the drag is steady."""
    runs = Path(adj) / "part2-simulation" / "cfd_case_template" / "runs"
    while not done.wait(poll_s):
        rd = sorted(runs.glob(f"run_{pid}_*"), key=lambda p: p.stat().st_mtime)
        fs = sorted((rd[-1] / "postProcessing" / "forces").glob("*/force.dat")) if rd else []
        if not fs:
            continue
        try:
            rows = [[float(x) for x in re.sub(r"[()]", " ", l).split()] for l in open(fs[-1]) if l.strip() and not l.startswith("#")]
            n = max(len(r) for r in rows)
            F = np.array([r for r in rows if len(r) == n])          # a line being written is skipped
        except Exception:
            continue
        if len(F) < STEADY_MIN_ITERS:
            continue
        s = steadiness(F[:, 1] * 1e3)
        if s["span_mN"] <= STEADY_SPAN_MN:
            found.update(iteration=int(len(F)), span_mN=s["span_mN"], block_means_mN=s["block_means_mN"])
            (rd[-1] / "STEADY_STOP").write_text(json.dumps(found))
            cd = rd[-1] / "system" / "controlDict"
            cd.write_text(re.sub(r"\nstopAt\s+[^;\n]+;", "\nstopAt          writeNow;", cd.read_text(), count=1))
            return


def keep_state(st, dst):
    """The final converged state of the run folder st -> dst (moved, st is deleted right after)."""
    dst = Path(dst).resolve()
    if dst.exists():
        shutil.rmtree(dst)
    (dst / "constant").mkdir(parents=True)
    times = [p for p in st.iterdir() if p.is_dir() and re.fullmatch(r"\d+(\.\d+)?", p.name) and float(p.name) > 0]
    if not times:
        raise RuntimeError(f"no time folder in {st}")
    last = max(times, key=lambda p: float(p.name))
    shutil.move(str(st / "constant" / "polyMesh"), str(dst / "constant" / "polyMesh"))
    # OpenFOAM reads each mesh file from the newest instance at or before the time: snappyHexMesh's layer stage can
    # leave its points in 0/polyMesh (constant/polyMesh/points is then the pre-layer mesh's), a moved mesh in <t>/polyMesh
    over = []
    for tdir in sorted([p for p in st.iterdir() if p.is_dir() and re.fullmatch(r"\d+(\.\d+)?", p.name)
                        and float(p.name) <= float(last.name) and (p / "polyMesh").is_dir()], key=lambda p: float(p.name)):
        for f in (tdir / "polyMesh").iterdir():
            if f.is_file():
                shutil.copy(f, dst / "constant" / "polyMesh" / f.name); over.append(f"{tdir.name}/polyMesh/{f.name}")
    for f in (st / "constant").glob("*Properties"):
        shutil.copy(f, dst / "constant" / f.name)
    shutil.move(str(st / "system"), str(dst / "system"))
    (dst / last.name).mkdir()
    for f in ("U", "p", "k", "omega", "nut", "phi"):
        for g in (last / f, last / (f + ".gz")):
            if g.exists():
                shutil.move(str(g), str(dst / last.name / g.name))
    rec = {"path": str(dst), "time": last.name, "fields": sorted(p.name for p in (dst / last.name).iterdir()),
           "mesh_files_from_time_dirs": over}
    # consistency: owner's header note carries nPoints; the points file's count must match it
    pm = dst / "constant" / "polyMesh"
    note = re.search(rb"nPoints:\s*(\d+)", (pm / "owner").read_bytes()[:2000]) if (pm / "owner").exists() else None
    head = (pm / "points").read_bytes()[:3000] if (pm / "points").exists() else b""
    m = re.search(rb"\}\s*(?://[^\n]*\n\s*)*(\d+)\s*\(", head)
    rec["n_points_owner"] = int(note.group(1)) if note else None
    rec["n_points_file"] = int(m.group(1)) if m else None
    if rec["n_points_owner"] and rec["n_points_file"] and rec["n_points_owner"] != rec["n_points_file"]:
        raise RuntimeError(f"kept mesh inconsistent: owner says {rec['n_points_owner']} points, points has "
                           f"{rec['n_points_file']} (mesh files in time dirs: {over})")
    return rec


def main(adj, case, out):
    adj, out = Path(adj).resolve(), Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    sp = adj / "research" / "sidepod_opt"
    c = json.loads(case) if case.strip().startswith("{") else json.loads(Path(case).read_text())
    k, bg, turb = int(c["k"]), float(c.get("bg_div", 12)), c.get("turb", "kOmegaSST")
    rec = {"case": c, "converged": False, "adjoint_repo_sha": os.environ.get("ADJ_SHA", ""),
           "protocol": "fresh wall-resolved mesh, production linearUpwind, cold, 1000 its, score its 200-1000"}
    # SCORE_ITERS (owner 2026-12-01, DECISIONS Z14): a longer cold solve for a better-converged state; the score stays
    # the mean of the LAST 800 iterations and F2 the last 500 (both unchanged). Default 1000 = the protocol above.
    iters = int(os.environ.get("SCORE_ITERS") or 1000)
    py = sys.executable
    design = c["design"]
    if design.startswith("seedevo:"):
        i = design.split(":")[1]
        car = out / "design"
        r = subprocess.run([py, "-W", "ignore", "-m", "seedevo.campaign", "build", "seedevo/campaign_poc", i, str(car)],
                           cwd=sp, capture_output=True, text=True)
        (out / "build.log").write_text(r.stdout[-5000:] + r.stderr[-5000:])
        if r.returncode != 0:
            rec["error"] = "build: " + (r.stdout + r.stderr)[-400:]
            (out / "result.json").write_text(json.dumps(rec, indent=1)); return 1
        folder = car / "car"
    elif design.startswith("folder:"):                       # an already-built car folder (seedhybrid confirm stage)
        folder = Path(design.split(":", 1)[1])
    elif design == "hybrid_region":                          # the hybrid's in-region moves only (audit/region_only.py)
        folder = sp / "gate" / "hybrid_region"
        shutil.copytree(sp / "gate" / "original_rm", folder, ignore=shutil.ignore_patterns("_body_half.stl", "car_half.stl"))
        r = subprocess.run([py, "-W", "ignore", str(Path(__file__).resolve().parent / "region_only.py"), str(adj),
                            str(folder / "car_half.stl")], capture_output=True, text=True)
        (out / "region_only.log").write_text(r.stdout[-3000:] + r.stderr[-3000:])
        if r.returncode != 0:
            rec["error"] = "region_only: " + (r.stdout + r.stderr)[-400:]
            (out / "result.json").write_text(json.dumps(rec, indent=1)); return 1
    elif design.startswith("legal:"):                        # a morphed design put back through the legal builder
        name = design.split(":", 1)[1]
        if name == "hybrid_region":
            src = out / "region_only.stl"
            r = subprocess.run([py, "-W", "ignore", str(Path(__file__).resolve().parent / "region_only.py"), str(adj), str(src)],
                               capture_output=True, text=True)
            (out / "region_only.log").write_text(r.stdout[-3000:] + r.stderr[-3000:])
        else:
            src = {"hybrid_final": sp / "hybrid" / "final_design" / "car_half.stl",
                   "team_rm": sp / "gate" / "original_rm" / "car_half.stl"}[name]
        r = subprocess.run([py, "-W", "ignore", str(Path(__file__).resolve().parents[1] / "seedhybrid" / "legalise.py"),
                            str(adj), str(src), str(out / "legal"), design.split(":", 1)[1]], capture_output=True, text=True)
        (out / "legalise.log").write_text(r.stdout[-5000:] + r.stderr[-5000:])
        rec["legalise"] = json.loads((out / "legal" / "legalise.json").read_text()) if (out / "legal" / "legalise.json").exists() else None
        if r.returncode != 0:
            rec["error"] = "legalise: " + (r.stdout + r.stderr)[-400:]
            (out / "result.json").write_text(json.dumps(rec, indent=1, default=float)); return 1
        folder = out / "legal" / "car"
    else:
        folder = sp / "gate" / design
        if design == "hybrid_final":
            shutil.copytree(sp / "gate" / "original_rm", folder, ignore=shutil.ignore_patterns("_body_half.stl", "car_half.stl"))
            shutil.copy(sp / "hybrid" / "final_design" / "car_half.stl", folder / "car_half.stl")
        elif design != "team_rm":
            raise SystemExit(f"unknown design {design}")
        else:
            folder = sp / "gate" / "original_rm"
    # the case's own "iters" (fz_long, GitHub) wins; else SCORE_ITERS (AWS, also reaches fd_check's scores); else 1000
    iters = int(c.get("iters") or iters)   # the protocol is 1000; longer only for the convergence tests (score = last 800)
    if iters != 1000:
        rec["protocol"] = f"fresh wall-resolved mesh, production linearUpwind, cold, {iters} its, score = mean of the last 800 its"
    wall_res = "0" if os.environ.get("CARHYBRID_NO_LAYERS") == "1" else "1"
    res_name = os.environ.get("CARHYBRID_SCORE_RES") or "resolved"
    env = dict(os.environ, GATE_DOMAIN_DX_MM=f"{frame_shift_mm(k, bg):.4f}", PRODCHECK_WALL_RESOLVED=wall_res, PRODCHECK_RES=res_name,
               PRODCHECK_RESULTS=str(out), PRODCHECK_KEEP=str(out / "state"), PRODCHECK_ITERS=str(iters),
               PRODCHECK_TIMEOUT=str(c.get("timeout_s", 19000)), P2_BG_DIV=f"{bg:g}", PRODCHECK_TURB=turb)
    if int(c.get("mesh_np") or 1) > 1:                         # parallel snappyHexMesh test (carhybrid/patch_mesh.py)
        env.update(P2_MESH_NP=str(int(c["mesh_np"])), P2_MESH_DECOMPOSE=c.get("mesh_decompose") or "scotch")
    t = time.time()
    stop_steady = os.environ.get("SCORE_STOP_STEADY") == "1" and iters > STEADY_MIN_ITERS
    if stop_steady:
        rec["protocol"] = (f"fresh wall-resolved mesh, production linearUpwind, cold, up to {iters} its, stopped when the last "
                           f"500 its' drag blocks span <= {STEADY_SPAN_MN} mN (from {STEADY_MIN_ITERS} its); score = mean of the last 800 its")
    import threading
    p = subprocess.Popen([py, "-W", "ignore", "-u", "prodcheck.py", str(folder), c["name"], str(int(c.get("np", 4))), "cold"], cwd=sp, env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    done, found = threading.Event(), {}
    w = threading.Thread(target=steady_stop_watch, args=(adj, p.pid, done, found), daemon=True) if stop_steady else None
    if w:
        w.start()
    so, se_ = p.communicate()
    done.set()
    r = subprocess.CompletedProcess(p.args, p.returncode, so, se_)
    if found:
        rec["steady_stop"] = found
    rec["wall_s"] = round(time.time() - t, 1)
    (out / "prodcheck.log").write_text(r.stdout[-20000:] + r.stderr[-20000:])
    st = out / "state"
    for sub in ("logs", "postProcessing"):
        if (st / sub).exists():
            shutil.copytree(st / sub, out / sub, dirs_exist_ok=True)
    pj = out / f"prodcheck_{c['name']}.json"
    if pj.exists():
        j = json.loads(pj.read_text())
        rec.update(prodcheck=j, cells=j.get("n_cells"), y_plus_min=j.get("y_plus_min"), y_plus_max=j.get("y_plus_max"),
                   solver_converged=j.get("converged"))
    fs = sorted((st / "postProcessing" / "forces").glob("*/force.dat"))
    if fs and iters != 1000:                                   # long runs: the whole force history, kept even if the solve failed
        H = forces(fs[-1])
        (out / "force_history.json").write_text(json.dumps({"iterations": int(len(H)), "half_car": True,
            "drag_mN": [round(float(x) * 1e3, 4) for x in H[:, 1]],
            "lift_mN": [round(float(x) * 1e3, 4) for x in H[:, 3]] if H.shape[1] > 3 else None}))
    if r.returncode != 0 or not fs:
        rec["error"] = "solve: " + (r.stdout + r.stderr)[-400:]
        (out / "result.json").write_text(json.dumps(rec, indent=1)); return 1
    F = forces(fs[-1])
    rec["iterations_run"] = int(len(F))
    if len(F) < (STEADY_MIN_ITERS if found else iters):
        rec["error"] = f"only {len(F)} of {iters} iterations"
        (out / "result.json").write_text(json.dumps(rec, indent=1)); return 1
    # mean-flow mode (owner 2026-12-01, DECISIONS Z16; CARHYBRID_MEANFLOW_START, patch_daf MF1-MF3): the score is the
    # mean over the averaging window (from MEANFLOW_START to the end, the window the flow fields are averaged over)
    # instead of the last 800 iterations; its two halves' means are kept for the mean-flow steadiness check (F2m)
    mf0 = int(os.environ.get("CARHYBRID_MEANFLOW_START") or 0)
    win = ((len(F) - mf0) // 4) * 4 if mf0 and len(F) - mf0 >= 800 else 800
    if win != 800:
        h = len(F) - win // 2
        rec["meanflow"] = {"start": mf0, "end": int(len(F)), "window": win,
                           "halves_drag_mN": [float(F[-win:h, 1].mean() * 1e3), float(F[h:, 1].mean() * 1e3)]}
        rec["protocol"] += f"; mean-flow mode: score = mean of iterations {len(F) - win}-{len(F)} (the averaging window)"
    m, se, blocks = score(F[:, 1] * 1e3, win)                  # total Fx (half car, N -> mN), as campaign_case
    rec.update(drag_mN=m, drag_block_se_mN=se, drag_blocks_mN=blocks,
               lift_mN=float(F[-win:, 3].mean() * 1e3) if F.shape[1] > 3 else None, converged=True)
    rec["steady_drag"] = steadiness(F[:, 1] * 1e3)
    if F.shape[1] > 3:
        rec["steady_lift"] = steadiness(F[:, 3] * 1e3)
    if len(F) > 1000:                                          # F2's span had the run stopped earlier (information only)
        rec["steady_span_by_iterations_mN"] = {str(n): {"drag": steadiness(F[:n, 1] * 1e3)["span_mN"],
                                                        "lift": steadiness(F[:n, 3] * 1e3)["span_mN"] if F.shape[1] > 3 else None}
                                               for n in range(1000, len(F) + 1, 500)}
    for name in ("forces_car",):                               # the body alone (wheels = total - body)
        fc = sorted((st / "postProcessing" / name).glob("*/force.dat"))
        if fc:
            Fc = forces(fc[-1])
            rec["body_drag_mN"] = float(Fc[-win:, 1].mean() * 1e3)
            rec["wheels_drag_mN"] = m - rec["body_drag_mN"]
    if c.get("keep_state"):
        try:
            rec["kept_state"] = keep_state(st, c["keep_state"])
        except Exception as e:                                 # the score stands; the consumer sees the missing state
            rec["kept_state"] = {"error": repr(e)[:400]}
    rec["mesh"] = mesh_fingerprint(st, out / "logs", c)
    shutil.rmtree(st, ignore_errors=True)
    (out / "result.json").write_text(json.dumps(rec, indent=1))
    print(json.dumps({k: rec.get(k) for k in ("case", "drag_mN", "drag_block_se_mN", "cells", "y_plus_max", "wall_s")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:4]))
