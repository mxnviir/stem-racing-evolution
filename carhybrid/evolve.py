"""Evolution + adjoint over whole cars, two body representations side by side (carhybrid/EVOLUTION.md).

    python carhybrid/evolve.py init <campaign> [--kinds surfaces,levelset] [--seeds 8] [--gens 12] [--jobs 20]
                                    [--seed 20261128] [--gens-adjoint-from 1]
                                    [--grad-backend github|aws]
    python carhybrid/evolve.py advance <results dir> <run id>      (exit 0 next generation written: NEXT_BATCH= and,
                                    with the aws backend, NEXT_AWS_BATCH=; 5 waiting for the generation's other half;
                                    3 campaign done)
    python carhybrid/evolve.py status <campaign>
    python carhybrid/evolve.py screen <rec.json> <case json> <out result.json>   (in the job: the mass screen)

State: carhybrid/evolve/<campaign>/state.json; genomes in carhybrid/evolve/<campaign>/genomes/<id>.json (written back
after the job's projection: Lamarckian); batches in carhybrid/evolve/batches/<batch>.json (the workflow reads them).
A case: {"name", "type": "evo", "mode": "score" | "grad", "genome": <path>, "kind", "k", "bg_div" (grad),
"screen": {"T_best", "D20", "L20", "margin_s"} (score: skip CFD when the mass alone makes the car slower)}.

Per generation and representation (its share of the jobs): more frames for the most promising single-frame cars, two
adjoint children of the best elite along its last gradient (LOOP.md's metric direction, its own trust radius), one
gradient for the elite that steps next, and new children (crossover p 0.4, else mutation) of tournament parents.
A car's value: its mean race time over its frames, SE from the pooled frame scatter (prior 0.78 ms: 2.1 mN half car,
the seed evolution's pooled figure on unfamiliar shapes, x 2 x 0.185 ms/mN). Archive: MAP-Elites per representation
over the car's own mass (no lead) and its frontal area; an elite needs >= 2 frames.
"""
from __future__ import annotations

import copy, json, os, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EVO = HERE / "evolve"
sys.path.insert(0, str(HERE))
import genome as GN  # noqa: E402

NOISE_PRIOR_S, NOISE_PRIOR_DOF = 0.78e-3, 6
MASS_BINS = (44.0, 46.0, 48.2, 50.0, 52.5)          # g, the car without lead or cartridge (48.2: the lead floor)
AREA_BINS = (1400.0, 1700.0, 2000.0, 2300.0)        # mm^2, whole-car frontal area
GENERATORS = ("streamline", "blobs", "pods", "cppn", "team")
BG_DIV_GRAD = 4.5                                   # github backend: the coarse adjoint a 16 GB runner fits
BG_DIV_PROD = 12.889                                # aws backend: the production mesh
EXIT_NEXT, EXIT_REFUSED, EXIT_DONE, EXIT_WAIT = 0, 2, 3, 5


def load(p, default=None):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else default


def save(p, d):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_name(p.name + ".tmp"); t.write_text(json.dumps(d, indent=1) + "\n"); t.replace(p)


def camp_dir(c):
    return EVO / c


def rel(p):
    """A path relative to the repository (results are committed there); absolute when outside it (tests)."""
    p = Path(p).resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p)


# ------------------------------------------------------------------ the noise model and the archive
def noise_s(S):
    N = S["noise"]
    return float(np.sqrt((N["prior_dof"] * N["prior_s"] ** 2 + N["ss"]) / (N["prior_dof"] + N["dof"])))


def value(S, r):
    """(mean race time, SE) of a design from its frames (None if it has none)."""
    T = [f["T"] for f in r["frames"].values() if f.get("T") is not None]
    if not T:
        return None, None
    return float(np.mean(T)), noise_s(S) / np.sqrt(len(T))


def cell(r):
    m, a = r.get("car_g"), r.get("frontal_mm2")
    if m is None or a is None:
        return None
    return f"{int(np.digitize(m, MASS_BINS))}:{int(np.digitize(a, AREA_BINS))}"


def archive(S, kind):
    """{cell: design id} of the elites (>= 2 frames, lowest mean per cell) of one representation."""
    out = {}
    for i, r in S["designs"].items():
        if r["kind"] != kind or r.get("status") != "scored" or len(r["frames"]) < 2:
            continue
        c = cell(r)
        if c is None:
            continue
        v, _ = value(S, r)
        if c not in out or v < value(S, S["designs"][out[c]])[0]:
            out[c] = i
    return out


