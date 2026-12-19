"""
joints.py -- printed positives glued into machined negatives.

Team process (2026-09-27): wheel supports, nose cone and every other printed
part are POSITIVES glued ONTO NEGATIVES (pockets) in the main body, and the body
is 3-axis milled with a 6.25 mm ball-end cutter from the top and the bottom.

For each printed part P and the aero body B (right halves, metres):

    O      = P ∩ B                          the part's embedded volume
    fp     = O projected on the xy plane    its footprint
    plug   = prism(fp ⊕ r, from the open face to the far end of O)
    pocket = plug ∩ B                       what the mill removes

fp ⊕ r (a 3.175 mm buffer) is where the ball's CENTRE can go with its edge still
covering fp, so the milled pocket contains the plug; a straight prism to the
open face is what a vertical cutter can reach. The printed part is P ∪ pocket,
so the outside shape (and the CFD) is unchanged while plastic replaces foam
inside. The foam is then cut GLUE_GAP_MM larger than the plastic all round the
pocket: an exact fit does not go together, and glue needs somewhere to be.
Pockets never cut the T5.5 cartridge wall: parts are trimmed back from a keep-out
around it first.

    cut(parts, body_half, open_side, keep_out) -> JointResult per part
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

TOOL_R_MM = 3.175              # the team's smallest machined radius (team, 2026-11-14)
FOAM_G_CM3 = 0.163
NOSE_CUT_BACK_MM = 0.05       # the printed nose's body part ends this far ahead of Ref A (nose_part)
# Foam cut this much larger than the printed plug, per side. UNMEASURED: 0.1-0.2 mm
# is the usual SLS PA12 range. Set it from the first test print.
GLUE_GAP_MM = 0.15
# The exact seat re-cut's retries (joints, Phase B 2026-12-06): a hair of clearance breaks coincident-face
# degeneracies; and the seat counts as "already open" when this little of it is still foam in body_full.
SEAT_RETRY_GROW_MM = 0.02
SEAT_OPEN_TOL_MM3 = 1.0


@dataclass
class Joint:
    name: str
    open_side: str
    plug: object          # trimesh, right half, m
    pocket: object        # plug ∩ body
    printed: object       # (part - body) ∪ pocket
    pocket_cm3: float
    embedded_cm3: float
    fill: bool = True             # the printed part fills its pocket (a plug)
    export_file: bool = True      # False only for external team-CAD supports (no printed STL written)
    foam_counted: bool = False    # True when part builder (support_engine) already subtracted saddle foam
    plug_full: object = None      # the plug across BOTH halves
    cut_full: object = None       # what the mill removes: plug_full plus the glue gap
    part: object = None           # the part's right half as cut (one manifold, keep-out removed)
    printed_whole: object = None  # a pod: the whole printed solid, both halves, as made
    extra_plastic_cm3: float | None = None    # ... and what it adds to the part, both halves

    def mass_delta_kg(self, part_density_g_cm3: float) -> float:
        """Full-car (both halves) mass change vs 'foam body + whole part',
        which is what the mass rollup counted before joints existed."""
        if self.extra_plastic_cm3 is not None:
            # a pod: a hollow shell in place of the foam the channel removes
            return (self.extra_plastic_cm3 * part_density_g_cm3
                    - 2 * self.pocket_cm3 * FOAM_G_CM3) * 1e-3
        if self.foam_counted:
            # F02: support_engine.build already subtracted saddle foam in net_kg_each; don't double-subtract
            return 0.0
        if not self.fill:
            # the part keeps its designed shape inside the slot (the team's
            # ribbed CAD beam): only the foam cut out of the slot changes
            return -2 * self.pocket_cm3 * FOAM_G_CM3 * 1e-3
        dv = self.pocket_cm3 * (part_density_g_cm3 - FOAM_G_CM3) \
            - self.embedded_cm3 * part_density_g_cm3
        return 2 * dv * 1e-3


def _bool(op, meshes):
    import trimesh
    return getattr(trimesh.boolean, op)(meshes, engine="manifold")


def _closed(pieces) -> list:
    """The shells a union can take. A sealed void in a part reads as a shell of negative
    volume, which stops the union (2 cars in 1200); without it the part is simply solid."""
    return [p for p in pieces if p.is_volume] or list(pieces)


def _machinable_outline(fp, r):
    """The pocket outline the ball clears around footprint fp. If fp is
    already a union of r-discs (every convex corner >= r) it is cut as is;
    otherwise it is grown by r so the milled pocket still contains it."""
    opened = fp.buffer(-r).buffer(r)
    if fp.area > 0 and fp.symmetric_difference(opened).area < 0.02 * fp.area:
        return fp
    return fp.buffer(r)


def _prism_y(poly_xz, y0_mm, y1_mm):
    import trimesh
    parts = [poly_xz] if poly_xz.geom_type == "Polygon" else list(getattr(poly_xz, "geoms", []))
    out = []
    for p in parts:
        if p.area < 1e-6:
            continue
        m = trimesh.creation.extrude_polygon(p.simplify(0.05), (y1_mm - y0_mm))
        # extrude along +z in (x, z)-as-(x, y) coordinates -> rotate so +z_local = +y
        m.apply_transform(np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, 1, 0, 0], [0, 0, 0, 1.0]]))
        m.apply_translation([0, y0_mm, 0])
        m.apply_scale(1e-3)
        if m.volume < 0:
            m.invert()
        out.append(m)
    return trimesh.util.concatenate(out) if out else None


def _footprint(mesh, axes=(0, 1)):
    """Projected outline of a mesh on two axes (mm). Holes are filled: the
    union of projected triangles leaves sliver gaps that are not real, and a
    pocket outline has none anyway."""
    from shapely.geometry import Polygon, MultiPolygon
    from shapely.ops import unary_union
    tri = mesh.vertices[mesh.faces][:, :, list(axes)] * 1e3
    polys = [Polygon(t) for t in tri if abs((t[1][0]-t[0][0])*(t[2][1]-t[0][1])-(t[1][1]-t[0][1])*(t[2][0]-t[0][0])) > 1e-9]
    u = unary_union(polys).buffer(0.02).buffer(-0.02)
    geoms = [u] if u.geom_type == "Polygon" else list(getattr(u, "geoms", []))
    filled = [Polygon(g.exterior) for g in geoms if g.area > 1e-6]
    return filled[0] if len(filled) == 1 else MultiPolygon(filled)


def _prism(poly, z0_mm, z1_mm, half: bool = True):
    """Extrude a footprint between two heights. half=False keeps both sides of
    the centreline: one solid with no seam on the symmetry plane."""
    import trimesh
    from shapely.affinity import scale
    from shapely.geometry import box
    # Close the outline with its own mirror image first: an edge that runs a
    # few um off the centreline (buffer round-off) would leave a paper-thin
    # foam wedge between the pocket and the symmetry plane.
    poly = poly.union(scale(poly, yfact=-1.0, origin=(0, 0))).buffer(0.05).buffer(-0.05)
    if half:
        poly = poly.intersection(box(-1e3, 0.0, 1e3, 1e3))   # right half only
    parts = [poly] if poly.geom_type == "Polygon" else list(getattr(poly, "geoms", []))
    out = []
    for p in parts:
        if p.area < 1e-6:
            continue
        m = trimesh.creation.extrude_polygon(p.simplify(0.05), z1_mm - z0_mm)
        m.apply_translation([0, 0, z0_mm])
        m.apply_scale(1e-3)
        out.append(m)
    return trimesh.util.concatenate(out) if out else None


def t55_keep_out(x0_mm: float, x1_mm: float):
    """Cylinder around the cartridge chamber a pocket may not enter (T5.5 wall
    plus the cutter radius plus 0.5 mm)."""
    import trimesh
    from geometry_contract import CHAMBER_AXIS_Z_MM as z_axis_mm, MODEL_BLOCK_BORE_DIA_MM as bore
    r_mm = bore / 2.0 + 3.0 + TOOL_R_MM + 0.5
    c = trimesh.creation.cylinder(radius=r_mm / 1e3, height=(x1_mm - x0_mm) / 1e3, sections=64)
    c.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    c.apply_translation([(x0_mm + x1_mm) / 2e3, 0.0, z_axis_mm / 1e3])
    return c


def cut(name: str, part, body_half, open_side: str = "bottom", keep_out=None,
        tool_r_mm: float = TOOL_R_MM, embed_mm: float | None = 4.0,
        fill: bool = True, embed_probe=None) -> Joint | None:
    """embed_mm: how far into the body the printed part reaches, measured in
    from its outermost embedded point (in y for side parts, z for top/bottom).
    The rest of what the CAD buries in the body is dropped: a CAD support pod
    reaching the centreline would otherwise make a 16 g plug.
    embed_probe: measure the embedded volume with this instead of the part. A part made
    from the body itself shares its surfaces exactly, which a boolean can read as empty."""
    import trimesh
    # Parts are exported as concatenated shells (wing + pylon overlap); make
    # them one manifold first or the booleans see nothing.
    pieces = part.split(only_watertight=False)
    if len(pieces) > 1:
        part = _bool("union", _closed(pieces))
    if keep_out is not None:
        part = _bool("difference", [part, keep_out])
    O_full = _bool("intersection", [part if embed_probe is None else embed_probe, body_half])
    if O_full is None or O_full.is_empty or abs(O_full.volume) < 1e-12:
        return None
    O = O_full
    if embed_mm is not None and open_side != "side":   # a through-slot takes the whole beam
        b = O_full.bounds * 1e3
        if open_side == "top":           # parts on top: keep the top embed_mm
            slab = trimesh.creation.box(bounds=[[b[0, 0] - 1, -1, (b[1, 2] - embed_mm)],
                                                [b[1, 0] + 1, 1e3, b[1, 2] + 1]])
        elif b[1, 1] - b[0, 1] > b[1, 2] - b[0, 2]:   # side part: outermost y band
            slab = trimesh.creation.box(bounds=[[b[0, 0] - 1, b[1, 1] - embed_mm, b[0, 2] - 1],
                                                [b[1, 0] + 1, b[1, 1] + 1, b[1, 2] + 1]])
        else:                             # under the body: lowest z band
            slab = trimesh.creation.box(bounds=[[b[0, 0] - 1, -1, b[0, 2] - 1],
                                                [b[1, 0] + 1, 1e3, b[0, 2] + embed_mm]])
        slab.apply_scale(1e-3)
        O = _bool("intersection", [O_full, slab])
        if O is None or O.is_empty:
            O = O_full
    if open_side == "side":
        # Through-slot along y, machined from the left and right (team setups).
        fp = _machinable_outline(_footprint(O, (0, 2)), tool_r_mm)
        plug = _prism_y(fp, 0.0, body_half.bounds[1, 1] * 1e3 + 1.0)
        cut_full = _full(_prism_y(fp.buffer(GLUE_GAP_MM), 0.0, body_half.bounds[1, 1] * 1e3 + 1.0))
    else:
        fp = _machinable_outline(_footprint(O), tool_r_mm)
        zb, zt = body_half.bounds[:, 2] * 1e3
        oz0, oz1 = O.bounds[:, 2] * 1e3
        z0, z1 = (zb - 1.0, oz1) if open_side == "bottom" else (oz0, zt + 1.0)
        plug, plug_full = _prism(fp, z0, z1), _prism(fp, z0, z1, half=False)
        g = GLUE_GAP_MM
        cut_full = _prism(fp.buffer(g), z0 - (g if open_side != "bottom" else 0.0),
                          z1 + (g if open_side != "top" else 0.0), half=False)
    if plug is None:
        return None
    if open_side == "side":
        plug_full = _full(plug)
    if keep_out is not None:
        plug = _bool("difference", [plug, keep_out])
        plug_full = _bool("difference", [plug_full, keep_out])
        cut_full = _bool("difference", [cut_full, keep_out])
    pocket = _bool("intersection", [plug, body_half])
    if fill:
        outside = _bool("difference", [part, body_half])
        printed = _bool("union", [outside, pocket])
    else:
        printed = part
    return Joint(name, open_side, plug, pocket, printed,
                 pocket_cm3=abs(pocket.volume) * 1e6, embedded_cm3=abs(O_full.volume) * 1e6,
                 fill=fill, export_file=fill, plug_full=plug_full, cut_full=cut_full, part=part)


def engine_support_joint(part, body_half, keep_out=None) -> Joint | None:
    """The wheel supports support_engine.py designs (assembly.info.support_engine): each one's saddle, the part inside
    the body, IS the slot -- shaped for the ball mill from below, 3 mm of foam left over it, flush with the underside
    (support_engine.slot_ceiling / gates). So the pocket is the saddle itself, milled with GLUE_GAP_MM round it, and the
    printed part keeps its designed shape. cut() made a flat-topped prism of the saddle's footprint up to its highest
    point instead (the audit's 'full-height prism'): it cut foam the engine had kept (its 3 mm wall over the slot),
    and filled it with plastic the mass never counted."""
    import trimesh
    pieces = part.split(only_watertight=False)
    if len(pieces) > 1:
        part = _bool("union", _closed(pieces))
    if keep_out is not None:
        part = _bool("difference", [part, keep_out])
    saddle = _bool("intersection", [part, body_half])
    if saddle is None or saddle.is_empty or abs(saddle.volume) < 1e-12:
        return None
    # the glue gap: the saddle's surface moved out along its normals (0.15 mm, small against the 3.175 mm ball's
    # rounding of every corner the saddle has). Pin y=0 cap vertices so mirroring across y=0 stays clean.
    grown = saddle.copy()
    y0_mask = saddle.vertices[:, 1] <= 1e-6
    grown.vertices = grown.vertices + grown.vertex_normals * (GLUE_GAP_MM * 1e-3)
    grown.vertices[y0_mask, 1] = 0.0
    if grown.volume < 0:
        grown.invert()
    cut_full = _full(grown)
    if keep_out is not None:
        cut_full = _bool("difference", [cut_full, keep_out])
    # F02: export_file=True so printed_support_front/rear.stl are exported, checked by legality, and included in
    # mass_report.json; foam_counted=True because support_engine already subtracted saddle foam in net_kg_each.
    return Joint("supports", "bottom", saddle, saddle, part,
                 pocket_cm3=abs(saddle.volume) * 1e6, embedded_cm3=abs(saddle.volume) * 1e6,
                 fill=False, export_file=True, foam_counted=True,
                 plug_full=_full(saddle), cut_full=cut_full, part=part)


def pod_joint(part, body_half, channels: dict, keep_out=None) -> Joint | None:
    """The supports as pods (beam_support.py): at each axle the channel is
    milled from below across the whole width, and the printed support is the
    body's own shape there, hollowed to the wall thickness, with the plate,
    strip, disc and stub joined on. Its two end walls, which only face the
    foam, are opened to a rim (the glue land): lighter, and the unsintered
    powder falls out."""
    import manifold3d as m3
    import trimesh
    import beam_support as bsm

    def man(t):
        return m3.Manifold(m3.Mesh(vert_properties=np.array(t.vertices, np.float32, order="C"),
                                   tri_verts=np.array(t.faces, np.uint32, order="C")))

    def tm(M):
        # as manifold made it: merging vertices by position would pinch it
        o = M.to_mesh()
        return trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts),
                               process=False)

    pieces = part.split(only_watertight=False)
    if len(pieces) > 1:
        part = _bool("union", _closed(pieces))
    y_max = body_half.bounds[1, 1] * 1e3 + 1.0
    plug = trimesh.util.concatenate([_prism_y(bsm.channel_outline(ch), 0.0, y_max)
                                     for ch in channels.values()])
    plug_full = trimesh.util.concatenate([_prism_y(bsm.channel_outline(ch), -y_max, y_max)
                                          for ch in channels.values()])
    cut_full = trimesh.util.concatenate([_prism_y(bsm.channel_outline(ch).buffer(GLUE_GAP_MM), -y_max, y_max)
                                         for ch in channels.values()])
    if keep_out is not None:
        plug = _bool("difference", [plug, keep_out])
        plug_full = _bool("difference", [plug_full, keep_out])
        cut_full = _bool("difference", [cut_full, keep_out])
    pocket = _bool("intersection", [plug, body_half])
    if pocket is None or pocket.is_empty or abs(pocket.volume) < 1e-12:
        return None
    # An axle without a pod (a floor-high rod, beam_support FLOOR_EMBED_MM) still sits in
    # the foam: it gets its own slot milled from below, filled by the printed part.
    rest = _bool("difference", [part, plug])
    rest_in = None if rest is None or rest.is_empty else _bool("intersection", [rest, body_half])
    keel = None
    if rest_in is not None and not rest_in.is_empty and abs(rest_in.volume) > 1e-9:     # > 1 mm3
        jr = cut("supports", rest, body_half, "bottom", keep_out, embed_mm=None)
        if jr is not None:
            plug = _bool("union", [plug, jr.plug])
            plug_full = _bool("union", [plug_full, jr.plug_full])
            cut_full = _bool("union", [cut_full, jr.cut_full])
            pocket = _bool("intersection", [plug, body_half])
            keel = _full(jr.pocket)
    body_full = man(_full(body_half))
    shells = []
    for ch in channels.values():
        one = _prism_y(bsm.channel_outline(ch), -y_max, y_max)
        if keep_out is not None:
            one = _bool("difference", [one, keep_out])
        lump = body_full ^ man(one)
        # a polyhedral ball lies inside the true one: scaled so its faces reach the wall, or the
        # wall comes out thinner than asked (0.55-0.69 measured against 0.7, car 44719/0)
        cavity = lump.minkowski_difference(m3.Manifold.sphere(ch["wall_mm"] * 1e-3 / math.cos(math.pi / 24) ** 2, 24))
        if cavity.is_empty():
            shells.append(lump)
            continue
        shell = lump - cavity
        # the window through both end walls: the cavity drawn in by the rim,
        # stretched along the car
        # On a detailed cavity this step ran past 15 minutes (4 cars in 400). The window
        # does not need the detail: it only has to leave the rim.
        inner = cavity.simplify(3e-4).minkowski_difference(m3.Manifold.sphere(ch.get("rim_mm", 3.0) * 1e-3, 12))
        if not inner.is_empty():
            bb = cavity.bounding_box()
            cx = (bb[0] + bb[3]) / 2
            shell = shell - inner.translate((-cx, 0, 0)).scale((4.0, 1.0, 1.0)).translate((cx, 0, 0))
        shells.append(shell)
    whole = m3.Manifold.batch_boolean(shells + [man(_full(part))] + ([man(keel)] if keel is not None else []),
                                      m3.OpType.Add)
    # crumbs (under 1 mm3) the hollowing leaves where the wall is thinner than itself
    whole = m3.Manifold.batch_boolean([c for c in whole.decompose() if c.volume() > 1e-9 * 1e-3],
                                      m3.OpType.Add)
    embedded = _bool("intersection", [part, body_half])
    return Joint("supports", "bottom", plug, pocket, None,
                 pocket_cm3=abs(pocket.volume) * 1e6,
                 embedded_cm3=0.0 if embedded is None or embedded.is_empty else abs(embedded.volume) * 1e6,
                 plug_full=plug_full, cut_full=cut_full, part=part, printed_whole=tm(whole),
                 extra_plastic_cm3=(whole.volume() - 2 * abs(part.volume)) * 1e6)


def machined_body(body_half, joints, x_ref_a_mm: float | None = None):
    """The body the mill makes: aero body minus every pocket, minus the nose
    ahead of Ref A (printed separately)."""
    import trimesh
    b = body_half
    pockets = [j.pocket for j in joints if j is not None]
    if pockets:
        b = _bool("difference", [b] + pockets)
    if x_ref_a_mm is not None:            # boolean, not slice_mesh_plane: keeps it closed
        keep = trimesh.creation.box(bounds=[[x_ref_a_mm / 1e3, -0.01, -0.01], [1.0, 0.2, 0.2]])
        b = _bool("intersection", [b, keep])
    pieces = sorted(b.split(only_watertight=False), key=lambda m: -abs(m.volume))
    b = pieces[0]
    b.metadata["dropped_fragments_mm3"] = float(sum(abs(m.volume) for m in pieces[1:]) * 1e9)
    return b


# Which way each printed part's pocket opens. The rear wing sits over the
# cartridge chamber, where the body is only the 3 mm T5.5 wall: no pocket is
# possible, so it is surface-bonded (cut() returns None after the keep-out).
# Supports are ONE piece per axle (team spec): discs and stubs at both ends are
# wider than the beam, so the beam cannot slide through a side slot -- it drops
# in from below into a full-width channel, and the printed part includes the
# keel that fills the channel under the beam (the v2 CAD beam already reaches
# down to z 4.5 mm, i.e. the team does this).
OPEN_SIDE = {"supports": "bottom", "fwing": "bottom", "tethers": "bottom",
             "rwing": "top", "nose": "bottom"}
DENSITY_G_CM3 = {"supports": 1.04, "fwing": 1.04, "rwing": 1.04, "tethers": 1.04,   # ABS (team, 2026-11-14)
                 "nose": 1.04}


def density_source(rho_g_cm3: float) -> tuple:
    """Where a part's density comes from, and whether the team has weighed it yet.
    No printed part has been weighed: every printed density is a material datasheet
    value until the team gives its real print weights."""
    if abs(rho_g_cm3 - FOAM_G_CM3) < 1e-9:
        return "foam block, team spec (geometry_contract.DENSITY_BODY_KGM3 = 163)", False
    if abs(rho_g_cm3 - 1.04) < 1e-9:
        return "ABS 1.04 g/cm3, generic material datasheet (the team prints ABS, 2026-11-14), solid print", False
    if abs(rho_g_cm3 - 1.01) < 1e-9:
        return "SLS PA12 datasheet 1.01 g/cm3 (team material spec 2026-09-27)", False
    if abs(rho_g_cm3 - 1.24) < 1e-9:
        return "PLA datasheet 1.24 g/cm3 (component_contract.DENSITY_G_CM3), solid print", False
    return f"{rho_g_cm3} g/cm3, no source recorded", False


def nose_part(body_half, x_ref_a_mm: float, tenon_mm: float = 8.0, tenon_half_w_mm: float = 4.0):
    """The printed nose: the body ahead of Ref A plus a tenon reaching
    `tenon_mm` aft of it (8 mm wide: the cutter needs >= 6.25)."""
    import trimesh
    # The body is cut NOSE_CUT_BACK_MM ahead of Ref A, not on it: the printed cone shell
    # copies the body's section just aft of Ref A, so a cut exactly at Ref A ended the
    # body's skin on the cone's skin and pinched one edge (4 faces) on the Ref A plane,
    # which no remesh size could close (50135, 50250, 50323: 68-82 % slivers). The cone
    # and the tenon (from Ref A - 1 mm) still overlap the gap. Nothing is measured at the
    # cut: T8 limits are measured ahead of Ref A on the whole assembly, the datum is unmoved.
    ahead = trimesh.creation.box(bounds=[[-1.0, -0.01, -0.01], [(x_ref_a_mm - NOSE_CUT_BACK_MM) / 1e3, 0.2, 0.2]])
    nose = _bool("intersection", [body_half, ahead])
    if nose is None or nose.is_empty or abs(nose.volume) < 1e-12:
        return None
    zc = 0.5 * sum(nose.bounds[:, 2])
    ten = trimesh.creation.box(bounds=[[x_ref_a_mm / 1e3 - 0.001, 0.0, 0.0],
                                       [(x_ref_a_mm + tenon_mm) / 1e3, tenon_half_w_mm / 1e3, zc]])
    out = _bool("union", [nose, _bool("intersection", [ten, body_half])])
    out.metadata["tenon"] = ten
    return out


def seat_cut_exact(body_full, seat_x_front_mm: float, ballast_tm, pk_box_m, report: dict):
    """The exact halo-seat and ballast cuts on the machined body (both halves, metres), in place of the
    quiet sharp-box fallback. `ballast_tm`: the capsule as a trimesh (what the trimesh fallback cuts
    with); it is made a manifold for the exact cuts. The re-cut can fail `is_volume` where a joint's
    cut_full already opened the seat: the second subtraction then runs along coincident faces (Phase B
    2026-12-06, team_finalist: the fallback box then cut through the halo's tapered wall,
    team_halo_walled 43.8 % air, machined_min_wall 0.008 mm). So: the exact cut; on failure a hair of
    clearance on the seat (distinct surfaces); on failure again, "already open" when almost nothing of
    the seat is still foam — the ballast capsule is still cut on its own there; the sharp box (bounds =
    the pocket's, up to z 0.1 m) only as the last resort. Records what happened in `report`."""
    import manifold3d as m3
    import trimesh
    import halo_seat as hs

    def mf(t):
        return m3.Manifold(m3.Mesh(vert_properties=np.asarray(t.vertices, np.float32),
                                   tri_verts=np.asarray(t.faces, np.uint32)))

    def as_tm(M):
        mesh = M.to_mesh()
        return trimesh.Trimesh(np.asarray(mesh.vert_properties)[:, :3].astype(np.float64),
                               np.asarray(mesh.tri_verts))

    ballast_m = mf(ballast_tm)
    overlap_mm3 = None
    for grow in (0.0, SEAT_RETRY_GROW_MM, 2 * SEAT_RETRY_GROW_MM):
        seat = hs.seat_manifold_m(seat_x_front_mm, grow_mm=grow)
        cut = as_tm(mf(body_full) - seat - ballast_m)
        if cut.is_volume:
            if grow:
                report["seat_cut_retry_grow_mm"] = grow
            return cut
        if grow == 0.0:
            overlap_mm3 = float((mf(body_full) ^ seat).volume() * 1e9)     # m3 -> mm3
    if overlap_mm3 is not None and overlap_mm3 < SEAT_OPEN_TOL_MM3:
        # the joints' cut_full already removed the seat (the overlap is coincidence dust, not foam);
        # the ballast capsule is cut on its own, or is already open too
        report["seat_cut_already_open_mm3"] = round(overlap_mm3, 4)
        cut = as_tm(mf(body_full) - ballast_m)
        return cut if cut.is_volume else body_full
    report["seat_cut_fallback"] = True
    return _bool("difference", [body_full, trimesh.creation.box(
        bounds=[[pk_box_m["x_min_m"], pk_box_m["y_min_m"], pk_box_m["z_min_m"]],
                [pk_box_m["x_max_m"], pk_box_m["y_max_m"], 0.1]]),
        ballast_tm])


def make_all(body_half, assembly: dict, x_ref_a_mm: float, rear_face_mm: float,
             out_dir=None) -> dict:
    """Every joint on one car. Returns a report with the machined body, the
    printed parts and the full-car mass change per part (kg)."""
    import trimesh
    from pathlib import Path
    # evo_patches/nose_material.py: a split nose's foam is milled with the body (from x_cut), its print already
    # carries the tenon and the body the pocket: the print is kept as it is, glued in (not cut again here)
    split = (assembly.get("info") or {}).get("nose_split")
    spatial_split = bool(split and split.get("version") == 2)
    if spatial_split:
        # export_body already removed base ABS with the packed spatial mask.
        milled = body_half
    else:
        x_keep = split["x_cut_mm"] if split else x_ref_a_mm
        keep = trimesh.creation.box(bounds=[[x_keep / 1e3, -0.01, -0.01], [1.0, 0.2, 0.2]])
        milled = _bool("intersection", [body_half, keep])      # aft of Ref A (or of a foam nose's face)
    from geometry_contract import MODEL_BLOCK_BORE_DEPTH_MM
    ko = t55_keep_out(rear_face_mm - MODEL_BLOCK_BORE_DEPTH_MM - 4.0, rear_face_mm + 1.0)
    parts = {s["name"]: trimesh.load(s["stl"], force="mesh") for s in assembly["extra_surfaces"]
             if not s["name"].startswith("wheel") and s["name"] != "halo"}
    split_nose = parts.pop("nose", None) if split else None      # (evo_patches/nose_material.py)
    cone = parts.get("nose")                  # the CFD cone (Part 4 nose.py), if any
    np_ = nose_part(body_half, x_ref_a_mm) if not split else None
    if np_ is not None:
        parts["nose"] = np_
    elif cone is not None:
        del parts["nose"]                     # no body ahead of Ref A: nothing to joint
    joints, report = [], {"parts": {}, "mass_delta_kg": {}}
    cad_supports = assembly.get("support") is None
    for name, mesh in parts.items():
        fill = not (name == "supports" and cad_supports)
        pods = assembly.get("info", {}).get("pod") if name == "supports" else None
        if name == "supports" and assembly.get("info", {}).get("support_engine"):
            j = engine_support_joint(mesh, milled, ko)        # its saddle is already the milled slot
        else:
            j = pod_joint(mesh, milled, pods, ko) if pods else cut(
                name, mesh, milled, OPEN_SIDE.get(name, "bottom"), ko,
                embed_mm=None if name == "supports" else 4.0, fill=fill,
                embed_probe=mesh.metadata.get("tenon") if name == "nose" else None)
        dm = 0.0
        if j is None:
            report["parts"][name] = {"joint": "surface bond (no pocket possible)"}
        else:
            joints.append(j)
            dm = j.mass_delta_kg(DENSITY_G_CM3.get(name, 1.04))
            if name == "nose":
                # The nose ahead of Ref A is already in the body's mass (Part 1's
                # nose density): only its tenon's pocket is new.
                dm = 2 * j.pocket_cm3 * (DENSITY_G_CM3["nose"] - FOAM_G_CM3) * 1e-3
            report["parts"][name] = {"joint": ("through-slot from the sides" if j.open_side == "side"
                                               else f"pocket from the {j.open_side}")
                                     + ("" if j.fill else " (part keeps its own shape)"),
                                     "pocket_cm3_per_side": j.pocket_cm3,
                                     "embedded_cm3_per_side": j.embedded_cm3}
        report["mass_delta_kg"][name] = dm
    if split_nose is not None:    # the split print is already made; do not cut it again here
        parts["nose"] = split_nose
        t = split.get("tenon")
        if spatial_split:
            report["parts"]["nose"] = {
                "joint": "root-connected spatial ABS/foam interfaces (nose_split v2; no tenon)",
                "pocket_cm3_per_side": 0.0}
        else:
            report["parts"]["nose"] = (
                {"joint": "tenon glued in a pocket from the bottom, face glued at x_cut (nose_split)",
                 "pocket_cm3_per_side": (t["x1"] - t["x0"]) * t["hw"] * (t["z1"] - t["z0"]) / 1e3}
                if t else {"joint": "face glued at x_cut, no tenon fits (nose_split)"})
        report["mass_delta_kg"]["nose"] = 0.0
    mb = machined_body(milled, joints)
    report["machined_body_cm3_full"] = 2 * abs(mb.volume) * 1e6
    report["machined_body_watertight"] = bool(mb.is_watertight)
    report["dropped_fragments_mm3"] = mb.metadata.get("dropped_fragments_mm3", 0.0)

    # ---- what is actually made: one solid per file, both halves, in mm ----
    by = {j.name: j for j in joints}
    # The full body: the clean (un-pocketed) halves fused, THEN full-width
    # pockets cut. Fusing two pocketed halves left torn seams wherever a
    # pocket met the centreline (2026-09-30).
    body_full = _full(milled)
    if joints:
        body_full = _drop_dust(_bool("difference", [body_full] + [j.cut_full for j in joints]),
                               1e-9)
    # F14: cut bore, halo seat, and ballast BEFORE sliver_wedges so sliver_wedges sees thin walls next to those
    # cavities and refused wedges never re-fill the bore/halo/ballast cavity.
    # The block arrives with its bore. The 1 mm grid draws it slightly small, so the
    # exact one is cut here: this file is the car, and it must fit the real block.
    from geometry_contract import CHAMBER_AXIS_Z_MM, MODEL_BLOCK_BORE_DIA_MM
    bore_end = float(rear_face_mm) if rear_face_mm is not None else (assembly["x_front_mm"] + assembly["W_mm"] + 56.0)
    bore = trimesh.creation.cylinder(radius=MODEL_BLOCK_BORE_DIA_MM / 2e3,
                                     height=(MODEL_BLOCK_BORE_DEPTH_MM + 2.0) / 1e3, sections=96)
    bore.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    bore.apply_translation([(bore_end - MODEL_BLOCK_BORE_DEPTH_MM / 2.0 + 1.0) / 1e3, 0.0,
                            CHAMBER_AXIS_Z_MM / 1e3])
    body_full = _bool("difference", [body_full, bore])
    report["bore_end_x_mm"] = bore_end - MODEL_BLOCK_BORE_DEPTH_MM      # the chamber's closed end
    report["bore_axis_z_mm"] = CHAMBER_AXIS_Z_MM
    # The halo pocket too, floor at exactly 24 mm (T4.4.4). Open to the top: T4.4.3 wants
    # the halo clear in plan view.
    from halo_pocket import ballast_capsule_mesh_m, compute_halo_pocket_box_m
    pk = compute_halo_pocket_box_m(x_ref_a_mm / 1e3, assembly["d_halo_mm"])
    _ballast_tm = ballast_capsule_mesh_m(x_ref_a_mm / 1e3, assembly["d_halo_mm"])
    body_full = seat_cut_exact(body_full, pk["x_min_m"] * 1e3, _ballast_tm, pk, report)
    # foam the pockets leave under the machined wall goes to the part that made it
    wedges = {}
    if joints:
        wedges, body_full = sliver_wedges(body_full, {j.name: j.cut_full for j in joints})
    foam_less_wedges = body_full
    axles = ()
    if "supports" in wedges:
        wd = assembly.get("wheel_design")
        if not wd:
            raise ValueError("sliver wedge of supports: no wheel_design in the assembly to check T7.12.1 / T7.13 against")
        import assembly as p4asm
        axles = tuple((x, wd[tag]["R_mm"], wd[tag]["R_mm"]) for tag, x in
                      (("front", assembly["x_front_mm"]), ("rear", assembly["x_front_mm"] + assembly["W_mm"])))
    report["sliver_wedges"] = {}
    for name, w in wedges.items():
        cm3 = abs(w.volume) * 1e6
        rho = DENSITY_G_CM3.get(name, 1.04)
        report["mass_delta_kg"][name] = report["mass_delta_kg"].get(name, 0.0) + cm3 * (rho - FOAM_G_CM3) * 1e-3
        report["sliver_wedges"][name] = {"cm3": cm3, "g_foam_to_plastic": cm3 * (rho - FOAM_G_CM3),
                                         "at_mm": np.round(w.centroid * 1e3, 2).tolist()}
    made = {"machined_body": (body_full, FOAM_G_CM3, 1)}
    clean_body = _full(milled)

    def printed_full(j):
        """(part - body) U (plug n body), both halves. Computed as
        (part U (plug n body)) - machined body: the whole part overlaps the
        plug it sits in, so no two solids that merely TOUCH are ever unioned
        (that, and fusing pocketed halves, is what tore these files). A sliver wedge its
        pocket left in the foam joins it (sliver_wedges)."""
        m = _printed_full(j)
        w = wedges.get(j.name)
        if w is None:
            return m
        try:
            other_ex = [o.cut_full for o in joints if o.name != j.name] + [
                w2 for k2, w2 in wedges.items() if k2 != j.name]
            return join_wedge(j.name, m, w, j.cut_full, clean_body, axles if j.name == "supports" else (),
                              foam=foam_less_wedges, other_cuts=other_ex)
        except ValueError as e:
            # the thin foam cannot become this part (it would stand alone, or thin the part, or leave a rule's room):
            # it stays foam, named, and the referee's machined_min_wall judges it; a finalist build is not stopped
            refused[j.name] = str(e)
            return m

    def _printed_full(j):
        if j.printed_whole is not None:          # a pod is already the whole printed solid
            return _drop_dust(_bool("difference", [j.printed_whole, body_full]), 1e-9)
        if not j.fill:
            if j.export_file:
                # F02: engine support trimmed against body_full so zero foam overlap remains
                return _drop_dust(_bool("difference", [_full(j.printed), body_full]), 1e-9)
            return _full(j.printed)
        inside = _bool("intersection", [j.plug_full, clean_body])
        both = _bool("union", [_full(j.part), inside])
        return _drop_dust(_bool("difference", [both, body_full]), 1e-9)

    # every printed part's own solid ...
    P, refused = {}, {}
    for name, mesh in parts.items():
        if name in by:
            P[name] = printed_full(by[name])
        else:                     # surface-bonded: the part, trimmed at the body's surface
            pieces = mesh.split(only_watertight=False)
            whole = _full(_bool("union", _closed(pieces)) if len(pieces) > 1 else mesh)
            P[name] = _drop_dust(_bool("difference", [whole, clean_body]), 1e-9)
    if refused:                   # refused wedges go back into the foam
        body_full = _bool("union", [body_full] + [wedges[k] for k in refused])
        made["machined_body"] = (body_full, FOAM_G_CM3, 1)
        for k, why in refused.items():
            row = report["sliver_wedges"][k]
            report["mass_delta_kg"][k] -= row["g_foam_to_plastic"] * 1e-3
            row.update(refused=why, kept_as_foam=True)
    if cone is not None:                             # the hollow cone joins the nose piece
        shell, drain = nose_shell(cone, assembly["nose"]["wall_mm"], x_ref_a_mm)
        P["nose"] = _bool("union", [P["nose"], shell]) if "nose" in P else shell
        if drain is not None:
            P["nose"] = _bool("difference", [P["nose"], drain])

    def front_rear(m):
        mid = 0.5 * (m.bounds[0, 0] + m.bounds[1, 0])
        out = []
        for side in (-1, 1):
            sel = [q for q in m.split(only_watertight=False) if side * (q.centroid[0] - mid) > 0]
            out.append(trimesh.util.concatenate(sel) if sel else None)
        return out

    # ... then the parts AS PRINTED. Around the front axle four of them want
    # the same space (the wing mount runs through the nose cone; the nose
    # tenon, the tether guide and the support keel overlap: 0.85 cm3 counted
    # twice, 2026-09-30). So: nose + front wing are one front assembly, each
    # tether guide is printed on its support, and the support wins any overlap.
    no_file = set()
    pa12 = DENSITY_G_CM3["supports"]
    # a support with no joint (surface-bonded, car 43559/21) is printed as it is, like a filled one
    if "supports" in P and "supports" in by and not by["supports"].export_file:
        # the team's own CAD supports keep their shape: their CAD is the file
        made["supports_team_cad"] = (P.pop("supports"), pa12, 2)
        no_file.add("supports_team_cad")
    elif "supports" in P:
        sup = front_rear(P.pop("supports"))
        teth = front_rear(P.pop("tethers")) if "tethers" in P else (None, None)
        pods = assembly.get("info", {}).get("pod", {})
        bare = front_rear(_full(parts["tethers"])) if pods and "tethers" in parts else (None, None)
        for tag, a_, b_, plain in zip(("front", "rear"), sup, teth, bare):
            if a_ is None:
                continue
            # In a pod the guide is just its ring and stalk. With its plug of body it brought
            # the body's own floor, lying on the pod's copy of that floor under 5 um away:
            # surfaces no STL can keep apart (a front support in 130 would not close).
            # Trimmed against the foam, as it may reach past the pod's channel.
            if b_ is not None and plain is not None and tag in pods:
                b_ = _drop_dust(_bool("difference", [plain, body_full]), 1e-9)
            u = _drop_dust(_bool("union", [a_, b_]), 1e-9) if b_ is not None else a_
            # The line runs through the supports too: a keel low enough to cross it gets the
            # guide's own bore, or the car is illegal for no reason (T6.1, 3 cars in 1600).
            guides = assembly.get("info", {}).get("tethers", [])
            if len(guides) == 2:
                z = (guides[0]["bottom_mm"] + guides[0]["od_mm"] / 2.0) / 1e3
                line = trimesh.creation.cylinder(radius=guides[0]["id_mm"] / 2e3, sections=32, segment=[
                    (guides[0]["x_mm"] / 1e3 - 2e-3, 0.0, z), (guides[1]["x_mm"] / 1e3 + 2e-3, 0.0, z)])
                u = _drop_dust(_bool("difference", [u, line]), 1e-9)
            pieces = _solid_shells(u)
            made[f"printed_support_{tag}"] = (pieces[0], pa12, 1)
            # A guide the support does not reach is its own part. A scrap of one under 1 % of
            # the support is not (2-11 mm3 files too small to remesh, 2 cars in 400).
            loose = [p for p in pieces[1:] if p.volume >= 0.01 * pieces[0].volume]
            if loose:
                made[f"printed_tether_{tag}"] = (trimesh.util.concatenate(loose),
                                                  DENSITY_G_CM3["tethers"], None)
    for tag, path in assembly.get("info", {}).get("hubcap_stls", {}).items():
        cap = trimesh.load(path, force="mesh")           # right side; the left is its mirror
        left = cap.copy()
        left.vertices[:, 1] *= -1
        left.invert()
        made[f"printed_hubcaps_{tag}"] = (trimesh.util.concatenate([cap, left]), pa12, 2)
    front = [P.pop(k) for k in ("nose", "fwing") if k in P]
    if front:
        solid = _bool("union", front) if len(front) > 1 else front[0]
        if "printed_support_front" in made:
            # end the tenon on a flat face 0.2 mm ahead of the support (its
            # channel takes the rest): a plane cuts cleanly, the keel's own
            # surface left a pinched edge
            x_cut = made["printed_support_front"][0].bounds[0, 0] - 2e-4
            if "nose" in wedges and "nose" not in refused and wedges["nose"].bounds[1, 0] > x_cut:
                # the trim would cut the wedge off: foam gone from the body and from the part
                raise ValueError(f"sliver wedge of nose reaches x {wedges['nose'].bounds[1, 0] * 1e3:.2f} mm, "
                                 f"past the front support's trim at {x_cut * 1e3:.2f} mm")
            if solid.bounds[1, 0] > x_cut:
                solid = _bool("intersection", [solid, trimesh.creation.box(
                    bounds=[[-1.0, -1.0, -1.0], [x_cut, 1.0, 1.0]])])
        # The solid nose or the wing mount can cut the cone's cavity off from its drain
        # (up to 2.2 cm3, 6 cars in 780). Sealed, it holds powder the mass doesn't count,
        # so it is printed solid, and the file and the mass both say so.
        solid = _fill_voids(_drop_dust(solid, 1e-9))
        made["printed_front_assembly"] = (solid, DENSITY_G_CM3["nose"], 1)
    for name, m in P.items():
        made[f"printed_{name}"] = (m, DENSITY_G_CM3.get(name, 1.04),
                                   2 if name == "tethers" else 1)
    report["manufactured"] = {k: {"cm3": abs(m.volume) * 1e6, "g": abs(m.volume) * 1e6 * rho, "g_cm3": rho,
                                  "density_source": density_source(rho)[0],
                                  "weighed": density_source(rho)[1],
                                  "pieces_expected": n} for k, (m, rho, n) in made.items()}
    report["manufactured_g"] = float(sum(v["g"] for v in report["manufactured"].values()))
    if out_dir is not None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        # metres, right half: the analysis copy legality probes for T5.5
        report["machined_body_half_stl"] = str(out.parent / "machined_body_half.stl")
        mb.export(report["machined_body_half_stl"])
        for k, (m, _rho, _n) in made.items():
            if k not in no_file:
                done = report["manufactured"][k]
                done.update(_export_mm(m, out / f"{k}.stl", fair=(k == "machined_body")))
                if done["pieces_expected"] is None:   # a loose guide is as many pieces as it is
                    done["pieces_expected"] = done["pieces"]
        if assembly.get("wheel_design", {}).get("design") == "team_stl":
            # the team's wheels with the 6 mm bearing seat, in the STL's own frame (mm)
            import wheel as wh
            wheels = {}
            for tag, (mesh, *_rest) in zip(("front", "rear"), wh.team_wheel_meshes()):
                mesh.export(str(out / f"printed_wheel_{tag}_x2.stl"))
                # Listed for the team, not in report["manufactured"]: they are in their own
                # frame, not placed on the car, and their mass is counted with the wheels.
                wheels[f"printed_wheel_{tag}_x2"] = {
                    "cm3": abs(mesh.volume) / 1e3, "g": abs(mesh.volume) / 1e3 * wh.ABS_G_CM3,
                    "file": str(out / f"printed_wheel_{tag}_x2.stl"), "closed": bool(mesh.is_volume),
                    "pieces": len(mesh.split(only_watertight=False)), "copies": 2}
        else:
            wheels = {}
        report["parts_list"] = str(out / "parts_list.csv")
        write_parts_list({**report["manufactured"], **wheels}, report["parts_list"])
    return report


MATERIAL_BY_DENSITY = {FOAM_G_CM3: ("Model Block foam", "CNC mill, 6.35 mm ball end, 4 sides"),
                       1.01: ("PA12", "SLS print"), 1.24: ("PLA", "FDM print"), 1.04: ("ABS", "FDM print")}


def write_parts_list(made: dict, path) -> None:
    """parts_list.csv: one row per file to make, with how, from what, how many, and its size."""
    import csv
    from pathlib import Path
    import trimesh
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "made by", "material", "copies per car", "volume cm3", "mass g each",
                    "length x width x height mm", "closed solid", "pieces"])
        for k, v in sorted(made.items()):
            if "file" not in v:
                continue
            rho = v["g"] / v["cm3"] if v["cm3"] else 0.0
            mat, how = min(MATERIAL_BY_DENSITY.items(), key=lambda kv: abs(kv[0] - rho))[1]
            ext = trimesh.load(v["file"], force="mesh").extents
            w.writerow([Path(v["file"]).name, how, mat, v.get("copies", 1), f"{v['cm3']:.3f}", f"{v['g']:.2f}",
                        " x ".join(f"{e:.1f}" for e in ext), v.get("closed"), v.get("pieces")])


