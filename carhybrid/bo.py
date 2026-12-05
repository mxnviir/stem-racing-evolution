"""P3: the stage-1 layout search (Bayesian: Gaussian process + expected improvement over the 12 layout numbers) on
OpenFOAM (carhybrid/DESIGN.md P3; carhybrid/BO.md).

The search (rewritten 2026-11-28 after the owner's audit; carhybrid/bo_model.py): Sobol for the first `initial` cars
asked, then a DECOMPOSED model - GPs on whole-car drag and lift (with a noise term), on the car's own mass without
lead (exact), on the probability of a usable car, and on the race model's layout residual - pushed through the race
model's partials with the exact lead/mass kink; MAP hyper-parameters under a length-scale prior; Monte-Carlo expected
improvement on the latent predictions against the best posterior mean of a timed car; candidates over every legal
layout plus neighbourhoods of the best five, a local hill-climb, the kriging believer for the batch. Only the data come from a different place: each
car is built by carhybrid/make_car.py (the patched builder, the stage-1 car's organic free-form body, u = 0) and
timed by the audit protocol (fresh wall-resolved production mesh, 1000 iterations, frame k) on the GitHub workflow;
its race time is the evolution race model at the car's own mass and layout, with that frame's drag and lift
(carhybrid/loop.py frame_score), so search and loop use one race time.

    python carhybrid/bo.py init [--budget 48] [--batch 8] [--initial 16] [--seed 1]
    python carhybrid/bo.py advance <results folder> <run id> [--evo <builder checkout>]   (0 next, 3 done / halted,
                                    2 refused)
    python carhybrid/bo.py resume [--retry-failed]   (after a halt: the next batch; --retry-failed asks the cars the
                                    engine failed on again, same numbers, new ids)
    python carhybrid/bo.py status
    python carhybrid/bo.py layouts <out.json> [--top 4]   (the confirm stage's best layouts, by their mean over its
                                    frames: the input of evolve.py init --layouts, placements BO-1 / BO-2, ARCHITECTURES §4b)

State: carhybrid/bo/state.json (config, the batches, what is pending), carhybrid/bo/designs.jsonl (one row per car:
id, genes, batch, frame, legal, why, drag/lift, race time). Batches: bo_<n> ("search", one frame per car: frame =
car number mod 4, so the GP's noise term sees the frame-to-frame scatter) and, once the budget is spent, bo_confirm
(the three fastest layouts on frames 0-3, P3's mark). Each advance writes the next batch into carhybrid/request.json
and sets "launch"; the workflow's collect hook dispatches it (as for loop batches).

Failures (2026-12-05, bo_1 on claude/geo-run-bo: 0 of 12 cars usable, and the search went on to bo_2): every car is
classified (row "outcome"): "timed"; "rule" (built and refereed illegal: design data, P(usable) learns it); "engine"
(the builder crashed or refused the car, its CFD solid or adapt failed); "score" (legal, but the CFD score failed);
"lost" (no build record: the job died, or the record is not this car's). Engine, score and lost failures are bugs or
infrastructure, not facts about the layout: the model never sees them and they do not count against the budget. A
search batch with no timed car, or with engine failures in half its cars or more, HALTS the campaign (status "halted",
exit 3, an ::error:: line naming the failures and the referee rules most cars failed): fix the engine, then
`bo.py resume`.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE / "bo"
REQ = HERE / "request.json"
EXIT_OK, EXIT_REFUSED, EXIT_DONE = 0, 2, 3
ENGINE_OUTCOMES = ("engine", "score", "lost")      # not design data (module docstring)
HALT_ENGINE_SHARE = 0.5                            # a batch with this share of engine failures or more halts
CONFIRM_TOP, CONFIRM_FRAMES = 3, (0, 1, 2, 3)
# re-run alongside the best layouts in the confirm stage, paired by frame (P3's mark: does the search's best beat the
# layout P2 starts from by >= 3 SE): L0039 (P2's start, named_layouts.json) and the team car
CONFIRM_REFS = (("REF_L0039", "L0039"), ("REF_team", "team"))


def load(p, default=None):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else default


def save(p, d):
    p = Path(p); p.parent.mkdir(parents=True, exist_ok=True)
    t = p.with_suffix(".tmp"); t.write_text(json.dumps(d, indent=1, default=float) + "\n"); t.replace(p)


def rows(root=None):
    p = Path(root or ROOT) / "designs.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def append_rows(new, root=None):
    p = Path(root or ROOT) / "designs.jsonl"; p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        for r in new:
            f.write(json.dumps(r, default=float) + "\n")


# ------------------------------------------------------------------ the evolution search, fed with OpenFOAM data
def evo_modules(evo):
    """(layout_genes, race) from the builder (vendored: the repo root)."""
    sys.path.insert(0, str(HERE))
    from grad import evo_import
    evo_import(evo)
    import layout_genes as LG
    import race as SL
    return LG, SL


# ------------------------------------------------------------------ batches
def search_cases(st, genes_list):
    cases, ids = [], []
    for x in genes_list:
        cid = f"B{st['n_cars']:03d}"
        k = st["n_cars"] % 4
        st["n_cars"] += 1
        ids.append({"id": cid, "genes": [round(float(v), 6) for v in x], "k": k})
        cases.append({"name": f"bo_{cid}_k{k}", "type": "score", "layout": json.dumps([round(float(v), 6) for v in x]),
                      "k": k})
    return cases, ids


def write_batch(st, name, cases, meta):
    R = load(REQ, {}) or {}
    R.setdefault("batches", {})[name] = cases
    R["launch"] = name
    R.setdefault("_bo_note", "P3 (carhybrid/bo.py, carhybrid/BO.md): batches bo_<n> and bo_confirm are written by "
                             "bo.py advance; its state is carhybrid/bo/state.json and designs.jsonl")
    save(REQ, R)
    st["pending"] = {"batch": name, **meta}
    st.setdefault("batches", []).append({"batch": name, **{k: v for k, v in meta.items() if k != "cars"},
                                         "n": len(cases)})


MIN_FIT = 8               # timed cars before the model is trusted (else Sobol continues, and says why)


def car_mass_fields(rec):
    m = (rec or {}).get("mass") or {}
    return {"car_g": m.get("car_g"), "lead_g": m.get("lead_g"), "lead_cap_g": m.get("lead_cap_g"),
            "com_x_car_mm": m.get("com_x_car_mm"), "com_z_mm": m.get("com_z_mm")}


def classify(rec, res=None, genes=None):
    """(outcome, why) of one car of a search batch from its build record and score (module docstring)."""
    if rec is None:
        return "lost", "no build record (job failed before the build finished)"
    if genes is not None and rec.get("genes") is not None and \
            np.max(np.abs(np.clip(np.asarray(genes, float), 0, 1) - np.asarray(rec["genes"], float))) > 1e-5:
        return "lost", "stale build record: its genes are not this car's (DECISIONS R7)"
    failed = [str(f) for f in (rec.get("failed") or [])]
    if not rec.get("legal") or failed:
        engine = [f for f in failed if f.startswith(("adapt.py failed", "CFD car is not one closed solid"))]
        if not failed or engine:                             # no referee verdict: the build itself failed
            return "engine", "; ".join(engine or [str(rec.get("why") or rec.get("cfd_error") or "build failed")])[:300]
        return "rule", "; ".join(failed)[:300]
    if "cfd" not in rec:
        return "engine", f"legal, but no CFD solid: {str(rec.get('cfd_error'))[:250]}"
    if res is None or res.get("error") or res.get("drag_mN") is None:
        return "score", ("no score result" if res is None else f"score failed: {str(res.get('error'))[:250]}")
    return "timed", None


def row_outcome(r):
    """A row's outcome; rows written before the field existed are classified from what they recorded."""
    if r.get("outcome"):
        return r["outcome"]
    if r.get("T") is not None:
        return "timed"
    why = str(r.get("why") or "")
    if r.get("legal") is None or why.startswith("no build record"):
        return "lost"
    if why.startswith("build failed") or "refused" in why or "adapt.py failed" in why or "not one closed solid" in why:
        return "engine"
    if r.get("legal"):
        return "score"
    return "rule"


