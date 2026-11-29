"""Gates G3 and G4 (carhybrid/ARCHITECTURES.md section 1): does the production adjoint converge and predict on
ORGANIC, evolved shapes, and what is their frame noise? Run once AWS is up; nothing in architectures B, C or E is
trusted before G3 passes.

    python carhybrid/org_gates.py prepare [--per-kind 3] [--seed 20261128]
        writes 3 organic seeds per representation (streamline, blobs, cppn) to carhybrid/evolve/org/genomes/ and two
        batches into carhybrid/evolve/batches/: org_adj (AWS: production fine_adjoint of each seed, frame 0) and
        org_noise (GitHub: each seed scored on frames 0-3). Launch: aws/launch.sh org_adj (or carhybrid_cloud.yml) and
        the carhybrid workflow with batch org_noise.
    python carhybrid/org_gates.py prepare --candidates 6
        6 seeds per representation and a build-only batch org_cand (GitHub); then
    python carhybrid/org_gates.py select carhybrid/results/org_cand [--per-kind 3]
        the first 3 LEGAL per representation become org_adj / org_noise (exit 3 if fewer were legal)
    python carhybrid/org_gates.py steps <org_adj results dir> [--h-mm 0.5]
        for every seed whose gradient passed its gates: cars at -h and +h along the metric direction and at h along
        two random directions (same metric, seeded) -> batch org_p1 (GitHub, frames 0 and 1)
    python carhybrid/org_gates.py judge <org_adj results> <org_noise results> <org_p1 results>
        G3: converged on >= 5 of 6 seeds AND along beats against by >= 3 SE (paired, frames 0-1, pooled noise) on
        >= 4 of 6; G4: the pooled frame scatter of org_noise. Writes carhybrid/evolve/org/gates.json.
"""
from __future__ import annotations

import copy, json, sys, zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import genome as GN  # noqa: E402
import loop as LP  # noqa: E402
from evolve import EVO, load, save, rel  # noqa: E402

GENS = ("streamline", "blobs", "cppn")
ORG = EVO / "org"


def _batches(chosen):
    """org_adj (AWS) and org_noise (GitHub) for the chosen (gid, kind) seeds."""
    adj, noise = [], []
    for gid, kind in chosen:
        p = ORG / "genomes" / f"{gid}.json"
        adj.append({"name": f"org_adj_{gid}_g", "type": "evo", "mode": "grad", "kind": kind, "genome": rel(p),
                    "k": 0, "bg_div": 12.889, "id": gid, "runner": "aws",
                    "grid": "24,9,12,9" if kind == "surfaces" else ""})
        noise += [{"name": f"org_noise_{gid}_k{k}", "type": "evo", "mode": "score", "kind": kind, "genome": rel(p),
                   "k": k, "id": gid} for k in range(4)]
    save(EVO / "batches" / "org_adj.json", adj)
    save(EVO / "batches" / "org_noise.json", noise)
    return adj, noise


def select(build_results, per_kind=3):
    """After a build check of the candidates (batch org_cand, GitHub): the first per_kind LEGAL candidates of each
    representation, in their generated order, become the G3 seeds (org_adj, org_noise). Mechanical: no candidate is
    picked by eye; an illegal one would make G3's 'converged on >= 5 of 6' unreachable whatever the adjoint does."""
    st = load(ORG / "state.json") or {}
    cands = st.get("candidates") or [[g, "surfaces" if g.startswith("OS") else "levelset"] for g in st.get("ids", [])]
    legal = {}
    for br in str(build_results).split(","):                  # several build batches: comma-separated
        for d in Path(br).iterdir():
            r = load(d / "rec.json")
            if r is not None:
                legal[d.name.rsplit("_", 1)[-1]] = bool(r.get("legal"))
    chosen = []
    for kind in ("surfaces", "levelset"):
        ok = [g for g, k in cands if k == kind and legal.get(g)]
        chosen += [(g, kind) for g in ok[:per_kind]]
        print(f"{kind}: legal {ok} of {[g for g, k in cands if k == kind]} -> {ok[:per_kind]}")
    adj, noise = _batches(chosen)
    st.update(ids=[g for g, _ in chosen], selected_from=str(build_results))
    save(ORG / "state.json", st)
    print(f"org_adj: {len(adj)} AWS cases; org_noise: {len(noise)} GitHub cases")
    return 0 if len(chosen) == 2 * per_kind else 3


def more(kind, n, seed):
    """n more candidates of one representation (new ids after the existing ones, their own seed): batch org_cand_more."""
    st = load(ORG / "state.json") or {}
    cands = st.get("candidates") or []
    have = [int(g[2:]) for g, k in cands if k == kind]
    rng = np.random.default_rng(seed)
    build = []
    for j in range(max(have, default=-1) + 1, max(have, default=-1) + 1 + n):
        gid = f"O{'S' if kind == 'surfaces' else 'L'}{j}"
        g = GN.seed(kind, GENS[j % len(GENS)], rng, gid=gid)
        p = ORG / "genomes" / f"{gid}.json"
        GN.save(g, p)
        cands.append([gid, kind])
        build.append({"name": f"org_cand_{gid}", "type": "build", "genome": rel(p)})
    save(EVO / "batches" / "org_cand_more.json", build)
    st["candidates"] = cands
    save(ORG / "state.json", st)
    print(f"org_cand_more: {len(build)} build-only GitHub cases ({kind})")
    return 0


