#!/bin/bash
# After a driver's advance (loop.py, bo.py, evolve.py; bilevel.py through its arms): commit, push, and dispatch every
# batch it wrote. Used by both collectors (.github/workflows/carhybrid.yml's collect step, carhybrid_cloud.yml's waiter).
#
#   bash carhybrid/dispatch.sh <driver> <exit code of its advance> <advance output file> <label for the commit>
#
# Exit codes of advance: 0 next batch(es) written; 4 (loop.py) the next batch is an AWS grad stage; 3 stopped / done;
# 5 (evolve.py, bilevel.py) waiting for the other half / the other arms. Batches: NEXT_BATCH=<b> lines (GitHub, or AWS
# with exit 4), NEXT_AWS_BATCH=<b> lines (AWS); bo.py writes request.json's "launch" instead.
# A loop arm named bl_* that stopped belongs to a bilevel campaign: bilevel.py arm_done runs and its batches follow.
# Needs GH_TOKEN, GITHUB_REPOSITORY and REF (the branch).
set -uo pipefail
DRV=$1; RC=$2; OUTF=$3; LABEL=$4
REF=${REF:?REF}; REPO=${GITHUB_REPOSITORY:?GITHUB_REPOSITORY}

if [ "$RC" = 3 ] && [ "$DRV" = carhybrid/loop.py ]; then
  ARM=$(sed -n 's/^\([^ :]*\): stopped (.*/\1/p' "$OUTF" | tail -1)
  case "$ARM" in bl_*)
    python carhybrid/bilevel.py arm_done "$ARM" | tee -a "$OUTF"; RC=${PIPESTATUS[0]}
    DRV=carhybrid/bilevel.py ;;
  esac
fi
case "$RC" in 0|4) ;; 3|5) echo "$DRV: nothing to dispatch now (exit $RC)";; *) echo "$DRV advance FAILED (exit $RC)"; exit 1;; esac

GH_NEXT=$(sed -n 's/^NEXT_BATCH=//p' "$OUTF")
AWS_NEXT=$(sed -n 's/^NEXT_AWS_BATCH=//p' "$OUTF")
if [ "$RC" = 4 ]; then AWS_NEXT="$AWS_NEXT $GH_NEXT"; GH_NEXT=""; fi
if [ "$RC" = 0 ] && [ -z "$GH_NEXT$AWS_NEXT" ] && [ "$DRV" = carhybrid/bo.py ]; then
  GH_NEXT=$(python3 -c "import json; print(json.load(open('carhybrid/request.json'))['launch'])")
fi
for B in $GH_NEXT $AWS_NEXT; do
  python3 -c "import json, os, sys; b = sys.argv[1]; r = json.load(open('carhybrid/request.json')); sys.exit(0 if b in r['batches'] or any(os.path.exists(f'carhybrid/{d}/batches/{b}.json') for d in ('loop', 'evolve')) else 1)" "$B" \
    || { echo "$DRV wrote next batch $B but there is no such batch"; exit 1; }
done

git add carhybrid
git commit -q -m "carhybrid: advance after $LABEL${GH_NEXT:+, next $GH_NEXT}${AWS_NEXT:+, AWS $AWS_NEXT}" || true
PUSHED=0
for i in 1 2 3 4 5; do git pull -q --rebase origin "$REF" && git push -q origin "HEAD:$REF" && PUSHED=1 && break; sleep $((i * 10)); done
[ "$PUSHED" = 1 ] || { echo "push failed: nothing dispatched"; exit 1; }

# Paused (carhybrid/DISPATCH_PAUSED exists): the advance is committed as usual, the next batch is written, but nothing is
# dispatched. To resume: delete the file and run each held batch named in the commit ("next ...") with
#   gh workflow run carhybrid.yml -f batch=<batch>
if [ -f carhybrid/DISPATCH_PAUSED ]; then
  echo "::warning::dispatch paused (carhybrid/DISPATCH_PAUSED): held ${GH_NEXT}${AWS_NEXT:+ AWS $AWS_NEXT}"
  exit 0
fi

for B in $GH_NEXT; do
  gh workflow run carhybrid.yml --repo "$REPO" --ref "$REF" -f batch="$B" && echo "dispatched $B"
done
for B in $AWS_NEXT; do
  # carhybrid_cloud.yml launches it on EC2 when the repository variables CARHYBRID_AWS_* are set (aws/README.md §5)
  gh workflow run carhybrid_cloud.yml --repo "$REPO" --ref "$REF" -f action=launch -f batch="$B" \
    && echo "AWS launch requested for $B" || echo "::warning::$B needs AWS: bash carhybrid/aws/launch.sh $B"
done
exit 0