def nose_shell(cone_half, wall_mm: float, x_ref_a_mm: float):
    """The printed cone as it is printed: a hollow shell of `wall_mm`, both
    halves, ending at Ref A in a `wall_mm` bulkhead that glues to the body's
    front face and carries the tenon. A 3 mm hole through the bulkhead lets the
    SLS powder out of the cavity (a sealed shell keeps it: ~0.5 g/cm3). The
    CFD cone is a closed solid; printing THAT would weigh three times the
    shell the mass rollup assumes."""
    import trimesh
    import component_contract as cc
    wall_mm = max(wall_mm, cc.BUILD_WALL_MM)           # never under the print minimum (with the build margin)
    outer = _full(cone_half)
    v = cone_half.vertices
    x_tip, x_root = v[:, 0].min(), v[:, 0].max()
    root = v[v[:, 0] > x_root - 1e-7]
    b0, z0, z1 = root[:, 1].max(), root[:, 2].min(), root[:, 2].max()
    h0, zc, w, L = (z1 - z0) / 2, (z1 + z0) / 2, wall_mm / 1e3, x_root - x_tip
    xa = x_ref_a_mm / 1e3
    ahead = trimesh.creation.box(bounds=[[-1.0, -0.2, -0.01], [xa, 0.2, 0.2]])
    if w >= 0.5 * min(b0, h0):
        # a wall this thick leaves no cavity worth printing: a SOLID cone.
        # With no ballast that is mass with no aero cost (the alternative is
        # a fatter body), and it needs no powder drain.
        return _bool("intersection", [outer, ahead]), None
    # A true offset of the outside by the wall (a scaled copy left the wall at 0.55 mm
    # where the cone narrows, against 0.8 asked: car 44719/0). The polyhedral ball is
    # scaled so its faces reach the wall.
    import manifold3d as m3
    o = m3.Manifold(m3.Mesh(vert_properties=np.asarray(outer.vertices, np.float32),
                            tri_verts=np.asarray(outer.faces, np.uint32)))
    c = o.minkowski_difference(m3.Manifold.sphere(w / math.cos(math.pi / 24) ** 2, 24)).to_mesh()
    inner = trimesh.Trimesh(np.asarray(c.vert_properties)[:, :3], np.asarray(c.tri_verts), process=False)
    cavity = _bool("intersection", [inner, trimesh.creation.box(
        bounds=[[-1.0, -0.2, -0.01], [xa - w, 0.2, 0.2]])])
    drain = trimesh.creation.cylinder(radius=1.5e-3, height=0.02, sections=24)
    drain.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    drain.apply_translation([xa, 0.0, zc + 0.5 * h0])      # above the tenon, on the centreline
    return _bool("difference", [_bool("intersection", [outer, ahead]), cavity]), drain