def lead_corrected(rec):
    """A record whose lead was placed at the container's mid-depth, 34 mm behind the pocket front (before 2026-11-29,
    DECISIONS V10 / R12): its race mass's COM moved to where the lead really sits (filled from the floor, 35 mm)."""
    m = rec.get("mass") or {}
    it = (m.get("items") or {}).get("lead")
    if not it or not it[0] or abs(float(it[2]) - (24.0 - 6.35 / 2)) > 1e-6 or m.get("com_z_mm") is None:
        return rec
    sys.path.insert(0, str(HERE.parent / "car" / "body"))
    import ballast
    z_new = 24.0 + ballast.lead_fill_mm(min(float(it[0]), float(m.get("lead_cap_g") or 1e9)))[0]
    rec = json.loads(json.dumps(rec))
    rec["mass"]["com_z_mm"] = float(m["com_z_mm"]) + float(it[0]) * (z_new - float(it[2])) / float(m["race_mass_g"])
    rec["mass"]["items"]["lead"] = [it[0], it[1] + 1.0, z_new]
    rec["mass"]["lead_corrected"] = True
    return rec


def model_rows(evo):
    """designs.jsonl rows in the model's terms: D20_N / L20_N (whole car, N) from drag_mN / lift_mN; car_g (the car
    without lead or cartridge) from the row, else from the car's committed rec.json, else from the race mass when it
    was above the floor (a race mass AT the floor only says car_g <= 48.2: such a row stays out of the mass model)."""
    import bo_model as BM
    out = []
    for r in rows():
        r = dict(r)
        r["outcome"] = row_outcome(r)
        r["engine_failure"] = r["outcome"] in ENGINE_OUTCOMES   # bo_model leaves these out of every GP
        if r.get("drag_mN") is not None:
            r["D20_N"], r["L20_N"] = 2 * r["drag_mN"] / 1e3, 2 * (r.get("lift_mN") or 0.0) / 1e3
        if r.get("car_g") is None and r.get("batch") and r.get("legal"):   # older rows: the exact mass from rec.json
            recp = HERE / "results" / r["batch"] / f"bo_{r['id']}_k{r['k']}" / "rec.json"
            if recp.exists():
                r.update({k: v for k, v in car_mass_fields(json.loads(recp.read_text())).items() if v is not None})
        if r.get("car_g") is None and r.get("mass_g") is not None and r["mass_g"] > BM.FLOOR_G + BM.CART_G + 1e-6:
            r["car_g"] = r["mass_g"] - BM.CART_G             # above the floor the race mass gives it exactly
        # T from the CURRENT race model (the car's own record, its measured D20 / L20): a stored T is from the model
        # of its day (the rows before the COM-to-thrust factor, R12, were 0.002-0.025 s off, and not uniformly, so the
        # change was fitted as a layout effect; audit 2026-11-29)
        if r.get("T") is not None and r.get("D20_N") is not None and r.get("batch"):
            recp = HERE / "results" / r["batch"] / f"bo_{r['id']}_k{r['k']}" / "rec.json"
            if recp.exists():
                try:
                    import grad as G
                    _, SL, _ = G.evo_import(evo)
                    rc = lead_corrected(json.loads(recp.read_text()))
                    r["T_stored"], r["T"] = r["T"], G.race_fn(SL, rc)(r["D20_N"], r["L20_N"])
                    r["com_z_mm"] = rc["mass"]["com_z_mm"]
                except Exception as e:                       # noqa: BLE001  keep the stored T, say why
                    r["T_recompute_error"] = repr(e)[-200:]
        out.append(r)
    return out


