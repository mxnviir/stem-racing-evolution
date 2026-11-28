"""Race time of a built car: Part 2's race model (car/race/objective.py) with THIS car's own layout and mass.

    race_time(rec, D20, L20) -> s     rec: layout_car.build's record (decoded layout, mass); D20, L20: whole-car drag
                                      and lift at 20 m/s (N, lift + up)
    race_model(decoded) -> objective.RaceModel (jitted once per layout: reuse it for many D20 / L20)

Moved here from simscale_layout.py on 2026-11-28 when the SimScale route was removed (same code).
"""
from __future__ import annotations

import sys as _sys, pathlib as _pl  # the repo root, then every code folder (repo_paths.py)
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))
import repo_paths  # noqa: E402,F401
from types import SimpleNamespace

import layout_car as LC  # noqa: E402

SWITCHES = ("cargo_flip", "fw_pieces")   # genes that are a choice (below 0.5 / above), not a dial


def race_model(d):
    """objective.RaceModel for this car's own layout. RaceModel works in the team STEP's mirrored
    frame (x decreasing to the rear); x -> -x maps the car frame (x from the nose tip) onto it."""
    from objective import RaceModel
    rear_face = d["x_front"] + d["W"] + d["rear"]
    spec = SimpleNamespace(x_nose_mm=0.0, x_front_axle=-d["x_front"], x_rear_axle=-(d["x_front"] + d["W"]),
                           tail_x=-rear_face, cartridge_out_mm=LC.CARTRIDGE_OUT_MM, thrust_z=LC.CHAMBER_Z_MM)
    return RaceModel(spec)


def race_time(rec, D20, L20):
    m = rec["mass"]
    T, _ = race_model(rec["decoded"])(D20, L20, {"race_mass_g": m["race_mass_g"], "com_z_mm": m["com_z_mm"],
                                                  "com_x_car_mm": m["com_x_car_mm"]})
    return T