def _bridge_pinches(mesh_mm, written):
    """Fill the lines where a solid touches itself. An edge with four faces on it is not
    a solid in any STL, whatever the merge tolerance, so a box 0.1 mm past each such edge
    joins the two sides. Also bridges winding-inconsistent seams (directed edge count > 1
    on a watertight mesh where every undirected edge has 2 faces, seen on team_finalist
    printed_support_front 2026-12-06). None if the file has no such edge."""
    import manifold3d as m3
    import trimesh
    edges, n = np.unique(written.edges_sorted, axis=0, return_counts=True)
    bad = edges[n > 2]
    if not len(bad) and written.is_watertight and not written.is_winding_consistent:
        de, dn = np.unique(written.edges, axis=0, return_counts=True)
        bad = de[dn > 1]
    if not len(bad) or len(bad) > 200:
        return None
    ends = written.vertices[bad]
    base = m3.Manifold(m3.Mesh(vert_properties=np.asarray(mesh_mm.vertices, np.float32),
                               tri_verts=np.asarray(mesh_mm.faces, np.uint32)))
    if base.is_empty() or base.volume() <= 0:
        return None
    for e in ends:
        lo = e.min(axis=0) - 0.1
        hi = e.max(axis=0) + 0.1
        base = base + m3.Manifold.cube((hi - lo).tolist()).translate(lo.tolist())
    o = base.to_mesh()
    return trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3].astype(np.float64),
                           np.asarray(o.tri_verts), process=False)


