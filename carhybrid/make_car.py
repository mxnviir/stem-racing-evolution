"""Build one whole car with the pinned evolution builder and adapt it for OpenFOAM (carhybrid/DESIGN.md P0).

    python carhybrid/make_car.py <evolution checkout> <layout: "team" | genes json | Lxxxx (search/layout/results)>
                                 <stage-2 numbers u: "zero" | json list> <out folder> [--grid gu,gv,gw,gb]
                                 [--wing '{"rw_rise": 6, "rwsup_root": 0.9, ...}']
    python carhybrid/make_car.py <evolution checkout> --genome <genome json> <out folder>   (carhybrid/genome.py)

Writes <out>/evo/ (the evolution car folder: summary.json, layout_car.json, body_half.stl, parts/, body_full.stl,
wheels), <out>/rec.json (the build record: genes, decoded layout incl. the free-form seed, legal, mass, cfd report) and
<out>/cfd/ (the OpenFOAM half-car folder, carhybrid/adapt.py). Exit code 0 only if the car is legal and adapted.
The stage-2 numbers move the free-form body and nose exactly as stage 2 does (the former stage-2 campaign:
freeform.from_unit(seed, u, AMP_MM, *grid)); the seed is the stage-1 car's own organic free-form surfaces.
grid: [--grid gu,gv,gw,gb] (carhybrid/grad.py's), else from the length of u: 45 = stage 2's COARSE (5,2,3,4), the
seed's own grid's count (team car: 720 = 24,9,12,9, carhybrid/FINE_ADJOINT.md) = that grid; any other length is
refused (exit 2: u is never truncated, so a fine-grid u can not silently build a coarse car).
--wing: the rear wing's shape and strut numbers by their layout_params.json names (rw_*: chord, t, half_span, x_le,
lift and evo_patches/rear_wing_shape.py's camber, camber_pos, rise, rise_p, sweep, sweep_p, tip_chord_ratio,
tip_t_ratio; rwsup_*: the strut's 13 numbers), over the layout's own (rec.json records them as "wing").
"""
import json, subprocess, sys
from pathlib import Path

import numpy as np

# The builder's support engine falls back on pymeshlab in some of its variants and used to swallow the import error:
# without it every such variant "could not be built" and the car read illegal for no geometric reason (local builds,
# 2026-11-28). The runners install it (PY_DEPS); refuse to build anywhere it is missing.
try:
    import pymeshlab  # noqa: F401
except ImportError as _e:                                    # pragma: no cover
    raise SystemExit(f"make_car: pymeshlab is required by the builder ({_e}); pip install pymeshlab==2025.7.post1 "
                     "(and the system's libOpenGL, e.g. apt-get install libopengl0)")

HERE = Path(__file__).resolve().parent


def genome_of(layout):
    """layout "genome:<path>": an evolved car (carhybrid/genome.py) refined by the loop: its genes, body and wing."""
    if isinstance(layout, str) and layout.startswith("genome:"):
        p = Path(layout.split(":", 1)[1])
        return json.loads((p if p.is_absolute() else (HERE.parent / p)).read_text())
    return None


def genes_of(evo, layout):
    import layout_genes as LG
    g = genome_of(layout)
    if g is not None:
        return np.asarray(g["genes"], float)
    if layout == "team":
        return LG.x_default()
    if layout.strip().startswith("["):
        return np.asarray(json.loads(layout), float)
    named = json.loads((evo / "search" / "layout" / "named_layouts.json").read_text())["layouts"]
    if layout in named:
        return np.asarray(named[layout], float)
    raise SystemExit(f"layout {layout} not found")


def grid_of(fr, SS, seed, n_u, grid=None):
    """The free-form grid u is on: explicit, else stage 2's COARSE or the seed's own grid, by the count."""
    if grid:
        g = tuple(int(v) for v in str(grid).split(","))
        return g if len(g) == 4 else g + (None,)
    for g in (tuple(SS.COARSE), (seed.nu, seed.nv, seed.nw, seed.nv)):
        if fr.n_genes(*g) == n_u:
            return g
    raise SystemExit(f"u has {n_u} numbers: neither stage 2's {fr.n_genes(*SS.COARSE)} nor the seed grid's; pass --grid")


