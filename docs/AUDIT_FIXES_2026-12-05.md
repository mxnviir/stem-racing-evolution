# Audit Fixes & Deep-Dive Report (`claude/geo-engine-merged`, 2026-12-05)

- **Branch:** `claude/geo-engine-merged` (starting from `6e858240`)
- **Companion audit:** `docs/AUDIT_2026-12-05.md` (on `claude/geo-audit-agy`, commit `066e8229`)
- **Scope:** Fixes for F01–F20 across all optimisation approaches (01 Evolution A/B/D, 02 BO, 03 Adjoint Loop, Bilevel C, `surfaces` & `levelset` bodies, `--no-joints` search & finalist manufacturing builds), plus deep-dive root-cause analysis and fixes for the open §7 problems discovered in `6e858240`.

---

## New Deep-Dive Findings Fixed (Beyond Initial Audit)

### D01 — Why `loop.py` Saturated 359 of 513 Numbers to `±1` at the Shortest Step (`DECISIONS.md` §7)
- **Affected Approaches:** `03 Adjoint Loop`, `Architecture A (polish)`, `Architecture C (Bilevel)`
- **File:** `carhybrid/loop.py:177-205, 273-276, 431-438`
- **Why it was wrong / bad:**
  1. **Zero-metric explosion (207 of 720 numbers on the `24,9,12,9` grid):** Off-car or held control points have `M_jj = 0`, meaning they move zero surface area. Previously, `direction()` solved `(M + reg * I) d = -g` without freezing `M_jj == 0` components. Any tiny numerical gradient noise on those 207 numbers was divided by `reg = 1e-3 * mean(diag(M))`, exploding `|d_j|` to `>> 1` and smashing them into `±1` during `np.clip(x + a * r * d, -1, 1)`.
  2. **Fine-grid nullspace checkerboard amplification (359 of 513 active numbers):** On a 720-D cubic B-spline grid, adjacent control points have high-frequency checkerboard modes (`+1, -1, +1, -1`) whose surface displacements largely cancel in `d^T M d`. Inverting `M + 1e-3 * mean(diag(M)) * I` amplified those near-nullspace modes to `||d||_∞ ≈ 10..50` even while `sqrt(d^T M d / area) = 1.0 mm`. At `a * r = 0.25 mm`, `np.clip` slammed 70% of the active control points flat onto `±1.0`, so all three line-search candidates (`0.5 r, 1.0 r, 2.0 r`) collapsed toward the same hypercube corner rather than moving along the computed descent direction — explaining why the smoke run got `measured_over_predicted = -1.03` and `verdict = too_big`.
- **Fix:**
  - Freeze zero-metric components (`diag(M) <= 1e-9 * mean_diag`) in `direction()` so off-car/inactive control points always get `d_j = 0.0`.
  - Add Levenberg-Marquardt Tikhonov damping (`max_inf = 1.0 / (0.5 * r)` passed from `line_from_gradients` and `random_direction`): when `||d||_∞ > max_inf`, `lam` is increased geometrically (`×3` up to `1e3`), smoothly rotating the step from ill-conditioned `M^{-1} g` toward Euclidean steepest descent `-g` (always guaranteed `d^T g < 0` and unit RMS surface motion) until the shortest step `0.5 r` stays inside `[-1, 1]` along the actual computed direction.
  - Added regression test `test_zero_metric_and_box_damping` in `carhybrid/tests/test_loop.py`.

### D02 — Root Cause of `integ5` 1 mg Run-to-Run Mass Wobble (`DECISIONS.md` §7)
- **Affected Approaches:** All methods (search, confirm, loop, evolution, finalist)
- **File:** `car/parts/rear_wing_engine.py:310, 522, 576, 581`
- **Why it was wrong / bad:** Four `trimesh.sample()` calls (`cloud` for wing height `z`, `_clear` for strut T7.9/wheel rejection, and `measure` for wing/strut T7.9 & wheel-clear gates) omitted `seed=`. Over 5 identical builds on the exact same body (Run `47490266402`), wing `z` drifted by `0.0088 mm` (changing strut length and mass by ~1 mg) and `rw_support_wheel_clear` drifted by `0.2421 mm` — enough to flip legality near a constraint boundary.
- **Fix:** Passed explicit `seed=1` to all 4 `.sample(...)` calls, pinned HiGHS `threads=1, random_seed=0` in `carhybrid/constraints.py`, canonicalized SVD column signs in `carhybrid/evolve.py:latent()`, sorted `glob()` in `evolve.py` & `bilevel.py`, and restored `enforce_symmetry` after `close_pinches` in `car/body/param_body.py:_shave_to`.

