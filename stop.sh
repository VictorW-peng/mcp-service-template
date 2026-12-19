#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/scripts/common.sh"
[ "$#" -eq 0 ] || { echo "Usage: bash ./stop.sh" >&2; exit 2; }
[ "$(uname -s)" = Linux ] || { echo "Lifecycle scripts require Linux (including WSL)." >&2; exit 1; }
lock_runtime
set_process_paths
if [ ! -f "${PID_FILE}" ]; then echo "MCP service is not running."; exit 0; fi
PROCESS_PID="$(<"${PID_FILE}")"
[[ "${PROCESS_PID}" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid PID file; refusing to stop." >&2; exit 1; }
WAIT_RECORD="${PID_FILE%.pid}.wait-seconds"
if ! process_alive "${PROCESS_PID}"; then
  rm -f -- "${PID_FILE}" "$WAIT_RECORD" "${WAIT_RECORD}.next"
  echo "Removed stale MCP PID file."; exit 0
fi
managed_process "${PROCESS_PID}" || { echo "PID identity mismatch; refusing to signal process." >&2; exit 1; }
WAIT_SECONDS=45
if [ -e "${WAIT_RECORD}" ] || [ -L "${WAIT_RECORD}" ]; then
  if [ -L "${WAIT_RECORD}" ] || [ ! -f "${WAIT_RECORD}" ]; then
    echo "Invalid shutdown budget record; refusing to stop." >&2; exit 1
  fi
  WAIT_SECONDS="$(<"${WAIT_RECORD}")"
  [[ "${WAIT_SECONDS}" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid shutdown budget record; refusing to stop." >&2; exit 1; }
fi
# Signal the isolated session so uv, the ASGI process can exit together.
kill -TERM -- "-${PROCESS_PID}"
DEADLINE=$((SECONDS + WAIT_SECONDS))
while kill -0 -- "-${PROCESS_PID}" 2>/dev/null; do
  if (( SECONDS >= DEADLINE )); then
    echo "Process group still exists after ${WAIT_SECONDS} seconds; retained PID file for diagnosis." >&2
    exit 1
  fi
  sleep 1
done
rm -f -- "${PID_FILE}" "$WAIT_RECORD" "${WAIT_RECORD}.next"
echo "MCP service and its process group stopped."; exit 0
