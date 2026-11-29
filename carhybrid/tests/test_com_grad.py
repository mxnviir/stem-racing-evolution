"""com_grad.py: the race-time term of a mass change through mass AND the COM's height (owner 2026-11-29: the
COM-to-thrust factor wired into the gradients), against the COM recomputed directly, with and without lead."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import com_grad as CG  # noqa: E402


def test_lead_fill_level():
    assert abs(CG.lead_top_z(0.0) - (24.0 - 6.35)) < 1e-9
    full = 1490.9 * CG.LEAD_G_MM3                          # the App. ix container (V10), mm^3 -> g of lead
    assert abs(CG.lead_top_z(full) - 24.0) < 0.02
    assert CG.lead_top_z(0.85) < CG.lead_top_z(5.0) < CG.lead_top_z(10.0)


def _T(M, zc, dT_dm=7.5e-3, dT_dz=-14.9e-3, M0=69.35, z0=23.46):
    """a linear race model about (M0, z0): s"""
    return dT_dm * (M - M0) + dT_dz * (zc - z0)


def test_no_lead_matches_the_recomputed_com():
    rec = {"mass": {"race_mass_g": 69.35, "com_z_mm": 23.46, "lead_g": 0.0}}
    dm, z = 0.01, 35.0                                     # 10 mg of foam high on the body
    t, dz = CG.mass_com_term([dm], [dm * z], rec, 7.5e-3, -14.9e-3)
    M1, z1 = 69.35 + dm, (69.35 * 23.46 + dm * z) / (69.35 + dm)
    assert abs(dz[0] - (z1 - 23.46)) < 1e-6
    assert abs(t[0] - _T(M1, z1)) < 1e-8


def test_with_lead_the_mass_is_held_and_the_lead_leaves_from_its_top():
    lead = 3.0
    rec = {"mass": {"race_mass_g": 69.35, "com_z_mm": 23.46, "lead_g": lead}}
    dm, z = 0.01, 35.0
    t, dz = CG.mass_com_term([dm], [dm * z], rec, 7.5e-3, -14.9e-3)
    zt = CG.lead_top_z(lead)
    z1 = (69.35 * 23.46 + dm * z - dm * zt) / 69.35
    assert abs(dz[0] - (z1 - 23.46)) < 1e-9
    assert abs(t[0] - _T(69.35, z1)) < 1e-9 and t[0] < 0  # foam up, lead out low: the COM rises, faster
