#!/bin/bash
# The geometry-free gradient check (carhybrid/fd_check.py) after a fine_adjoint case: the frozen car's CFD surface moved
# by +-a and +-a/2 along the drag gradient, the four moved cars scored IN PARALLEL (same frame, same mesh settings as
# the case's own score), then judged against the adjoint's prediction.
#
#   CAR=<car folder with cfd/> OUT=<the case's out folder (dafoam_sens.npz, result.json)> K BG_DIV ADJ NP \
#     [FD_TARGET=0.015] [FD_SIGMA_MM=4] bash carhybrid/fd_check.sh
# NP: the cores to share among the four scores (each gets NP/4). Writes OUT/fd/fd_plan.json, OUT/fd/<step>/result.json,
# OUT/fd_check.json. Exit 0 when judged (pass or not: the verdict is in fd_check.json), 1 when it could not be run.
set -uo pipefail
CAR=${CAR:?}; OUT=$(realpath "${OUT:?}"); K=${K:-0}; BG_DIV=${BG_DIV:-12.889}; ADJ=$(realpath "${ADJ:-adj}")
NP=${NP:-$(nproc)}; PY=${PY:-python}
say() { echo "[fd_check $(date -u +%T)] $*"; }
[ -f "$OUT/dafoam_sens.npz" ] || { say "no $OUT/dafoam_sens.npz: nothing to check"; exit 1; }
[ -f "$OUT/result.json" ] || { say "no base score $OUT/result.json"; exit 1; }
FD=$OUT/fd; mkdir -p "$FD"
$PY -W ignore carhybrid/fd_check.py make "$CAR/cfd" "$OUT/dafoam_sens.npz" "$FD" \
    --target "${FD_TARGET:-0.015}" --sigma-mm "${FD_SIGMA_MM:-4}" || { say "make failed"; exit 1; }
EACH=$(( NP / 4 > 1 ? NP / 4 : 1 ))
for S in p1 m1 p05 m05; do
  (
    mkdir -p "$FD/$S/score"
    $PY - "$FD/$S/case.json" <<PY
import json, sys
json.dump({"name": "fd_$S", "design": "folder:$FD/$S", "k": int("$K"), "bg_div": float("$BG_DIV"), "np": int("$EACH"),
           "timeout_s": int("${SCORE_TIMEOUT_S:-60000}")}, open(sys.argv[1], "w"))
PY
    for TRY in 1 2 3 4; do
      env -u CARHYBRID_NO_LAYERS -u CARHYBRID_SCORE_RES -u CFD_DIV_U -u CARHYBRID_MEANFLOW_START \
        $PY -W ignore audit/run_case.py "$ADJ" "$FD/$S/case.json" "$FD/$S/score" > "$FD/$S/score.log" 2>&1
      if grep -q -E "decomposePar -force' died with <Signals.SIGFPE|failed \(exit -8\): decomposePar" "$FD/$S/score/prodcheck.log" 2>/dev/null && [ $TRY -lt 4 ]; then
        continue
      fi
      break
    done
    cp "$FD/$S/score/result.json" "$FD/$S/result.json" 2>/dev/null || true
  ) &
done
wait
say "scores: $(for S in p1 m1 p05 m05; do printf '%s %s; ' $S "$($PY -c "import json; print(round(json.load(open('$FD/$S/result.json'))['drag_mN'], 3))" 2>/dev/null || echo missing)"; done)"
$PY -W ignore carhybrid/fd_check.py judge "$FD" "$OUT/result.json"
cp "$FD/fd_check.json" "$OUT/fd_check.json" 2>/dev/null || true
cp "$FD/fd_plan.json" "$OUT/fd_plan.json" 2>/dev/null || true
[ -f "$OUT/fd_check.json" ] || exit 1
exit 0
