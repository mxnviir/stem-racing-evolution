"""
halo_pocket.py --- T4.4.4 halo mounting pocket geometry, positioned by d_halo.

The halo sits in a shallow recess machined into the main body's top surface
(regs Appendix ix, "Halo pocket and legal ballast container dimensions"): a
50mm x 25mm footprint, 3.175mm deep, cut with a 6.35mm ball-nose tool. The
pocket FLOOR is fixed at z = HALO_MIN_Z_M = 24mm above the track (T4.4.4 --
a SAFETY regulation, not a search variable; the circular notch centre must
sit at 34mm +/-1mm above track, and the notch centre is 10mm above the
pocket floor, so the floor is pinned at exactly 24mm).

d_halo is the ONE free variable here: it sets how far aft of Ref Plane A the
pocket's front edge sits. Range: [0, calibrate_d_halo_max_mm(W_mm)) mm =
[0, W-34) mm (strict upper; placement-derived so the 50mm pocket's rear can't
reach the rear axle). For W in [120, 140] that is [0, 86) .. [0, 106) mm. (The
old min(100, W+16) bound quoted here was stale -- geometry_contract overrode
it to W-34 and that is what validates and what the Bayesian bounds use.)

This module models the pocket as its full bounding rectangle rather than the
tapered/rounded outline shown in the diagram -- a conservative choice.
Forbidding the full rectangle can only ever exclude MORE volume than the true
rounded shape strictly needs, never less, so it can't produce an illegal
design; it just leaves a little extra volume on the table right at the
pocket's corners. Revisit with the exact polygon (from the "50.0 / 30.0 /
10.0 / 10.0 / R6.35 / R9.0 / R3.175" dimensions in the diagram) if reclaiming
that sliver of volume matters later.
"""
from __future__ import annotations
import numpy as np

from geometry_contract import GRID_SPACING_M, mm_to_m, HALO_MIN_Z_M

HALO_POCKET_LENGTH_MM: float = 50.0    # x extent (Appendix ix)
HALO_POCKET_WIDTH_MM: float = 25.0     # y extent, symmetric about centerline
HALO_POCKET_DEPTH_MM: float = 3.175    # z extent, matches the ball-nose-tool cut depth

# Legal ballast container (Appendix ix, "Halo and Ballast container drawings").
# A mandatory EMPTY oval slot inside the halo pocket footprint, below the helmet
# aperture, for optional lead ballast. It must exist AT ALL TIMES regardless of
# what the optimiser does -- it is forced air (phi > 0), and nothing may fill it.
# Plan: a capsule 12.7mm wide (= 2 x R6.35 rounded ends), ~20mm long, biased
# toward the pocket tail (under the retardation notch). Section: cut 6.35mm below
# the pocket floor, so it opens UP through the (already-void) halo pocket to the
# top surface -- an open recess, never a sealed internal bubble.
BALLAST_SLOT_WIDTH_MM: float = 12.7            # y, = 2 x R6.35
BALLAST_SLOT_LENGTH_MM: float = 22.7           # x, total incl. the two R6.35 caps: App. ix side view "22.70"
BALLAST_DEPTH_MM: float = 6.35                 # z, below the pocket floor
BALLAST_CENTRE_FROM_POCKET_FRONT_MM: float = 35.0  # App. ix plan: the arcs' centres are dimensioned 30.0 and 40.0 aft
                                               # of the pocket's front (was 34.0 / 20.0 "measured at scale": wrong)
BALLAST_BOTTOM_R_MM: float = 3.175             # App. ix side view: the floor's edges are the 6.35 mm ball's R3.175


def ballast_inside_mm(X, aY, Z, cx_mm, z_floor_mm, grow_mm=0.0):
    """Signed distance-like field (mm, negative inside) of the App. ix container: an R6.35-ended slot, 22.7 long,
    6.35 deep below the pocket floor, cut with a 6.35 mm ball-nose (its floor's edges R3.175). Exact distance inside
    the rounded part, a box-like bound elsewhere (only its sign and the zero set are used)."""
    r, rb = BALLAST_SLOT_WIDTH_MM / 2.0 + grow_mm, BALLAST_BOTTOM_R_MM + grow_mm
    hs = max(BALLAST_SLOT_LENGTH_MM / 2.0 - BALLAST_SLOT_WIDTH_MM / 2.0, 0.0)
    q = np.hypot(np.maximum(np.abs(X - cx_mm) - hs, 0.0), aY)          # plan distance to the slot's centre segment
    z_bot = z_floor_mm - BALLAST_DEPTH_MM - grow_mm
    zc = z_bot + rb                                                     # the ball's centre on the floor pass
    upper = np.maximum(q - r, z_bot - Z)                                # the slot's walls
    lower = np.hypot(np.maximum(q - (r - rb), 0.0), np.minimum(Z - zc, 0.0)) - rb
    body = np.where(Z >= zc, q - r, lower)
    return np.maximum(np.maximum(body, upper), Z - z_floor_mm - 1e3)


