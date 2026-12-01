#!/bin/bash
# Keep one AWS run going through spot interruptions (owner 2026-12-01: "constantly monitor it and resume it the moment
# that happens"). Run on a computer with the AWS CLI and ~/.config/carhybrid/aws.env, from the repository root:
#
#   bash carhybrid/aws/autoresume.sh <batch> <run_id>
#
# Every POLL_S (30 s): if the run has a live instance, nothing to do; if the run is DONE (finished, or a case or setup
# failed: the harness writes DONE then), stop; on a spot interruption notice (INTERRUPTED; the old instance may still be
# saving) or with no live instance at all, launch it again
# with RESUME=<run_id>. The resumed instance skips finished cases, restores the interrupted case's checkpoints
# (instance_run.sh: score + DAFoam case, then the colouring) and reruns only fd_check when the gradient is stored.
# Launch order: each type of TYPES in turn, each in its availability zones from the cheapest current spot price up.
# No capacity anywhere: retry after RETRY_S (300 s). Stops after MAX_LAUNCHES (6) launches, and when the cost guard's
# STOP flag exists (launch.sh refuses then). Code is repackaged from HEAD on the first launch only (REPACK=1), then
# reused (REPACK=0), so every attempt runs the same harness.
#
# Environment: TYPES (default r6a.16xlarge,r7a.16xlarge,r8a.16xlarge,m7a.16xlarge,m6a.16xlarge: the 512 GB types
#   first; m7a/m6a have 256 GB, too little for a 2.12 M-cell DAFoam case by the F0 extrapolation, ~253 GB),
#   MAX_HOURS (each instance's hard stop, default 20), POLL_S, RETRY_S, MAX_LAUNCHES, REPACK (first launch, default 1).
set -uo pipefail
BATCH=${1:?usage: autoresume.sh <batch> <run_id>}; RUN=${2:?usage: autoresume.sh <batch> <run_id>}
cd "$(git rev-parse --show-toplevel)"
CONF=${CONF:-$HOME/.config/carhybrid/aws.env}; . "$CONF"; export AWS_DEFAULT_REGION=$REGION
P=s3://$BUCKET/runs/$RUN
TYPES=${TYPES:-r6a.16xlarge,r7a.16xlarge,r8a.16xlarge,m7a.16xlarge,m6a.16xlarge}
POLL_S=${POLL_S:-30}; RETRY_S=${RETRY_S:-300}; MAX_LAUNCHES=${MAX_LAUNCHES:-6}; REPACK_NEXT=${REPACK:-1}
launches=0; TMPC=$(mktemp); trap 'rm -f "$TMPC"' EXIT
log() { echo "[autoresume $(date -u +%FT%TZ)] $*"; }
s3_has() { aws s3api head-object --bucket "$BUCKET" --key "runs/$RUN/$1" > /dev/null 2>&1; }
live() { aws ec2 describe-instances --filters "Name=tag:carhybrid-run,Values=$RUN" \
           "Name=instance-state-name,Values=pending,running,stopping,shutting-down" \
           --query 'Reservations[].Instances[].[InstanceId,InstanceType,Placement.AvailabilityZone,State.Name]' --output text 2>/dev/null; }
try_launch() {   # 0: an instance started; 1: no capacity anywhere; exits on the cost guard's STOP
  local t az sn out
  for t in ${TYPES//,/ }; do
    for az in $(aws ec2 describe-spot-price-history --instance-types "$t" --product-descriptions Linux/UNIX \
                  --start-time "$(date -u -d '-3 hours' +%FT%TZ)" --query 'SpotPriceHistory[].[AvailabilityZone,SpotPrice]' \
                  --output text 2>/dev/null | sort -u -k1,1 | sort -k2 -g | awk '{print $1}'); do
      sn=$(aws ec2 describe-subnets --filters "Name=availability-zone,Values=$az" Name=default-for-az,Values=true \
             --query 'Subnets[0].SubnetId' --output text 2>/dev/null)
      [ -n "$sn" ] && [ "$sn" != None ] || continue
      grep -v '^SUBNET_ID=' "$CONF" > "$TMPC"; echo "SUBNET_ID=$sn" >> "$TMPC"
      out=$(CONF=$TMPC RESUME=$RUN REPACK=$REPACK_NEXT TYPE=$t WORKER=0 MAX_HOURS=${MAX_HOURS:-20} \
            bash carhybrid/aws/launch.sh "$BATCH" 2>&1)
      REPACK_NEXT=0                                       # the code is in the run's folder now
      if echo "$out" | grep -q 'started:'; then log "launched $t (spot) in $az: $(echo "$out" | grep 'started:' | sed 's/.*instance //')"; return 0; fi
      if echo "$out" | grep -q 'cost guard has stopped'; then log "the cost guard's STOP flag is set: not launching; exiting"; exit 3; fi
      log "$t in $az: $(echo "$out" | grep -E 'did not start|no run|not batch' | head -1 | sed 's/.*operation[^:]*: //' | cut -c1-110)"
    done
  done
  return 1
}
log "watching run $RUN (batch $BATCH): types $TYPES; poll ${POLL_S}s; at most $MAX_LAUNCHES launches"
last=
while :; do
  if s3_has DONE; then
    log "run DONE: $(aws s3 cp --quiet "$P/status.json" - 2>/dev/null | python3 -c 'import json,sys; s=json.load(sys.stdin); print(s.get("phase"), json.dumps(s.get("cases")))' 2>/dev/null | cut -c1-600)"
    exit 0
  fi
  L=$(live)
  # the interrupted instance writes INTERRUPTED within seconds of the 2-minute notice and saves its case in < 100 s;
  # launch the replacement at once (it needs ~3 min to set up before it reads the checkpoints), not after the old one
  # is gone. launch.sh RESUME clears INTERRUPTED, so the flag always belongs to the newest instance.
  if [ -n "$L" ] && s3_has INTERRUPTED; then
    log "spot interruption notice ($(aws s3 cp --quiet "$P/INTERRUPTED" - 2>/dev/null)); old instance still saving: $(echo "$L" | tr '\t\n' '  ')"
    L=
  fi
  if [ -n "$L" ]; then
    now=$(aws s3 cp --quiet "$P/status.json" - 2>/dev/null | python3 -c 'import json,sys; s=json.load(sys.stdin); print(s.get("phase"), s.get("current"))' 2>/dev/null)
    [ "$now|$L" != "$last" ] && log "live: $(echo "$L" | tr '\t\n' '  ') | $now"; last="$now|$L"
    sleep "$POLL_S"; continue
  fi
  if s3_has INTERRUPTED; then why="spot interruption ($(aws s3 cp --quiet "$P/INTERRUPTED" - 2>/dev/null))"; else why="no live instance and no DONE"; fi
  if [ "$launches" -ge "$MAX_LAUNCHES" ]; then log "$why, but $MAX_LAUNCHES launches already: stopping for a human"; exit 2; fi
  log "$why: launching (attempt $((launches + 1)) of $MAX_LAUNCHES)"
  if try_launch; then launches=$((launches + 1)); last=; sleep 90
  else log "no spot capacity for any type in any zone: retrying in ${RETRY_S}s"; sleep "$RETRY_S"; fi
done