def race_partials(evo, mrows):
    """The race model's partials at the best timed car (its own rec.json, as committed by the workflow)."""
    sys.path.insert(0, str(HERE))
    import grad as G
    _, SL, _ = G.evo_import(evo)
    timed = sorted((r for r in mrows if r.get("T") is not None and r.get("D20_N") is not None), key=lambda r: r["T"])
    for r in timed:
        recp = HERE / "results" / r["batch"] / f"bo_{r['id']}_k{r['k']}" / "rec.json"
        if recp.exists():
            rec = lead_corrected(json.loads(recp.read_text()))
            break
    else:
        raise RuntimeError("no rec.json of a timed car under carhybrid/results: the race model's partials need one")
    RT = G.race_fn(SL, rec)
    D, L, h = r["D20_N"], r["L20_N"], 1e-3
    import com_grad as CG                                     # the COM's height (R12; owner 2026-11-29: wired in)
    _t, _m, dTz = CG.partials(SL, rec, D, L)
    return {"ref": r["id"], "T_ref": RT(D, L), "D_ref": D, "L_ref": L, "m_ref": rec["mass"]["race_mass_g"],
            "aD": (RT(D + h, L) - RT(D - h, L)) / (2 * h), "aL": (RT(D, L + h) - RT(D, L - h)) / (2 * h),
            "am": (RT(D, L, 0.05) - RT(D, L, -0.05)) / 0.1,
            "az": dTz, "z_ref": float(rec["mass"]["com_z_mm"])}


