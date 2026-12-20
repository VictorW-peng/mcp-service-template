#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/scripts/common.sh"
[ "$#" -le 1 ] && [[ "${1:-}" =~ ^(--nacos|--all)?$ ]] || { echo "Usage: bash ./verify.sh [--nacos|--all]" >&2; exit 2; }
require_python
cd "${SERVICE_ROOT}"
export PYTHONPATH="${SERVICE_ROOT}/src"
"${VENV_PYTHON}" -m ruff check src tests scripts
"${VENV_PYTHON}" -m pytest "$@"
echo "MCP service verification passed."
