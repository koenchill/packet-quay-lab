#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
for script in scripts/*.sh; do bash -n "$script"; done
node --check app/console/console.js
python3 -m unittest discover -s tests -v
if command -v cfn-lint >/dev/null; then
  cfn-lint -t infra/*.json
fi