def ranked(S, kind, min_frames=1):
    rs = [(value(S, r)[0], i) for i, r in S["designs"].items()
          if r["kind"] == kind and r.get("status") == "scored" and len(r["frames"]) >= min_frames]
    return [i for v, i in sorted(rs) if v is not None]


# ------------------------------------------------------------------ batches
def new_id(S, kind):
    S["n_designs"] = S.get("n_designs", 0) + 1
    return f"{'S' if kind == 'surfaces' else 'L'}{S['n_designs']:04d}"


def add_design(S, g, gen, kind):
    gid = g["id"] or new_id(S, kind)
    g["id"] = gid
    p = camp_dir(S["campaign"]) / "genomes" / f"{gid}.json"
    GN.save(g, p)
    S["designs"][gid] = {"id": gid, "kind": kind, "op": g.get("op"), "parents": g.get("parents", []), "gen": gen,
                         "genome": rel(p), "frames": {}, "status": "pending"}
    return gid


def score_case(S, batch, gid, k, screen=True):
    r = S["designs"][gid]
    c = {"name": f"{batch}_{gid}_k{k}", "type": "evo", "mode": "score", "kind": r["kind"], "genome": r["genome"],
         "k": int(k), "id": gid}
    best = ranked(S, r["kind"], 2) or ranked(S, r["kind"], 1)
    if screen and best:
        b = S["designs"][best[0]]
        f0 = next(iter(b["frames"].values()))
        c["screen"] = {"T_best": value(S, b)[0], "D20": f0["D20"], "L20": f0["L20"], "margin_s": 3 * noise_s(S)}
    return c


def grad_case(S, batch, gid):
    r = S["designs"][gid]
    aws = S.get("grad_backend") == "aws"
    return {"name": f"{batch}_{gid}_g", "type": "evo", "mode": "grad", "kind": r["kind"], "genome": r["genome"],
            "k": int(S["gen"] % 4), "bg_div": BG_DIV_PROD if aws else BG_DIV_GRAD, "id": gid,
            "runner": "aws" if aws else "hosted",
            "grid": "24,9,12,9" if r["kind"] == "surfaces" else ""}


def tournament(S, kind, rng, k=3):
    pool = list(archive(S, kind).values()) or ranked(S, kind, 1)[:8]
    if not pool:
        return None
    pick = rng.choice(pool, size=min(k, len(pool)), replace=False)
    return min(pick, key=lambda i: value(S, S["designs"][i])[0])


def adjoint_children(S, kind, rng):
    """Steps of the representation's best elite along its stored gradient: a = 0.5 and 1 x its radius (mm RMS)."""
    import loop as LP
    best = (ranked(S, kind, 2) or [None])[0]
    if best is None:
        return []
    r = S["designs"][best]
    gr = r.get("grad")
    if not gr:
        return []
    g = json.loads((ROOT / gr["grad_json"]).read_text())
    Z = np.load(ROOT / gr["metric"])
    M, area = np.asarray(Z["M"], float), float(Z["area_mm2"])
    parent = GN.load(ROOT / r["genome"])
    out = []
    if kind == "surfaces":
        dT = np.asarray(g["dT_du_s"], float)
        d = LP.direction(dT, M, area, np.zeros(len(dT)))
        if d is None:
            return []
        GN.builder()
        import freeform as fr
        import shape_space as SS
        ff = fr.Freeform.from_dict(parent["body"])
        for a in (0.5, 1.0):
            c = copy.deepcopy(parent)
            c["body"] = fr.from_unit(ff, a * r.get("radius_mm", 0.5) * d, SS.AMP_MM, ff.nu, ff.nv, ff.nw, ff.nv).as_dict()
            c.update(id=None, op=f"adjoint:a{a}", parents=[best])
            out.append(c)
    else:
        GN.builder()
        import levelset_body as lsb
        act = np.asarray(g["active"], int)
        dT = np.asarray(g["dT_dc_s"], float)
        d = LP.direction(dT, M, area, np.zeros(len(dT)))
        if d is None:
            return []
        L = lsb.LevelSetBody.from_dict(parent["body"])
        for a in (0.5, 1.0):
            C = L.c().ravel().copy()
            C[act] += a * r.get("radius_mm", 0.5) * d
            c = copy.deepcopy(parent)
            c["body"] = L.with_coef(C.reshape(L.shape)).as_dict()
            c.update(id=None, op=f"adjoint:a{a}", parents=[best])
            out.append(c)
    return out


