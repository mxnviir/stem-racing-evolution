"""T4 (G3 without the builder) with early stopping (owner 2026-11-30, DECISIONS Z8).

T4 passes when the drag adjoint converges (F3) on >= 4 of the 5 organic seeds AND fd_check passes on >= 4 of 5
(docs/AWS_TESTS.md section 2). Phase 2 runs OS0, OS1, OL0, OL1 first; OL4 runs only when the verdict is still open after
those four, so the verdict is always the one all five would give:
  - a count <= 2 of 4 can reach at most 3 of 5: T4 fails whatever OL4 does;
  - both counts 4 of 4: T4 passes whatever OL4 does;
  - otherwise (both counts >= 3 and at least one exactly 3): OL4 decides.

    python carhybrid/aws/t4_verdict.py <case folder> ...      (the seeds' result folders, e.g. carhybrid/results/fz_p2/*)

Reads <folder>/fine_adjoint.json (F3_pass) and <folder>/fd_check.json (pass) of the seed cases (folder name contains
OS0 / OS1 / OL0 / OL1 / OL4; others, e.g. the team frame, are ignored). Prints the counts and the verdict as JSON.
Exit: 0 T4 passes, 1 T4 fails, 3 run OL4 (fz_org_OL4 or fz_org_OL4_m, the same mesh), 2 cannot judge (a seed's
fine_adjoint.json or fd_check.json is missing or has no verdict: an infrastructure failure to fix and rerun, never a
seed to count as failed).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

SEEDS = ("OS0", "OS1", "OL0", "OL1", "OL4")
FIRST = SEEDS[:4]


def _seed(folder: Path):
    hits = [s for s in SEEDS if f"_{s}_" in f"_{folder.name}_"]
    return hits[0] if len(hits) == 1 else None


def judge(folders):
    res, missing = {}, []
    for f in map(Path, folders):
        s = _seed(f)
        if s is None:
            continue
        try:
            f3 = json.loads((f / "fine_adjoint.json").read_text()).get("F3_pass")
            fd = json.loads((f / "fd_check.json").read_text()).get("pass")
        except (OSError, ValueError):
            f3 = fd = None
        if f3 is None or fd is None:
            missing.append(s)
        else:
            res[s] = {"F3": bool(f3), "fd_check": bool(fd)}
    have = [s for s in SEEDS if s in res]
    out = {"seeds": res, "missing": missing}
    if missing or any(s not in res for s in FIRST):
        out.update(verdict="cannot judge", why=f"no complete result for {sorted(set(missing) | (set(FIRST) - set(res)))}")
        return out, 2
    n = len(have)
    f3 = sum(res[s]["F3"] for s in have)
    fd = sum(res[s]["fd_check"] for s in have)
    out.update(n=n, F3_passed=f3, fd_check_passed=fd)
    if n >= 5:
        ok = f3 >= 4 and fd >= 4
    elif min(f3, fd) <= 2:
        ok = False                                       # at most 3 of 5 on that count, whatever OL4 does
    elif f3 == 4 and fd == 4:
        ok = True                                        # 4 of 5 already on both counts
    else:
        out.update(verdict="open: run OL4", why=f"F3 {f3}/4, fd_check {fd}/4: OL4 decides")
        return out, 3
    out.update(verdict="T4 passes (G3 without the builder)" if ok else "T4 fails",
               rule="F3 on >= 4 of 5 and fd_check on >= 4 of 5" + ("" if n >= 5 else "; decided on 4 of 5, OL4 not needed"))
    return out, 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    o, code = judge(sys.argv[1:])
    print(json.dumps(o, indent=1))
    sys.exit(code)
