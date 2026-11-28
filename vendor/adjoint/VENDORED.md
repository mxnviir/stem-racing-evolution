# The adjoint code, vendored (2026-11-28)

The owner asked for this branch to be self-contained. Until now every run checked out `mxnviir/stem-racing-adjoint`
at a pinned commit for the OpenFOAM installer, the case setup and meshing, the scoring and the DAFoam case machinery.
That code now lives here, and no workflow or script reaches the other repository any more.

## Where it comes from

- Source: `mxnviir/stem-racing-adjoint`, commit `9ab9092debd0e0297b290d886bf45a765045448c`, the commit every
  earlier run of this branch used.
- **Copied unchanged.** `MANIFEST.sha256` lists every file's hash, and each one matches the source commit.
- **Patched only at run time, in a copy.** The workflows copy this folder to `adj/` and patch the copy there:
  - `seedhybrid/patch_adj.py`: the sidepod-region moves and the mesh settings of `part2-simulation/openfoam_case.py`;
  - `carhybrid/patch_daf.py`: DAFoam drag and lift, the GMRES record, mesh-quality limits.

  The folder in git stays byte-identical to the source.

## What was copied

Directory structure as in the source:

| Path | What it is |
|---|---|
| `.github/scripts/install_openfoam.sh` | the OpenFOAM v2412 installer (runners and the AWS instance) |
| `part1-simulation/` | geometry contract, masks and hardware used by the case setup |
| `part2-simulation/` | `openfoam_case.py` (case, mesh, solver, forces), the race objective and its thrust data |
| `research/sidepod_opt/` | `prodcheck.py` (the scoring protocol), `gate.py` (remesh), `hybrid/coarse_state.py`, `dafoam/` (case builder, run script, Docker runner), `seedevo/` (campaign build and ingest, seed designs), `esi/make_step.py`, `geometry.py`, `cadio.py`, `shape_loop.py` and their imports |

**Rule:**
- all code and configuration of those folders (`.py`, `.sh`, `.json`, `.md`, `.txt`, `.csv`);
- the data the code reads at run time:
  - `seedevo/designs/*.tgz` (the seeds window, channel, original, slots);
  - `seedevo/campaign_poc/` (the d-designs' fields);
  - `seedevo/organic_seeds/`;
  - `hybrid/final_design/car_half.stl` (the audit's hybrid_final case);
  - the thrust CSVs.

In all: 411 files, 41 MB.

`IMPORT_CLOSURE.txt` lists the 41 modules our entry points import, found with an AST walk from the entry points
(`prodcheck.py`, `gate.py`, `seedevo/campaign.py`, `seedevo/ingest.py`, `shape_loop.py`, `cadio.py`, `geometry.py`,
`esi/make_step.py`, `hybrid/coarse_state.py`, `dafoam/make_case.py`, `dafoam/runScript.py`). Every one is here.

## What was left out, and why

All left-out items are results, renders or unused reference files. The code writes the result folders at run time
(for example `GATE_RESULTS`, `PRODCHECK_RESULTS`); it never reads an earlier run's results from them.

| Left out | Why |
|---|---|
| `research/sidepod_opt/gate_results*/`, `runs/`, `seedevo/results/`, `esi/results/`, `fine_campaign/results/`, `hybrid/esi_after/`, `hybrid/dafoam_actions/`, `hybrid/g3`–`g6/`, `hybrid/r2/` | earlier campaigns' results (about 640 MB) |
| `seedevo/campaign_test/`, `seedevo/campaign_approval/` | test campaigns |
| `*.png`, `*.log`, `*.out`, `renders/`, `seedevo/flowchart/`, `seedevo/organic_renders/` | renders and logs |
| `research/sidepod_opt/cad/*.step` | example CAD exports, not read by the pipeline |
| `part1-simulation/hardware_cad/` (45 MB) | the competition hardware STLs; the code only cites measurements taken from them in comments and never loads them |
| `part3`–`part5-simulation/`, `research/organic_feasibility`, `research/sidepod_region`, the source's own workflows | not used by any run of this branch |

If a run ever needs a left-out file, it fails loudly with a missing path. The fix is to copy that file from the same
commit, add it to `MANIFEST.sha256` and note it here.

## How runs use it

- **GitHub workflows** (`carhybrid.yml`, `seedhybrid.yml`, `audit_drag.yml`): `cp -r vendor/adjoint adj`, then the
  same steps as before (install OpenFOAM from `adj/.github/scripts/`, patch, run).
- **AWS** (`carhybrid/aws/launch.sh`): ships `vendor/adjoint` from HEAD as `repo/adj` in the code archive.
- **Locally:** pass `vendor/adjoint` (or a copy, if you will run the patchers) wherever a script asks for the adjoint
  checkout (`ADJ=...`).

`ADJ_SHA` stays in the workflows as provenance only.

## Checking it

```bash
cd vendor/adjoint && sha256sum -c MANIFEST.sha256 --quiet && echo intact
```
