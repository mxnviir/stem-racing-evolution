"""com_thrust_offset: the study's relative effect is reproduced, 1 at the reference, flat outside the studied range,
and the race model's slope with respect to the COM's height includes it exactly (finite difference)."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import com_thrust_offset as C  # noqa: E402


def test_factor_shape():
    assert abs(C.factor(C.DZ_REF_MM)[0] - 1.0) < 1e-12
    lo, hi = C.DZ_RANGE_MM
    ratio = C.factor(hi)[0] / C.factor(lo)[0]
    study = C.DIGITISED_T_S[-1] / C.DIGITISED_T_S[0]
    assert abs(ratio - study) < 0.01                       # the line spans the study's +15.7 % within 1 %
    assert C.factor(lo - 3)[0] == C.factor(lo)[0] and C.factor(lo - 3)[1] == 0.0   # no extrapolation inside [-lo, lo]
    assert C.factor(hi + 3)[0] == C.factor(hi)[0] and C.factor(hi + 3)[1] == 0.0
    # F09: COM above thrust line (dz < 0) is penalized symmetrically, not given the max speed bonus
    assert abs(C.factor(-5.0)[0] - C.factor(5.0)[0]) < 1e-12
    assert abs(C.factor(-5.0)[1] + C.factor(5.0)[1]) < 1e-12
    f, df = C.factor(6.0)
    h = 1e-4
    assert abs(df - (C.factor(6.0 + h)[0] - C.factor(6.0 - h)[0]) / (2 * h)) < 1e-9


def test_race_model_slope():
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
    from types import SimpleNamespace
    from objective import RaceModel
    M = RaceModel(SimpleNamespace(x_nose_mm=0.0, x_front_axle=-55.4, x_rear_axle=-193.4, tail_x=-257.2,
                                  cartridge_out_mm=12.5, thrust_z=31.0))
    mass = {"race_mass_g": 71.8, "com_z_mm": 25.0, "com_x_car_mm": 150.0}
    T, g = M(0.47, 0.2, mass)
    h = 0.01                                               # mm
    Tp = M(0.47, 0.2, dict(mass, com_z_mm=25.0 + h))[0]
    Tm = M(0.47, 0.2, dict(mass, com_z_mm=25.0 - h))[0]
    fd = (Tp - Tm) / (2 * h * 1e-3)                        # per metre
    assert abs(g["com_height_m"] - fd) <= 1e-3 * abs(fd)
    assert g["com_height_m"] < 0                           # raising the COM towards the thrust line is faster
