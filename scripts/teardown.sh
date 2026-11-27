#!/usr/bin/env bash
# Delete the lab stacks in reverse dependency order. Run from the repository root.
# The setup stack and artifact bucket are left in place for future runs.
set -euo pipefail
: "${AWS_REGION:?}" "${EXPECTED_ACCOUNT:?}"
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$EXPECTED_ACCOUNT" ]]
export AWS_PAGER=""

stack_exists() {
  aws cloudformation describe-stacks --stack-name "$1" >/dev/null 2>&1
}

remove() {
  local stack="packetquay-$1"
  if ! stack_exists "$stack"; then
    echo "Skipping $stack: not found"
    return
  fi
  echo "Deleting $stack"
  aws cloudformation delete-stack --stack-name "$stack"
  if ! aws cloudformation wait stack-delete-complete --stack-name "$stack"; then
    echo "Deletion of $stack failed. Review its CloudFormation events, fix the blocker, and rerun." >&2
    return 1
  fi
}

remove nodes
remove database
remove foundation
echo "PacketQuay stacks deleted. The setup stack and artifact bucket remain."
