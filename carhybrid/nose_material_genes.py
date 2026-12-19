"""Evolvable, backward-compatible controls for the version-2 spatial nose.

The four normalized genes move material through conservative physical controls:
foam opening radius, ABS structural-path radius, foam-core routing radius, and
extra collar around real contacts.  Missing genes preserve the original plan.
The fixed feasibility thresholds remain in car/body/nose_spatial.py; these
controls cannot reduce its 1.5 mm foam/path minima or its 1.0 mm2 wall limit.
"""
from __future__ import annotations

import numpy as np

NAMES = ("foam_opening_radius", "abs_path_radius", "foam_core_radius", "joint_collar_expansion")
DEFAULT_VALUES = (0.0, 0.0, 0.0, 0.0)
MIN_RADIUS_MM = 1.5
MAX_RADIUS_MM = 3.0
MAX_COLLAR_EXTRA_MM = 2.0
MUTATION_SIGMA = 0.08


def vector(values=None) -> np.ndarray:
    """Return four finite normalized genes, clipped like the legacy layout genes."""
    if values is None:
        return np.asarray(DEFAULT_VALUES, dtype=float)
    out = np.asarray(values, dtype=float)
    if out.shape != (len(NAMES),):
        raise ValueError(f"nose material genome needs {len(NAMES)} genes {NAMES}, got shape {out.shape}")
    if not np.all(np.isfinite(out)):
        raise ValueError("nose material genes must be finite")
    return np.clip(out, 0.0, 1.0)


def decode(values=None) -> dict:
    """Map normalized genes to physical nose_spatial plan controls."""
    g = vector(values)
    return {
        "spatial_foam_radius_mm": float(MIN_RADIUS_MM + (MAX_RADIUS_MM - MIN_RADIUS_MM) * g[0]),
        "spatial_path_radius_mm": float(MIN_RADIUS_MM + (MAX_RADIUS_MM - MIN_RADIUS_MM) * g[1]),
        "spatial_core_radius_mm": float(MIN_RADIUS_MM + (MAX_RADIUS_MM - MIN_RADIUS_MM) * g[2]),
        "spatial_collar_extra_mm": float(MAX_COLLAR_EXTRA_MM * g[3]),
    }


def _reflect01(values: np.ndarray) -> np.ndarray:
    """Reflect at the cube walls instead of clipping, avoiding half-no-op mutations at zero."""
    out = np.asarray(values, dtype=float).copy()
    for _ in range(16):
        out = np.where(out < 0.0, -out, out)
        out = np.where(out > 1.0, 2.0 - out, out)
        if np.all((out >= 0.0) & (out <= 1.0)):
            break
    return np.clip(out, 0.0, 1.0)


def mutate(values, rng, strength=1.0) -> np.ndarray:
    """One reflective Gaussian material move; zero strength is an explicit no-op."""
    strength = float(strength)
    if not np.isfinite(strength) or strength < 0.0:
        raise ValueError("nose material mutation strength must be finite and non-negative")
    base = vector(values)
    moved = base + rng.normal(0.0, MUTATION_SIGMA * strength, base.shape)
    return np.round(_reflect01(moved), 6)


def crossover(a, b, rng) -> np.ndarray:
    """Blend material controls continuously; a missing parent means the default plan."""
    va, vb = vector(a), vector(b)
    weight = rng.uniform(0.2, 0.8, va.shape)
    return np.round((1.0 - weight) * va + weight * vb, 6)
