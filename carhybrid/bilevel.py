"""Architecture C (carhybrid/ARCHITECTURES.md): evolution outside, the adjoint trust-region loop inside. Every individual
is refined by its own loop arm (loop.py, K iterations) before it is judged; its value is its race time AFTER refinement
and the refined body is what it passes on (Lamarckian).

    python carhybrid/bilevel.py init <campaign> [--pop 4] [--inner 3] [--gens 4] [--grad-backend aws|github] [--seed S]
    python carhybrid/bilevel.py arm_done <arm>          (the collect step, when loop.py advance stops a bl_* arm)
    python carhybrid/bilevel.py status <campaign>

Surfaces genomes only: a loop arm's numbers are the body's own control grid (24 x 9 x 12 x 9). Level-set cars are not
loop arms yet (docs/DECISIONS.md, OPEN). Each init / generation prints NEXT_BATCH= / NEXT_AWS_BATCH= for every arm's
first stage (the collect step dispatches all of them); exit 0 next, 5 the generation is still running, 3 done.
State: carhybrid/evolve/<campaign>/bilevel.json; genomes in carhybrid/evolve/<campaign>/genomes/.
"""
from __future__ import annotations

import copy, json, sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import genome as GN  # noqa: E402
import loop as LP  # noqa: E402
from evolve import EVO, load, save, rel, GENERATORS  # noqa: E402

GRID = "24,9,12,9"
EXIT_NEXT, EXIT_REFUSED, EXIT_DONE, EXIT_WAIT = 0, 2, 3, 5


def state_path(c):
    return EVO / c / "bilevel.json"


def start_arms(S, gids):
    """One loop arm per individual (its projected genome), started; prints the arms' first batches."""
    out = []
    for gid in gids:
        r = S["ind"][gid]
        arm = f"bl_{S['campaign']}_{gid}"
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()):     # its NEXT_BATCH line is re-printed typed (print_first)
            code = LP.init(f"genome:{r['genome']}", GRID, arm=arm, grad_backend=S["grad_backend"], max_iter=S["inner"])
        r["arm"], r["status"] = arm, ("running" if code in (LP.EXIT_NEXT, LP.EXIT_AWS) else "failed")
        out.append(arm)
    return out


def new_individual(S, g, rng, project=True):
    S["n"] = S.get("n", 0) + 1
    gid = f"B{S['n']:04d}"
    g["id"] = gid
    if project:
        g, info = GN.project(g)
    p = EVO / S["campaign"] / "genomes" / f"{gid}.json"
    GN.save(g, p)
    S["ind"][gid] = {"id": gid, "gen": S["gen"], "op": g.get("op"), "parents": g.get("parents", []), "genome": rel(p),
                     "status": "pending"}
    return gid


def arm_value(arm):
    """(mean race time at the arm's final numbers, frames, refined genome) of a stopped arm."""
    A = load(LP.arm_path(arm))
    m = A["meas"].get(LP.xkey(A, LP.xvec(A)), {})
    T = [v["T"] for v in m.values()]
    return (float(np.mean(T)) if T else None), len(T), A


def refined_genome(r, A):
    """Lamarckian: the genome's body moved by the arm's final numbers (make_car's own map: from_unit on its grid)."""
    GN.builder()
    import freeform as fr
    import shape_space as SS
    g = GN.load(ROOT / r["genome"])
    if any(A["u"]):
        ff = fr.Freeform.from_dict(g["body"])
        g["body"] = fr.from_unit(ff, np.asarray(A["u"], float), SS.AMP_MM, ff.nu, ff.nv, ff.nw, ff.nv).as_dict()
    return g


def init(campaign, pop=4, inner=3, gens=4, grad_backend="aws", seed=20261128):
    if state_path(campaign).exists():
        print(f"campaign {campaign} exists", file=sys.stderr)
        return EXIT_REFUSED
    S = {"campaign": campaign, "pop": pop, "inner": inner, "gens": gens, "grad_backend": grad_backend, "seed": seed,
         "gen": 0, "ind": {}}
    rng = np.random.default_rng(seed)
    gids = [new_individual(S, GN.seed("surfaces", GENERATORS[j % len(GENERATORS)], rng), rng) for j in range(pop)]
    arms = start_arms(S, gids)
    save(state_path(campaign), S)
    for a in arms:
        print_first(a)
    return EXIT_NEXT


def print_first(arm):
    A = load(LP.arm_path(arm))
    if A.get("pending"):
        print(f"NEXT_AWS_BATCH={A['pending']}" if A.get("next_is_aws") else f"NEXT_BATCH={A['pending']}")


def arm_done(arm):
    for p in sorted(EVO.glob("*/bilevel.json")):
        S = load(p)
        hit = [g for g, r in S["ind"].items() if r.get("arm") == arm]
        if hit:
            break
    else:
        print(f"no bilevel campaign has arm {arm}", file=sys.stderr)
        return EXIT_REFUSED
    r = S["ind"][hit[0]]
    T, n, A = arm_value(arm)
    r.update(status="done", T=T, frames=n, stop=A.get("stop_reason"), accepted=len(A.get("accepted", [])))
    if T is not None:                                         # the refined car is the individual (Lamarckian)
        g = refined_genome(r, A)
        GN.save(g, ROOT / r["genome"])
    live = [g for g, q in S["ind"].items() if q["gen"] == S["gen"] and q["status"] == "running"]
    if live:
        save(p, S)
        print(f"{S['campaign']}: {arm} done (T {T}); waiting for {len(live)} arms")
        return EXIT_WAIT
    if S["gen"] + 1 >= S["gens"]:
        S["status"] = "done"
        save(p, S)
        print(f"{S['campaign']}: done")
        return EXIT_DONE
    # next generation: the best half survive (already refined), children of them fill the population
    rng = np.random.default_rng([S["seed"], S["gen"] + 1])
    S["gen"] += 1
    valued = sorted((q["T"], g) for g, q in S["ind"].items() if q.get("T") is not None)
    elite = [g for _, g in valued[:max(1, S["pop"] // 2)]]
    kids = []
    while len(kids) < S["pop"] - len(elite) and elite:
        a = GN.load(ROOT / S["ind"][rng.choice(elite)]["genome"])
        if len(elite) > 1 and rng.random() < 0.4:
            c = GN.crossover(a, GN.load(ROOT / S["ind"][rng.choice(elite)]["genome"]), rng)
        else:
            c = GN.mutate(a, rng, strength=1.5)               # large moves: the inner loop does the fine work
        c["id"] = None
        kids.append(new_individual(S, c, rng))
    S.setdefault("elite_history", []).append({g: S["ind"][g]["T"] for g in elite})
    arms = start_arms(S, kids)
    save(p, S)
    print(f"{S['campaign']}: generation {S['gen']}: {len(kids)} new arms")
    for a_ in arms:
        print_first(a_)
    return EXIT_NEXT


def status(campaign):
    S = load(state_path(campaign))
    for g, r in sorted(S["ind"].items()):
        print(json.dumps({k: r.get(k) for k in ("id", "gen", "status", "T", "frames", "accepted", "stop", "op")}))
    return 0


def main(argv):
    opt = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d
    cmd = argv[0] if argv else ""
    if cmd == "init":
        return init(argv[1], int(opt("--pop", 4)), int(opt("--inner", 3)), int(opt("--gens", 4)),
                    opt("--grad-backend", "aws"), int(opt("--seed", 20261128)))
    if cmd == "arm_done":
        return arm_done(argv[1])
    if cmd == "status":
        return status(argv[1])
    print(__doc__, file=sys.stderr)
    return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