def compute_halo_pocket_box_m(ref_plane_A_m: float, d_halo_mm: float) -> dict:
    """
    Return the halo pocket's axis-aligned bounding box in metres.

    x: [ref_plane_A_m + d_halo_m, ref_plane_A_m + d_halo_m + pocket_length_m]
    y: [-half_width_m, +half_width_m]  (symmetric about centerline)
    z: [HALO_MIN_Z_M, HALO_MIN_Z_M + pocket_depth_m]  (floor fixed at 24mm, T4.4.4)
    """
    d_halo_m = mm_to_m(d_halo_mm)
    x_front_m = ref_plane_A_m + d_halo_m
    x_rear_m = x_front_m + mm_to_m(HALO_POCKET_LENGTH_MM)
    half_width_m = mm_to_m(HALO_POCKET_WIDTH_MM) / 2.0
    z_min_m = HALO_MIN_Z_M
    z_max_m = z_min_m + mm_to_m(HALO_POCKET_DEPTH_MM)
    return {
        "x_min_m": x_front_m, "x_max_m": x_rear_m,
        "y_min_m": -half_width_m, "y_max_m": half_width_m,
        "z_min_m": z_min_m, "z_max_m": z_max_m,
    }


def build_halo_pocket_forbidden_mask(
    origin_m: tuple,
    shape: tuple,
    ref_plane_A_m: float,
    d_halo_mm: float,
) -> np.ndarray:
    """Bool mask, True = forbidden (must be phi > 0 / air) for the halo pocket recess: the ball-cut seat
    round the official halo (halo_seat.seat_air, user 2026-11-23), not the 50 x 25 x 3.175 bounding box
    (its square walls left a trench round the halo's rounded base). Below the rim only: over it is the
    halo's own air (fixed_hardware.halo_seat_mask)."""
    import halo_seat as hs
    from fixed_hardware import halo_seat_mask
    box = compute_halo_pocket_box_m(ref_plane_A_m, d_halo_mm)

    def below_rim(X, aY, Z, x0):
        return np.minimum(hs.seat_air(X, aY, Z, x0), hs.RIM_Z_MM + 1e-6 - Z)
    return halo_seat_mask(tuple(shape), tuple(origin_m), box["x_min_m"] * 1e3, field=below_rim)


def pocket_floor_layer_mask(origin_m: tuple, shape: tuple, ref_plane_A_m: float,
                            d_halo_mm: float) -> np.ndarray:
    """The cells at the pocket floor's height under the halo, over the ballast slot too.

    A surface falls halfway between the last solid cell and the first air cell, so with
    these cells air the floor was drawn half a cell low: 23.5 mm on the 1 mm grid, with
    the halo hovering over it. They stay solid; Part 4 cuts the exact pocket into the
    machined file, the same way it cuts the exact bore. Over the slot as well: the slot is
    cut exactly, not drawn, and leaving these cells air there sagged the floor beside it
    0.15 mm on the 1 mm grid (0.007 mm under the T4.2 cargo top after the cut, 2026-11-10)."""
    box = compute_halo_pocket_box_m(ref_plane_A_m, d_halo_mm)
    ox, oy, oz = origin_m
    nx, ny, nz = shape
    dx = GRID_SPACING_M
    xs = ox + np.arange(nx) * dx
    ys = oy + np.arange(ny) * dx
    zs = oz + np.arange(nz) * dx
    in_x = (xs >= box["x_min_m"] - dx) & (xs <= box["x_max_m"] + dx)
    in_y = (ys >= box["y_min_m"] - dx) & (ys <= box["y_max_m"] + dx)
    in_z = (zs >= box["z_min_m"] - 1e-9) & (zs < box["z_min_m"] + 0.5 * dx)
    layer = in_x[:, None, None] & in_y[None, :, None] & in_z[None, None, :]
    return layer


