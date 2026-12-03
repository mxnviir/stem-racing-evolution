#!/usr/bin/env python
"""DAFoam (v5, discrete adjoint): half-car drag and its exact derivative with respect to every surface
point of the `car` patch. Run inside the DAFoam image, in the case folder made by make_case.py:

    mpirun -np 4 python runScript.py            # -> dafoam_sens.npz (Xs, dD_dXs, D_N, ...)

Drag = the force on car + wheelF + wheelR along +x, in N for the half car (DASimpleFoam's force is
kinematic, so scale = rho). The design surface is `car` only (the sidepod lives there).
No FFD: the derivative is taken with respect to the surface coordinates themselves (mesh.x_aero0 ->
cruise.x_aero), so any shape change can be scored afterwards as  dD = sum_i dD/dXs_i . dX_i .
Boundary conditions come from the 0/ files as written (useWallFunction is NOT set, so DAFoam keeps
the pipeline's Spalding wall functions, rolling road and rotating wheels).
"""
import json
import os
import time

import numpy as np
import openmdao.api as om
from mphys.core import Multipoint
from mphys.scenarios import ScenarioAerodynamic
from mpi4py import MPI

from dafoam.mphys import DAFoamBuilder

# carhybrid/patch_daf.py D2: the adjoint solver's convergence, one record per solve_linear call (one per function)
from dafoam.mphys import mphys_dafoam as _MD

ADJ_SOLVES = []
_solve_linear0 = _MD.DAFoamSolver.solve_linear


# DAF_KEEP_UNCONVERGED=1 (default): an adjoint that misses its GMRES tolerance (DAFoam raises AnalysisError after it
# has stored psi) is recorded as not converged and its gradient is still computed and saved (gate F3 reads the
# record); 0 = DAFoam's own behaviour (the function's gradient is lost)
KEEP_UNCONVERGED = os.environ.get("DAF_KEEP_UNCONVERGED", "1") == "1"


def _solve_linear(self, d_outputs, d_residuals, mode):
    t, err = time.time(), None
    try:
        return _solve_linear0(self, d_outputs, d_residuals, mode)
    except Exception as e:
        err = repr(e)[:300]
        if not (KEEP_UNCONVERGED and "Adjoint solution failed" in str(e)):
            raise
    finally:
        r = {"seconds": round(time.time() - t, 1), "error": err}
        ksp = getattr(self.DASolver, "ksp", None)
        if ksp is not None and self.DASolver.getOption("adjEqnSolMethod") == "Krylov":
            try:
                r.update(iterations=int(ksp.getIterationNumber()), reason=int(ksp.getConvergedReason()),
                         residual_norm=float(ksp.getResidualNorm()))
                r["converged"] = r["reason"] > 0 and err is None
                r["gradient_kept_unconverged"] = err is not None and KEEP_UNCONVERGED
            except Exception as e2:
                r["ksp_error"] = repr(e2)[:200]
        else:
            r["converged"] = err is None
        ADJ_SOLVES.append(r)


_MD.DAFoamSolver.solve_linear = _solve_linear

gcomm = MPI.COMM_WORLD
U0, RHO = 20.0, 1.225
K0, OMEGA0 = 0.015, 202.7027
GMRES_TOL = float(os.environ.get("DAF_GMRES_TOL", "1e-6"))
GMRES_IT = int(os.environ.get("DAF_GMRES_ITERS", "2000"))
GMRES_RESTART = int(os.environ.get("DAF_GMRES_RESTART", "200"))   # Krylov basis kept in memory: restart x states x 8 B
FILL = 2  # owner 2026-12-01 (DECISIONS Z18): ILU fill level 2, set live on this instance before DAFoam started
# preconditioner-matrix connectivity: DAFoam's default (2, phi 1) needs > 15 GB for this 520 k-cell
# case; level 1 (phi 0) is far sparser: less memory, more GMRES iterations
PC_LV = int(os.environ.get("DAF_PC_LEVEL", "1"))

# Krylov (GMRES + PC matrix) needs a Jacobian colouring whose memory exceeded 40 GB on this 520 k-cell
# case; fixedPoint iterates the adjoint with the primal's own segregated scheme: no colouring, no PC
ADJ = os.environ.get("DAF_ADJ", "fixedPoint")
FP_ITERS = int(os.environ.get("DAF_FP_ITERS", "2000"))
FP_TOL = float(os.environ.get("DAF_FP_TOL", "1e-6"))