RW_KEYS = {"rw_chord": "chord_mm", "rw_t": "t_mm", "rw_half_span": "half_span_mm", "rw_x_le": "x_le_mm",
           "rw_lift": "lift_mm", "rw_camber": "camber", "rw_camber_pos": "camber_pos", "rw_rise": "rise_mm",
           "rw_rise_p": "rise_p", "rw_sweep": "sweep_mm", "rw_sweep_p": "sweep_p",
           "rw_tip_chord_ratio": "tip_chord_ratio", "rw_tip_t_ratio": "tip_t_ratio"}
SUP_KEYS = {"out": "aim_out_deg", "fwd": "aim_fwd_deg", "leave": "leave", "arrive": "arrive", "chord": "chord_mm",
            "thick": "thick_mm", "flare": "flare", "round": "round", "mid_x": "mid_x", "mid_y": "mid_y",
            "mid_z": "mid_z", "swell": "swell", "root": "root"}


def rear_wing_of(d, over):
    """The layout's rear wing (decoded) with the --wing numbers over it."""
    rw = json.loads(json.dumps(d["rwing"]))
    sup = rw.setdefault("support", {})
    for k, v in (over or {}).items():
        if k in RW_KEYS:
            rw[RW_KEYS[k]] = float(v)
        elif k.startswith("rwsup_") and k[6:] in SUP_KEYS:
            sup[SUP_KEYS[k[6:]]] = float(v)
        else:
            raise SystemExit(f"--wing: unknown number {k!r} (rw_* or rwsup_*: {sorted(RW_KEYS) + ['rwsup_' + q for q in SUP_KEYS]})")
    return rw


def genome_parts(d, g, over=None):
    """(rwing, fwing) build arguments of a genome on its decoded layout d (LG.decode(x, g["shape"])): the rear wing
    with the loop's numbers `over` on top, and both wings' support fields (support_field.py). Used by main (the
    loop / bilevel / polish's "genome:<path>" layouts) and main_genome, so neither drops what the genome carries
    (audit 2026-11-29: main used only its body and wing numbers)."""
    rw = rear_wing_of(d, over) if over else None
    fw = None
    sfield = (g or {}).get("support_field") or {}
    if sfield.get("rear") is not None:
        rw = dict(rw or d["rwing"], support_field=sfield["rear"])
    if sfield.get("front") is not None:
        fw = {"support_field": sfield["front"]}
    return rw, fw


def nose_material_of(g):
    """Physical spatial-nose controls and plan version carried by a genome."""
    if not g:
        return None, 2
    version = int(g.get("nose_version", 2))
    if version not in (1, 2):
        raise ValueError(f"unsupported nose plan version: {version}")
    if "nose_material" not in g:
        return None, version
    if version != 2:
        raise ValueError("spatial nose material genes require plan version 2; "
                         "refusing to drop them from the genome")
    import nose_material_genes as NMG
    return NMG.decode(g["nose_material"]), version


