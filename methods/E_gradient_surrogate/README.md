# E Gradient-enhanced surrogate optimisation (not built)

Design only: [ARCHITECTURES.md §3E](../../carhybrid/ARCHITECTURES.md).

## How it would work

```
every evaluation = one AWS fine_adjoint case: it returns the score on its frame AND the gradient
a gradient-enhanced GP on a learned low-dimensional shape space (PCA of the evaluated bodies, 20–40 numbers;
the gradient projected onto it) -> expected improvement -> the next batch of bodies (decoded back to genomes)
```

With a gradient attached, each evaluation is worth about 20–40 plain ones to the model in its learned space. This is
Bayesian optimisation that the adjoint makes high-dimensional.

## Cost

8 AWS cases per round. 10 rounds = 80 gradients, about 200–400 $, 4–6 days on one instance. It needs no GitHub.

## Status (2026-12-03)

| | |
|---|---|
| Built | **no** (about 2–3 days of code) |
| Weaknesses | the learned space only spans what has been evaluated; the most code; the newest method here |
| If the adjoint never works | not viable |
| When to build it | only if A–D leave a clear gap (ARCHITECTURES.md) |