def base_candidates(LG, rng, per=3):
    """Every legal (W, rear, halo_rear) on the 1 mm grid x `per` random draws of the other numbers."""
    iW, iR, iH = (LG.NAMES.index(k) for k in ("W", "rear", "halo_rear"))
    L = np.array(LG.legal_layouts(1.0))
    X = rng.random((len(L) * per, LG.DIM))
    Lr = np.repeat(L, per, axis=0)
    X[:, iW] = (Lr[:, 0] - LG.LO[iW]) / (LG.HI[iW] - LG.LO[iW])
    X[:, iR] = (Lr[:, 1] - LG.LO[iR]) / np.maximum(np.minimum(LG.HI[iR], LG.BLOCK_MM - 16.0 - Lr[:, 0]) - LG.LO[iR], 1e-9)
    lo = np.maximum(Lr[:, 1] + 50.0, 102.0); hi = Lr[:, 0] + Lr[:, 1]
    X[:, iH] = np.clip((Lr[:, 2] - lo - 0.5) / np.maximum(hi - lo - 0.5, 1e-9), 0, 1)
    return X


def ask_next(st, evo, n):
    """Sobol for the first `initial` cars ASKED (a car that fails to build does not buy another Sobol batch: the
    model uses failures too); then the decomposed model (carhybrid/bo_model.py)."""
    from scipy.stats import qmc
    LG, SL = evo_modules(evo)
    mrows = model_rows(evo)
    timed = [r for r in mrows if r.get("T") is not None and r.get("D20_N") is not None]
    if st["sobol_used"] < st["initial"] or len(timed) < MIN_FIT:
        k = n if st["sobol_used"] >= st["initial"] else min(n, st["initial"] - st["sobol_used"])
        S = qmc.Sobol(LG.DIM, seed=st["seed"]).random(128)[st["sobol_used"]:st["sobol_used"] + k]
        st["sobol_used"] += k
        import bo_model as BM
        S = BM.snap(S, LG.NAMES, SL.SWITCHES)
        why = "the Sobol start" if st["sobol_used"] <= st["initial"] else f"only {len(timed)} timed cars (< {MIN_FIT})"
        return list(S), {"mode": "sobol", "why": why}
    import bo_model as BM
    part = race_partials(evo, mrows)
    M = BM.Model(mrows, part, seed=st["seed"] + st["n_batches"])
    rng = np.random.default_rng(st["seed"] + 1000 * st["n_batches"])
    picks, info = BM.propose(M, base_candidates(LG, rng), LG.NAMES, SL.SWITCHES, n, seed=st["seed"] + st["n_batches"])
    return picks, {"mode": "model", "partials": part, "picks": info, "n_fit": len(timed),
                   "noise_D_mN": round(M.gD.noise_sd() * 1e3, 3), "model_best_T": round(M.best(), 5),
                   "length_scales_D": {k: round(float(v), 2) for k, v in zip(LG.NAMES, M.gD.ls)}}


