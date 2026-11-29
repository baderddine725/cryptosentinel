#!/bin/bash
# CryptoSentinel - deploy and manage the WHOLE platform from one YAML (standard AWS account).
# Run from the repo root, on the laptop (Git Bash / WSL, after "aws login") or in CloudShell.
#
#   bash infra/cloudformation/deploy.sh up            create or update the stack
#   bash infra/cloudformation/deploy.sh status        what is deployed, instance state, links
#   bash infra/cloudformation/deploy.sh stop | start  stop / start the EC2 instance (stopped = no compute cost)
#   bash infra/cloudformation/deploy.sh serve <xgb_model_s3> <anomaly_model_s3>  trained models -> endpoints
#   bash infra/cloudformation/deploy.sh unserve       remove the endpoints (keeps everything else)
#   bash infra/cloudformation/deploy.sh down          delete everything except the S3 data lake
#
# Settings (environment, all optional): AWS_PROFILE, AWS_REGION (default: the profile's region,
# else eu-north-1), BUCKET (default cryptosentinel-<account>-<region>).
set -uo pipefail
export AWS_REGION=${AWS_REGION:-$(aws configure get region 2>/dev/null)}
export AWS_REGION=${AWS_REGION:-eu-north-1}
export AWS_DEFAULT_REGION=$AWS_REGION
export AWS_PAGER=""
STACK=cryptosentinel
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
TEMPLATE="$HERE/cryptosentinel.yaml"
die() { echo "[FAIL] $*"; exit 1; }

ACCOUNT=$(aws sts get-caller-identity --query Account --output text 2>/dev/null) \
  || die "AWS CLI not logged in: run  aws login"
BUCKET=${BUCKET:-cryptosentinel-$ACCOUNT-$AWS_REGION}

out() { aws cloudformation describe-stacks --stack-name $STACK \
          --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null; }
stack_exists() { aws cloudformation describe-stacks --stack-name $STACK >/dev/null 2>&1; }

deploy() {  # "Key=Value" overrides; on an update, parameters not listed keep their previous value
  aws cloudformation deploy --stack-name $STACK --template-file "$TEMPLATE" \
    --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
    --parameter-overrides "$@" --tags project=cryptosentinel \
    || die "deployment failed: CloudFormation console -> $STACK -> Events shows the failing resource"
}

# SageMaker's XGBoost and scikit-learn images live in a per-region AWS account
# (the same one for both). Versions must match requirements-train.txt.
image_account() {
  case "$AWS_REGION" in
    eu-north-1) echo 662702820516 ;;  us-east-1) echo 683313688378 ;;
    eu-west-1)  echo 141502667606 ;;  eu-central-1) echo 492215442770 ;;
    *) echo "" ;;
  esac
}
algo_image() {  # $1 = xgboost | sklearn
  local acct; acct=$(image_account)
  [ -n "$acct" ] || return 0
  [ "$1" = xgboost ] && echo "$acct.dkr.ecr.$AWS_REGION.amazonaws.com/sagemaker-xgboost:1.7-1" \
                     || echo "$acct.dkr.ecr.$AWS_REGION.amazonaws.com/sagemaker-scikit-learn:1.2-1-cpu-py3"
}

budget() {  # $1 = e-mail. Monthly $50 budget, e-mails at $10/$25/$40 actual + forecast > $50.
  local name=cryptosentinel-monthly n subs="[{\"SubscriptionType\":\"EMAIL\",\"Address\":\"$1\"}]" notes=""
  if aws budgets describe-budget --account-id "$ACCOUNT" --budget-name $name >/dev/null 2>&1; then
    echo "budget $name exists"; return
  fi
  for n in "ACTUAL GREATER_THAN 10 ABSOLUTE_VALUE" "ACTUAL GREATER_THAN 25 ABSOLUTE_VALUE" \
           "ACTUAL GREATER_THAN 40 ABSOLUTE_VALUE" "FORECASTED GREATER_THAN 100 PERCENTAGE"; do
    set -- $n
    notes+="${notes:+,}{\"Notification\":{\"NotificationType\":\"$1\",\"ComparisonOperator\":\"$2\",\"Threshold\":$3,\"ThresholdType\":\"$4\"},\"Subscribers\":$subs}"
  done
  aws budgets create-budget --account-id "$ACCOUNT" \
    --budget "{\"BudgetName\":\"$name\",\"BudgetType\":\"COST\",\"TimeUnit\":\"MONTHLY\",\"BudgetLimit\":{\"Amount\":\"50\",\"Unit\":\"USD\"}}" \
    --notifications-with-subscribers "[$notes]" \
    && echo "budget $name created: e-mails at \$10, \$25, \$40 and if the forecast passes \$50" \
    || echo "[warn] budget not created: add it in Billing -> Budgets"
}