def _export_mm(mesh, path, fair: bool = False, bridges_left: int = 3) -> dict:
    """Write one manufacturing STL in MILLIMETRES (what CAM and slicers assume)
    and report what the file holds once re-read. Booleans leave vertices closer
    together than an STL's 32-bit floats can tell apart, which tears the
    surface on save; simplifying to 1 um in 32-bit first keeps it closed."""
    import manifold3d as m3
    import trimesh
    m = mesh.copy()
    m.apply_scale(1e3)
    if m.is_watertight and not m.is_winding_consistent:
        trimesh.repair.fix_normals(m)
    if m.is_watertight and m.volume < 0:
        m.invert()
    # A very few cars still tear at 1 um (about 4 % of the search range): merging at
    # 10 and then 50 um closes them, far below what any machine here can make.
    for merge_mm in (1e-3, 1e-2, 5e-2):
        man = m3.Manifold(m3.Mesh(vert_properties=np.asarray(m.vertices, np.float32),
                                  tri_verts=np.asarray(m.faces, np.uint32))).simplify(merge_mm)
        o = man.to_mesh()
        tm = trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts),
                             process=False)
        tm.merge_vertices()
        # a collapsed sliver is two triangles on the same three vertices, back to
        # back: zero volume, and four faces on each of its edges. Remove both.
        key = np.sort(tm.faces, axis=1)
        _u, inv, cnt = np.unique(key, axis=0, return_inverse=True, return_counts=True)
        # Only faces that lost a vertex go: a zero-area triangle on three distinct
        # collinear vertices is what joins a T-junction, and dropping it opens the
        # surface along a line (front support at the pod's end, 2 Oct 2026).
        f = tm.faces
        kept = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
        tm.update_faces((cnt[inv.ravel()] == 1) & kept)
        tm.remove_unreferenced_vertices()
        tm = _drop_dust(tm, 1.0)
        tm = _drop_crumbs(tm)
        if fair:                          # foam body only: printed parts stay exact
            import mesh_fairing
            tm = mesh_fairing.clean(tm)
        if not tm.is_winding_consistent:    # the merge can flip faces next to a pinch
            trimesh.repair.fix_normals(tm)
        if tm.is_watertight and tm.volume < 0:
            tm.invert()
        tm.export(str(path))
        back = trimesh.load(str(path), force="mesh")
        # 32-bit STL export can flip winding on a reloaded closed shell even when float64 tm was clean;
        # repair the reloaded mesh in place and re-export before falling through to larger merge / bridges.
        if back.is_watertight and not back.is_volume:
            if not back.is_winding_consistent:
                trimesh.repair.fix_normals(back)
            if back.volume < 0:
                back.invert()
            if back.is_volume:
                back.export(str(path))
                back = trimesh.load(str(path), force="mesh")
        # A volume, not just watertight: closed with flipped faces cannot be measured.
        if back.is_volume:
            break
    if not back.is_volume and bridges_left:
        whole = _bridge_pinches(m, back)    # a bridge can leave a new pinch beside it
        if whole is not None:
            whole.apply_scale(1e-3)
            return _export_mm(whole, path, fair, bridges_left - 1)
    return {"file": str(path), "closed": bool(back.is_volume),
            "pieces": len(back.split(only_watertight=False)),
            "file_cm3": abs(back.volume) / 1e3}