# ------------------------------------------------------------------ commands
def init(budget=48, batch=8, initial=16, seed=1, evo=None, force=False):
    evo = evo or str(Path(__file__).resolve().parents[1])   # the builder is vendored: the repo root
    if load(ROOT / "state.json") and not force:
        print("bo: already initialised (carhybrid/bo/state.json); --force starts again", file=sys.stderr)
        return EXIT_REFUSED
    if force and (ROOT / "designs.jsonl").exists():
        (ROOT / "designs.jsonl").unlink()
    st = {"budget": budget, "batch": batch, "initial": initial, "seed": seed, "sobol_used": 0, "n_cars": 0,
          "n_batches": 0, "status": "search", "runs": []}
    picks, info = ask_next(st, evo, initial)              # the first batch: the whole Sobol start at once
    st["n_batches"] = 1
    cases, ids = search_cases(st, picks)
    write_batch(st, "bo_1", cases, {"kind": "search", "mode": info.get("mode"), "cars": ids})
    save(ROOT / "state.json", st)
    print(f"bo: init, batch bo_1 ({len(cases)} cars, {info.get('mode')})")
    return EXIT_OK


def frame_T(results, name, evo):
    """(T s, block SE s, info) for one scored car: loop.frame_score (the race model at the car's own mass)."""
    import loop
    return loop.frame_score(results, name, evo)


def resources(results, name):
    """Wall time and peak memory of one case's build and score (carhybrid/memcap.sh; rec.json's build_s)."""
    D = Path(results) / name
    rb, rs, res = load(D / "resources_build.json") or {}, load(D / "resources_score.json") or {}, load(D / "result.json") or {}
    return {"build_s": (load(D / "rec.json") or {}).get("build_s"), "build_peak_GB": rb.get("peak_GB"),
            "build_oom_kill": rb.get("oom_kill"), "score_s": res.get("wall_s"), "score_peak_GB": rs.get("peak_GB")}


def ingest_search(st, results, run_id, evo):
    P = st["pending"]
    new = []
    for c in P["cars"]:
        name = f"bo_{c['id']}_k{c['k']}"
        rec = load(Path(results) / name / "rec.json")
        res = load(Path(results) / name / "result.json")
        row = {"id": c["id"], "genes": c["genes"], "batch": P["batch"], "k": c["k"], "run": str(run_id)}
        outcome, why = classify(rec, res, c["genes"])
        if outcome in ("lost",):
            row.update(legal=None, why=why)
            rec = None
        elif outcome in ("engine", "rule"):
            row.update(legal=False, why=why,
                       decoded={k: rec.get("decoded", {}).get(k) for k in ("W", "rear", "halo_rear", "x_front")})
        else:
            row.update(legal=True, decoded={k: rec.get("decoded", {}).get(k) for k in ("W", "rear", "halo_rear", "x_front")},
                       mass_g=(rec.get("mass") or {}).get("race_mass_g"), **car_mass_fields(rec))
            T, se, info = frame_T(results, name, evo) if outcome == "timed" else (None, None, {"why": why})
            if T is None:
                outcome = "score"
                row.update(T=None, why=info.get("why") or why)
            else:
                row.update(T=float(T), T_se=float(se), drag_mN=info.get("drag_mN"), lift_mN=info.get("lift_mN"),
                           drag_se_mN=info.get("se_mN"))
        row["outcome"] = outcome
        row["resources"] = resources(results, name)
        new.append(row)
    append_rows(new)
    return new


def batch_failures(new):
    """The failure summary of one search batch, and whether it halts the campaign (module docstring)."""
    n = len(new)
    by = {}
    for r in new:
        by.setdefault(r["outcome"], []).append(r["id"])
    timed, engine = len(by.get("timed", [])), sum(len(by.get(o, [])) for o in ENGINE_OUTCOMES)
    rules = {}
    for r in new:
        if r["outcome"] == "rule":
            for f in str(r.get("why") or "").split("; "):
                rules[f] = rules.get(f, 0) + 1
    n_rule = len(by.get("rule", []))
    common = {f: k for f, k in sorted(rules.items(), key=lambda kv: -kv[1]) if n_rule and k >= 0.75 * n_rule}
    halt = []
    if n >= 2 and timed == 0:
        halt.append(f"no car of the batch was timed")
    if n and engine >= HALT_ENGINE_SHARE * n:
        halt.append(f"engine / score / lost failures in {engine} of {n} cars")
    return {"n": n, "timed": timed, "engine_failures": engine, "by_outcome": by, "common_rules": common,
            "halt": halt}


