#!/bin/bash
# Launch one batch of fine-mesh DAFoam cases on a fresh EC2 instance with the AWS CLI (carhybrid/aws/README.md).
# Run on YOUR computer, from a clone of stem-racing-evolution on branch claude/wizardly-brahmagupta-1edalc, after
# aws_setup.sh. The instance runs the batch's cases one after another, copies each case's results to S3 as soon as it
# ends, and terminates itself when the batch is done (or after MAX_HOURS, whatever happens).
#
#   bash carhybrid/aws/launch.sh <batch>            # a key of carhybrid/request.json "batches", e.g. aws_smoke, f0, p1f
#
# Environment (all optional):
#   TYPE        instance type, or a comma-separated list tried in order until one starts (spot capacity for large
#               types comes and goes). Default by region (carhybrid/aws/README.md, "Which instance"):
#                 us-east-1/us-east-2: m7a.32xlarge,r7a.16xlarge,m7a.48xlarge,m8a.48xlarge,r8a.16xlarge,m6a.32xlarge
#                 ap-south-1:          m8i.32xlarge,m6a.32xlarge,r8i.16xlarge,r8i.24xlarge,r6a.16xlarge
#               aws_smoke: m7a.4xlarge,m6a.4xlarge,m8i.4xlarge (64 GiB is plenty for 129 k cells)
#   SPOT=0      on-demand instead of spot (default SPOT=1: spot only; ONDEMAND_FALLBACK=1 also tries the same list
#               on-demand, at ~3-5x the price, when no spot type starts). hpc7a / hpc6a are on-demand only:
#               TYPE=hpc7a.96xlarge SPOT=0
#   RESUME=<run_id>  start a new instance on an earlier run (same code, same manifest, same S3 folder): the cases
#               already finished there are skipped. For a run stopped by a spot interruption or MAX_HOURS.
#   MAX_HOURS   hard stop: the instance powers off (and terminates) after this many hours (default: the batch's
#               "aws_max_hours" note, else 8 h per case, at most 48)
#   DISK_GB     root volume (default 500 GB gp3)
#   (the adjoint code is vendored in this branch: vendor/adjoint, shipped from HEAD as repo/adj)
#   STOP_ON_FAIL=0  run every case even after one fails a gate (default 1: a failed case or gate F1/F3 stops the batch)
#   WORKER=1    (default) the instance stays up for queued runs after its own (WORKER_IDLE_MIN, default 30 min idle, then
#               it powers off; hard stop MAX_HOURS_WORKER, default 48 h); a launch while a worker is alive only queues
#               the run (s3://$BUCKET/queue/). WORKER=0: one instance per batch, as before.
#   DRY_RUN=1   package and print what would be sent, call no AWS API
# What is shipped: this repository at HEAD (uncommitted changes are NOT included: commit first), with the car builder
# vendored in it and the adjoint code from vendor/adjoint, so the instance runs exactly what the GitHub workflow would.
set -euo pipefail
BATCH=${1:?usage: launch.sh <batch in carhybrid/request.json>}
ROOT=$(git rev-parse --show-toplevel); cd "$ROOT"
CONF=${CONF:-$HOME/.config/carhybrid/aws.env}
if [ "${DRY_RUN:-0}" != 1 ]; then
  [ -f "$CONF" ] || { echo "no $CONF: run carhybrid/aws/aws_setup.sh first"; exit 1; }
fi
[ -f "$CONF" ] && . "$CONF"
REGION=${REGION:-us-east-1}; BUCKET=${BUCKET:-dry-run-bucket}; PROFILE_NAME=${PROFILE_NAME:-carhybrid-dafoam}
export AWS_DEFAULT_REGION=$REGION
WF=.github/workflows/carhybrid.yml
EVO_SHA=vendored; ADJ_SHA=$(sed -n 's/^ *ADJ_SHA: *\([^ ]*\).*/\1/p' $WF | head -1)
PY_DEPS=$(sed -n 's/^ *PY_DEPS: *//p' $WF | head -1)
RUN_ID=${RESUME:-${BATCH}_$(date -u +%Y%m%dT%H%M%SZ)}
PREFIX=s3://$BUCKET/runs/$RUN_ID
say() { echo "[launch] $*"; }