def prepare(per_kind=3, seed=20261128, candidates=None):
    """candidates > per_kind: that many seeds per representation are written, with a build-only batch org_cand
    (GitHub); `select` then takes the first per_kind legal ones."""
    rng = np.random.default_rng(seed)
    adj, noise, ids = [], [], []
    if candidates and candidates > per_kind:
        cands, build = [], []
        for kind in ("surfaces", "levelset"):
            for j in range(candidates):
                gid = f"O{'S' if kind == 'surfaces' else 'L'}{j}"
                g = GN.seed(kind, GENS[j % len(GENS)], rng, gid=gid)
                p = ORG / "genomes" / f"{gid}.json"
                GN.save(g, p)
                cands.append([gid, kind])
                build.append({"name": f"org_cand_{gid}", "type": "build", "genome": rel(p)})
        save(EVO / "batches" / "org_cand.json", build)
        save(ORG / "state.json", {"candidates": cands, "seed": seed})
        print(f"org_cand: {len(build)} build-only GitHub cases; then: org_gates.py select carhybrid/results/org_cand")
        return 0
    for kind in ("surfaces", "levelset"):
        for j in range(per_kind):
            gid = f"O{'S' if kind == 'surfaces' else 'L'}{j}"
            g = GN.seed(kind, GENS[j % len(GENS)], rng, gid=gid)
            p = ORG / "genomes" / f"{gid}.json"
            GN.save(g, p)
            ids.append(gid)
            adj.append({"name": f"org_adj_{gid}_g", "type": "evo", "mode": "grad", "kind": kind, "genome": rel(p),
                        "k": 0, "bg_div": 12.889, "id": gid, "runner": "aws",
                        "grid": "24,9,12,9" if kind == "surfaces" else ""})
            noise += [{"name": f"org_noise_{gid}_k{k}", "type": "evo", "mode": "score", "kind": kind, "genome": rel(p),
                       "k": k, "id": gid} for k in range(4)]
    save(EVO / "batches" / "org_adj.json", adj)
    save(EVO / "batches" / "org_noise.json", noise)
    save(ORG / "state.json", {"ids": ids, "seed": seed})
    print(f"org_adj: {len(adj)} AWS cases; org_noise: {len(noise)} GitHub cases")
    return 0


def _step(g, kind, grad_dir, d, a):
    """g's body moved by a * d (d: per mm RMS, in the gradient's numbers)."""
    c = copy.deepcopy(g)
    GN.builder()
    if kind == "surfaces":
        import freeform as fr
        import shape_space as SS
        ff = fr.Freeform.from_dict(g["body"])
        c["body"] = fr.from_unit(ff, a * d, SS.AMP_MM, ff.nu, ff.nv, ff.nw, ff.nv).as_dict()
    else:
        import levelset_body as lsb
        L = lsb.LevelSetBody.from_dict(g["body"])
        C = L.c().ravel().copy()
        C[np.asarray(load(grad_dir / "grad.json")["active"], int)] += a * d
        c["body"] = L.with_coef(C.reshape(L.shape)).as_dict()
    return c


def steps(adj_results, h_mm=0.5):
    S = load(ORG / "state.json")
    R = Path(adj_results)
    cases, made = [], {}
    for gid in S["ids"]:
        D = R / f"org_adj_{gid}_g"
        g = GN.load(D / "genome.json") if (D / "genome.json").exists() else None
        fa, gr = load(D / "fine_adjoint.json") or {}, load(D / "grad.json")
        if g is None or gr is None or fa.get("F3_pass") is False or fa.get("F1_pass") is False:
            made[gid] = {"skipped": "no usable gradient", "gates": {k: fa.get(k) for k in ("F1_pass", "F2_pass", "F3_pass")}}
            continue
        Z = np.load(D / gr["metric_file"])
        M, area = np.asarray(Z["M"], float), float(Z["area_mm2"])
        gv = np.asarray(gr.get("dT_du_s") or gr.get("dT_dc_s"), float)
        dirs = {"along": LP.direction(gv, M, area, np.zeros(len(gv)))}
        rng = np.random.default_rng(zlib.crc32(gid.encode()))     # stable: hash() of a str changes per process
        for k in ("r1", "r2"):
            dirs[k] = LP.direction(rng.standard_normal(len(gv)), M, area, np.zeros(len(gv)))
        GN.save(g, ORG / "genomes" / f"{gid}_base.json")     # the projected seed: the base the steps are paired with
        vars_ = {"base": g, "m": _step(g, g["kind"], D, dirs["along"], h_mm),
                 "p": _step(g, g["kind"], D, dirs["along"], -h_mm),
                 "r1": _step(g, g["kind"], D, dirs["r1"], h_mm), "r2": _step(g, g["kind"], D, dirs["r2"], h_mm)}
        made[gid] = {"predicted_s": {"m": float(gv @ dirs["along"]) * h_mm, "p": -float(gv @ dirs["along"]) * h_mm}}
        for tag, c in vars_.items():
            p = ORG / "genomes" / f"{gid}_{tag}.json"
            GN.save(c, p)
            cases += [{"name": f"org_p1_{gid}_{tag}_k{k}", "type": "evo", "mode": "score", "kind": g["kind"],
                       "genome": rel(p), "k": k, "id": f"{gid}_{tag}", "project": "none" if tag != "base" else ""} for k in (0, 1)]
    save(EVO / "batches" / "org_p1.json", cases)
    S["steps"] = made
    save(ORG / "state.json", S)
    print(f"org_p1: {len(cases)} cases; " + json.dumps(made)[:800])
    return 0