def ingest_confirm(st, results, run_id, evo):
    out = {}
    for lay in st["pending"]["layouts"]:
        Ts, miss = {}, {}
        for k in CONFIRM_FRAMES:
            name = f"bo_confirm_{lay['id']}_k{k}"
            T, se, info = frame_T(results, name, evo)
            if T is not None:
                Ts[k] = {"T": float(T), "se": float(se), "drag_mN": info.get("drag_mN"), "lift_mN": info.get("lift_mN"),
                         **resources(results, name)}
            else:
                miss[k] = "{}: {}".format(*classify(load(Path(results) / name / "rec.json"),
                                                    load(Path(results) / name / "result.json")))[:200]
        out[lay["id"]] = {"genes": lay["genes"], "frames": Ts, "missing": miss,
                          "T_mean": float(np.mean([v["T"] for v in Ts.values()])) if Ts else None}
    # P3's mark: the search's best (lowest mean over the frames it has) against each reference, paired by frame
    best = min((k for k in out if not k.startswith("REF_") and out[k]["T_mean"] is not None),
               key=lambda k: out[k]["T_mean"], default=None)
    marks = {}
    for ref in (k for k in out if k.startswith("REF_")):
        if best is None:
            break
        ks = sorted(set(out[best]["frames"]) & set(out[ref]["frames"]))
        if len(ks) >= 2:
            d = np.array([out[best]["frames"][k]["T"] - out[ref]["frames"][k]["T"] for k in ks])
            se = float(d.std(ddof=1) / np.sqrt(len(d)))
            marks[f"{best}-{ref}"] = {"mean_ms": float(d.mean() * 1e3), "se_ms": se * 1e3, "frames": ks,
                                      "beats_by_3SE": bool(d.mean() <= -3 * se)}
    st["confirm"] = {"run": str(run_id), "layouts": out, "best": best, "marks": marks}
    return out


def confirm_cases(st, evo=None):
    """The CONFIRM_TOP best cars by the model's posterior mean race time at their genes (de-noised: a single lucky
    frame does not pick a finalist); without a model, by the mean of each car's frames."""
    evo = evo or str(Path(__file__).resolve().parents[1])   # the builder is vendored: the repo root
    mrows = model_rows(evo)
    byid = {}
    for r in mrows:
        if r.get("T") is not None:
            byid.setdefault(r["id"], []).append(r)
    cars = [dict(v[0], T=float(np.mean([q["T"] for q in v]))) for v in byid.values()]
    try:
        import bo_model as BM
        M = BM.Model(mrows, race_partials(evo, mrows))
        mt = M.mean_T(np.array([c["genes"] for c in cars], float))
        for c, m in zip(cars, mt):
            c["T_model"] = float(m)
        key = "T_model"
    except Exception as e:                                   # noqa: BLE001  too little data for a model
        print(f"bo: confirm ranks by the frames' mean ({e!r})", file=sys.stderr)
        key = "T"
    top = sorted(cars, key=lambda r: r[key])[:CONFIRM_TOP]
    lays = [{"id": r["id"], "layout": json.dumps(r["genes"]), "genes": r["genes"], "T_search": r["T"]} for r in top]
    lays += [{"id": rid, "layout": lay, "genes": None, "T_search": None} for rid, lay in CONFIRM_REFS]
    cases = [{"name": f"bo_confirm_{L['id']}_k{k}", "type": "score", "layout": L["layout"], "k": k}
             for L in lays for k in CONFIRM_FRAMES]
    return cases, lays


