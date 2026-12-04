# 03 Adjoint trust-region loop

**Code:** [carhybrid/loop.py](../../carhybrid/loop.py), with [grad.py](../../carhybrid/grad.py),
[wing_grad.py](../../carhybrid/wing_grad.py) and [fine_adjoint.sh](../../carhybrid/fine_adjoint.sh). Method and the
reason for every rule: [carhybrid/LOOP.md](../../carhybrid/LOOP.md), [carhybrid/FINE_ADJOINT.md](../../carhybrid/FINE_ADJOINT.md).

## How it works

Each iteration at the current numbers x (body control grid, plus the rear-wing numbers with `--wing`):

1. **grad:** one production adjoint case (AWS) gives the race-time gradient and the surface-displacement metric M. If
   F1, F2 or F3 fails, it is retried on the next frame. If all retries fail, the arm continues with the gradients it
   already has at x, or stops if it has none.
2. **line:** the direction is δ = −(M + λI)⁻¹g, the steepest descent per mm of surface motion, scaled to 1 mm RMS.
   Candidates are x + a·r·δ for a = 0.5, 1 and 2 (r = trust radius, starting at 0.5 mm), each scored on a frame pair.
3. **judge:** Δ = mean over the pair of T(candidate) − T(base). The SE uses the pooled per-frame scatter of paired
   differences. The best candidate is accepted only if Δ ≤ −3 SE and Δ ≤ −0.1 ms.
4. **radius:**
   - On acceptance, r ← a·r, and a new gradient is taken at the new x.
   - If improvement grew with step length, r doubles and the same direction is tried again.
   - If even the shortest step is worse or illegal, r halves and a gradient from another frame is averaged in.
5. **stop:** r < the minimum radius, 20 line stages, failed gates with no gradient at x, or no feasible direction.

The loop runs on the team car or a named layout (`team`, a genes json), or on an evolved car (`genome:<path>`,
surfaces body, grid `24,9,12,9`).

## Run it

```bash
python carhybrid/loop.py init team 24,9,12,9 --arm <name> --grad-backend aws --radius-mm 0.5 --max-iter 20
```

```bash
python carhybrid/loop.py status
```

`advance` exits 0 when the next GitHub batch is written, 4 when the next stage is an AWS gradient, 3 when the arm has
stopped.

## Cost

Each step costs 1 AWS gradient (about 1–3 h, about 3–5 $ on spot) plus 2–6 GitHub scores. 10 steps ≈ 30–50 $ and
about 1.5–2 days.

## Status (2026-12-04)

| | |
|---|---|
| Built | yes |
| Uses the geometry engine | yes, through `make_car.py` |
| Tested without AWS | 15 unit tests (`tests/test_loop.py`), 7 gradient-map tests (`tests/test_grad.py`) |
| Run on real cars | team car: P0's coarse DAFoam gradient; P1 confirmed it predicts on the production mesh (race-time step −11.3 ms; the drag step beat its opposite by 29.6 ± 2.8 mN). Never run as a loop with a production gradient. |
| Blocked by | the production adjoint does not converge at 2.12 M (Z21, Z22). On the merged engine its line stage built and scored step cars from the stored fz_smoke gradient (plumbing only); most numbers hit the ±1 box at the shortest step, so the built steps are not the computed direction (DECISIONS §7) |
| Limits | level-set bodies cannot be loop arms (open). Coarse gradients on a 16 GB GitHub runner are not viable (O11). |
