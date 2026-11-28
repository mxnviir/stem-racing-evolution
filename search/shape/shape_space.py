"""The free-form body's stage-2 numbers: the coarse displacement grid and its mm per unit (freeform.from_unit).
Moved here from simscale_shape.py on 2026-11-28 when the SimScale route was removed (same values)."""

COARSE = (5, 2, 3, 4)        # displacement control points: along the car, across the top, up the side, across the floor
AMP_MM = (6.0, 4.0, 6.0)     # mm per unit of the numbers: top, bottom, side
FIT_GRID = (24, 9, 12)       # the surfaces' own control grid, fitted to the stage-1 car (IoU 0.85 on L0044)
NOSE_LEAD_MM = 2.0           # the seed nose starts this far ahead of the seed front wing's leading edge
