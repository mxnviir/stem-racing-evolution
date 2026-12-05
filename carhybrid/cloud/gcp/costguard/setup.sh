#!/bin/bash
# Deploy the GCP cost guard (main.py, DECISIONS Z28): a Cloud Run function, called every 10 min by Cloud Scheduler.
# Idempotent; rerun it to change the cap. Needs ~/.config/carhybrid/gcp.env (gcp_setup.sh) and gcloud as a project owner.
#
#   CAP_USD=200 [BASE_USD=0] [GUARD_REGION=us-central1] bash carhybrid/cloud/gcp/costguard/setup.sh
#
# Everything it uses is inside Google's free tiers at this rate (an estimate: 4,320 calls a month, ~1 s each; one
# Scheduler job of the three free per billing account; one small function image).
set -euo pipefail
cd "$(dirname "$0")"
CONF=${CONF:-$HOME/.config/carhybrid/gcp.env}; . "$CONF"
: "${PROJECT:?}" "${BUCKET:?}"; CAP_USD=${CAP_USD:?set CAP_USD}; BASE_USD=${BASE_USD:-0}
GR=${GUARD_REGION:-us-central1}; SA=carhybrid-costguard@$PROJECT.iam.gserviceaccount.com; FN=carhybrid-costguard
say() { echo "[costguard setup] $*"; }
gcloud services enable run.googleapis.com cloudfunctions.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com cloudscheduler.googleapis.com cloudbilling.googleapis.com --project "$PROJECT"
gcloud iam service-accounts describe "$SA" --project "$PROJECT" > /dev/null 2>&1 || \
  gcloud iam service-accounts create carhybrid-costguard --project "$PROJECT" --display-name "carhybrid cost guard"
for r in roles/compute.instanceAdmin.v1 roles/compute.viewer; do       # see and delete every machine; nothing else
  gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" --role $r --condition=None > /dev/null; done
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member "serviceAccount:$SA" --role roles/storage.objectAdmin > /dev/null
# Cloud Build builds the function as the default compute service account in new projects
PN=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$PN-compute@developer.gserviceaccount.com" \
  --role roles/cloudbuild.builds.builder --condition=None > /dev/null
gcloud functions deploy $FN --gen2 --project "$PROJECT" --region "$GR" --runtime python312 --source . \
  --entry-point entry --trigger-http --no-allow-unauthenticated --service-account "$SA" --memory 512Mi \
  --timeout 300 --max-instances 1 --set-env-vars "PROJECT=$PROJECT,BUCKET=$BUCKET,CAP_USD=$CAP_USD,BASE_USD=$BASE_USD"
URL=$(gcloud functions describe $FN --gen2 --project "$PROJECT" --region "$GR" --format='value(serviceConfig.uri)')
gcloud functions add-invoker-policy-binding $FN --project "$PROJECT" --region "$GR" --member "serviceAccount:$SA" > /dev/null
if gcloud scheduler jobs describe $FN --project "$PROJECT" --location "$GR" > /dev/null 2>&1; then
  gcloud scheduler jobs update http $FN --project "$PROJECT" --location "$GR" --schedule "*/10 * * * *" --uri "$URL" \
    --http-method POST --oidc-service-account-email "$SA" --oidc-token-audience "$URL" > /dev/null
else
  gcloud scheduler jobs create http $FN --project "$PROJECT" --location "$GR" --schedule "*/10 * * * *" --uri "$URL" \
    --http-method POST --oidc-service-account-email "$SA" --oidc-token-audience "$URL" --attempt-deadline 320s > /dev/null
fi
gcloud scheduler jobs run $FN --project "$PROJECT" --location "$GR"
say "deployed: cap $CAP_USD USD, every 10 min; first run started. Ledger: gs://$BUCKET/costguard/ledger.json"
