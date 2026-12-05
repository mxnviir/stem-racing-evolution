#!/bin/bash
# Where a GCP or OCI run is (AWS: carhybrid/aws/status.sh). On your computer:
#   bash carhybrid/cloud/status.sh <gcp|oci> <run_id>
set -uo pipefail
CLOUD=${1:?usage: status.sh <gcp|oci> <run_id>}; RUN=${2:?run id}
. "$HOME/.config/carhybrid/$CLOUD.env"
case $CLOUD in gcp) STORE=gs://$BUCKET;; oci) STORE=oci://$BUCKET; export OCI_NS;; *) echo "gcp or oci"; exit 2;; esac
. "$(dirname "$0")/store.sh"
P=$STORE/runs/$RUN
INFO=$(store_cp "$P/instance.json" - 2>/dev/null)
IID=$(python3 -c "import json,sys; print(json.loads(sys.argv[1])['instance_id'])" "$INFO" 2>/dev/null)
case $CLOUD in
  gcp) G=$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get('group',''))" "$INFO" 2>/dev/null)
       if [ -n "$G" ]; then         # a managed group of one machine (gcp/launch.sh, DECISIONS Z29)
         RG=$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get('region',''))" "$INFO" 2>/dev/null)
         IID=$G; ST=$(gcloud compute instance-groups managed list-instances "$G" --region "$RG" --project "$PROJECT" \
           --format='value(name,instance.scope().segment(1),instanceStatus)' 2>/dev/null | tr '\t\n' '  ')
         [ -n "$ST" ] || ST="no machine (group ended or not found in $RG)"
       else
         ZONE=$(python3 -c "import json,sys; print(json.loads(sys.argv[1]).get('zone',''))" "$INFO" 2>/dev/null)
         ST=$(gcloud compute instances describe "$IID" --zone "$ZONE" --project "$PROJECT" --format='value(status)' 2>/dev/null || echo gone)
       fi ;;
  oci) ST=$(oci compute instance get --instance-id "$IID" --query 'data."lifecycle-state"' --raw-output 2>/dev/null || echo gone) ;;
esac
echo "run $RUN  machine ${IID:-?}: $ST"
store_exists "$P/DONE" && echo "(batch ended: $(store_cp "$P/DONE" -))"
echo "=== status"; store_cp "$P/status.json" - 2>/dev/null || echo "(no status yet: booting / installing)"
echo; echo "=== instance log (tail)"; store_cp "$P/instance.log" - 2>/dev/null | tail -15
[ "$CLOUD" = gcp ] && { echo "=== progress"; store_cp "$P/progress.txt" - 2>/dev/null; }
echo "=== running case (tail)"; store_cp "$P/current_job.log" - 2>/dev/null | tail -"${TAIL:-25}"
store_cp "$P/boot.log" - 2>/dev/null | tail -20 | sed 's/^/boot: /'