def main(evo, layout, u_s, out, grid=None, wing=None):
    evo, out = Path(evo).resolve(), Path(out).resolve()
    sys.path.insert(0, str(evo)); import repo_paths; repo_paths.add()
    import layout_car as LC, layout_genes as LG, freeform as fr, shape_space as SS
    x = genes_of(evo, layout)
    gen = genome_of(layout)
    shape = (gen or {}).get("shape") or None          # an evolved car's own wing and support shape numbers
    d = LG.decode(x, shape)
    if gen is not None:                              # an evolved car: its own body is the seed, its wing the base
        d["freeform"] = gen["body"]
        if gen.get("wing"):
            wing = json.dumps({**gen["wing"], **(json.loads(wing) if wing else {})})
    freeform, g = (gen["body"] if gen is not None else None), None
    if u_s != "zero":
        u = np.asarray(json.loads(u_s), float)
        seed = fr.Freeform.from_dict(d["freeform"])
        g = grid_of(fr, SS, seed, len(u), grid)
        if fr.n_genes(*g) != len(u):
            print(f"u has {len(u)} numbers, grid {g} {fr.n_genes(*g)}", file=sys.stderr)
            return 2
        freeform = fr.from_unit(seed, u, SS.AMP_MM, *g).as_dict()
    car = out / "evo"
    over = json.loads(wing) if wing else None
    rw, fw = genome_parts(d, gen, over)
    nose_material, nose_version = nose_material_of(gen)
    rec = LC.build(x, car, freeform=freeform, rwing=rw, shape=shape, fwing=fw,
                   nose_material=nose_material, nose_version=nose_version)
    rec["wing"] = over
    rec["u"] = None if u_s == "zero" else json.loads(u_s)
    rec["grid"] = None if g is None else [v for v in g]
    rec["layout_name"] = layout if not layout.strip().startswith("[") else "genes"
    if gen is not None:
        rec["genome_id"], rec["genome_kind"] = gen.get("id"), gen.get("kind")
        rec["nose_material_genes"] = gen.get("nose_material")
        rec["nose_version"] = nose_version
    if rec.get("legal") and "cfd" not in rec:
        try:
            rec.update(LC.export_cfd(car, rec["decoded"]))
        except Exception as e:                       # noqa: BLE001  (refused: not one closed piece, etc.)
            rec["cfd_error"] = repr(e)[-400:]
    (out / "rec.json").write_text(json.dumps(rec, indent=1, default=float))
    print(json.dumps({k: rec.get(k) for k in ("legal", "failed", "why", "mass", "build_s")}, default=float)[:1500])
    if not rec.get("legal") or "cfd" not in rec:
        return 2
    r = subprocess.run([sys.executable, str(HERE / "adapt.py"), str(car), str(out / "cfd")])
    if r.returncode != 0:
        # F18: do not leave rec.json claiming legal=True if adapt.py failed
        rec["legal"] = False
        rec["adapt_failed"] = True
        rec.setdefault("failed", []).append(f"adapt.py failed ({r.returncode})")
        (out / "rec.json").write_text(json.dumps(rec, indent=1, default=float))
    return r.returncode


def main_genome(evo, genome_path, out):
    """A carhybrid/genome.py genome: its layout numbers, its body (either representation) and its wing numbers."""
    evo, out = Path(evo).resolve(), Path(out).resolve()
    sys.path.insert(0, str(evo)); import repo_paths; repo_paths.add()
    import layout_car as LC, layout_genes as LG
    g = json.loads(Path(genome_path).read_text())
    x = np.asarray(g["genes"], float)
    shape = g.get("shape") or None               # the wings' and supports' own numbers (genome.seed_shape; owner 2026-11-29)
    d = LG.decode(x, shape)
    car = out / "evo"
    over = g.get("wing") or None                 # a loop arm's rear-wing numbers, over the shape numbers
    rw, fw = genome_parts(d, g, over)            # and the wings' supports as fields (car/parts/support_field.py)
    nose_material, nose_version = nose_material_of(g)
    rec = LC.build(x, car, freeform=g["body"], rwing=rw, shape=shape, fwing=fw,
                   nose_material=nose_material, nose_version=nose_version)
    rec.update(wing=over, u=None, grid=None, layout_name="genome", genome_id=g.get("id"),
               genome_kind=g.get("kind"), nose_material_genes=g.get("nose_material"),
               nose_version=nose_version)
    if rec.get("legal") and "cfd" not in rec:   # judge() already exports a legal car's CFD solid (audit: done twice)
        try:
            rec.update(LC.export_cfd(car, rec["decoded"]))
        except Exception as e:                       # noqa: BLE001
            rec["cfd_error"] = repr(e)[-400:]
    (out / "rec.json").write_text(json.dumps(rec, indent=1, default=float))
    print(json.dumps({k: rec.get(k) for k in ("legal", "failed", "why", "mass", "build_s")}, default=float)[:1500])
    if not rec.get("legal") or "cfd" not in rec:
        return 2
    r = subprocess.run([sys.executable, str(HERE / "adapt.py"), str(car), str(out / "cfd")])
    if r.returncode != 0:
        rec["legal"] = False
        rec["adapt_failed"] = True
        rec.setdefault("failed", []).append(f"adapt.py failed ({r.returncode})")
        (out / "rec.json").write_text(json.dumps(rec, indent=1, default=float))
    return r.returncode


if __name__ == "__main__":
    a = sys.argv[1:]
    if "--genome" in a:
        sys.exit(main_genome(a[0], a[a.index("--genome") + 1], a[a.index("--genome") + 2]))
    sys.exit(main(*a[:4], grid=a[a.index("--grid") + 1] if "--grid" in a else None,
                  wing=a[a.index("--wing") + 1] if "--wing" in a else None))