# carhybrid/patch_daf.py D1: the functions, in adjoint-solve order (drag first: its gradient is the one never lost)
FUNC_DIRS = {"D": [1.0, 0.0, 0.0], "L": [0.0, 0.0, 1.0]}
FUNCS = [f.strip() for f in os.environ.get("DAF_FUNCS", "D,L").split(",") if f.strip()]
assert FUNCS and all(f in FUNC_DIRS for f in FUNCS), f"DAF_FUNCS must be a list of {sorted(FUNC_DIRS)}, got {FUNCS}"

daOptions = {
    "solverName": "DASimpleFoam",
    "designSurfaces": ["car"],
    # the pipeline's steady solves stall near a 1e-3 residual (a wake that never quite settles): run the
    # fixed number of iterations in controlDict and never flag the primal as failed for its residual
    "primalMinResTol": 1.0e-12,
    "primalMinResTolDiff": 1.0e12,
    # carhybrid/patch_daf.py D1: D (+x) and L (+z), selectable by DAF_FUNCS (default "D,L")
    "function": {f: {"type": "force", "source": "patchToFace", "patches": ["car", "wheelF", "wheelR"],
                     "directionMode": "fixedDirection", "direction": FUNC_DIRS[f], "scale": RHO} for f in FUNCS},
    "normalizeStates": {} if ADJ == "fixedPoint" else {"U": U0, "p": U0 * U0 / 2.0, "k": K0, "omega": OMEGA0, "phi": 1.0},
    "adjEqnSolMethod": ADJ,
    "adjEqnOption": {"gmresRelTol": GMRES_TOL, "gmresAbsTol": 1.0e-16, "gmresMaxIters": GMRES_IT,
                     "gmresRestart": GMRES_RESTART, "pcFillLevel": FILL, "jacMatReOrdering": "rcm",
                     "fpMaxIters": FP_ITERS, "fpRelTol": FP_TOL, "fpMinResTolDiff": 1.0e12},
    "adjPCLag": 1,
    "maxResConLv4JacPCMat": {"pRes": PC_LV, "phiRes": max(PC_LV - 1, 0), "URes": PC_LV, "kRes": PC_LV, "omegaRes": PC_LV},
    # carhybrid/patch_daf.py D4: DAFoam refuses to start on a mesh past these limits ("Mesh quality error!"); the
    # fine adjoint runs on the mesh the score was already solved on (gate F1 compares the two primals), so
    # fine_adjoint.sh relaxes them by env (defaults = the original limits)
    "checkMeshThreshold": {"maxAspectRatio": float(os.environ.get("DAF_MAX_ASPECT", "1000")),
                           "maxNonOrth": float(os.environ.get("DAF_MAX_NONORTH", "70")),
                           "maxSkewness": float(os.environ.get("DAF_MAX_SKEW", "6")),
                           "maxIncorrectlyOrientedFaces": int(os.environ.get("DAF_MAX_BADFACES", "0"))},
    "inputInfo": {"aero_vol_coords": {"type": "volCoord", "components": ["solver", "function"]}},
}

meshOptions = {
    "gridFile": os.getcwd(),
    "fileType": "OpenFOAM",
    "symmetryPlanes": [[[0.0, 0.0, 0.0], [0.0, 1.0, 0.0]]],   # the half-car plane y = 0
}


class Top(Multipoint):
    def setup(self):
        b = DAFoamBuilder(daOptions, meshOptions, scenario="aerodynamic")
        b.initialize(self.comm)
        self.add_subsystem("mesh", b.get_mesh_coordinate_subsystem())
        self.mphys_add_scenario("cruise", ScenarioAerodynamic(aero_builder=b))
        self.connect("mesh.x_aero0", "cruise.x_aero")