def advance(results, run_id, evo=None):
    evo = evo or str(Path(__file__).resolve().parents[1])   # the builder is vendored: the repo root
    st = load(ROOT / "state.json")
    if not st or not st.get("pending"):
        print("bo: nothing pending", file=sys.stderr)
        return EXIT_REFUSED
    P = st["pending"]
    if Path(results).name != P["batch"]:
        print(f"bo: results {Path(results).name} are not the pending batch {P['batch']}", file=sys.stderr)
        return EXIT_REFUSED
    st["runs"].append({"batch": P["batch"], "run": str(run_id)})
    if P["kind"] == "confirm":
        out = ingest_confirm(st, results, run_id, evo)
        st["pending"], st["status"] = None, "done"
        save(ROOT / "state.json", st)
        print("bo: confirm ingested: " + ", ".join(f"{k} {v['T_mean']}" for k, v in out.items()))
        for k, v in out.items():
            for f, why in v["missing"].items():
                print(f"  {k} frame {f} not timed: {why}")
        print("bo: marks " + json.dumps(st["confirm"]["marks"]))
        return EXIT_DONE
    new = ingest_search(st, results, run_id, evo)
    timed = [r for r in rows() if r.get("T") is not None]
    F = batch_failures(new)
    print(f"bo: {P['batch']}: {F['timed']} timed, {len(F['by_outcome'].get('rule', []))} illegal (referee), "
          f"{F['engine_failures']} engine / score / lost failures, {len(new)} cars; {len(timed)} timed in all")
    for o in ("rule", "engine", "score", "lost"):
        for r in new:
            if r["outcome"] == o:
                print(f"  {r['id']} {o}: {str(r.get('why'))[:200]}")
    st.setdefault("failures", []).append({"batch": P["batch"], **{k: F[k] for k in ("timed", "engine_failures",
                                                                                   "common_rules", "halt")}})
    st["engine_failures"] = st.get("engine_failures", 0) + F["engine_failures"]
    if st.get("paused"):                # owner, 2026-11-28: the search waits for the newer car; keep the data, ask nothing
        st["pending"], st["status"] = None, "paused"
        save(ROOT / "state.json", st)
        print(f"bo: paused ({st['paused']}); {P['batch']} ingested, no next batch")
        return EXIT_DONE
    if F["halt"]:
        st["pending"], st["status"] = None, "halted"
        st["halted"] = {"batch": P["batch"], "run": str(run_id), "why": F["halt"], "common_rules": F["common_rules"],
                        "retry": [{"genes": r["genes"]} for r in new if r["outcome"] in ENGINE_OUTCOMES]}
        save(ROOT / "state.json", st)
        rules = ", ".join(f"{f} ({k})" for f, k in F["common_rules"].items())
        print(f"::error::bo: HALTED after {P['batch']} (run {run_id}): {'; '.join(F['halt'])}"
              + (f"; referee rules most illegal cars failed: {rules}" if rules else "")
              + ". Nothing dispatched; fix the engine / referee, then python carhybrid/bo.py resume [--retry-failed]")
        return EXIT_DONE
    return next_search(st, evo)


def spent(st):
    """Cars counted against the budget: every car asked but those the engine failed on (not design data)."""
    return st["n_cars"] - st.get("engine_failures", 0)


def next_search(st, evo, retry=()):
    """Write the next batch: bo_confirm once the budget is spent, else the next search batch (`retry`: gene vectors
    asked again first)."""
    if spent(st) >= st["budget"]:
        cases, lays = confirm_cases(st, evo)
        write_batch(st, "bo_confirm", cases, {"kind": "confirm", "layouts": lays})
        st["status"] = "confirm"
        save(ROOT / "state.json", st)
        print(f"bo: budget spent ({spent(st)} cars): bo_confirm, {len(lays)} layouts x {len(CONFIRM_FRAMES)} frames")
        return EXIT_OK
    n = min(st["batch"], st["budget"] - spent(st))
    retry = [list(g) for g in retry][:n]
    picks, info = ask_next(st, evo, n - len(retry)) if n > len(retry) else ([], {"mode": "retry"})
    st["n_batches"] += 1
    name = f"bo_{st['n_batches']}"
    cases, ids = search_cases(st, retry + list(picks))
    meta = {"kind": "search", "mode": info.get("mode"), "cars": ids, "retried": len(retry)}
    for k in ("why", "partials", "picks", "n_fit", "noise_D_mN", "model_best_T", "length_scales_D"):
        if k in info:
            meta[k] = info[k]
    st["status"] = "search"
    write_batch(st, name, cases, meta)
    save(ROOT / "state.json", st)
    print(f"bo: next {name} ({len(cases)} cars, {info.get('mode')}"
          + (f", {len(retry)} retried" if retry else "")
          + (f", model best {info['model_best_T']:.4f} s, noise {info.get('noise_D_mN')} mN of D20" if "model_best_T" in info else "") + ")")
    return EXIT_OK