def judge(adj_results, noise_results, p1_results, evo=None):
    evo = evo or str(ROOT)
    S = load(ORG / "state.json")
    T = lambda R, name: LP.frame_score(R, name, evo)[0]
    # G4: the frame scatter of each seed over frames 0-3, pooled
    ss, dof = 0.0, 0
    for gid in S["ids"]:
        v = [t for t in (T(noise_results, f"org_noise_{gid}_k{k}") for k in range(4)) if t is not None]
        if len(v) >= 2:
            ss += float(np.sum((np.asarray(v) - np.mean(v)) ** 2)); dof += len(v) - 1
    sig = float(np.sqrt(ss / dof)) if dof else None
    # G3: convergence and the along / against mark
    conv, marks, dks = 0, {}, {}
    for gid in S["ids"]:
        fa = load(Path(adj_results) / f"org_adj_{gid}_g" / "fine_adjoint.json") or {}
        conv += bool(fa.get("F3_pass")) and bool(fa.get("F1_pass"))
        if "skipped" in (S.get("steps") or {}).get(gid, {"skipped": 1}):
            continue
        get = lambda tag: [T(p1_results, f"org_p1_{gid}_{tag}_k{k}") for k in (0, 1)]
        m, p, r1, r2 = get("m"), get("p"), get("r1"), get("r2")
        if None in m + p:
            marks[gid] = {"incomplete": True}; continue
        dks[gid] = np.asarray(m) - np.asarray(p)
        marks[gid] = {"along_minus_against_ms": float(dks[gid].mean() * 1e3),
                      "beats_random": all(None not in r and np.mean(m) < np.mean(r) for r in (r1, r2)),
                      "predicted_ms": {k: v * 1e3 for k, v in S["steps"][gid]["predicted_s"].items()}}
    # the SE of a seed's along-minus-against: the per-frame scatter of those paired differences, pooled over the seeds
    # (each seed gives 1 dof on its 2 frames), with P1's 0.46 ms as a 6-dof prior
    ss_d = sum(float(np.sum((d - d.mean()) ** 2)) for d in dks.values())
    s_d = float(np.sqrt((6 * LP.NOISE_PRIOR_S ** 2 + ss_d) / (6 + len(dks))))
    for gid, d in dks.items():
        se = s_d / np.sqrt(len(d))
        marks[gid].update(se_ms=se * 1e3, pass_=bool(d.mean() <= -3 * se))
        marks[gid]["pass"] = marks[gid].pop("pass_")
    n_pass = sum(1 for v in marks.values() if v.get("pass"))
    out = {"G4_frame_sigma_ms": None if sig is None else sig * 1e3, "G4_dof": dof, "G3_converged": conv,
           "G3_mark_pass": n_pass, "G3_pass": conv >= 5 and n_pass >= 4, "per_seed": marks}
    save(ORG / "gates.json", out)
    print(json.dumps(out, indent=1))
    return 0


def main(argv):
    opt = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d
    if not argv:
        print(__doc__); return 2
    if argv[0] == "more":
        return more(argv[1], int(opt("--n", 6)), int(opt("--seed", 20261129)))
    if argv[0] == "select":
        return select(argv[1], int(opt("--per-kind", 3)))
    if argv[0] == "prepare" and "--candidates" in argv:
        return prepare(int(opt("--per-kind", 3)), int(opt("--seed", 20261128)), int(opt("--candidates")))
    if argv[0] == "prepare":
        return prepare(int(opt("--per-kind", 3)), int(opt("--seed", 20261128)))
    if argv[0] == "steps":
        return steps(argv[1], float(opt("--h-mm", 0.5)))
    if argv[0] == "judge":
        return judge(argv[1], argv[2], argv[3])
    print(__doc__); return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
