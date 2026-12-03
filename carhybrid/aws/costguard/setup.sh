#!/bin/bash
# Deploy (or update) the carhybrid cost guard (handler.py): a Lambda in us-east-1 run every 10 minutes that estimates
# the campaign's spend from its own ledger and, at CAP_USD, keeps the disks, terminates every carhybrid instance in
# REGIONS and writes s3://$LEDGER_BUCKET/costguard/STOP. Idempotent.
#   LEDGER_BUCKET=<bucket> [CAP_USD=120] [REGIONS=us-east-1,ap-south-1] [BASE_USD=0] [DRY_RUN=0] bash carhybrid/aws/costguard/setup.sh
set -euo pipefail
export AWS_DEFAULT_REGION=us-east-1
: "${LEDGER_BUCKET:?set LEDGER_BUCKET}"
NAME=carhybrid-costguard; HERE=$(cd "$(dirname "$0")" && pwd)
ACCT=$(aws sts get-caller-identity --query Account --output text)
say() { echo "[costguard] $*"; }
TRUST='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
aws iam get-role --role-name $NAME > /dev/null 2>&1 || { aws iam create-role --role-name $NAME --assume-role-policy-document "$TRUST" \
  --description "carhybrid cost guard Lambda" > /dev/null; say "role created"; sleep 10; }
aws iam put-role-policy --role-name $NAME --policy-name $NAME --policy-document '{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["ec2:DescribeInstances","ec2:DescribeVolumes","ec2:DescribeSpotPriceHistory"],"Resource":"*"},
 {"Effect":"Allow","Action":["ec2:TerminateInstances","ec2:ModifyInstanceAttribute"],"Resource":"*",
  "Condition":{"StringLike":{"ec2:ResourceTag/carhybrid-run":"*"}}},
 {"Effect":"Allow","Action":["s3:GetObject","s3:PutObject"],"Resource":"arn:aws:s3:::'"$LEDGER_BUCKET"'/costguard/*"},
 {"Effect":"Allow","Action":["s3:ListBucket"],"Resource":"arn:aws:s3:::'"$LEDGER_BUCKET"'"},
 {"Effect":"Allow","Action":["logs:CreateLogGroup","logs:CreateLogStream","logs:PutLogEvents"],"Resource":"*"}]}'
ZIP=$(mktemp -d)/f.zip; (cd "$HERE" && python3 -c "import zipfile,sys; z=zipfile.ZipFile(sys.argv[1],'w'); z.write('handler.py'); z.close()" "$ZIP")
ENV=$(python3 -c "import json, sys; print(json.dumps({'Variables': dict(zip(['LEDGER_BUCKET', 'CAP_USD', 'REGIONS', 'BASE_USD', 'DRY_RUN'], sys.argv[1:]))}))" \
      "$LEDGER_BUCKET" "${CAP_USD:-120}" "${REGIONS:-us-east-1,ap-south-1}" "${BASE_USD:-0}" "${DRY_RUN:-0}")
if aws lambda get-function --function-name $NAME > /dev/null 2>&1; then
  aws lambda update-function-code --function-name $NAME --zip-file "fileb://$ZIP" > /dev/null
  aws lambda wait function-updated --function-name $NAME
  aws lambda update-function-configuration --function-name $NAME --environment "$ENV" --timeout 120 > /dev/null
  say "function updated"
else
  aws lambda create-function --function-name $NAME --runtime python3.12 --handler handler.handler --timeout 120 \
    --role arn:aws:iam::$ACCT:role/$NAME --zip-file "fileb://$ZIP" --environment "$ENV" > /dev/null
  say "function created"
fi
aws lambda wait function-updated --function-name $NAME 2>/dev/null || aws lambda wait function-active --function-name $NAME
ARN=$(aws lambda get-function --function-name $NAME --query Configuration.FunctionArn --output text)
aws events put-rule --name $NAME --schedule-expression "rate(10 minutes)" --state ENABLED > /dev/null
aws lambda add-permission --function-name $NAME --statement-id events --action lambda:InvokeFunction \
  --principal events.amazonaws.com --source-arn "arn:aws:events:us-east-1:$ACCT:rule/$NAME" > /dev/null 2>&1 || true
aws events put-targets --rule $NAME --targets "Id=1,Arn=$ARN" > /dev/null
say "scheduled every 10 min; cap ${CAP_USD:-120} USD; regions ${REGIONS:-us-east-1,ap-south-1}; dry run ${DRY_RUN:-0}"
