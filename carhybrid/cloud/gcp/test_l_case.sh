#!/bin/bash
# Run ONE carhybrid evolution/score case in an isolated worker slot on GCP for Stage 2 (Test L),
# matching .github/workflows/carhybrid.yml exactly (including 90-min build & 300-min score timeouts).
#
#   bash test_l_case.sh <batch> <case_json_file> <slot_id>
set -uo pipefail

BATCH=${1:?batch}
CASE_JSON=${2:?case_json}
SLOT=${3:?slot}

REPO=${REPO:-/opt/ch/repo}
ADJ_BASE=${ADJ_BASE:-/opt/ch/adj_base}
SLOTS_DIR=${SLOTS_DIR:-/opt/ch/slots}
BUILD_TIMEOUT_S=${BUILD_TIMEOUT_S:-5400}   # 90 min, matching .github/workflows/carhybrid.yml:113
SCORE_TIMEOUT_S=${SCORE_TIMEOUT_S:-18000}  # 300 min, matching .github/workflows/carhybrid.yml:181

cd "$REPO"

eval "$(python3 - "$CASE_JSON" "${DEFAULT_BGDIV:-12.889}" <<'PY'
import json, shlex, sys
c = json.load(open(sys.argv[1]))
def s(k, d=""):
    v = c.get(k)
    if v is None:
        return d
    if isinstance(v, bool):
        return "1" if v else ""
    if isinstance(v, (list, dict)):
        return json.dumps(v)
    return str(v)
vals = {
    "C_NAME": s("name"),
    "C_TYPE": s("type"),
    "C_MODE": s("mode"),
    "C_KIND": s("kind"),
    "C_LAYOUT": s("layout", "team"),
    "C_U": s("u", "zero") or "zero",
    "C_WING": s("wing"),
    "C_GRID": s("grid"),
    "C_GENOME": s("genome"),
    "C_PROJECT": s("project"),
    "C_K": s("k", "0") or "0",
    "C_BGDIV": s("bg_div", sys.argv[2]) or sys.argv[2],
    "C_ITERS": s("iters", "1000") or "1000",
    "C_SCORE_NP": s("score_np", "4") or "4",
    "C_MESH_NP": s("mesh_np", "1") or "1",
    "C_MESH_DECOMPOSE": s("mesh_decompose", "scotch") or "scotch",
}
for k, v in vals.items():
    print(f"{k}={shlex.quote(v)}")
PY
)"

WK="$SLOTS_DIR/slot_${SLOT}"
CAR="$WK/car"
ADJ="$WK/adj"
OUT="$REPO/carhybrid/results/$BATCH/$C_NAME"
rm -rf "$WK" "$OUT"
mkdir -p "$WK/tmp" "$OUT"
cp -a "$ADJ_BASE" "$ADJ"

export TMPDIR="$WK/tmp"
export OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 NUMBA_NUM_THREADS=4 MKL_NUM_THREADS=4
export GATE_DOMAIN_JSON="$DOMAIN_JSON"

say() { echo "[case $BATCH/$C_NAME slot=$SLOT $(date -u +%T)] $*"; }
say "start type=$C_TYPE mode=$C_MODE kind=$C_KIND k=$C_K bg_div=$C_BGDIV np=$C_SCORE_NP mesh_np=$C_MESH_NP"

# ------------------------------------------------------------------ 1. Build car (90-min hard timeout)
RC=0
if [ "$C_TYPE" = "evo" ] || [ -n "$C_GENOME" ]; then
  G_IN="$OUT/genome_in.json"
  if [ "$C_PROJECT" = "lp" ]; then
    python -W ignore carhybrid/genome.py project "$C_GENOME" "$G_IN" "$OUT/project.json" 2>&1 | grep -v "HiGHS\|THIRD_PARTY" | tail -3
  elif [ "$C_PROJECT" = "none" ]; then
    cp "$C_GENOME" "$G_IN"
  else
    python -W ignore carhybrid/genome.py csg "$C_GENOME" "$G_IN" || cp "$C_GENOME" "$G_IN"
  fi
  timeout --kill-after=60 "$BUILD_TIMEOUT_S" /usr/bin/time -v python -W ignore carhybrid/make_car.py . --genome "$G_IN" "$CAR" > "$OUT/make_car.log" 2>&1
  RC=$?
  if [ "$RC" -eq 124 ] || [ "$RC" -eq 137 ]; then
    say "TIMEOUT: make_car.py exceeded ${BUILD_TIMEOUT_S}s (rc=$RC)"
    echo "TIMEOUT: make_car.py exceeded ${BUILD_TIMEOUT_S}s (rc=$RC)" >> "$OUT/make_car.log"
  fi
  grep -E "Maximum resident set size|Elapsed \(wall" "$OUT/make_car.log" || true
  if [ -f "$CAR/evo/body_half.stl" ]; then
    python -W ignore carhybrid/genome.py fitback "$G_IN" "$CAR/evo" "$OUT/genome.json" \
      || { say "WARNING: fitback failed; keeping CSG input"; cp "$G_IN" "$OUT/genome.json"; }
  else
    cp "$G_IN" "$OUT/genome.json"
  fi
