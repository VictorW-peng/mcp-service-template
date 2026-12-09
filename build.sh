#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/scripts/common.sh"
ENVIRONMENT="${1:-production}"
if [ "$#" -gt 1 ] || [[ "${ENVIRONMENT}" != local && "${ENVIRONMENT}" != test && "${ENVIRONMENT}" != production ]]; then
  echo "Usage: bash ./build.sh [local|test|production]" >&2; exit 2
fi
require_python
cd "${SERVICE_ROOT}"
uv lock --check --offline
"${VENV_PYTHON}" scripts/build_artifact.py "${ENVIRONMENT}"
