"""The vertical distance between the car's COM and the thrust line: its measured effect on track time.

Source (owner, 2026-11-29): "Vertical COM Placement Results". 14 vertical distances between the COM and the thrust
vector were tested; each point is the average of 10 track times, mass held constant. The closer the thrust vector and
the COM, the shorter the track time: the tipping moment matters, through reduced thrust efficiency or the extra
normal force (and friction) on the front wheels.

Why it is added on top of the race model: the model's own pitch balance moves load between the front and rear wheels
when the COM rises or falls, but with one rolling coefficient for all four wheels the total friction does not change.
Across 2.5-10 mm it moved the team car's race time by 0.014 % (measured 2026-11-29), against about 16 % in the study.
The mechanism the study names is missing from the model, so its measured effect is applied as a correction.

How it is applied: as a RELATIVE factor on the modelled race time. The study's track times (4.2-4.9 s) are from its
own car and track, so only their ratio is transferred:
    T = T_model * f(dz),   f(dz) = (A + B * clip(dz)) / (A + B * DZ_REF_MM),   dz = z_thrust - z_COM (mm)
- A straight line fitted to the curve (rms residual 21 ms; the largest, 40 ms, at the step near 5 mm).
- clip to the studied range [2.5, 10] mm: no extrapolation. A COM above the thrust line, or more than 10 mm below
  it, gets the end value.
- DZ_REF_MM is where the factor is 1: the car the race model's TIME_COEFFICIENT was calibrated on already carries
  its own offset. That car is not recorded (physics_contract: "set to 0.802 by the team lead"). The team car's offset,
  7.7 mm (chamber axis 31.0 mm, COM 23.3 mm), is used until the owner confirms it.

ASSUMPTIONS TO CONFIRM (docs/DECISIONS.md R12):
- the points are digitised from the owner's graph (about +-0.02 s), not the study's 14 measured values;
- the effect transfers as a ratio to this car and track;
- the reference offset, 7.7 mm.

The correction is on by default. ENABLED = False gives the plain model.
"""
from __future__ import annotations

import numpy as np

ENABLED = True

# Read along the plotted line every 0.5 mm, plus the step after 5.0 mm (owner's graph, 2026-11-29). Seconds: the
# average of 10 track times in the study.
DIGITISED_DZ_MM = (2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.1, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 8.5, 9.0, 9.5, 10.0)
DIGITISED_T_S = (4.24, 4.27, 4.30, 4.34, 4.385, 4.435, 4.495, 4.52, 4.58, 4.635, 4.65, 4.68, 4.73, 4.79, 4.82,
                 4.84, 4.905)
DZ_RANGE_MM = (2.5, 10.0)
DZ_REF_MM = 7.7

_B, _A = np.polyfit(np.asarray(DIGITISED_DZ_MM), np.asarray(DIGITISED_T_S), 1)


def factor(dz_mm: float) -> tuple[float, float]:
    """(f, df/d dz per mm) at a COM-to-thrust distance dz (mm, thrust above COM positive).
    F09: clip |dz_mm| symmetrically so a COM rising ABOVE the thrust line (dz < 0) is penalized
    symmetrically rather than receiving the maximum -10.1% speed bonus."""
    if not ENABLED:
        return 1.0, 0.0
    lo, hi = DZ_RANGE_MM
    ad = abs(dz_mm)
    inside = lo <= ad <= hi
    d = min(max(ad, lo), hi)
    den = _A + _B * DZ_REF_MM
    sgn = 1.0 if dz_mm >= 0.0 else -1.0
    return float((_A + _B * d) / den), float((_B / den) * sgn if inside else 0.0)