def _full(half, overlap_m: float = 1e-5):
    """Both halves as ONE solid. The halves only touch on the symmetry plane,
    and a boolean of two touching solids leaves them separate with coincident
    caps: once an STL merges the vertices every cap edge has four faces and
    the file is not a solid (measured 105 such edges on the front wing,
    2026-09-30). So each half is pushed 10 um through the plane first."""
    a = half.copy()
    a.vertices[np.abs(a.vertices[:, 1]) < 1e-9, 1] = -overlap_m
    b = a.copy()
    b.vertices[:, 1] *= -1
    b.invert()
    return _drop_dust(_bool("union", [a, b]), 1e-9)


def _fill_voids(mesh):
    """The mesh with its sealed voids filled, by a union with each void made solid and 0.2 %
    larger, so that it overlaps the walls round it instead of only touching them."""
    fills = []
    for shell in mesh.split(only_watertight=False):
        if shell.volume < 0 and shell.is_watertight:
            fill = shell.copy()
            fill.invert()
            centre = fill.centroid.copy()
            fill.apply_translation(-centre)
            fill.apply_scale(1.002)
            fill.apply_translation(centre)
            fills.append(fill)
    return _bool("union", [mesh] + fills) if fills else mesh


def _solid_shells(mesh) -> list:
    """The parts in a mesh, largest first. A shell of negative volume is a sealed void in
    another part, not a part: written alone it made a 2 mm3 inside-out file (1 car in 390).
    Leaving it out fills the void, which a print could not have emptied anyway."""
    shells = mesh.split(only_watertight=False)
    return sorted((s for s in shells if s.volume > 0), key=lambda s: -s.volume)


