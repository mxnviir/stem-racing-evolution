#!/bin/bash
# One-time Google Cloud setup for the DAFoam runs (carhybrid/cloud/README.md). Run on your computer with gcloud logged
# in (gcloud auth login) as a project owner. Idempotent.
#
#   PROJECT=<project id> BUCKET=<globally unique name> [REGION=northamerica-northeast2] [GITHUB_REPO=owner/name] \
#     bash carhybrid/cloud/gcp/gcp_setup.sh
#
# Creates: the bucket (uniform access, public access prevented); a VPC network "carhybrid" with NO firewall rules (no
# inbound at all; outbound allowed); a service account carhybrid-dafoam for the machines (read/write on the bucket only,
# plus a custom role that lets a machine delete itself); with GITHUB_REPO, Workload Identity Federation for GitHub
# Actions (no key in GitHub) and a launcher service account. Writes ~/.config/carhybrid/gcp.env.
set -euo pipefail
: "${PROJECT:?set PROJECT}"; : "${BUCKET:?set BUCKET}"
REGION=${REGION:-northamerica-northeast2}
CONF=${CONF:-$HOME/.config/carhybrid/gcp.env}
say() { echo "[gcp_setup] $*"; }
gcloud config set project "$PROJECT" > /dev/null
gcloud services enable compute.googleapis.com storage.googleapis.com iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com
# ---- bucket
gcloud storage buckets describe "gs://$BUCKET" > /dev/null 2>&1 || {
  gcloud storage buckets create "gs://$BUCKET" --location "$REGION" --uniform-bucket-level-access --public-access-prevention
  say "bucket gs://$BUCKET created"; }
# ---- network: no firewall rules = no inbound
gcloud compute networks describe carhybrid > /dev/null 2>&1 || {
  gcloud compute networks create carhybrid --subnet-mode auto; say "network carhybrid created (no inbound rules)"; }
# ---- the machines' service account
SA=carhybrid-dafoam@$PROJECT.iam.gserviceaccount.com
gcloud iam service-accounts describe "$SA" > /dev/null 2>&1 || {
  gcloud iam service-accounts create carhybrid-dafoam --display-name "carhybrid DAFoam machines"; say "service account $SA created"; }
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member "serviceAccount:$SA" --role roles/storage.objectAdmin > /dev/null
# a machine deletes itself, or (managed group of size 1, DECISIONS Z29) its own group when the run ends
PERMS=compute.instances.delete,compute.instances.get,compute.zoneOperations.get,compute.instanceGroupManagers.get,compute.instanceGroupManagers.update,compute.instanceGroupManagers.delete,compute.instanceGroups.delete,compute.instanceGroups.get,compute.regionOperations.get
if gcloud iam roles describe carhybridSelfDelete --project "$PROJECT" > /dev/null 2>&1; then
  gcloud iam roles update carhybridSelfDelete --project "$PROJECT" --permissions "$PERMS" --quiet > /dev/null
else
  gcloud iam roles create carhybridSelfDelete --project "$PROJECT" --title "carhybrid: a machine deletes itself" \
    --permissions "$PERMS" > /dev/null
fi
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$SA" \
  --role "projects/$PROJECT/roles/carhybridSelfDelete" --condition=None > /dev/null
# ---- GitHub Actions (optional): Workload Identity Federation, restricted to one repository
if [ -n "${GITHUB_REPO:-}" ]; then
  PN=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
  gcloud iam workload-identity-pools describe github --location global > /dev/null 2>&1 || \
    gcloud iam workload-identity-pools create github --location global --display-name "GitHub Actions"
  gcloud iam workload-identity-pools providers describe github --workload-identity-pool github --location global > /dev/null 2>&1 || \
    gcloud iam workload-identity-pools providers create-oidc github --workload-identity-pool github --location global \
      --issuer-uri https://token.actions.githubusercontent.com \
      --attribute-mapping "google.subject=assertion.sub,attribute.repository=assertion.repository" \
      --attribute-condition "assertion.repository == '$GITHUB_REPO'"
  LA=carhybrid-launcher@$PROJECT.iam.gserviceaccount.com
  gcloud iam service-accounts describe "$LA" > /dev/null 2>&1 || \
    gcloud iam service-accounts create carhybrid-launcher --display-name "carhybrid: GitHub launches DAFoam machines"
  gcloud iam service-accounts add-iam-policy-binding "$LA" --role roles/iam.workloadIdentityUser \
    --member "principalSet://iam.googleapis.com/projects/$PN/locations/global/workloadIdentityPools/github/attribute.repository/$GITHUB_REPO" > /dev/null
  gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$LA" --role roles/compute.instanceAdmin.v1 --condition=None > /dev/null
  gcloud iam service-accounts add-iam-policy-binding "$SA" --member "serviceAccount:$LA" --role roles/iam.serviceAccountUser > /dev/null
  gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member "serviceAccount:$LA" --role roles/storage.objectAdmin > /dev/null
  say "GitHub: repository variables (not secrets) CARHYBRID_CLOUD=gcp CARHYBRID_GCP_PROJECT=$PROJECT CARHYBRID_GCP_BUCKET=$BUCKET"
  say "  CARHYBRID_GCP_SA=$SA CARHYBRID_GCP_LAUNCHER=$LA"
  say "  CARHYBRID_GCP_WIF=projects/$PN/locations/global/workloadIdentityPools/github/providers/github"
fi
mkdir -p "$(dirname "$CONF")"
cat > "$CONF" <<EOF
# written by carhybrid/cloud/gcp/gcp_setup.sh $(date -u +%FT%TZ)
PROJECT=$PROJECT
BUCKET=$BUCKET
SA_EMAIL=$SA
NETWORK=carhybrid
REGION=$REGION
ZONES=$(gcloud compute zones list --filter="region~$REGION\$" --format="value(name)" | sort | paste -sd,)
EOF
say "config written to $CONF"; cat "$CONF"
say "check the spot quota for the machine family (IAM & Admin -> Quotas: 'Preemptible CPUs' and the family's CPUs in $REGION)"
