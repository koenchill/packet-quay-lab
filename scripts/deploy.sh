#!/usr/bin/env bash
# Run from the repository root on the GitHub runner.
set -euo pipefail
: "${AWS_REGION:?}" "${ARTIFACT_BUCKET:?}" "${GITHUB_SHA:?}" "${EXPECTED_ACCOUNT:?}"
[[ "$GITHUB_SHA" =~ ^[0-9a-f]{40}$ ]]
[[ "$ARTIFACT_BUCKET" =~ ^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$ ]]
[[ "$AWS_REGION" =~ ^[a-z]{2}(-[a-z]+)+-[0-9]+$ ]]
# Quay Console always sits in the public subnet with an Elastic IP. Port 443 stays closed to the internet
# unless CONSOLE_ALLOWED_CIDR names one workstation or a small network that may connect.
client_cidr=${CONSOLE_ALLOWED_CIDR:-}
if [[ -n "$client_cidr" ]]; then
  [[ "$client_cidr" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}/(2[4-9]|3[0-2])$ && "$client_cidr" != 0.* ]] || {
    echo "CONSOLE_ALLOWED_CIDR must be an IPv4 CIDR between /24 and /32, not an open range" >&2
    exit 2
  }
fi
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$EXPECTED_ACCOUNT" ]]
export AWS_PAGER=""
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
key="packetquay/releases/$GITHUB_SHA.tar.gz"
tar --exclude='__pycache__' -czf "$tmp/release.tar.gz" app scripts/install.sh scripts/tls.sh
aws s3 cp "$tmp/release.tar.gz" "s3://$ARTIFACT_BUCKET/$key" --only-show-errors

deploy() {
  local name=$1
  shift
  local role_args=()
  if [[ -n "${CFN_ROLE_ARN:-}" ]]; then role_args=(--role-arn "$CFN_ROLE_ARN"); fi
  # A stack whose first creation failed cannot be updated; remove it so the rerun can create it.
  local status
  status=$(aws cloudformation describe-stacks --stack-name "packetquay-$name" \
    --query 'Stacks[0].StackStatus' --output text 2>/dev/null || true)
  if [[ "$status" == ROLLBACK_COMPLETE ]]; then
    echo "Removing failed stack packetquay-$name before retrying"
    aws cloudformation delete-stack --stack-name "packetquay-$name"
    aws cloudformation wait stack-delete-complete --stack-name "packetquay-$name"
  fi
  aws cloudformation deploy --stack-name "packetquay-$name" --template-file "infra/$name.json" \
    --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset --tags Project=PacketQuay \
    "${role_args[@]}" "$@"
}

output() {
  local value
  value=$(aws cloudformation describe-stacks --stack-name "packetquay-$1" \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue | [0]" --output text)
  [[ -n "$value" && "$value" != None ]] || { echo "Missing $1 output $2" >&2; return 1; }
  printf '%s' "$value"
}

parameters() {
  local stack=$1 key
  shift
  for key; do
    local value
    value=$(output "$stack" "$key") || return
    printf '%s=%s\n' "$key" "$value"
  done
}

wait_online() {
  local id=$1
  for ((attempt=0; attempt<60; attempt++)); do
    if [[ "$(aws ssm describe-instance-information --filters "Key=InstanceIds,Values=$id" \
      --query 'InstanceInformationList[0].PingStatus' --output text)" == Online ]]; then return; fi
    sleep 10
  done
  echo "Systems Manager did not register $id" >&2
  return 1
}

run_remote() {
  local id=$1 command=$2 command_id state
  command_id=$(aws ssm send-command --instance-ids "$id" --document-name AWS-RunShellScript \
    --parameters "$(jq -cn --arg cmd "$command" '{commands:[$cmd], executionTimeout:["900"]}')" \
    --query 'Command.CommandId' --output text)
  for ((attempt=0; attempt<120; attempt++)); do
    state=$(aws ssm get-command-invocation --command-id "$command_id" --instance-id "$id" \
      --query Status --output text 2>"$tmp/ssm-error") || {
      if ! grep -q InvocationDoesNotExist "$tmp/ssm-error"; then cat "$tmp/ssm-error" >&2; return 1; fi
      state=Pending
    }
    case "$state" in
      Success)
        aws ssm get-command-invocation --command-id "$command_id" --instance-id "$id" \
          --query StandardOutputContent --output text
        return ;;
      Pending|InProgress|Delayed|Cancelling) sleep 8 ;;
      *)
        echo "SSM command $command_id on $id: $state" >&2
        aws ssm get-command-invocation --command-id "$command_id" --instance-id "$id" \
          --query StandardErrorContent --output text >&2
        return 1 ;;
    esac
  done
  echo "SSM command $command_id did not finish in time" >&2
  return 1
}