case "${1:-}" in
  up)
    echo "account $ACCOUNT | region $AWS_REGION | bucket $BUCKET"
    read -rp "Your laptop public IP (see checkip.amazonaws.com): " ip
    case "$ip" in */*) ;; *) ip="$ip/32" ;; esac
    read -rp "E-mail for alerts + budget warnings (empty = none): " email
    read -rp "LLM: bedrock | groq | none [bedrock]: " llm; llm=${llm:-bedrock}
    model="eu.amazon.nova-lite-v1:0"; key=""
    case "$AWS_REGION" in us-*) model="us.amazon.nova-lite-v1:0" ;; esac
    if [ "$llm" = groq ]; then
      read -rsp "Groq API key: " key; echo; model="openai/gpt-oss-120b"
    fi
    if aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then make_bucket=false; else make_bucket=true; fi
    deploy "MyIp=$ip" "AlertEmail=$email" "LlmProvider=$llm" "LlmModel=$model" "LlmApiKey=$key" \
           "CreateBucket=$make_bucket" "BucketName=$BUCKET"
    aws s3 cp "$ROOT/processing/glue_klines.py" "s3://$BUCKET/code/glue_klines.py" >/dev/null \
      && echo "Glue script -> s3://$BUCKET/code/glue_klines.py"
    [ -n "$email" ] && budget "$email"
    echo; echo "Deployed. The instance installs itself in ~5 min (log: /var/log/cs-bootstrap.log)."
    [ -n "$email" ] && echo "Confirm the SNS e-mail (check spam)."
    bash "$0" status ;;

  status)
    stack_exists || die "no stack yet: bash infra/cloudformation/deploy.sh up"
    aws cloudformation describe-stacks --stack-name $STACK --query 'Stacks[0].StackStatus' --output text
    iid=$(out InstanceId)
    echo "instance $iid: $(aws ec2 describe-instances --instance-ids "$iid" \
         --query 'Reservations[0].Instances[0].State.Name' --output text)"
    aws cloudformation describe-stacks --stack-name $STACK --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output table
    aws sagemaker list-endpoints --query 'Endpoints[].[EndpointName,EndpointStatus]' --output table ;;

  stop)  aws ec2 stop-instances  --instance-ids "$(out InstanceId)" --output table ;;
  start) aws ec2 start-instances --instance-ids "$(out InstanceId)" --output table
         aws ec2 wait instance-running --instance-ids "$(out InstanceId)"
         echo "running at $(aws ec2 describe-instances --instance-ids "$(out InstanceId)" \
              --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)"
         echo "shell: $(out Shell)" ;;

  serve)
    [ -n "${2:-}" ] && [ -n "${3:-}" ] || die "usage: deploy.sh serve s3://.../xgb/model.tar.gz s3://.../anomaly/model.tar.gz  (printed by ml/train.py)"
    xgb_img=${XGB_IMAGE:-$(algo_image xgboost)}; sk_img=${ANOMALY_IMAGE:-$(algo_image sklearn)}
    [ -n "$xgb_img" ] && [ -n "$sk_img" ] || die "set XGB_IMAGE / ANOMALY_IMAGE for $AWS_REGION"
    deploy "XgbModelDataUrl=$2" "AnomalyModelDataUrl=$3" "XgbImage=$xgb_img" "AnomalyImage=$sk_img"
    echo "Endpoints cs-xgb + cs-anomaly: serverless, billed per request." ;;

  unserve) deploy "XgbModelDataUrl=" "AnomalyModelDataUrl=" ;;

  down)
    read -rp "Delete the whole stack (the S3 data lake s3://$BUCKET is KEPT)? type yes: " ok
    [ "$ok" = "yes" ] || exit 0
    aws cloudformation delete-stack --stack-name $STACK
    aws cloudformation wait stack-delete-complete --stack-name $STACK \
      && echo "deleted. Only s3://$BUCKET remains (next 'up' reuses it)." ;;

  *) sed -n '2,14p' "$0" ;;
esac