# ---------------------------------------------------------------- the batch and its manifest
WORKD=$(mktemp -d); trap 'rm -rf "$WORKD"' EXIT
if [ -n "${RESUME:-}" ]; then
  aws s3 cp --only-show-errors "$PREFIX/manifest.json" "$WORKD/manifest.json" || { echo "no run $RESUME in s3://$BUCKET/runs/"; exit 1; }
  [ "$(python3 -c "import json; print(json.load(open('$WORKD/manifest.json'))['batch'])")" = "$BATCH" ] || { echo "run $RESUME is not batch $BATCH"; exit 1; }
  say "resuming run $RESUME (its manifest; finished cases are skipped; code: ${REPACK:-1}=1 HEAD's harness, 0 the run's own)"
else
python3 - "$BATCH" "$RUN_ID" "$WORKD/manifest.json" "$EVO_SHA" "$ADJ_SHA" "$(git rev-parse HEAD)" "$PY_DEPS" \
         "${STOP_ON_FAIL:-1}" <<'PY'
import json, sys
batch, run_id, out, evo, adj, head, deps, stop = sys.argv[1:9]
R = json.load(open("carhybrid/request.json"))
import os
for lb in (f"carhybrid/loop/batches/{batch}.json", f"carhybrid/evolve/batches/{batch}.json"):   # loop.py / evolve.py
    if batch not in R["batches"] and os.path.exists(lb):
        R["batches"][batch] = json.load(open(lb))
if batch not in R["batches"]:
    sys.exit(f"batch {batch!r} is not in carhybrid/request.json (have: {', '.join(R['batches'])})")
cases = R["batches"][batch]
bad = [c.get("name") for c in cases if not (c.get("type") == "fine_adjoint" or (c.get("type") == "evo" and c.get("mode") == "grad"))]
if bad:
    sys.exit(f"launch.sh runs fine_adjoint (and evo gradient) cases only; not those: {bad}")
names = [c["name"] for c in cases]
if len(set(names)) != len(names):
    sys.exit("duplicate case names")
json.dump({"run_id": run_id, "batch": batch, "cases": cases, "domain_m": R["domain_m"], "bg_div": R["bg_div"],
           "evo_sha": evo, "adj_sha": adj, "repo_sha": head, "py_deps": deps, "stop_on_fail": stop == "1",
           "note": R.get(f"_{batch}_note", ""), "aws_max_hours": R.get(f"_{batch}_aws_max_hours")},
          open(out, "w"), indent=1)
print(f"{len(cases)} cases: " + ", ".join(names))
PY

fi
# ---------------------------------------------------------------- the code (three pinned trees in one archive)
# RESUME re-ships HEAD's harness by default (REPACK=1; AWS deploy 2026-11-30): the plan is "fix the harness, push,
# RESUME", and the run's old code.tgz would re-run the broken code. The frozen tree is the same commit either way; the
# manifest (cases, settings) is the run's own. REPACK=0 resumes with the run's original code.
if [ -z "${RESUME:-}" ] || [ "${REPACK:-1}" = 1 ]; then
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  say "WARNING: uncommitted changes in $ROOT are not shipped (the archive is HEAD $(git rev-parse --short HEAD))"
fi
mkdir -p "$WORKD/repo/adj"                                # the builder is vendored in the repository itself
# results folders are not needed on the instance (it writes its own out/); everything else as the workflow checks out
# FROZEN code (owner 2026-11-30: the tests must not run the geometry engine that is still being changed): the
# repository as it was at the fixtures' commit (carhybrid/fixtures/manifest.json: the gradient maps read the same
# parametrisation the frozen cars were built with), with the test harness taken from HEAD on top. FROZEN=head ships
# HEAD as it is (the old behaviour).
FROZEN=${FROZEN:-$(python3 -c "import json; print(json.load(open('carhybrid/fixtures/manifest.json'))['frozen_sha'])" 2>/dev/null || echo head)}
if [ "$FROZEN" != head ]; then
  git cat-file -e "$FROZEN^{commit}" 2>/dev/null || { echo "frozen commit $FROZEN is not in this clone: git fetch"; exit 1; }
  git archive "$FROZEN" | tar -x -C "$WORKD/repo" --exclude="carhybrid/results" --exclude="audit/results"
  # the harness from HEAD: the AWS scripts, the job scripts, the fixtures, the batches, the gradient check, and
  # audit/run_case.py (DECISIONS Z14: identical to the frozen one but for SCORE_ITERS, default 1000)
  HARNESS=$(for p in carhybrid/aws carhybrid/cloud carhybrid/fixtures carhybrid/fine_adjoint.sh carhybrid/fd_check.py \
                     carhybrid/fd_check.sh carhybrid/patch_daf.py carhybrid/request.json carhybrid/evolve/batches \
                     carhybrid/loop/batches audit/run_case.py; do [ -z "$(git ls-tree HEAD "$p")" ] || echo "$p"; done)
  # shellcheck disable=SC2086
  git archive HEAD $HARNESS | tar -x -C "$WORKD/repo"
  say "code: frozen at ${FROZEN:0:10} + harness from HEAD $(git rev-parse --short HEAD)"
