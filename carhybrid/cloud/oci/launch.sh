#!/bin/bash
# Launch one batch of production-mesh DAFoam cases on Oracle Cloud (OCI Compute, preemptible by default): the same
# batch, code, runner (carhybrid/aws/instance_run.sh) and results layout as the AWS launcher. carhybrid/cloud/README.md.
#
#   bash carhybrid/cloud/oci/launch.sh <batch>
#
# Environment (optional): SHAPES (comma list, default VM.Standard.E5.Flex,VM.Standard.E4.Flex), OCPUS (64 = 128 vCPU),
#   MEM_GB (512), ADS (availability domains, comma list), SPOT=0 (on-demand), RESUME=<run_id>, MAX_HOURS, DISK_GB (500),
#   WORKER=1, DRY_RUN=1.
# Needs ~/.config/carhybrid/oci.env from oci_setup.sh (COMPARTMENT_ID, SUBNET_ID, ADS, BUCKET, OCI_NS).
set -euo pipefail
BATCH=${1:?usage: launch.sh <batch>}
ROOT=$(git rev-parse --show-toplevel); cd "$ROOT"
CONF=${CONF:-$HOME/.config/carhybrid/oci.env}
if [ "${DRY_RUN:-0}" != 1 ]; then [ -f "$CONF" ] || { echo "no $CONF: run carhybrid/cloud/oci/oci_setup.sh first"; exit 1; }; fi
[ -f "$CONF" ] && . "$CONF"
BUCKET=${BUCKET:-dry-run-bucket}; COMPARTMENT_ID=${COMPARTMENT_ID:-ocid1.compartment.dry}; SUBNET_ID=${SUBNET_ID:-ocid1.subnet.dry}
export OCI_NS=${OCI_NS:-}
STORE=oci://$BUCKET
OCI_CLI_AUTH_INSTANCE=instance_principal                 # the machine's own identity (oci_setup.sh's dynamic group)
WORKD=$(mktemp -d); trap 'rm -rf "$WORKD"' EXIT
. carhybrid/cloud/common.sh
package
SHAPES=${SHAPES:-VM.Standard.E5.Flex,VM.Standard.E4.Flex}
OCPUS=${OCPUS:-64}; MEM_GB=${MEM_GB:-512}
[ "$BATCH" = aws_smoke ] && { OCPUS=${OCPUS_SMOKE:-8}; MEM_GB=${MEM_SMOKE_GB:-64}; }
# OCI has no maximum run duration: the boot script starts a timer that terminates the machine after MAX_HOURS
boot_script oci "$WORKD/user_data.sh" "apt-get update -q && apt-get install -y -q python3-venv curl
python3 -m venv /opt/ocicli && /opt/ocicli/bin/pip install -q oci-cli
( sleep \$(( $MAX_HOURS * 3600 )); oci compute instance terminate --force --auth instance_principal \\
    --instance-id \$(curl -s -H 'Authorization: Bearer Oracle' http://169.254.169.254/opc/v2/instance/id); shutdown -h now ) &"
NAME=$(name_of)
say "batch $BATCH -> run $RUN_ID ($NCASES cases) as $NAME; shapes $SHAPES ($OCPUS OCPU, $MEM_GB GB); hard stop $MAX_HOURS h; $STORE/runs/$RUN_ID/"
if [ "${DRY_RUN:-0}" = 1 ]; then say "DRY_RUN: user data"; head -30 "$WORKD/user_data.sh"; exit 0; fi
queue_if_worker
upload
PRE=(--preemptible-instance-config '{"preemptionAction": {"type": "TERMINATE", "preserveBootVolume": false}}')
[ "${SPOT:-1}" = 1 ] || PRE=()
IID=""
IFS=, read -r -a SL <<< "$SHAPES"; IFS=, read -r -a AL <<< "${ADS:?set ADS (availability domains) in $CONF}"
for SH in "${SL[@]}"; do
  IMG=${IMAGE_ID:-$(oci compute image list --compartment-id "$COMPARTMENT_ID" --operating-system "Canonical Ubuntu" \
        --operating-system-version "24.04" --shape "$SH" --sort-by TIMECREATED --sort-order DESC --limit 1 \
        --query 'data[0].id' --raw-output)}
  for AD in "${AL[@]}"; do
    if OUTP=$(oci compute instance launch --availability-domain "$AD" --compartment-id "$COMPARTMENT_ID" --shape "$SH" \
        --shape-config "{\"ocpus\": $OCPUS, \"memoryInGBs\": $MEM_GB}" --image-id "$IMG" --subnet-id "$SUBNET_ID" \
        --assign-public-ip true --boot-volume-size-in-gbs "${DISK_GB:-500}" --user-data-file "$WORKD/user_data.sh" \
        --display-name "$NAME" --freeform-tags "{\"carhybrid-run\": \"$RUN_ID\"}" "${PRE[@]}" \
        --query 'data.id' --raw-output 2>&1); then
      IID=$OUTP; STARTED="$AD:$SH"; break 2
    fi
    say "$SH in $AD did not start: $(echo "$OUTP" | tail -1 | cut -c1-200)"
  done
done
[ -n "$IID" ] || { say "no shape / availability domain could start (capacity or limits): nothing launched"; exit 1; }
echo "{\"run_id\": \"$RUN_ID\", \"instance_id\": \"$IID\", \"ad\": \"${STARTED%%:*}\", \"shape\": \"${STARTED#*:}\", \"cloud\": \"oci\", \"started\": \"$(date -u +%FT%TZ)\"}" \
  | store_cp - "$PREFIX/instance.json"
say "machine $IID started: ${STARTED#*:} in ${STARTED%%:*}"
echo "RUN_ID=$RUN_ID"
echo "  status:  bash carhybrid/cloud/status.sh oci $RUN_ID"
echo "  results: bash carhybrid/cloud/fetch.sh oci $RUN_ID"
echo "  stop:    oci compute instance terminate --instance-id $IID --force"
