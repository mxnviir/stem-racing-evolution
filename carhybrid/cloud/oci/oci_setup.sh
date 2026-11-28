#!/bin/bash
# One-time Oracle Cloud setup for the DAFoam runs (carhybrid/cloud/README.md). Run on your computer with the OCI CLI
# configured (oci setup config) as a user who may manage the compartment and, for the policies, the tenancy's IAM.
# Idempotent.
#
#   COMPARTMENT_ID=<ocid> BUCKET=<name> [TENANCY_ID=<ocid>] bash carhybrid/cloud/oci/oci_setup.sh
#
# Creates in the compartment: the bucket (no public access); a VCN "carhybrid" with an internet gateway and a public
# subnet whose security list allows ALL outbound and NO inbound; a dynamic group "carhybrid-dafoam" (instances tagged
# carhybrid-run in this compartment) and a policy: its machines may read/write the bucket's objects and terminate
# themselves. Writes ~/.config/carhybrid/oci.env.
set -euo pipefail
: "${COMPARTMENT_ID:?set COMPARTMENT_ID}"; : "${BUCKET:?set BUCKET}"
CONF=${CONF:-$HOME/.config/carhybrid/oci.env}
TENANCY_ID=${TENANCY_ID:-$(awk -F= '/^tenancy/{print $2; exit}' ~/.oci/config | tr -d ' ')}
say() { echo "[oci_setup] $*"; }
q() { oci "$@" --raw-output 2>/dev/null; }
NS=$(oci os ns get --query data --raw-output)
# ---- bucket
oci os bucket get --bucket-name "$BUCKET" > /dev/null 2>&1 || {
  oci os bucket create --compartment-id "$COMPARTMENT_ID" --name "$BUCKET" --public-access-type NoPublicAccess > /dev/null
  say "bucket $BUCKET created"; }
# ---- network: outbound only
VCN=$(q network vcn list --compartment-id "$COMPARTMENT_ID" --display-name carhybrid --query 'data[0].id')
if [ -z "$VCN" ] || [ "$VCN" = null ]; then
  VCN=$(q network vcn create --compartment-id "$COMPARTMENT_ID" --display-name carhybrid --cidr-blocks '["10.42.0.0/16"]' \
        --wait-for-state AVAILABLE --query data.id)
  IGW=$(q network internet-gateway create --compartment-id "$COMPARTMENT_ID" --vcn-id "$VCN" --is-enabled true \
        --display-name carhybrid --wait-for-state AVAILABLE --query data.id)
  RT=$(q network route-table create --compartment-id "$COMPARTMENT_ID" --vcn-id "$VCN" --display-name carhybrid \
       --route-rules "[{\"destination\": \"0.0.0.0/0\", \"networkEntityId\": \"$IGW\"}]" --wait-for-state AVAILABLE --query data.id)
  SL=$(q network security-list create --compartment-id "$COMPARTMENT_ID" --vcn-id "$VCN" --display-name carhybrid \
       --egress-security-rules '[{"destination": "0.0.0.0/0", "protocol": "all"}]' --ingress-security-rules '[]' \
       --wait-for-state AVAILABLE --query data.id)
  oci network subnet create --compartment-id "$COMPARTMENT_ID" --vcn-id "$VCN" --display-name carhybrid \
    --cidr-block 10.42.0.0/24 --route-table-id "$RT" --security-list-ids "[\"$SL\"]" --wait-for-state AVAILABLE > /dev/null
  say "VCN carhybrid created (outbound only)"
fi
SUBNET=$(q network subnet list --compartment-id "$COMPARTMENT_ID" --vcn-id "$VCN" --display-name carhybrid --query 'data[0].id')
# ---- identity: the machines' own principal (dynamic group) and what it may do
DG_RULE="ALL {instance.compartment.id = '$COMPARTMENT_ID'}"      # freeform tags cannot be matched: the compartment
q iam dynamic-group list --compartment-id "$TENANCY_ID" --name carhybrid-dafoam --query 'data[0].id' | grep -q ocid1 || {
  oci iam dynamic-group create --compartment-id "$TENANCY_ID" --name carhybrid-dafoam \
    --description "carhybrid DAFoam machines" --matching-rule "$DG_RULE" > /dev/null
  say "dynamic group carhybrid-dafoam created"; }
STMTS="[\"Allow dynamic-group carhybrid-dafoam to manage objects in compartment id $COMPARTMENT_ID where target.bucket.name = '$BUCKET'\",
        \"Allow dynamic-group carhybrid-dafoam to read buckets in compartment id $COMPARTMENT_ID where target.bucket.name = '$BUCKET'\",
        \"Allow dynamic-group carhybrid-dafoam to manage instances in compartment id $COMPARTMENT_ID where request.permission = 'INSTANCE_DELETE'\"]"
q iam policy list --compartment-id "$COMPARTMENT_ID" --name carhybrid-dafoam --query 'data[0].id' | grep -q ocid1 || {
  oci iam policy create --compartment-id "$COMPARTMENT_ID" --name carhybrid-dafoam \
    --description "carhybrid DAFoam machines: the bucket, and terminating themselves" --statements "$STMTS" > /dev/null
  say "policy carhybrid-dafoam created"; }
ADS=$(oci iam availability-domain list --compartment-id "$TENANCY_ID" --query 'join(`,`, data[].name)' --raw-output)
mkdir -p "$(dirname "$CONF")"
cat > "$CONF" <<EOF
# written by carhybrid/cloud/oci/oci_setup.sh $(date -u +%FT%TZ)
COMPARTMENT_ID=$COMPARTMENT_ID
SUBNET_ID=$SUBNET
ADS=$ADS
BUCKET=$BUCKET
OCI_NS=$NS
EOF
say "config written to $CONF"; cat "$CONF"
say "check the service limits for the shape (Governance -> Limits: 'Standard E5 cores' / 'preemptible cores') in each AD"
say "GitHub (optional): secrets OCI_CLI_USER, OCI_CLI_TENANCY, OCI_CLI_FINGERPRINT, OCI_CLI_KEY_CONTENT, OCI_CLI_REGION"
say "  and variables CARHYBRID_CLOUD=oci, CARHYBRID_OCI_COMPARTMENT, CARHYBRID_OCI_SUBNET, CARHYBRID_OCI_ADS, CARHYBRID_OCI_BUCKET, CARHYBRID_OCI_NS"
