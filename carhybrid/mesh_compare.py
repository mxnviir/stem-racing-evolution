"""Does a coarser mesh give the same gradient? (DECISIONS Z4, pre-registered 2026-11-30 before any AWS result.)

    python carhybrid/mesh_compare.py <fine case dir> <coarse case dir> [<out json>]

Each case dir is a fine_adjoint case's results folder (grad.json, fd_check.json, fine_adjoint.json), both the same
car and frame on the same parametrisation (the team car, frame 0, 2.12 M vs 1.24 M cells in fz_f0). Compares the
race-time gradients dT/du (grad.json "dT_du_s", the numbers the loop steps along):
  cosine  = the angle between them (direction is what a step uses)
  ratio   = |coarse| / |fine| (scale, reported only)
Rule (fixed before any result): the coarse mesh replaces the fine one for the remaining gradients (phase 2 and the
adjoint loop) only if
  - both cases passed F1-F3,
  - fd_check passed on both,
  - cosine >= 0.9.
Otherwise the fine mesh stays. Exit 0: the coarse mesh may be used; 1: keep the fine mesh; 2: could not compare.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

COS_MIN = 0.9


def _load(d, name):
    p = Path(d) / name
    return json.loads(p.read_text()) if p.exists() else None


def compare(fine, coarse):
    gf, gc = _load(fine, "grad.json"), _load(coarse, "grad.json")
    if not gf or not gc or "dT_du_s" not in gf or "dT_du_s" not in gc:
        return {"error": "a grad.json (dT_du_s) is missing"}, 2
    a, b = np.asarray(gf["dT_du_s"], float), np.asarray(gc["dT_du_s"], float)
    if a.shape != b.shape:
        return {"error": f"different parametrisations: {a.shape} vs {b.shape}"}, 2
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    cos = float(a @ b / (na * nb)) if na > 0 and nb > 0 else None
    fa, fb = _load(fine, "fine_adjoint.json") or {}, _load(coarse, "fine_adjoint.json") or {}
    gates = {k: all(f.get(g) is True for g in ("F1_pass", "F2_pass", "F3_pass")) for k, f in (("fine", fa), ("coarse", fb))}
    fd = {k: bool((_load(d, "fd_check.json") or {}).get("pass")) for k, d in (("fine", fine), ("coarse", coarse))}
    ok = cos is not None and cos >= COS_MIN and all(gates.values()) and all(fd.values())
    rep = {"fine": str(fine), "coarse": str(coarse), "cells": {"fine": fa.get("cells"), "coarse": fb.get("cells")},
           "cosine": cos, "norm_ratio_coarse_over_fine": (nb / na) if na else None, "F1_F3_pass": gates,
           "fd_check_pass": fd, "cos_min": COS_MIN, "use_coarse": ok,
           "rule": "pre-registered (DECISIONS Z4): coarse replaces fine for the remaining gradients only if both passed "
                   "F1-F3 and fd_check and cosine >= 0.9"}
    return rep, (0 if ok else 1)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    rep, code = compare(sys.argv[1], sys.argv[2])
    if len(sys.argv) > 3:
        Path(sys.argv[3]).write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))
    sys.exit(code)
