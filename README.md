# STEM Racing car optimiser

Designs a STEM Racing Professional Class car (2026-27 regulations): every candidate is built as a real, legal,
millable car by the builder, timed in OpenFOAM on the audit protocol, and scored by race time. CFD runs on GitHub
Actions (hosted runners) and, for production-mesh adjoints, on AWS EC2 (`carhybrid/aws/`). SimScale is not used.

```
car/            the car builder: one set of numbers -> a whole legal car (vendored: docs/VENDORED_BUILDER.md)
  body/           the milled body (layout, rule masks, free-form field, 3.175 mm ball milling, mass)
  race/           the race-time model (thrust curve, mass and COM, pitch, wheel friction; objective.RaceModel)
  parts/          nose cone, wings, wheels, halo, tether guides, supports, glue joints
  build/          run_car.py (build one car) and legality.py (the scrutineer's checks)
search/layout/  layout numbers, one car's record (layout_car), race time (race.py), named layouts
search/shape/   the free-form body's stage-2 grid (shape_space.py)
cfd/            CAD I/O and the closed CFD surface of a car (cadio, layout_wrap)
methods/        one folder per optimisation method: how it works, commands, cost, status (methods/README.md)
carhybrid/      OpenFOAM + DAFoam: adapt, score, adjoint gradient, the trust-region loop, the layout search,
                evolution; GitHub and AWS automation (METHOD.md, LOOP.md, BO.md, EVOLUTION.md)
audit/          the audit protocol's scoring script (fresh wall-resolved mesh, 1000 its, mean of 200-1000)
seedhybrid/     the earlier seeded sidepod campaign (adjoint-led hybrid on the team car's sidepod)
vendor/adjoint/ the OpenFOAM installer, case setup, meshing and DAFoam machinery (vendored)
evo_patches/    the builder fixes, now applied in car/ and search/ (kept for their documentation and tests)
docs/           how the builder works, the rules map, every parameter, every method tried
```

**Plans and decisions:** [carhybrid/ARCHITECTURES.md](carhybrid/ARCHITECTURES.md) (how evolution and the adjoint
work together: five architectures, the AWS gates, the bake-off), [carhybrid/EVOLUTION.md](carhybrid/EVOLUTION.md)
(genomes, seeds, driver), [carhybrid/LOOP.md](carhybrid/LOOP.md) (the trust-region loop),
[docs/DECISIONS.md](docs/DECISIONS.md) (every choice with its reason, and what is left open for testing).

Start with [carhybrid/METHOD.md](carhybrid/METHOD.md) (the method and its state), then
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (how a car flows through the builder) and
[docs/RULES.md](docs/RULES.md) (every regulation and its check).

Status: race times are model numbers (CFD drag and lift on a model of the car, a calibrated race model), not track
measurements.

No licence is granted. All rights reserved.
