#!/bin/bash
# Copy a GCP or OCI run's results into carhybrid/results/<batch>/ (as carhybrid/aws/fetch.sh does for AWS); then review
# and commit, or let carhybrid_cloud.yml do it.
#   bash carhybrid/cloud/fetch.sh <gcp|oci> <run_id>
set -euo pipefail
CLOUD=${1:?usage: fetch.sh <gcp|oci> <run_id>}; RUN=${2:?run id}
CONF=${CONF:-$HOME/.config/carhybrid/$CLOUD.env}; . "$CONF"
case $CLOUD in gcp) STORE=gs://$BUCKET;; oci) STORE=oci://$BUCKET; export OCI_NS;; *) echo "gcp or oci"; exit 2;; esac
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/store.sh"
cd "$(git rev-parse --show-toplevel)"
P=$STORE/runs/$RUN
BATCH=$(store_cp "$P/manifest.json" - | python3 -c "import json,sys; print(json.load(sys.stdin)['batch'])")
D=${RESULTS_DIR:-carhybrid/results/$BATCH}   # RESULTS_DIR: another folder, e.g. not to overwrite another cloud's run of the same batch
mkdir -p "$D/_cloud/$RUN"
CASES=$(store_cp "$P/manifest.json" - | python3 -c "import json,sys; print(' '.join(c['name'] for c in json.load(sys.stdin)['cases']))")
for C in $CASES; do
  for F in $(store_ls "$P/out/$C/"); do
    case "$F" in *.json|*.log|*.out|*.md|*.png|*.npz) mkdir -p "$D/$C"; store_cp "$P/out/$C/$F" "$D/$C/$F" ;; esac
  done
done
for f in manifest.json status.json instance.log boot.log DONE instance.json; do store_cp "$P/$f" "$D/_cloud/$RUN/$f" 2>/dev/null || true; done
find "$D" -name "*.npz" -size +90M -print -delete | sed 's/^/too large for git, left in the bucket: /'
echo "fetched into $D:"; ls "$D"