def _drop_crumbs(mesh, share: float = 0.01):
    """Remove shells under 1 % of the largest: a 2 mm3 scrap left inside a hollow nose
    by the wing mount's trim is not a part. Real second pieces (a pair of hubcaps) are
    the same size as the first, and a body cut in two stays in two, for T4.1 to reject."""
    import trimesh
    pieces = mesh.split(only_watertight=False)
    if len(pieces) < 2:
        return mesh
    big = max(abs(p.volume) for p in pieces)
    keep = [p for p in pieces if abs(p.volume) >= share * big]
    return mesh if len(keep) == len(pieces) else trimesh.util.concatenate(keep)


def _drop_dust(mesh, min_volume: float):
    """Remove closed shells smaller than `min_volume` (mesh units cubed).
    Pockets that meet the centreline leave foam slivers under 0.1 mm thick;
    each touches the body along an edge, which an STL cannot represent, and
    collapses to a zero-volume flap when written. 1 mm3 is dust, not a part."""
    import trimesh
    pieces = mesh.split(only_watertight=False)
    keep = [m for m in pieces if abs(m.volume) >= min_volume]
    return mesh if len(keep) == len(pieces) or not keep else trimesh.util.concatenate(keep)


MACHINED_WALL_MM = 3.0      # the referee's rules_constants.MACHINED_MIN_WALL_MM (team, 2026-11-14)
SLIVER_BAND_MM = 4.0        # the opening only acts this close to a pocket's cut faces
SLIVER_MARGIN_MM = 0.05     # opened 0.05 mm wider than the wall, like BUILD_WALL_MM over MIN_WALL_MM