---

## Summary of Audit Fixes Applied (F01–F20)

| ID | Area | Files Fixed | What Changed |
|---|---|---|---|
| **F01** | Organic body freedom | `car/body/unified_phi.py`, `car/body/exact_zones.py`, `car/body/bounding_volumes.py` | Removed forced non-regulation cuboids (`_marking_room_mask` 55 mm T4.6 brick & floor-to-rim T4.7 wall, `_axle_support_mask` axle bars, Ref A stub, 11 mm under-halo & behind-halo blocks); fixed front-wheel width copy-paste bug (`13.25 mm` vs `17.25 mm`); widened `y_body_half_m` from `28.0 mm` to `32.5 mm` (65 mm Model Block). |
| **F02** | Finalist wheel-support joints (Q3) | `car/parts/joints.py` | Added explicit `export_file` and `foam_counted` fields on `Joint`; `engine_support_joint` now exports `printed_support_front/rear.stl`, trims against `body_full`, pins `y = 0` cap vertices, enters `legality.manufactured_checks` and `mass_report.json`, and stops double-subtracting saddle foam mass. |
| **F03** | Severed 2-piece body | `car/body/exact_zones.py`, `car/build/legality.py` | `cut_boxes` requires `len(out.split(only_watertight=False)) == 1`; `T4.1_single_body` checks `max(n_mesh, field_bodies)` so `field_bodies=1` never masks a severed STL. |
| **F04** | T6.1 tether line plug bypass | `car/build/legality.py` | Fixed `"printed_tether"` prefix skip, removed global `±1.5 mm` exemption for non-tether solids (plugs inside the guide now fail), and interpolated the line across both guides' `(x0, z0) → (x1, z1)`. |
| **F05** | T5.6 cartridge protrusion & silent skip | `car/build/legality.py` | Measured `T5.6_protrusion` from the actual rear of the car (`allb[:, 0].max()`) and ran `T5.6_cartridge_seen_all_round` unconditionally (failing if `x1 <= x0`). |
| **F06** | Stale `_grid_bore` waiver | `search/layout/layout_car.py` | Removed unbounded `BORE_BOX` and `T5.5_chamber_clear` waivers; retained only `< 1.0 mm³` speck tolerance on `block_body_inside_official_block`. |
| **F07** | Level-set `fitback` `y = 0` air sheet | `carhybrid/genome.py` | Mirrored `m` across `y = 0` (removing internal cap) before `signed_distance` and mirrored `j = 0` from `j = 2` before `spline_filter`. |
| **F08** | Surfaces `bspline` negative-`S` clamp | `car/body/freeform.py`, `carhybrid/genome.py` | Stopped clamping `bspline=True` `S` coefficients to `>= 0` in `from_unit` and `_body_move`; clamped evaluated `side >= 0` in `freeform.surfaces()`. |
| **F09** | `com_thrust_offset` sign/clip bug | `car/race/com_thrust_offset.py`, `car/race/tests/test_com_thrust_offset.py` | Clipped `abs(dz_mm)` symmetrically with signed derivative so COM above thrust line (`dz < 0`) is penalized symmetrically instead of getting `-10.1%` speed bonus. |
| **F10** | Front-wing T8.7 engine vs referee | `car/parts/front_wing_engine.py` | Matched referee's `JOINT_EXEMPT_MM = 5.5 mm` and mirrored `body_half_m` across `y = 0` before the P15 buried-point filter. |
| **F11** | Other engine vs referee mismatches | `car/parts/front_wing_engine.py`, `car/parts/rear_wing_engine.py`, `car/parts/support_field.py`, `car/parts/assembly.py` | Fixed R2 `min(gates)` blocking valid T8.6.1 fixes; added `T6.1_fw_tether_corridor` to `_place_for_clear_air`; stopped swallowing T6.1 exceptions to `+1.0`; added `T3.4_fw_width_max` & `T3.7_rw_clearance`; fixed `support_field.build_front` `y_touch` & `TIP_BAND_MM = 1.0`; matched `assembly.py` chamber keep-out radius (`15.75 mm`) with `joints.py`; checked `tether_offsets_mm >= 0`. |
| **F12** | Referee vs regulation text | `car/build/legality.py` | Included hubcaps in `T3.4`/`T3.5`/`T3.7`/`T7.12.1`; bounded `T7.12.1` by wheel outer `y`; checked all rear-wing elements in `T9.6`/`T9.7`; fixed `T8.8` blind spot & embedded-wing `T8.7` failure; checked `depth_max_mm` in `T5.3`; checked `3.0 mm` over 45 mm min depth in `T5.5`; failed `T4.2` when `cargo_placement` is explicitly `None`. |
| **F13** | `cut_boxes` fallback & `AttributeError` | `car/body/exact_zones.py`, `car/body/unified_phi.py`, `car/build/run_car.py` | Clamped `_seat_cut` vertical offset to `<= 0.5 µm`; guarded `attempt()` exceptions; recorded `cut_exact_tol_e`; removed 75-line `except AttributeError: pass`; refused `cut_exact_new_zones is False` in `run_car.py`. |
| **F14** | `sliver_wedges` / `join_wedge` (R4) | `car/parts/joints.py` | Moved `sliver_wedges` after bore/halo/ballast cuts; excluded other parts' wedges in `join_wedge`; guarded refused nose wedge at `x_cut`; aligned conservation tolerance with `_drop_dust`; checked `piece` against `T7.13` claw. |
| **F15** | Non-determinism | `car/parts/rear_wing_engine.py`, `carhybrid/constraints.py`, `car/body/param_body.py`, `carhybrid/evolve.py`, `carhybrid/bilevel.py` | Seeded all 4 `.sample()` calls; pinned HiGHS; canonicalized SVD signs; sorted `glob()`; added `enforce_symmetry` in `_shave_to`. |
| **F16** | Body globals & ballast crash | `car/body/param_body.py`, `car/body/exact_zones.py`, `car/build/run_car.py`, `car/body/unified_phi.py` | Persisted `t851_cap_aft_mm` on `UnifiedGeometry`; fixed `run_car.py` ballast update; anchored bore to exact `rear_face_m`. |
| **F17** | AWS & `DISPATCH_PAUSED` safety | `.github/workflows/carhybrid_cloud.yml`, `carhybrid/evolve.py`, `carhybrid/loop.py` | Enforced `DISPATCH_PAUSED` and `FROZEN=head` in `carhybrid_cloud.yml` (`launch` and `wait`); stopped infinite AWS re-dispatch on `grad_refused` in `evolve.py`; aligned `loop.gate_problem` F2 with Z25. |
| **F18** | Drivers & `collect` (R7) | `carhybrid/evolve.py`, `carhybrid/make_car.py`, `.github/workflows/carhybrid.yml` | Protected scored cars from failed 2nd-frame runners; prevented multi-frame fitback drift; shrunk radius on illegal adjoint steps; updated `rec.json` on `adapt.py` failure; added `highspy`, `shopt -s nullglob`, `grad_metric.npz` 90 MB rule, and `PUSHED=1` check in `carhybrid.yml`. |
| **F19** | Gradient maps | `carhybrid/grad.py`, `carhybrid/genome_grad.py`, `carhybrid/wing_grad.py`, `carhybrid/com_grad.py`, `carhybrid/loop.py` | Used `nose_bare.stl` and `nose_split["x_cut_mm"]` for foam/printed density; added `narrowed_for_supports_mm` to `wing_grad.topology()`; checked `lead < lead_cap_g` in `com_grad.py`; preserved `gen["shape"]` in `loop.wing_start`. |
| **F20** | CFD export & stale mutation metadata | `search/layout/layout_car.py`, `carhybrid/genome.py` | Fixed `piece = piece.translate(...)` (no duplicated wing pieces in CFD); cleared stale `support_anchor`/`fitted_from_build` in `mutate` & `crossover`. |