install_node() {
  local id=$1 role=$2 args
  shift 2
  printf -v args '%q ' "$role" "$@"
  # Systems Manager shells do not always carry a region, and install.sh calls the AWS CLI on the node.
  run_remote "$id" "set -eu
export AWS_DEFAULT_REGION='$AWS_REGION'
release_dir=\$(mktemp -d)
trap 'rm -rf \"\$release_dir\"' EXIT
aws s3 cp 's3://$ARTIFACT_BUCKET/$key' \"\$release_dir/release.tar.gz\" --only-show-errors
tar -xzf \"\$release_dir/release.tar.gz\" -C \"\$release_dir\"
bash \"\$release_dir/scripts/install.sh\" $args" >&2
}

deploy foundation --parameter-overrides "ConsoleClientCidr=$client_cidr"
db_params=$(parameters foundation DbASubnet DbBSubnet DbGroup)
mapfile -t db_inputs <<< "$db_params"
deploy database --parameter-overrides "${db_inputs[@]}"
node_params=$(parameters foundation AppSubnet PublicSubnet Zone ConsoleGroup RelayGroup BeaconGroup)
secret_params=$(parameters database AdminSecret AppSecret)
mapfile -t node_inputs <<< "$node_params"$'\n'"$secret_params"
# Pass the pinned AMI explicitly: an existing stack otherwise keeps its previously stored Ami value.
deploy nodes --parameter-overrides "${node_inputs[@]}" "Bucket=$ARTIFACT_BUCKET" "Ami=${NODE_AMI_ID:-ami-0aacbf72109c53c0c}"
relay=$(output nodes Relay)
console=$(output nodes Console)
beacon=$(output nodes Beacon)
for id in "$relay" "$console" "$beacon"; do wait_online "$id"; done

db_host=$(output database DbHost)
admin_secret=$(output database AdminSecret)
app_secret=$(output database AppSecret)
install_node "$relay" relay "$db_host" "$admin_secret" "$app_secret"
install_node "$console" console
install_node "$beacon" beacon
run_remote "$console" "cat /etc/packetquay/tls/ca.pem" > "$tmp/lab-ca.pem"
openssl x509 -in "$tmp/lab-ca.pem" -noout
certificate=$(base64 -w0 "$tmp/lab-ca.pem")
run_remote "$beacon" "set -eu
printf '%s' '$certificate' | base64 -d > /opt/packetquay/lab-ca.pem
curl -fsS --noproxy '*' --retry 5 --retry-all-errors --max-time 8 --cacert /opt/packetquay/lab-ca.pem https://console.packetquay.example.test/ -o /opt/packetquay/console-smoke.html
grep -q 'Quay Console' /opt/packetquay/console-smoke.html
python3 /opt/packetquay/app/beacon/beacon.py --relay http://relay.packetquay.example.test:8080 --console https://console.packetquay.example.test --ca /opt/packetquay/lab-ca.pem"
console_ip=$(output nodes ConsolePublicIp)
if [[ -n "$client_cidr" ]]; then
  echo "Quay Console public IP $console_ip (443 allowed from $client_cidr)"
else
  echo "Quay Console public IP $console_ip (443 closed to the internet; set CONSOLE_ALLOWED_CIDR to allow a client)"
fi
echo "PacketQuay verified commit $GITHUB_SHA"