def build_ballast_container_forbidden_mask(
    origin_m: tuple,
    shape: tuple,
    ref_plane_A_m: float,
    d_halo_mm: float,
    inset_cells: int = 0,
) -> np.ndarray:
    """Bool mask, True = forbidden (phi > 0 / air) for the mandatory ballast slot.

    inset_cells: the surface settles next to the solid cell, so air cells out to the
    true faces draw the slot up to a cell too big (0.7 mm too deep, measured). The build
    draws it a cell small and Part 4 cuts the exact capsule, ballast_capsule_mesh_m.

    A capsule (oval) BALLAST_SLOT_WIDTH_MM wide x BALLAST_SLOT_LENGTH_MM long,
    centred BALLAST_CENTRE_FROM_POCKET_FRONT_MM aft of the pocket front edge and
    on y=0, cut BALLAST_DEPTH_MM below the pocket floor. Membership test is
    distance-to-centreline-segment <= radius, so the R6.35 rounded ends are
    exact rather than a boxy approximation.
    """
    box = compute_halo_pocket_box_m(ref_plane_A_m, d_halo_mm)
    r = mm_to_m(BALLAST_SLOT_WIDTH_MM) / 2.0            # = R6.35
    half_straight = max(mm_to_m(BALLAST_SLOT_LENGTH_MM) / 2.0 - r, 0.0)
    cx = box["x_min_m"] + mm_to_m(BALLAST_CENTRE_FROM_POCKET_FRONT_MM)
    z_top = box["z_min_m"]                              # pocket floor (24mm)
    z_bot = z_top - mm_to_m(BALLAST_DEPTH_MM)

    ox, oy, oz = origin_m
    nx, ny, nz = shape
    dx = GRID_SPACING_M
    xs = ox + np.arange(nx) * dx
    ys = oy + np.arange(ny) * dx
    zs = oz + np.arange(nz) * dx
    r -= inset_cells * dx
    z_bot += inset_cells * dx

    X, Y, Z = np.meshgrid(xs * 1e3, np.abs(ys) * 1e3, zs * 1e3, indexing="ij")
    f = ballast_inside_mm(X, Y, Z, cx * 1e3, z_top * 1e3, grow_mm=-inset_cells * dx * 1e3)
    return (f <= 0.0) & (Z <= z_top * 1e3 + 1e-9)


def ballast_capsule_mesh_m(ref_plane_A_m: float, d_halo_mm: float, above_floor_mm: float = 1.0,
                           grow_mm: float = 0.0):
    """The exact ballast slot as a solid, metres; `above_floor_mm` over the pocket floor
    so that cutting it leaves the slot open to the pocket. grow_mm: sides and bottom moved
    out that far (Part 1's own cut, so Part 4's exact cut meets no coincident face)."""
    import trimesh
    from shapely.geometry import LineString
    box = compute_halo_pocket_box_m(ref_plane_A_m, d_halo_mm)
    m = ballast_container_mesh_mm(box["x_min_m"] * 1e3 + BALLAST_CENTRE_FROM_POCKET_FRONT_MM, box["z_min_m"] * 1e3,
                                  above_floor_mm, grow_mm)
    m.apply_scale(1e-3)
    return m


def ballast_container_mesh_mm(cx_mm, z_floor_mm, above_floor_mm=1.0, grow_mm=0.0, n=96):
    """The App. ix container as a closed convex solid (mm): the hull of the slot's outline at the top (above_floor_mm
    over the floor, so a cut leaves it open) and down to the ball's centre, and the ball (R3.175) swept round the
    floor's edge. Convex, so the hull is exact up to the n-gon."""
    import trimesh
    r, rb = BALLAST_SLOT_WIDTH_MM / 2.0 + grow_mm, BALLAST_BOTTOM_R_MM + grow_mm
    hs = max(BALLAST_SLOT_LENGTH_MM / 2.0 - BALLAST_SLOT_WIDTH_MM / 2.0, 0.0)
    z_bot = z_floor_mm - BALLAST_DEPTH_MM - grow_mm
    zc = z_bot + rb
    t = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)

    def outline(rad):
        P = np.c_[rad * np.cos(t), rad * np.sin(t)]
        P[:, 0] += np.where(np.cos(t) >= 0.0, hs, -hs)
        return P + [cx_mm, 0.0]
    pts = [np.c_[outline(r), np.full(n, z)] for z in (z_floor_mm + above_floor_mm, zc)]
    for a in np.linspace(0.0, 0.5 * np.pi, 13)[1:]:                    # the ball's quarter round the floor's edge
        pts.append(np.c_[outline(r - rb + rb * np.cos(a)), np.full(n, zc - rb * np.sin(a))])
    return trimesh.convex.convex_hull(np.vstack(pts))
