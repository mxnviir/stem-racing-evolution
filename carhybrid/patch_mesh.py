"""Opt-in parallel snappyHexMesh for the vendored case builder (owner 2026-12-01: test parallel against one-core meshing).

    python carhybrid/patch_mesh.py <adj copy>        (the workflow's adj/; vendor/adjoint itself stays byte-identical)

Patches adj/part2-simulation/openfoam_case.py at run time, like seedhybrid/patch_adj.py and carhybrid/patch_daf.py.
Off unless P2_MESH_NP > 1, so every existing run is unchanged.

With P2_MESH_NP=N (P2_MESH_DECOMPOSE=scotch | hierarchical, default scotch):
  1. decomposePar -no-fields on the blockMesh, with its own system/decomposeParDict.mesh (the solve's dict is untouched);
  2. mpirun -np N snappyHexMesh -parallel -overwrite;
  3. a time-0 mesh left by the layer stage (processor*/0/polyMesh, the quirk patch_daf M1 handles for the serial mesh)
     is moved into processor*/constant/polyMesh;
  4. reconstructParMesh -constant, then the processor folders are removed.
The finished mesh is then a plain serial case again: checkMesh, the ground patch, decomposePar for the solve and the
solve itself run exactly as for a one-core mesh. Meshing serially and decomposing the finished mesh is why the 0/
fields never meet the blockMesh's patches (the bug openfoam_case.py's comment records), and that is kept: the fields
are not decomposed for meshing at all.
"""
from __future__ import annotations

import sys
from pathlib import Path

OLD = '''    if snap:
        _run("snappyHexMesh -overwrite", run, bashrc, "snappyHexMesh.log", timeout_s)
'''
NEW = '''    if snap:
        _snappy_mesh(run, bashrc, timeout_s)   # carhybrid/patch_mesh.py: one core unless P2_MESH_NP > 1
'''
FUNC = '''

def _snappy_mesh(run: Path, bashrc: str, timeout_s: int) -> None:
    """snappyHexMesh on one core, or on P2_MESH_NP cores and reconstructed (carhybrid/patch_mesh.py)."""
    n = int(os.environ.get("P2_MESH_NP") or 1)
    if n <= 1:
        _run("snappyHexMesh -overwrite", run, bashrc, "snappyHexMesh.log", timeout_s)
        return
    method = os.environ.get("P2_MESH_DECOMPOSE") or "scotch"
    _write(run / "system" / "decomposeParDict.mesh", _decompose_dict(n, method))
    for d in run.glob("processor*"):
        shutil.rmtree(d, ignore_errors=True)
    dd = "-decomposeParDict system/decomposeParDict.mesh"
    _run(f"decomposePar -force -no-fields {dd}", run, bashrc, "decomposePar_mesh.log", timeout_s)
    _run(f"mpirun -np {n} snappyHexMesh -parallel -overwrite {dd}", run, bashrc, "snappyHexMesh.log", timeout_s)
    moved = 0
    for p in run.glob("processor*"):
        z = p / "0" / "polyMesh"
        if z.is_dir():
            dst = p / "constant" / "polyMesh"
            for f in z.iterdir():
                if f.is_file():
                    shutil.copy2(f, dst / f.name)
            shutil.rmtree(z)
            moved += 1
    _run("reconstructParMesh -constant -mergeTol 1e-6", run, bashrc, "reconstructParMesh.log", timeout_s)
    for d in run.glob("processor*"):
        shutil.rmtree(d, ignore_errors=True)
    print(f"[openfoam_case] snappyHexMesh on {n} cores ({method}), reconstructed; time-0 meshes moved: {moved}", flush=True)
'''
ANCHOR = "\ndef _mesh(run: Path, cfg: OpenFOAMRunConfig, bashrc: str, timeout_s: int) -> str:"


def patch(adj):
    p = Path(adj) / "part2-simulation" / "openfoam_case.py"
    s = p.read_text()
    if "_snappy_mesh(" in s:
        print("patch_mesh: already applied")
        return
    if s.count(OLD) != 1 or s.count(ANCHOR) != 1:
        sys.exit("patch_mesh: openfoam_case.py does not match (snappy call or _mesh anchor not found once)")
    s = s.replace(OLD, NEW).replace(ANCHOR, FUNC + ANCHOR)
    p.write_text(s)
    print("patch_mesh: parallel snappyHexMesh available (P2_MESH_NP)")


if __name__ == "__main__":
    patch(sys.argv[1])
