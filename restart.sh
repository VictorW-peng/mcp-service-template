#!/usr/bin/env bash
set -euo pipefail
SERVICE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
if [ "$#" -gt 1 ] || [[ "${1:-local}" != local && "${1:-local}" != test ]]; then
  echo "Usage: bash ./restart.sh [local|test]" >&2; exit 2
fi
bash "${SERVICE_ROOT}/stop.sh"
exec bash "${SERVICE_ROOT}/start.sh" "${1:-local}"
