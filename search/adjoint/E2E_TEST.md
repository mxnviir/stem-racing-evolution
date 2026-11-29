# The adjoint chain, end to end on a coarse mesh (written 2026-11-28, before any run)

Owner 2026-11-28: link the adjoint to the free-form body; the real gradients come from DAFoam on the 2.1 M-cell
wall-resolved mesh on AWS Batch; before AWS, "prove the whole chain end to end on a coarse mesh on GitHub Actions"
("Yes, run it"). The coarse gradient is only the general direction; this test is about the MECHANISM: that every
piece runs and joins up, inside the very container AWS will run.

## What runs (`.github/workflows/adjoint_e2e.yml`)
1. **image**: `search/adjoint/aws/Dockerfile` built on a runner (DAFoam v5.1.1 + OpenFOAM v2412 + the pipeline's
   Python) and pushed to GHCR, tagged with the commit.
2. **adjoint** (one runner, 4 cores, 16 GB + 16 GB swap): `batch.py package` makes the job archive exactly as for
   AWS; the container runs `entrypoint.sh` on it (IN_TGZ / OUT_DIR instead of S3). The car: the team layout
   (`layout_genes.x_default()`), its own free-form body as the seed, CMA vector v = 0. The mesh: the pipeline's
   coarse mesh without wall layers (the setting on which DAFoam's coarse gradient was validated, r 0.98 on bumps;
   a wall-resolved mesh's adjoint does not fit a runner). Production 1000 iterations from cold; steady continuation
   2000 iterations (linearUpwind; upwind if not steady; coarse steadiness mark 0.02 mN); DAFoam Krylov, PC fill 0,
   level 1, restart 200 (the coarse settings that converged on runners); the link -> 45 coarse gradients.
3. **fd** (six runners, same container): the three body numbers with the largest |dD/dv| (fixed rule), each at
   v = +delta e_k and -delta e_k, delta_k = clip(3 mN / |dD/dv_k (half car)|, 0.1, 0.6): each car built, meshed fresh,
   production + the same steady continuation (`stop_after: steady`). Measured slope s_k = (D+ - D-) / (2 delta_k) on
   the steady model's half-car drag (mean of its last 1000 iterations).
4. **verdict** (`e2e_verdict.py`): the marks below; results committed to `docs/checks/adjoint_e2e/<run id>/`.

## Marks (fixed now)
- **E1 (the chain):** the image builds; the adjoint job ends with DAFoam `ok` (no adjoint failure), a steady base
  (either rung), DAFoam's primal within 2 % of OpenFOAM's steady drag, and a gradient for all 45 body numbers.
- **E2 (the gradient means something):** for the three tested numbers, the predicted slope p_k and the measured
  s_k have the same sign for all three, and p_k / s_k lies in [0.5, 4] for at least two of three (DAFoam's coarse
  steady gradient was seen to overstate realised gains about 2.5x; a wrong sign convention, frame, unit or chain
  would miss by far more, or flip signs). A measured slope smaller than 2 SE of itself (fresh-mesh noise, SE from
  the coarse mesh-to-mesh sd 0.32 mN: SE(s_k) = 0.32 sqrt(2) / (2 delta_k)) counts as no evidence either way and is
  reported; if two or more are like that, E2 is INCONCLUSIVE (re-run with larger delta).
- **PASS = E1 and E2.**
- Reported, not marked: each step's time and memory, the steady rung used, the active points and their share of
  the sensitivity, DAFoam's residual history, the sum of dD/dX (translation check), the link's exact geometric
  test (`test_link.py`, run separately on a built car: volume and first moments).

## What it does NOT show
Anything about the 2.1 M-cell wall-resolved adjoint: its memory, its convergence (it stalled on some designs
before), the wall-resolved boundary conditions in DAFoam. The first AWS job is that test; its result is read the
same way (E1, and E2 with fresh-mesh checks on the fine mesh if wanted).

## Amendment 1 (2026-11-28 18:10, after e2e-4; before any probe)
**e2e-4 (run 46163110187): E1 FAIL, the adjoint did not converge.**
- **What worked in the container:** the car built; the production run was coarse (93,932 cells, 229.20 mN); the
  linearUpwind continuation was steady (span 0.0002 mN, so the upwind rung was not used); DAFoam's primal reproduced
  OpenFOAM's drag to 0.0001 %.
- **What failed:** both Krylov adjoints (D and L) stalled. D went 3.15e-2 to 2.12e-2 by iteration 200, then stayed
  flat to 2000 (PetscConvergedReason -3). L stalled at 5.2e-2. The settings were the registered coarse ones (PC fill 0,
  level 1, restart 200).
- **Why that is not new:** the same settings converged on the coarse mesh's first-order upwind steady flow before
  (adjoint repo ROUTES.md 2026-11-20) and stalled on linearUpwind states.

**Probes (one run, no forward checks).** The same car and chain, three variants:
- `pc`: linearUpwind base, stronger preconditioner (fill 1, level 2, restart 400, 3000 iterations);
- `upwind`: an upwind-only steady base, the registered preconditioner;
- `upwind_pc`: both changes.

**Read-out:** whether DAFoam's drag adjoint converges (`converged_D`), its iterations and time. The full test (E1, E2
with the six forward checks) is then re-run with the first converging variant in this order: `pc` (it keeps the
owner's linearUpwind-first choice), then `upwind`, then `upwind_pc`. Taking the adjoint on an upwind base for the AWS
jobs changes the owner's choice, so it goes to the owner first. Marks unchanged.

## Amendment 2 (2026-11-28 20:40, after the probes; owner's decision: "Both in parallel")
**Probe results (run 46173187207, same car):**

| Variant | Steady base | Drag adjoint | Lift adjoint |
|---|---|---|---|
| `upwind` (registered PC) | upwind | not converged: 3.2e-2 → 1.0e-5 in 2000 iterations, still falling | not converged: 6.0e-6 |
| **`upwind_pc`** (fill 1, level 2) | upwind | **converged in 157 iterations** (3.0e-8) | **converged in 155 iterations** |
| `pc` (fill 1, level 2) | linearUpwind | runner lost at about 90 min, before DAFoam ended; most likely out of memory on 16 GB + 16 GB swap | — |

- **`upwind_pc` passes E1:** DAFoam's primal matches OpenFOAM to 0.002 %, and all 45 gradients come out. The masked
  link agrees with the shared core's `grad.py` at cosine 0.991. 1,618 of 3,103 points are active.
- **The upwind base is a different flow:** its steady drag is 272.8 mN against the production run's 231.3 mN on the
  same mesh, 17 % higher.

**What runs next (owner):**
1. The full test (E1, E2 with the six forward checks) on `upwind_pc`, under the registered marks: E2 compares the
   predicted slope with the steady model's measured slope.
   - Reported, not marked: each forward car's PRODUCTION drag. These give the same slopes on production drag, which
     is what the score uses: does the upwind adjoint predict production changes?
2. In parallel, `pc` again with 40 GB of swap, to see whether linearUpwind plus the strong preconditioner converges.

**Then:** the AWS jobs use linearUpwind if `pc` converges there, otherwise upwind (`upwind_pc` settings). This is
recorded as decided by the owner. On AWS memory is not the limit; the 2.1 M-cell case is set to fill 1, level 2.

## Amendment 3 (2026-11-28 22:45, after the two amendment-2 runs; before the next probe)
**Neither run gave a converged adjoint.**

| Run | Variant | Steady drag | Drag adjoint (restart 400) |
|---|---|---|---|
| 46187320439 | `upwind_pc` | 270.9 mN | residual 3.2e-2 → 2.2e-2 by iteration 300, then GMRES "breakdown" (reason −5) at 400 |
| 46187329394 | `pc`, 40 GB swap | 231.3 mN | did not run out of memory; residual 3.2e-2 → 2.5e-2 by 700, then breakdown at 800 |

- **The breakdowns:** both came exactly at a restart boundary, with the residual estimate collapsing to about
  1e-310. Every earlier run with restart 200 ran on without breaking down.
- **No gradient, no forward checks:** an unconverged drag adjoint is not kept, so neither run produced a gradient.
- **Mesh dependence:** the same `upwind_pc` settings converged in 157 iterations in run 46173187207, on another fresh
  mesh of the same car (steady drag 272.8 mN there). So whether the coarse adjoint converges depends on the mesh
  realisation, not only on the settings.

**Probe (one run, four jobs, 40 GB swap, no forward checks):** restart 200 with the strong preconditioner, on the
linearUpwind base (`pc_r200`) and the upwind base (`upwind_pc_r200`), each on meshing frames 0 and 1. The read-out is
convergence per job: how often each base converges, not one draw. Owner's rule unchanged: linearUpwind if it
converges reliably, else upwind.

### Amendment 3 result (run 46196963556): no job converged

| Job | Steady drag | Drag adjoint |
|---|---|---|
| `pc_r200` k0 (linearUpwind) | 231.2 mN | stalled: 2.7e-2 after 3000 iterations |
| `pc_r200` k1 (linearUpwind) | — | runner lost (memory) |
| `upwind_pc_r200` k0 | 270.3 mN | slow: 6.3e-3 after 3000 iterations |
| `upwind_pc_r200` k1 | 272.7 mN | breakdown at iteration 200 |

**All coarse probes so far (drag adjoint; the target is about 3e-8, a relative tolerance of 1e-6):**

| Base | Preconditioner, restart | Jobs | Outcome |
|---|---|---|---|
| linearUpwind | weak, 200 | 1 | stalled at 2.1e-2 |
| linearUpwind | strong, 400 or 200 | 4 | 1 stalled at 2.7e-2, 1 breakdown, 2 runners lost |
| upwind | weak, 200 | 1 | still falling steadily at 2000 iterations: 3e-2 → 1.0e-5 |
| upwind | strong, 400 | 2 | 1 converged in 157 iterations, 1 breakdown |
| upwind | strong, 200 | 2 | 1 slow (6.3e-3 at 3000), 1 breakdown |

**What this shows on the coarse mesh:**
- The strong preconditioner either converges fast or breaks down, depending on the mesh draw: 1 of 4 converged.
- linearUpwind never got below 2e-2.
- The weak preconditioner on the upwind base is the only steady descender, about 3× per 500 iterations. At that
  rate it would reach tolerance in about 4500–5000 iterations.

The next step goes to the owner.
