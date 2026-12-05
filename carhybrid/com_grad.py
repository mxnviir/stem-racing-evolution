"""The race time's dependence on mass AND the COM's height, for the gradient maps (grad.py, genome_grad.py,
wing_grad.py) and the layout model (bo_model.py). Owner 2026-11-29: keep the COM-to-thrust factor (docs/DECISIONS.md
R12) "and wire it".

The race model's own gradient (objective.RaceModel, com_thrust_offset applied) gives dT/dm (s per g of race mass) and
dT/dz_COM (s per mm). A shape change moves mass dm at heights z: its first moment dMz = sum z dm. Then

  no lead aboard:  the race mass grows by dm, z_COM moves by (dMz - z_COM dm) / M
  lead aboard:     the lead absorbs it (T1.22: the car is ballasted up to the floor), the race mass stays, and the lead
                   that comes out (or goes in) is at the TOP of its fill in the ballast container (App. ix):
                   z_COM moves by (dMz - z_lead_top dm) / M

dT/du = dT/dm * dm/du (no lead only) + dT/dz_COM * dz_COM/du. Before (audit 2026-11-29) the COM was held fixed and,
with lead, the mass term was zero: a shape change that put foam high and lead low (or the reverse) was invisible,
while the race model gives the COM's height ~15 ms per mm.
The COM's x does not enter the race model (its gradient is 0, measured on the team car).
"""
from __future__ import annotations

import json

import numpy as np

# App. ix ballast container (car/body/halo_pocket.py; DECISIONS V10): floor of the halo pocket, slot depth, the
# ball-nose radius, slot half-width, straight length between the arcs' centres
POCKET_FLOOR_Z_MM, DEPTH_MM, BALL_R_MM, HALF_W_MM, STRAIGHT_MM = 24.0, 6.35, 3.175, 6.35, 10.0
LEAD_G_MM3 = 11.34e-3


def lead_top_z(lead_g: float) -> float:
    """Height (mm) of the top of lead_g of lead filled into the container from its floor."""
    zb = POCKET_FLOOR_Z_MM - DEPTH_MM
    z = np.linspace(zb, POCKET_FLOOR_Z_MM, 2001)
    r = np.where(z >= zb + BALL_R_MM, HALF_W_MM,
                 (HALF_W_MM - BALL_R_MM) + np.sqrt(np.maximum(BALL_R_MM ** 2 - (zb + BALL_R_MM - z) ** 2, 0.0)))
    area = STRAIGHT_MM * 2.0 * r + np.pi * r ** 2
    vol = np.r_[0.0, np.cumsum(0.5 * (area[1:] + area[:-1]) * np.diff(z))]
    return float(np.interp(min(max(lead_g, 0.0) / LEAD_G_MM3, vol[-1]), vol, z))


def partials(SL, rec, D20, L20, h_g=0.1, h_mm=0.05):
    """(T0, dT/dm s per g, dT/dz_COM s per mm) of this car at D20, L20 (central differences of the race model)."""
    m = rec["mass"]
    base = {"race_mass_g": float(m["race_mass_g"]), "com_z_mm": float(m["com_z_mm"]),
            "com_x_car_mm": float(m["com_x_car_mm"])}
    if hasattr(SL, "race_model"):
        M = SL.race_model(rec["decoded"])

        def T(**kw):
            return float(M(D20, L20, {**base, **kw})[0])
    else:
        def T(**kw):
            r2 = json.loads(json.dumps(rec)); r2["mass"].update(kw)
            return float(SL.race_time(r2, D20, L20))
    T0 = T()
    dTm = (T(race_mass_g=base["race_mass_g"] + h_g) - T(race_mass_g=base["race_mass_g"] - h_g)) / (2 * h_g)
    dTz = (T(com_z_mm=base["com_z_mm"] + h_mm) - T(com_z_mm=base["com_z_mm"] - h_mm)) / (2 * h_mm)
    return T0, dTm, dTz


def mass_com_term(dm, dmz, rec, dT_dm, dT_dz):
    """dT (s) of a change that adds dm (g) with first moment dmz (g mm) (arrays: per number), and the COM height's
    own change (mm), mass held by the lead when there is lead."""
    m = rec["mass"]
    dm, dmz = np.asarray(dm, float), np.asarray(dmz, float)
    M, zc = float(m["race_mass_g"]), float(m["com_z_mm"])
    lead = float(m.get("lead_g") or 0.0)
    lead_cap = float(m.get("lead_cap_g") or 1e9)
    if lead > 0 and lead < lead_cap - 1e-6:
        dz = (dmz - lead_top_z(lead) * dm) / M
        return dT_dz * dz, dz
    dz = (dmz - zc * dm) / M
    return dT_dm * dm + dT_dz * dz, dz