else
  git archive HEAD | tar -x -C "$WORKD/repo" --exclude="carhybrid/results" --exclude="audit/results"
fi
git archive HEAD vendor/adjoint | tar -x -C "$WORKD/repo/adj" --strip-components=2     # the vendored adjoint code
tar -czf "$WORKD/code.tgz" -C "$WORKD" repo
say "code: ${FROZEN:0:10} (frozen; harness $(git rev-parse --short HEAD)), adjoint ${ADJ_SHA:0:7}; $(du -h "$WORKD/code.tgz" | cut -f1)"
fi
NCASES=$(python3 -c "import json; print(len(json.load(open('$WORKD/manifest.json'))['cases']))")
MH=$(python3 -c "import json; print(json.load(open('$WORKD/manifest.json')).get('aws_max_hours') or '')")
USER_MAX_HOURS=${MAX_HOURS:-}
MAX_HOURS=${MAX_HOURS:-${MH:-$(( NCASES * 8 > 48 ? 48 : NCASES * 8 ))}}
# a worker takes later runs too: its hard stop is MAX_HOURS_WORKER unless MAX_HOURS was given
[ "${WORKER:-1}" = 1 ] && [ -z "$USER_MAX_HOURS" ] && MAX_HOURS=${MAX_HOURS_WORKER:-48}
case "$REGION" in
  ap-south-1) DEFAULT_TYPES=m8i.32xlarge,m6a.32xlarge,r8i.16xlarge,r8i.24xlarge,r6a.16xlarge ;;
  *)          DEFAULT_TYPES=m7a.32xlarge,r7a.16xlarge,m7a.48xlarge,m8a.48xlarge,r8a.16xlarge,m6a.32xlarge ;;
esac
[ "$BATCH" = aws_smoke ] && DEFAULT_TYPES=m7a.4xlarge,m6a.4xlarge,m8i.4xlarge
TYPES=${TYPE:-$DEFAULT_TYPES}

# ---------------------------------------------------------------- user data: fetch the code, start the runner
cat > "$WORKD/user_data.sh" <<EOF
#!/bin/bash
# carhybrid fine-mesh DAFoam instance, run $RUN_ID (carhybrid/aws/launch.sh)
exec > /var/log/carhybrid-boot.log 2>&1
set -x
shutdown -h +$(( MAX_HOURS * 60 )) "carhybrid MAX_HOURS=$MAX_HOURS reached"   # hard stop; the instance terminates
export BUCKET=$BUCKET RUN_ID=$RUN_ID AWS_DEFAULT_REGION=$REGION MAX_HOURS=$MAX_HOURS PATH=\$PATH:/snap/bin WORKER=${WORKER:-1} WORKER_IDLE_MIN=${WORKER_IDLE_MIN:-30}
for i in 1 2 3 4 5; do snap install aws-cli --classic && break; sleep 20; done
command -v aws || { apt-get update -q && apt-get install -y -q unzip curl && curl -sfL -o /tmp/awscli.zip \
  https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip && unzip -q /tmp/awscli.zip -d /tmp && /tmp/aws/install; }