else
  ARGS=(. "$C_LAYOUT" "$C_U" "$CAR")
  [ -n "$C_GRID" ] && ARGS+=(--grid "$C_GRID")
  [ -n "$C_WING" ] && ARGS+=(--wing "$C_WING")
  timeout --kill-after=60 "$BUILD_TIMEOUT_S" /usr/bin/time -v python -W ignore carhybrid/make_car.py "${ARGS[@]}" > "$OUT/make_car.log" 2>&1
  RC=$?
  if [ "$RC" -eq 124 ] || [ "$RC" -eq 137 ]; then
    say "TIMEOUT: make_car.py exceeded ${BUILD_TIMEOUT_S}s (rc=$RC)"
    echo "TIMEOUT: make_car.py exceeded ${BUILD_TIMEOUT_S}s (rc=$RC)" >> "$OUT/make_car.log"
  fi
  grep -E "Maximum resident set size|Elapsed \(wall" "$OUT/make_car.log" || true
fi

cp "$CAR/rec.json" "$CAR/cfd/adapt.json" "$OUT/" 2>/dev/null || true
cp "$CAR/evo/summary.json" "$CAR/evo/run_car.log" "$CAR/evo/report.md" "$OUT/" 2>/dev/null || true
cp "$CAR/evo/parts/assembly.json" "$OUT/assembly.json" 2>/dev/null || true

if [ -f "$CAR/evo/body_half.stl" ] && [ -f "$CAR/evo/parts/assembly.json" ]; then
  python -W ignore search/layout/layout_render.py "$CAR/evo" "$WK/render_full.png" > /dev/null 2>&1 || say "render failed"
  python3 -c "from PIL import Image; im = Image.open('$WK/render_full.png'); im.thumbnail((1400, 1600)); im.save('$OUT/render.png', optimize=True)" 2>/dev/null || true
  python -W ignore carhybrid/shape_audit.py "$CAR/evo" "$OUT/shape.json" || say "shape audit failed"
fi

if [ "$C_TYPE" = "evo" ] && [ "$RC" -eq 0 ]; then
  python -W ignore carhybrid/genome.py descr "$CAR/evo" "$OUT/descr.json" "$OUT/genome.json" || true
  python -W ignore carhybrid/evolve.py screen "$CAR/rec.json" "$CASE_JSON" "$OUT/result.json"
  SC=$?
  if [ "$SC" -eq 10 ]; then
    say "screened out by mass: no CFD"
    rm -rf "$WK"
    exit 0
  fi
fi

if [ "$RC" -ne 0 ]; then
  say "build failed or illegal (rc=$RC): skipping CFD"
  rm -rf "$WK"
  exit 0
fi

# ------------------------------------------------------------------ 2. Score (2.12 M OpenFOAM, np=4, mesh_np=1, 300-min timeout)
if [ "$C_TYPE" = "score" ] || { [ "$C_TYPE" = "evo" ] && [ "$C_MODE" = "score" ]; }; then
  if grep -q '"screened": true' "$OUT/result.json" 2>/dev/null; then
    say "screened: not scored"
    rm -rf "$WK"
    exit 0
  fi
  python3 - "$WK/case.json" "$C_NAME" "$CAR/cfd" "$C_K" "$C_BGDIV" "$C_ITERS" "$C_SCORE_NP" "$C_MESH_NP" "$C_MESH_DECOMPOSE" <<'PY'
import json, sys
out, name, cfd, k, bg, iters, np_, mnp, mdec = sys.argv[1:10]
json.dump({
    "name": name, "design": f"folder:{cfd}", "k": int(k), "bg_div": float(bg),
    "iters": int(iters), "np": int(np_), "mesh_np": int(mnp), "mesh_decompose": mdec,
}, open(out, "w"))
PY
  timeout --kill-after=60 "$SCORE_TIMEOUT_S" python -W ignore audit/run_case.py "$ADJ" "$WK/case.json" "$OUT" | tail -3
  SRC=${PIPESTATUS[0]}
  if [ "$SRC" -eq 124 ] || [ "$SRC" -eq 137 ]; then
    say "TIMEOUT: run_case.py exceeded ${SCORE_TIMEOUT_S}s (rc=$SRC)"
  fi
  say "score done rc=$SRC"
  rm -rf "$WK"
  exit $SRC
fi

say "unexpected case type=$C_TYPE mode=$C_MODE"
rm -rf "$WK"
exit 1