def next_batch(S):
    """The next generation's cases, both representations, by their shares of S['jobs']."""
    rng = np.random.default_rng([S["seed"], S["gen"]])
    S["gen"] += 1
    batch = f"evo_{S['campaign']}_g{S['gen']}"
    cases = []
    for kind in S["kinds"]:
        J = int(round(S["jobs"] * S["share"][kind]))
        mine = []
        # more frames for promising single-frame cars (the best two by mean)
        for gid in [i for i in ranked(S, kind, 1) if len(S["designs"][i]["frames"]) == 1][:2]:
            have = {int(k) for k in S["designs"][gid]["frames"]}
            mine.append(score_case(S, batch, gid, min({0, 1, 2, 3} - have), screen=False))
        # adjoint children of the best elite (its gradient from the last generation), scored on its frames
        best = (ranked(S, kind, 2) or [None])[0]
        for c in adjoint_children(S, kind, rng):
            gid = add_design(S, c, S["gen"], kind)
            for k in sorted(S["designs"][best]["frames"], key=int)[:2]:
                mine.append(score_case(S, batch, gid, int(k), screen=False))
        # a gradient for the best elite, when its genome has none yet
        if best and not S["designs"][best].get("grad") and S["gen"] >= S.get("adjoint_from", 1):
            mine.append(grad_case(S, batch, best))
        # new children
        while len(mine) < J:
            pa = tournament(S, kind, rng)
            if pa is None:
                break
            ga = GN.load(ROOT / S["designs"][pa]["genome"])
            if rng.random() < 0.4:
                pb = tournament(S, kind, rng)
                child = GN.crossover(ga, GN.load(ROOT / S["designs"][pb]["genome"]), rng) if pb and pb != pa else \
                    GN.mutate(ga, rng)
            else:
                child = GN.mutate(ga, rng)
            child["id"] = None
            gid = add_design(S, child, S["gen"], kind)
            mine.append(score_case(S, batch, gid, int(rng.integers(4))))
        cases += mine[:max(J, 1)]
    # the aws backend: gradients go to their own batch (an EC2 instance), the rest to GitHub; the generation is
    # complete when both are back (advance waits: EXIT_WAIT)
    parts = {batch: [c for c in cases if not (c["mode"] == "grad" and c.get("runner") == "aws")]}
    aws = [c for c in cases if c["mode"] == "grad" and c.get("runner") == "aws"]
    if aws:
        parts[f"{batch}_aws"] = aws
    for b, cs in parts.items():
        save(EVO / "batches" / f"{b}.json", cs)
    S["pending"] = {"batch": batch, "parts": {b: None for b in parts},
                    "cases": [{k: c.get(k) for k in ("name", "id", "mode", "k")} for c in cases]}
    return batch, cases