mkdir -p /opt/ch && cd /opt/ch
if ! { aws s3 cp $PREFIX/code.tgz . && aws s3 cp $PREFIX/manifest.json . && tar -xzf code.tgz; }; then
  aws s3 cp /var/log/carhybrid-boot.log $PREFIX/boot.log; shutdown -h now; exit 1
fi
nohup bash /opt/ch/repo/carhybrid/aws/instance_run.sh > /opt/ch/instance.log 2>&1 &
EOF

AMI_PARAM=/aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id
NET=(--security-group-ids "${SG_ID:-sg-dryrun}")
[ -n "${SUBNET_ID:-}" ] && NET=(--network-interfaces "DeviceIndex=0,SubnetId=$SUBNET_ID,Groups=$SG_ID,AssociatePublicIpAddress=true")
KEY=(); [ -n "${KEY_NAME:-}" ] && KEY=(--key-name "$KEY_NAME")
SPOT=${SPOT:-1}
# the attempts: each type as spot (SPOT=1), then, with ONDEMAND_FALLBACK=1, each as on-demand, in order
ATTEMPTS=()
IFS=, read -r -a TL <<< "$TYPES"
if [ "$SPOT" = 1 ]; then for t in "${TL[@]}"; do case "$t" in hpc*) ;; *) ATTEMPTS+=("spot:$t");; esac; done; fi
if [ "$SPOT" != 1 ] || [ "${ONDEMAND_FALLBACK:-0}" = 1 ]; then for t in "${TL[@]}"; do ATTEMPTS+=("ondemand:$t"); done; fi

say "batch $BATCH -> run $RUN_ID: $NCASES cases; tries ${ATTEMPTS[*]}; ${DISK_GB:-500} GB; hard stop after $MAX_HOURS h;" \
    "results to $PREFIX/out/"
