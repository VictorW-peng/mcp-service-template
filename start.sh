#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/scripts/common.sh"
if [ "$#" -gt 1 ] || [[ "${1:-local}" != local && "${1:-local}" != test ]]; then
  echo "Usage: bash ./start.sh [local|test]; production is managed by the external delivery process." >&2; exit 2
fi
[ "$(uname -s)" = Linux ] || { echo "Lifecycle scripts require Linux (including WSL)." >&2; exit 1; }
for command_name in uv setsid ps tr grep; do
  command -v "${command_name}" >/dev/null || { echo "${command_name} is required." >&2; exit 1; }
done
lock_runtime
set_process_paths
if [ -f "${PID_FILE}" ] && process_alive "$(<"${PID_FILE}")"; then
  managed_process "$(<"${PID_FILE}")" || { echo "PID identity mismatch; refusing to start." >&2; exit 1; }
  echo "MCP service is already running with PID $(<"${PID_FILE}")."; exit 0
fi
ENV_FILE="${SERVICE_ROOT}/.env.${1:-local}"
test -f "${ENV_FILE}" || { echo "Required environment file is missing; restore the tracked template and inject credentials." >&2; exit 1; }
# Pydantic loads dotenv without executing it as shell code. Process env has higher priority.
cd "${SERVICE_ROOT}"
export APP_ENV="${1:-local}"
mapfile -t LISTENER < <(PYTHONPATH="${SERVICE_ROOT}/src" "${VENV_PYTHON}" -c \
  'import math; from app.core.config import load_settings; s=load_settings(); grace=math.ceil(s.mcp_shutdown_timeout_seconds); print(s.server_host); print(s.server_port); print(grace); print(math.ceil(grace + s.mcp_shutdown_timeout_seconds + s.observability_audit_drain_timeout_seconds + 15))')
[ "${#LISTENER[@]}" -eq 4 ] || { echo "Invalid environment configuration." >&2; exit 1; }
WAIT_RECORD="${PID_FILE%.pid}.wait-seconds"
setsid env -u PYTHONPATH -u VIRTUAL_ENV MCP_TEMPLATE_MANAGED_ROOT="${SERVICE_ROOT}" \
  uv run --project "${SERVICE_ROOT}" --config-file "${UV_CONFIG}" --no-sync --no-python-downloads \
  uvicorn app.main:app --app-dir "${SERVICE_ROOT}/src" --host "${LISTENER[0]}" --port "${LISTENER[1]}" \
  --no-access-log --timeout-graceful-shutdown "${LISTENER[2]}" \
  >>"${PROCESS_LOG_FILE}" 2>&1 < /dev/null 9>&- &
printf '%s\n' "$!" > "${PID_FILE}.next"
mv "${PID_FILE}.next" "${PID_FILE}"
printf '%s\n' "${LISTENER[3]}" > "${WAIT_RECORD}.next"
mv "${WAIT_RECORD}.next" "${WAIT_RECORD}"
sleep 2
managed_process "$(<"${PID_FILE}")" || { echo "Startup failed; see ${PROCESS_LOG_FILE}." >&2; exit 1; }
echo "MCP service started: http://127.0.0.1:${LISTENER[1]} (local access)"
echo "Log: ${PROCESS_LOG_FILE}"