# ------------------------------------------------------------------ ingest
def ingest(S, Rs, evo):
    """Rs: the results folders of the generation's parts (GitHub, and AWS with the aws backend)."""
    import loop as LP
    P = S["pending"]
    Rs = [Rs] if isinstance(Rs, (str, Path)) else list(Rs)
    for cs in P["cases"]:
        name, gid = cs["name"], cs["id"]
        R = next((r for r in Rs if (Path(r) / name).is_dir()), Rs[0])
        D = Path(R) / name
        r = S["designs"].get(gid)
        if r is None:
            continue
        pg = D / "genome.json"
        if pg.exists():                                       # the projected genome: what was built (Lamarckian)
            GN.save(GN.load(pg), ROOT / r["genome"])
        rec = load(D / "rec.json")
        if rec is not None:
            m = rec.get("mass") or {}
            r.update(legal=bool(rec.get("legal")) and not rec.get("failed"), car_g=m.get("car_g"),
                     race_mass_g=m.get("race_mass_g"), why=(rec.get("failed") or rec.get("why")))
        ds = load(D / "descr.json")
        if ds:
            r["frontal_mm2"] = ds.get("frontal_mm2")
        if cs["mode"] == "grad":
            g = load(D / "grad.json")
            if g and g.get("metric_file") and (D / g["metric_file"]).exists():
                r["grad"] = {"grad_json": rel(D / "grad.json"), "metric": rel(D / g["metric_file"]),
                             "gen": S["gen"]}
            continue
        k = str(cs["k"])
        res = load(D / "result.json") or {}
        if res.get("screened"):
            r["status"] = "screened"; r["screen"] = res
            continue
        if rec is None or not r.get("legal"):
            r["status"] = "illegal" if rec is not None else "failed"
            continue
        T, se, info = LP.frame_score(R, name, evo)
        if T is None:
            r["status"] = r.get("status") if r["frames"] else "failed"
            continue
        r["frames"][k] = {"T": T, "se": se, "D20": 2 * info["drag_mN"] / 1e3, "L20": 2 * (info["lift_mN"] or 0) / 1e3,
                          "batch": P["batch"]}
        r["status"] = "scored"
    # recompute the pooled scatter from every design with >= 2 frames (idempotent)
    ss, dof = 0.0, 0
    for r in S["designs"].values():
        Ts = [f["T"] for f in r["frames"].values()]
        if len(Ts) >= 2:
            ss += float(np.sum((np.asarray(Ts) - np.mean(Ts)) ** 2)); dof += len(Ts) - 1
    S["noise"]["ss"], S["noise"]["dof"] = ss, dof
    # adjoint children: did the step beat its parent (paired by frame, >= 3 SE)? the parent's radius follows
    for gid, r in S["designs"].items():
        if r.get("op", "").startswith("adjoint") and r.get("status") == "scored" and not r.get("judged"):
            p = S["designs"][r["parents"][0]]
            ks = sorted(set(r["frames"]) & set(p["frames"]))
            if not ks:
                continue
            dlt = np.array([r["frames"][k]["T"] - p["frames"][k]["T"] for k in ks])
            se = noise_s(S) / np.sqrt(len(ks))
            r["judged"] = {"delta_s": float(dlt.mean()), "se_s": se, "won": bool(dlt.mean() <= -3 * se)}
            rad = p.get("radius_mm", 0.5)
            p["radius_mm"] = float(np.clip(rad * (1.5 if r["judged"]["won"] else 0.75), 0.1, 4.0))
    for kind in S["kinds"]:                                   # a new best elite needs a new gradient
        for gid in ranked(S, kind, 2)[:1]:
            S["designs"][gid].setdefault("radius_mm", 0.5)


def update_shares(S):
    """50/50 for 4 generations; then by each representation's improvement of its best mean over the last 3, floor 30 %."""
    hist = S.setdefault("best_history", [])
    hist.append({k: (value(S, S["designs"][ranked(S, k, 2)[0]])[0] if ranked(S, k, 2) else None) for k in S["kinds"]})
    if len(S["kinds"]) < 2 or S["gen"] < 4 or len(hist) < 4:
        return
    gain = {}
    for k in S["kinds"]:
        a, b = hist[-4].get(k), hist[-1].get(k)
        gain[k] = max(0.0, (a - b)) if a is not None and b is not None else 0.0
    tot = sum(gain.values())
    if tot <= 0:
        return
    for k in S["kinds"]:
        S["share"][k] = float(np.clip(gain[k] / tot, 0.3, 0.7))
    z = sum(S["share"].values())
    S["share"] = {k: v / z for k, v in S["share"].items()}


# ------------------------------------------------------------------ commands
def init(campaign, kinds=("surfaces", "levelset"), seeds=8, gens=12, jobs=20, seed=20261128, adjoint_from=1,
         grad_backend="github"):
    p = camp_dir(campaign) / "state.json"
    if p.exists():
        print(f"campaign {campaign} exists", file=sys.stderr)
        return EXIT_REFUSED
    S = {"campaign": campaign, "kinds": list(kinds), "seeds": seeds, "gens": gens, "jobs": jobs, "seed": seed,
         "adjoint_from": adjoint_from, "grad_backend": grad_backend, "gen": 0, "designs": {}, "share": {k: 1.0 / len(kinds) for k in kinds},
         "noise": {"prior_s": NOISE_PRIOR_S, "prior_dof": NOISE_PRIOR_DOF, "ss": 0.0, "dof": 0}, "runs": []}
    rng = np.random.default_rng(seed)
    batch = f"evo_{campaign}_g0"
    cases = []
    for kind in kinds:
        for j in range(seeds):
            gen = GENERATORS[j % len(GENERATORS)]
            g = GN.seed(kind, gen, rng)
            gid = add_design(S, g, 0, kind)
            cases.append(score_case(S, batch, gid, j % 4, screen=False))
    save(EVO / "batches" / f"{batch}.json", cases)
    S["pending"] = {"batch": batch, "parts": {batch: None},
                    "cases": [{k: c.get(k) for k in ("name", "id", "mode", "k")} for c in cases]}
    save(p, S)
    print(f"{campaign}: {len(cases)} seeds -> {batch}")
    print(f"NEXT_BATCH={batch}")
    return EXIT_NEXT


