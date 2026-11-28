# The vendored car builder

On 2026-11-28 (owner: "vendor and own it") the car builder was copied into this branch, and it is edited here from now
on.

## Where it came from

- `mxnviir/stem-racing-evolution` at commit `e9c896b9774622eb53552db5b1e2d36d4108b5a1`, on branch
  `claude/loving-keller-q72mvv`.
- Every `evo_patches/` fix was then applied once, with `python evo_patches/apply.py <checkout>`:
  - P1–P3 mass bookkeeping;
  - soft_cap v2.1;
  - sidepod_rules S1;
  - nose_material;
  - legality_fixes L1–L7;
  - rear_wing_shape W1–W9;
  - the layout_params changes.

## What it replaced

The `car/`, `search/` and `cfd/` folders previously in this branch were an older copy of the same code, a strict
subset of it. The second gene schema (10 evolved genes instead of 12) was that stale copy.

## Removed with it: the SimScale route (owner, 2026-11-28: no compute on SimScale)

| Removed | What it was |
|---|---|
| `cfd/simscale_*.py` | the evaluator, template, domain and render |
| `cfd/test_simscale.py`, `cfd/_parity.py` | their tests and parity check |
| `search/layout/simscale_layout.py` | the SimScale layout campaign |
| `search/shape/simscale_shape.py` | the SimScale stage-2 CMA campaign |
| `search/sidepod/` | the SimScale CMA search on the trial car's sidepods |
| `search/layout/results/` and `search/sidepod/results/` | SimScale results |
| `docs/RUNBOOK.md`, `docs/SEARCH.md` | the SimScale run book and the SimScale searches |

## Kept under new names (the code is unchanged)

| Was | Now |
|---|---|
| `simscale_layout.race_model` / `race_time` / `SWITCHES` | `search/layout/race.py` |
| `simscale_shape.COARSE` / `AMP_MM` | `search/shape/shape_space.py` |
| `search/sidepod/objective.py` (RaceModel) | `car/race/objective.py` |
| layout names such as L0039, from the SimScale results | `search/layout/named_layouts.json` (genes only) |

## How it is used now

- `carhybrid/*.py` take the builder's root as their `evo` argument, which defaults to this repository's root.
- The workflows no longer check out a second repository and no longer patch anything at run time.
- AWS ships the repository alone.

Records of earlier results (for example `carhybrid/results/`, `docs/METHODS_TRIED.md`) still mention SimScale where
those results came from it. They are history, not code.