def _ball(r_mm):
    import manifold3d as m3
    # a polyhedral ball lies inside the true one: scaled so its faces reach r (as pod_joint)
    return m3.Manifold.sphere(r_mm * 1e-3 / math.cos(math.pi / 24) ** 2, 24)


SLIVER_GRID_MM = 0.1        # the opening's voxel size (grown when the region would pass SLIVER_MAX_CELLS)
SLIVER_MAX_CELLS = 4.0e7
SLIVER_GROW_MM = 0.5         # the wedge grown r + this past the opened foam (see sliver_wedges) ...
SLIVER_GROWS_MM = (0.5, 1.0, 1.5, 2.0, 3.0)   # ... and more, until the foam it leaves passes the referee's wall
SLIVER_GROW_MAX_MM = SLIVER_GROWS_MM[-1]


def sliver_wedges(foam, cuts: dict):
    """The foam a pocket leaves thinner than the machined wall: where a straight cut face meets
    the curved skin at a shallow angle the foam between them runs to a knife edge (start car:
    0.02-0.06 mm beside the front pod and the nose socket, lab 43907299154). A mill leaves the
    same edge and it crumbles, so the printed part takes it instead.

    foam: the machined body (both halves, metres) with every pocket cut. cuts: {part: its
    full-width cut}. The foam within SLIVER_BAND_MM of the cuts is opened by a ball of radius
    MACHINED_WALL_MM / 2 (+ margin); of what that removes, only the pieces that touch a cut face
    and hold a corner sharper than 60 deg are taken (a thin skin edge no pocket made is the
    body's, for the referee to judge; a square pocket rim is not thin), grown by r + SLIVER_GROW_MM (more, up
    to SLIVER_GROW_MAX_MM, until the foam left passes the referee's wall) so neither the plastic nor the foam is
    left with an edge under 60 deg. Returns {part: wedge}
    and the foam without them. The wedge reaches at most SLIVER_BAND_MM + 3r + SLIVER_GROW_MAX_MM (+ a cell)
    from the cut.

    The opening is a distance transform on a voxel grid round each cut (SLIVER_GRID_MM), the
    wedge's surface drawn from a distance field and then cut exactly by the foam's own mesh, so
    the skin it leaves is the body's. It was manifold3d's minkowski_difference: on the pocketed
    foam of a whole car it did not finish in an hour (both finalist joint tests, 2026-11-30), and
    on small parts it returned a wrong opening (the sliver tests failed, before d803a53 too)."""
    import manifold3d as m3
    import trimesh
    from scipy import ndimage
    from skimage import measure
    import appendage as AP

    def man(t):
        return m3.Manifold(m3.Mesh(vert_properties=np.array(t.vertices, np.float32, order="C"),
                                   tri_verts=np.array(t.faces, np.uint32, order="C")))

    def tm(M):
        o = M.to_mesh()
        return trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts), process=False)

    edt = ndimage.distance_transform_edt
    r = MACHINED_WALL_MM / 2.0 + SLIVER_MARGIN_MM
    F = man(foam)
    out = {}
    for name, cut in cuts.items():
        cut_mm = cut.copy(); cut_mm.apply_scale(1e3)
        foam_mm = tm(F); foam_mm.apply_scale(1e3)
        reach = SLIVER_BAND_MM + 4.0 * r + 1.0
        # round the cut, and no further than the foam goes (a finer grid where the foam ends sooner)
        lo = np.maximum(cut_mm.bounds[0] - reach, foam_mm.bounds[0] - 0.5)
        hi = np.minimum(cut_mm.bounds[1] + reach, foam_mm.bounds[1] + 0.5)
        if np.any(hi <= lo):
            continue
        h = SLIVER_GRID_MM
        while float(np.prod(np.ceil((hi - lo) / h) + 1)) > SLIVER_MAX_CELLS:
            h *= 1.25
        g = AP.Grid(lo, hi, h)
        work = AP.occupancy(foam_mm, g)
        cocc = AP.occupancy(cut_mm, g)
        if not work.any() or not cocc.any():
            continue
        d_cut = edt(~cocc) * h
        band = d_cut <= SLIVER_BAND_MM
        # the region's own faces are not the foam's: the foam runs on past them (edge padding), so they open nothing
        pad = int(np.ceil(2.0 * r / h)) + 2
        inner = tuple(slice(pad, -pad) for _ in range(3))
        # a cell centre's EDT is to the nearest empty cell's CENTRE: the surface lies half a cell nearer
        E = (edt(np.pad(work, pad, mode="edge")) * h - 0.5 * h >= r)       # centres of every wall-thick ball
        dE = (edt(~E) * h)[inner]
        removed = work & (dE > r + 0.5 * h) & band                         # what the ball cannot reach
        if not removed.any():
            continue
        # Only the referee's thin foam: a corner sharper than 60 deg (its faces >= 120 deg apart,
        # legality._min_wall_mm) reaches past 2r from every ball centre; a 90 deg pocket rim only
        # r*sqrt(2), and stays foam.
        core = removed & (dE > 2.0 * r)
        touch = removed & (d_cut <= 0.05 + h)
        lab, n = ndimage.label(removed)
        ok = np.intersect1d(np.unique(lab[core]), np.unique(lab[touch]))
        ok = ok[ok > 0]
        if not len(ok):
            continue
        thin = np.isin(lab, ok)
        near = thin & (edt(~(core & thin)) * h <= 2.0 * r)
        # grown by r + SLIVER_GROW_MM: the opened surface meets the skin tangentially, and a plastic edge
        # there would be the printed part's own knife edge (1.0 mm gate). Grown, the plastic
        # meets the skin at acos(r / (2r + grow)), the foam left at 180 deg less that: 62 deg at the exact
        # opening's 0.2 mm, 2 deg past the referee's 60, which a half-cell error in the ball centres takes
        # back (0.17 mm foam, 0.001 mm plastic walls in the test at 0.2). 0.5 mm: 64.5 deg.
        # padded past the growth, so the surface closes inside the array (2 cells left it open where the wedge
        # reached the region's edge, and manifold3d took the open mesh as empty)
        # The first growth whose foam passes the referee's machined wall (its own ray rule, from the foam within
        # MACHINED_WALL_MM of the wedge): r + 0.5 was not always enough. The test's 15 deg pocket left foam
        # overhanging the wedge near the skin, 2.76 mm by the referee's rays where the wedge's rounded face turns
        # past 120 deg to the skin; r + 1.0 left 3.66 mm (sweep, 2026-12-04). Last resort: the thickest foam tried.
        gp = int(np.ceil((r + SLIVER_GROW_MAX_MM) / h)) + 3
        D_near = edt(~np.pad(near, gp)) * h
        # The foam loses the GROWN solid, not the wedge (the grown solid within the foam): the wedge's face on the
        # pocket is that face to float32 only, and taking it out left a film of foam there, a crack inside the part
        # the wedge joins (0.03 mm walls by the referee's rays, test_the_wedge_meets_the_skin_steeply). The grown
        # solid runs on into the pocket, so it has no face on the pocket's.
        w, best, cutter = None, -1.0, None
        for grow in SLIVER_GROWS_MM:
            v, f, _, _ = measure.marching_cubes(D_near - (r + grow), 0.0, spacing=(h, h, h))   # < 0 inside the wedge
            grown = trimesh.Trimesh((v - gp * h + g.lo) * 1e-3, f, process=True)
            if grown.volume < 0:
                grown.invert()
            Mg = man(grown)
            wg = Mg ^ F                                                                 # exactly inside the foam
            wg = sum((p for p in wg.decompose() if p.volume() > 1e-12), m3.Manifold())
            if wg.is_empty() or wg.volume() <= 1e-12:
                continue
            t = _foam_wall_near_mm(tm(F - Mg), tm(wg))
            if t > best:
                w, best, cutter = wg, t, grown
            if t >= MACHINED_WALL_MM - 1e-6:
                break
        if w is None:
            continue
        out[name] = (w, cutter)
        F = F - man(cutter)
    wedges = {k: tm(v[0]) for k, v in out.items()}
    # the same boolean as every other cut of the body (not F: float32 would move every vertex)
    new = _drop_dust(_bool("difference", [foam] + [v[1] for v in out.values()]), 1e-9) if wedges else foam
    # nothing but the wedges (plus <= 1 mm3 dust dropped by _drop_dust) moved
    if wedges:
        moved = sum(abs(w.volume) for w in wedges.values())
        if abs(abs(foam.volume) - abs(new.volume) - moved) > 1e-9 + 1e-11:
            raise ValueError(f"sliver wedges: foam {abs(foam.volume) * 1e9:.3f} mm3 is not "
                             f"foam {abs(new.volume) * 1e9:.3f} + wedges {moved * 1e9:.3f} mm3")
    return wedges, new