def find_campaign(results):
    b = Path(results).name
    for p in EVO.glob("*/state.json"):
        S = load(p)
        P = S.get("pending") or {}
        if P.get("batch") == b or b in (P.get("parts") or {}):
            return S
    return None


def print_next(S):
    P = S["pending"]
    for b in P.get("parts") or {P["batch"]: None}:
        print(f"NEXT_AWS_BATCH={b}" if b.endswith("_aws") else f"NEXT_BATCH={b}")


def advance(results, run_id, evo=None):
    evo = evo or str(ROOT)
    S = find_campaign(results)
    if S is None:
        print(f"no campaign waits on {results}", file=sys.stderr)
        return EXIT_REFUSED
    P = S["pending"]
    S["runs"].append({"batch": Path(results).name, "run": str(run_id)})
    parts = P.setdefault("parts", {P["batch"]: None})
    parts[Path(results).name] = str(results)
    if any(v is None for v in parts.values()):              # the other half (GitHub or AWS) is still running
        save(camp_dir(S["campaign"]) / "state.json", S)
        print(f"{S['campaign']}: {Path(results).name} in; waiting for " + ", ".join(b for b, v in parts.items() if v is None))
        return EXIT_WAIT
    ingest(S, list(parts.values()), evo)
    update_shares(S)
    if S["gen"] >= S["gens"]:
        S["pending"], S["status"] = None, "done"
        save(camp_dir(S["campaign"]) / "state.json", S)
        print(f"{S['campaign']}: done after {S['gen']} generations")
        return EXIT_DONE
    batch, cases = next_batch(S)
    save(camp_dir(S["campaign"]) / "state.json", S)
    print(f"{S['campaign']}: generation {S['gen']} -> {batch} ({len(cases)} cases)")
    print_next(S)
    return EXIT_NEXT


def screen(rec_p, case_p, out_p):
    """In the job, after the build: skip the CFD when the car's mass alone (with the best car's drag and lift) makes it
    slower than the best by more than the margin. Exit 0: score it; 10: screened out (result.json written)."""
    rec, case = load(rec_p), load(case_p)
    sc = (case or {}).get("screen")
    if not sc or not rec or not rec.get("legal"):
        return 0
    import loop as LP
    T, _ = LP.race_eval(rec, sc["D20"], sc["L20"], str(ROOT))
    if T > sc["T_best"] + sc["margin_s"]:
        save(out_p, {"screened": True, "T_mass_only_s": T, "T_best_s": sc["T_best"], "margin_s": sc["margin_s"],
                     "race_mass_g": rec["mass"]["race_mass_g"]})
        print(f"screened: with the best car's drag and lift its mass alone gives {T:.5f} s > {sc['T_best']:.5f} + margin")
        return 10
    return 0


def status(campaign):
    S = load(camp_dir(campaign) / "state.json")
    print(json.dumps({"gen": S["gen"], "share": S["share"], "noise_ms": round(noise_s(S) * 1e3, 3),
                      "pending": (S.get("pending") or {}).get("batch")}))
    for kind in S["kinds"]:
        top = ranked(S, kind, 1)[:5]
        print(kind, [(i, round(value(S, S["designs"][i])[0], 5), len(S["designs"][i]["frames"])) for i in top])
    return 0


def main(argv):
    opt = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d
    cmd = argv[0] if argv else ""
    if cmd == "init":
        return init(argv[1], tuple(opt("--kinds", "surfaces,levelset").split(",")), int(opt("--seeds", 8)),
                    int(opt("--gens", 12)), int(opt("--jobs", 20)), int(opt("--seed", 20261128)),
                    int(opt("--gens-adjoint-from", 1)), opt("--grad-backend", "github"))
    if cmd == "advance":
        return advance(argv[1], argv[2], opt("--evo"))
    if cmd == "status":
        return status(argv[1])
    if cmd == "screen":
        return screen(argv[1], argv[2], argv[3])
    print(__doc__, file=sys.stderr)
    return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
