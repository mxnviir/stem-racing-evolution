# The shared pipeline (every method uses it)

```
design (genome) ──► rules applied ──► geometry engine builds it ──► legal? ──► CFD score on GitHub ──► race time
                                        (car/, not ours)              │                                   │
                                                                      └─ built car written back ◄─────────┘
                                                        (gradient methods only) ──► DAFoam adjoint on AWS ──► gradient in the design's numbers
```

## The pieces

| Piece | What it does | Code | Runs on |
|---|---|---|---|
| Genome | the whole car: 12 layout numbers, body, rear wing (NACA 0015, 0°). Body as millable **surfaces** (a control grid) or a 3-D **level set** (B-spline coefficients) | [genome.py](../../carhybrid/genome.py) | anywhere |
| Seeds | organic bodies: streamline, blobs, pods, cppn, team | `genome.seed` | anywhere, seconds |
| Variation | multi-scale bumps, ripples, grow/shrink, crossover, layout and wing changes | `genome.mutate`, `genome.crossover` | anywhere |
| Rules | the regulations' required solid and required air applied to the body field before the build (`rule_csg`, default); LP projection (`"project": "lp"`) or none as options | `genome.rule_csg`, `genome.project` | the job |
| Build | the geometry engine builds the car: legal or refused, exact mass | [make_car.py](../../carhybrid/make_car.py) `--genome` → `car/` | GitHub job, ~10 min |
| Fitback | the car as built is written back into the genome (what is inherited) | `genome.fitback` | the job |
| Score | audit protocol: fresh wall-resolved mesh (2.1 M cells), 1000 iterations, drag and lift = mean of 200–1000, frame k (mesh shift 0–3) | [audit/run_case.py](../../audit/run_case.py), workflow [carhybrid.yml](../../.github/workflows/carhybrid.yml) | GitHub, ~2.2 h, free, ~20 at once |
| Race time | the race model at the car's own mass and layout with that frame's drag and lift | `loop.frame_score` | anywhere |
| Gradient | score with the state kept → DAFoam primal → adjoint (GMRES) for drag and lift → sensitivities mapped to the design's numbers, with the surface-displacement metric | [fine_adjoint.sh](../../carhybrid/fine_adjoint.sh), [grad.py](../../carhybrid/grad.py) (surfaces / team), [genome_grad.py](../../carhybrid/genome_grad.py) (level set), [wing_grad.py](../../carhybrid/wing_grad.py) | **AWS** (~315–420 GB at 2.1 M) |
| Dispatch | each driver's `advance` writes the next batch; the workflow's collect step commits it and dispatches it (GitHub) or launches it (AWS) | [dispatch.sh](../../carhybrid/dispatch.sh), [aws/](../../carhybrid/aws/README.md), [cloud/](../../carhybrid/cloud/README.md) | GitHub Actions |

## Gates on a gradient (never changed after a result)

| Gate | Passes when |
|---|---|
| F1 | DAFoam's drag within 2 % of the pipeline's |
| F2 | steady: 100-iteration block means of the last 500 iterations span ≤ 0.10 mN (a reading now: the flow is unsteady, DECISIONS Z25) |
| F3 | GMRES reaches 1e-6 |
| fd_check | a finite difference on fresh meshes has the gradient's sign and 0.5 ≤ ratio ≤ 2 |
| G3 | the adjoint works on organic shapes: F3 on ≥ 4 of 5 and fd_check on ≥ 4 of 5 |

## Noise (what a measured improvement must beat)

- Race time, pooled frame-to-frame SD: 1.32 ms (`fz_noise`, 6 cars × 4 frames at 2.12 M). Prior used by the drivers:
  0.69 ms on 20 dof (DECISIONS E15).
- Drag frame SD: team car 0.742 mN, OL4 4.403 mN; lift 6.663 / 8.580 mN.
- The 1000-iteration score agrees with a 2000–4000-iteration mean within about one frame SD (Z25).

## Meshing

snappyHexMesh runs on one core by default. 4-core hierarchical meshing passed the pre-registered test (Z24: identical
meshes, scores within frame noise, 2–2.7× faster); adopting it is the owner's call (`P2_MESH_NP`,
[patch_mesh.py](../../carhybrid/patch_mesh.py)).

## Starting a batch by hand

```bash
gh workflow run carhybrid.yml --ref <branch> -f batch=<batch>
```

While `carhybrid/DISPATCH_PAUSED` exists, `dispatch.sh` commits each next batch but dispatches nothing.