def main():
    t0 = time.time()
    prob = om.Problem()
    prob.model = Top()
    prob.setup(mode="rev")
    prob.run_model()
    # carhybrid/patch_daf.py D3: every function's value, then one compute_totals per function
    val = {f: float(prob.get_val(f"cruise.aero_post.{f}")[0]) for f in FUNCS}
    D = val.get("D")
    t1 = time.time()
    if gcomm.rank == 0:
        print("DAFOAM primal " + "  ".join(f"{f}_half = {v:.6f} N" for f, v in val.items()) + f"  ({t1 - t0:.0f} s)",
              flush=True)
    if os.environ.get("DAF_PRIMAL_ONLY") == "1":          # boundary-condition / steadiness check, no adjoint
        if gcomm.rank == 0:
            json.dump({**{f"{f}_half_N": v for f, v in val.items()}, "primal_s": t1 - t0, "nproc": gcomm.size,
                       "primal_only": True, "functions": FUNCS}, open("dafoam_primal.json", "w"), indent=1)
        return
    DASolver = prob.model.cruise.coupling.solver.DASolver
    Xs = np.asarray(DASolver.getSurfaceCoordinates(DASolver.designSurfacesGroup)).ravel()
    off = gcomm.exscan(len(Xs)) or 0
    allX = gcomm.gather(Xs, root=0)
    grads, gmres, secs = {}, {}, {}
    for f in FUNCS:
        ta, n0 = time.time(), len(ADJ_SOLVES)
        # a function whose adjoint an earlier run of this same case finished (dafoam_done_<f>.npz/.json, kept by
        # instance_run.sh's checkpoints across a spot interruption) is taken from there, not solved again
        if os.path.exists(f"dafoam_done_{f}.json") and os.path.exists(f"dafoam_done_{f}.npz"):
            rec = json.load(open(f"dafoam_done_{f}.json"))
            gmres[f], secs[f] = rec["gmres"], rec["seconds"]
            if gcomm.rank == 0:
                grads[f] = np.load(f"dafoam_done_{f}.npz")["g"]
                print(f"DAFOAM adjoint {f} RESTORED from dafoam_done_{f}.npz: {json.dumps(gmres[f])}", flush=True)
            continue
        try:
            tot = prob.compute_totals(of=[f"cruise.aero_post.{f}"], wrt=["mesh.x_aero0"], get_remote=True)
            g = np.asarray(tot[(f"cruise.aero_post.{f}", "mesh.x_aero0")]).ravel()
            allG = gcomm.gather(g[off:off + len(Xs)], root=0)
            if gcomm.rank == 0:
                grads[f] = np.concatenate(allG).reshape(-1, 3)
        except Exception as e:                            # e.g. AnalysisError: this function's adjoint failed
            if gcomm.rank == 0:
                print(f"DAFOAM adjoint {f} FAILED: {e!r}"[:400], flush=True)
            if not ADJ_SOLVES[n0:]:
                ADJ_SOLVES.append({"error": repr(e)[:300], "converged": False})
        secs[f] = time.time() - ta
        rec = ADJ_SOLVES[n0:]
        gmres[f] = rec[-1] if len(rec) == 1 else {"solves": rec, "converged": bool(rec) and all(r.get("converged") for r in rec)}
        if gcomm.rank == 0:
            print(f"DAFOAM adjoint {f}: {json.dumps(gmres[f])} ({secs[f]:.0f} s)", flush=True)
            if f in grads:                                # this function's result, at once (json last = complete)
                np.savez(f"dafoam_done_{f}.part.npz", g=grads[f]); os.replace(f"dafoam_done_{f}.part.npz", f"dafoam_done_{f}.npz")
                json.dump({"gmres": gmres[f], "seconds": secs[f], "value": val.get(f)}, open(f"dafoam_done_{f}.json.part", "w"))
                os.replace(f"dafoam_done_{f}.json.part", f"dafoam_done_{f}.json")
    t2 = time.time()
    if gcomm.rank == 0:
        X = np.concatenate(allX).reshape(-1, 3)
        arr = {f"d{f}_dXs": G for f, G in grads.items()}
        arr.update({f"{f}_N": v for f, v in val.items()})
        np.savez_compressed("dafoam_sens.npz", Xs=X, **arr, primal_s=t1 - t0, adjoint_s=t2 - t1,
                            nproc=gcomm.size, gmres_tol=GMRES_TOL)
        json.dump({**{f"{f}_half_N": v for f, v in val.items()}, "functions": FUNCS, "gradients": sorted(grads),
                   "adjoint_method": ADJ, "n_surface_points": int(len(X)), "primal_s": t1 - t0, "adjoint_s": t2 - t1,
                   "adjoint_s_per_function": secs, "nproc": gcomm.size, "gmres_rel_tol": GMRES_TOL, "gmres": gmres,
                   **{f"sum_d{f}_dXs": G.sum(0).tolist() for f, G in grads.items()}},
                  open("dafoam_sens.json", "w"), indent=1)
        print(f"DAFOAM adjoint done: {len(X)} surface points, gradients {sorted(grads)}, {t2 - t1:.0f} s", flush=True)


if __name__ == "__main__":
    main()