if [ "${DRY_RUN:-0}" = 1 ]; then
  say "DRY_RUN: manifest"; cat "$WORKD/manifest.json"; say "DRY_RUN: user data"; cat "$WORKD/user_data.sh"
  if [ -f "$WORKD/code.tgz" ]; then say "DRY_RUN: archive contents (top)"; tar -tzf "$WORKD/code.tgz" | awk -F/ 'NF<=3' | head -30; fi
  [ -n "${KEEP_DRY:-}" ] && cp "$WORKD"/*.json "$WORKD"/*.sh "$KEEP_DRY/" && { [ ! -f "$WORKD/code.tgz" ] || cp "$WORKD/code.tgz" "$KEEP_DRY/"; }
  exit 0
fi

if aws s3api head-object --bucket "${COSTGUARD_BUCKET:-$BUCKET}" --key costguard/STOP > /dev/null 2>&1; then
  say "the cost guard has stopped all runs (s3://${COSTGUARD_BUCKET:-$BUCKET}/costguard/STOP): nothing launched or queued"; exit 1
fi
# worker mode (default WORKER=1): an instance whose heartbeat is under 3 min old takes this run from the queue
if [ "${WORKER:-1}" = 1 ]; then
  HB=$(aws s3 cp --quiet "s3://$BUCKET/worker.json" - 2>/dev/null || true)
  ALIVE=$(python3 -c "import json,sys,time; h=json.loads(sys.argv[1] or '{}'); print(h['instance_id'] if h.get('state') in ('idle','busy') and time.time()-h.get('updated_epoch',0) < 180 else '')" "$HB" 2>/dev/null || true)
  if [ -n "$ALIVE" ]; then
    if [ -z "${RESUME:-}" ]; then
      aws s3 cp --only-show-errors "$WORKD/code.tgz" "$PREFIX/code.tgz"
      aws s3 cp --only-show-errors "$WORKD/manifest.json" "$PREFIX/manifest.json"
    else
      [ -f "$WORKD/code.tgz" ] && aws s3 cp --only-show-errors "$WORKD/code.tgz" "$PREFIX/code.tgz"
      aws s3 rm --only-show-errors "$PREFIX/DONE" 2>/dev/null || true; aws s3 rm --only-show-errors "$PREFIX/INTERRUPTED" 2>/dev/null || true
    fi
    echo "{\"run_id\": \"$RUN_ID\", \"instance_id\": \"$ALIVE\", \"worker\": true, \"region\": \"$REGION\", \"queued\": \"$(date -u +%FT%TZ)\"}" \
      | aws s3 cp --only-show-errors - "$PREFIX/instance.json"
    echo "$RUN_ID" | aws s3 cp --only-show-errors - "s3://$BUCKET/queue/$RUN_ID"
    say "queued for the running worker $ALIVE (no new instance)"
    echo "RUN_ID=$RUN_ID"
    exit 0
  fi
fi
if [ -z "${RESUME:-}" ]; then
  aws s3 cp --only-show-errors "$WORKD/code.tgz" "$PREFIX/code.tgz"
  aws s3 cp --only-show-errors "$WORKD/manifest.json" "$PREFIX/manifest.json"
else
  [ -f "$WORKD/code.tgz" ] && aws s3 cp --only-show-errors "$WORKD/code.tgz" "$PREFIX/code.tgz"
  aws s3 rm --only-show-errors "$PREFIX/DONE" 2>/dev/null || true; aws s3 rm --only-show-errors "$PREFIX/INTERRUPTED" 2>/dev/null || true
fi
# the cost guard (carhybrid/aws/costguard, owner 2026-11-30: spend above the cap stops everything): no launch while its
# STOP flag exists. COSTGUARD_BUCKET (aws.env) is the guard's one bucket, whichever region this launch is in.
if aws s3api head-object --bucket "${COSTGUARD_BUCKET:-$BUCKET}" --key costguard/STOP > /dev/null 2>&1; then
  say "the cost guard has stopped all runs (s3://${COSTGUARD_BUCKET:-$BUCKET}/costguard/STOP): nothing launched"; exit 1
fi
AMI=$(aws ssm get-parameter --name "$AMI_PARAM" --query Parameter.Value --output text)
IID=""
for A in "${ATTEMPTS[@]}"; do
  MARKET=(); T=${A#*:}
  [ "${A%%:*}" = spot ] && MARKET=(--instance-market-options 'MarketType=spot,SpotOptions={SpotInstanceType=one-time,InstanceInterruptionBehavior=terminate}')
  if OUTP=$(aws ec2 run-instances --image-id "$AMI" --instance-type "$T" --count 1 \
      --iam-instance-profile Name="$PROFILE_NAME" "${NET[@]}" "${KEY[@]}" "${MARKET[@]}" \
      --instance-initiated-shutdown-behavior terminate \
      --metadata-options HttpTokens=required,HttpEndpoint=enabled \
      --block-device-mappings "DeviceName=/dev/sda1,Ebs={VolumeSize=${DISK_GB:-500},VolumeType=gp3,DeleteOnTermination=true}" \
      --user-data "file://$WORKD/user_data.sh" \
      --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=carhybrid-$RUN_ID},{Key=carhybrid-run,Value=$RUN_ID}]" \
      --query 'Instances[0].InstanceId' --output text 2>&1); then
    IID=$OUTP; MKT=${A%%:*}; TYPE=$T; break
  fi
  say "$A did not start: $(echo "$OUTP" | tail -1 | cut -c1-200)"
done
[ -n "$IID" ] || { say "no instance type in the list could start (capacity or quota): nothing launched"; exit 1; }
echo "{\"run_id\": \"$RUN_ID\", \"instance_id\": \"$IID\", \"type\": \"$TYPE\", \"market\": \"$MKT\", \"region\": \"$REGION\", \"ami\": \"$AMI\", \"started\": \"$(date -u +%FT%TZ)\"}" \
  | aws s3 cp --only-show-errors - "$PREFIX/instance.json"
mkdir -p "$(dirname "$CONF")/runs"; echo "$IID" > "$(dirname "$CONF")/runs/$RUN_ID"
say "instance $IID started: $TYPE ($MKT)"
echo "RUN_ID=$RUN_ID"                                    # read by .github/workflows/carhybrid_cloud.yml
echo
echo "  status:   bash carhybrid/aws/status.sh $RUN_ID"
echo "  results:  bash carhybrid/aws/fetch.sh $RUN_ID        (into carhybrid/results/$BATCH/)"
echo "  resume:   RESUME=$RUN_ID bash carhybrid/aws/launch.sh $BATCH     (after a spot interruption or MAX_HOURS)"
echo "  stop now: aws ec2 terminate-instances --instance-ids $IID"