def _foam_wall_near_mm(foam, wedge, reach_mm=MACHINED_WALL_MM, per_mm2=40.0):
    """legality._min_wall_mm's rule (a ray in along the inward normal; a wall where it leaves through a face turned
    >= 120 deg back) on the foam, from its surface within reach_mm of the wedge: the wall that taking the wedge out
    leaves. Sampled densely (per_mm2) on the foam's faces round the wedge only; the rays are cast on those faces,
    which hold every face a ray shorter than reach_mm can meet. Metres in, mm out; inf where nothing is thin."""
    import trimesh
    from scipy.spatial import cKDTree
    m = foam.copy(); m.apply_scale(1e3)
    wm = wedge.copy(); wm.apply_scale(1e3)
    wv = np.vstack([wm.vertices, wm.sample(int(np.clip(wm.area * 50, 2000, 300000)), seed=1)])   # faces too, to ~0.1 mm
    lo, hi = wv.min(0) - 2.0 * reach_mm - 1.0, wv.max(0) + 2.0 * reach_mm + 1.0
    tri = m.triangles
    sel = np.nonzero(np.all(tri.max(1) >= lo, axis=1) & np.all(tri.min(1) <= hi, axis=1))[0]
    if not len(sel):
        return float("inf")
    loc = m.submesh([sel], append=True)
    pts, fi = trimesh.sample.sample_surface_even(loc, int(np.clip(loc.area * per_mm2, 2000, 60000)), seed=1)
    keep = cKDTree(wv).query(pts)[0] <= reach_mm
    if not keep.any():
        return float("inf")
    pts, nrm = pts[keep], loc.face_normals[fi[keep]]
    best = float("inf")
    for s in range(0, len(pts), 500):
        o, dv = pts[s:s + 500] - nrm[s:s + 500] * 1e-4, -nrm[s:s + 500]
        hl, ray, tr = loc.ray.intersects_location(o, dv, multiple_hits=False)
        if not len(ray):
            continue
        opp = (loc.face_normals[tr] * nrm[s:s + 500][ray]).sum(axis=1) < -0.5
        if opp.any():
            best = min(best, float(np.linalg.norm(hl[opp] - pts[s:s + 500][ray[opp]], axis=1).min()))
    return best


def join_wedge(name, part, wedge, cut, clean_body, axles=(), foam=None, other_cuts=()):
    """The wedge joined to the part whose pocket made it. Between them is the glue gap
    (GLUE_GAP_MM, cut larger than the part): the gap behind the wedge is filled so the two
    are one solid. Refused by name, before any file is written, if the joined part would
    break a rule the wedge can touch:
    - it stands alone (not joined);
    - the printed wall near it is under MIN_WALL_MM, by the referee's own ray rule
      (legality._min_wall_mm), counted only from points within 1 mm of the wedge, so a thin
      spot the part had before is not blamed on it;
    - a support's wedge reaches past R - CLAW_LIP_MM of its axle (x, z, R in axles): inside
      that it is clear of both T7.12.1 (within R) and the T7.13 claw band (outer lip of the
      radius), at any y. Stricter than either rule alone, never looser.
    The rod embed is not checked: a wedge moves neither the rod nor the floor it sits in.
    foam (the machined body with the wedges taken out) given: the wedge and the gap behind it are one solid, the
    body within reach of the wedge less the foam (and less the other parts' cuts), so the wedge's face on the cut
    is inside it, not a seam. The wedge alone met the cut's face only to float32 (sliver_wedges cuts it from a
    float32 foam): the union left a 0.001 mm plastic edge where they parted, or two shells (test 2026-12-04)."""
    import component_contract as cc
    import beam_support as bsm
    where = f"{abs(wedge.volume) * 1e9:.1f} mm3 at {np.round(wedge.centroid * 1e3, 2).tolist()} mm"
    # inside the body (the outer surface stays) and within the part's and the wedge's own extent: the grown wedge
    # otherwise left 0.2 mm lips past them wherever the cut runs on (0.29 mm walls, test_a_wedge_inside_the_support_zone)
    import trimesh as _t
    lo = np.minimum(part.bounds[0], wedge.bounds[0]); hi = np.maximum(part.bounds[1], wedge.bounds[1])
    extent = _t.creation.box(bounds=[lo, hi])
    G = _grow(wedge, GLUE_GAP_MM + 0.05)
    if foam is not None:
        piece = _bool("intersection", [clean_body, extent, G])
        piece = _bool("difference", [piece, foam] + list(other_cuts))
        joined = _bool("union", [part, piece])
    else:
        bridge = _bool("intersection", [cut, clean_body, extent, G])
        joined = _bool("union", [part, wedge] + ([bridge] if bridge is not None and not bridge.is_empty else []))
    shells = _solid_shells(joined)
    if len(shells) != len(_solid_shells(part)):
        raise ValueError(f"sliver wedge of {name}: {where} does not join the printed part")
    check_m = piece if (foam is not None and piece is not None and not piece.is_empty) else wedge
    v = check_m.vertices * 1e3
    for x, z, R in axles:
        near = np.abs(v[:, 0] - x) < R + 5.0
        if near.any():
            r = np.hypot(v[near, 0] - x, v[near, 2] - z).max()
            if r > R - bsm.CLAW_LIP_MM:
                raise ValueError(f"sliver wedge of {name}: {where} reaches {r:.2f} mm from the axle at x {x:.1f}, "
                                 f"past R - claw lip {R - bsm.CLAW_LIP_MM:.2f} (T7.12.1 / T7.13)")
    t = _wall_near_mm(joined, wedge, 1.0)
    if t < cc.MIN_WALL_MM - 1e-6:                      # legality._entry's pass rule
        raise ValueError(f"sliver wedge of {name}: {where} leaves the printed part {t:.3f} mm thick "
                         f"near it, under {cc.MIN_WALL_MM} mm")
    return joined


def _wall_near_mm(part, near, within_mm, n=8000, seed=1):
    """legality._min_wall_mm (same sampling, same 120 deg opposite-face rule) on the part,
    counting only rays that start within within_mm of `near`. Metres in, mm out."""
    import trimesh
    m = part.copy()
    m.apply_scale(1e3)
    w = near.copy()
    w.apply_scale(1e3)
    pts, fi = trimesh.sample.sample_surface_even(m, n, seed=seed)
    # distance to the wedge from its vertices and a dense sample of its faces (to ~0.1 mm): trimesh's signed_distance
    # on a marching-cubes wedge took a 16 GB runner down (test_strip_fit, 2026-12-04)
    from scipy.spatial import cKDTree
    W = np.vstack([w.vertices, w.sample(int(np.clip(w.area * 50, 2000, 300000)), seed=seed)])
    d_near = cKDTree(W).query(pts)[0]
    keep = d_near <= within_mm
    if not keep.any():
        return float("inf")
    pts, nrm = pts[keep], m.face_normals[fi[keep]]
    loc, ray, tri = m.ray.intersects_location(pts - nrm * 1e-4, -nrm, multiple_hits=False)
    if not len(ray):
        return float("inf")
    opposite = (m.face_normals[tri] * nrm[ray]).sum(axis=1) < -0.5
    if not opposite.any():
        return float("inf")
    return float(np.linalg.norm(loc[opposite] - pts[ray[opposite]], axis=1).min())


def _grow(mesh, mm):
    import manifold3d as m3
    import trimesh
    M = m3.Manifold(m3.Mesh(vert_properties=np.array(mesh.vertices, np.float32, order="C"),
                            tri_verts=np.array(mesh.faces, np.uint32, order="C"))).minkowski_sum(_ball(mm))
    o = M.to_mesh()
    return trimesh.Trimesh(np.asarray(o.vert_properties)[:, :3], np.asarray(o.tri_verts), process=False)