def resume(evo=None, retry_failed=False):
    """After a halt: the next batch (with --retry-failed, the halted batch's engine failures first)."""
    evo = evo or str(Path(__file__).resolve().parents[1])
    st = load(ROOT / "state.json")
    if not st or st.get("status") != "halted":
        print(f"bo: not halted ({(st or {}).get('status')})", file=sys.stderr)
        return EXIT_REFUSED
    retry = [r["genes"] for r in (st["halted"].get("retry") or [])] if retry_failed else []
    st.setdefault("resumed", []).append({"after": st["halted"]["batch"], "retried": len(retry)})
    st["halted"] = None
    return next_search(st, evo, retry)


def status():
    st = load(ROOT / "state.json")
    if not st:
        print("bo: not initialised"); return EXIT_OK
    R = rows()
    timed = sorted((r for r in R if r.get("T") is not None), key=lambda r: r["T"])
    out = {}
    for r in R:
        o = row_outcome(r)
        out[o] = out.get(o, 0) + 1
    print(f"bo: {st['status']}; {st['n_cars']} cars asked ({spent(st)}/{st['budget']} of the budget), {len(R)} back, "
          f"{len(timed)} timed, outcomes {out}; pending {(st.get('pending') or {}).get('batch')}")
    if st.get("status") == "halted":
        print(f"bo: halted after {st['halted']['batch']}: {'; '.join(st['halted']['why'])}")
    for r in timed[:5]:
        print(f"  {r['id']} T {r['T']:.5f} s (k{r['k']}), drag {r.get('drag_mN')} mN, layout {r.get('decoded')}")
    return EXIT_OK


def export_layouts(out_p, top=4):
    """The confirm stage's best layouts (not the references), fastest mean first, as a list of gene vectors."""
    st = load(ROOT / "state.json") or {}
    lays = (st.get("confirm") or {}).get("layouts") or {}
    ok = sorted(((v["T_mean"], v["genes"]) for k, v in lays.items()
                 if not k.startswith("REF_") and v.get("genes") and v.get("T_mean") is not None), key=lambda t: t[0])
    if not ok:
        print("bo: no confirmed layouts yet (run the search and its confirm stage first)", file=sys.stderr)
        return EXIT_REFUSED
    Path(out_p).write_text(json.dumps([g for _, g in ok[:top]], indent=1) + "\n")
    print(f"bo: {min(top, len(ok))} layouts -> {out_p}")
    return EXIT_OK


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__); return EXIT_OK
    opt = lambda k, d=None: argv[argv.index(k) + 1] if k in argv else d
    evo = opt("--evo", os.environ.get("CARHYBRID_EVO", str(Path(__file__).resolve().parents[1])))
    if argv[0] == "init":
        return init(int(opt("--budget", 48)), int(opt("--batch", 8)), int(opt("--initial", 16)), int(opt("--seed", 1)),
                    evo, force="--force" in argv)
    if argv[0] == "advance":
        return advance(argv[1], argv[2], evo)
    if argv[0] == "resume":
        return resume(evo, retry_failed="--retry-failed" in argv)
    if argv[0] == "status":
        return status()
    if argv[0] == "layouts":
        return export_layouts(argv[1], int(opt("--top", 4)))
    print(__doc__); return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
