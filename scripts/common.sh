#!/usr/bin/env bash
# Shared paths and fail-closed process identity checks; source from root entrypoints.
SERVICE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
RUNTIME_DIR="${SERVICE_ROOT}/.runtime"
UV_CONFIG="${SERVICE_ROOT}/uv.toml"
case "$(uname -s)" in
  MINGW*|MSYS*|CYGWIN*) VENV_PYTHON="${SERVICE_ROOT}/.venv/Scripts/python.exe" ;;
  *) VENV_PYTHON="${SERVICE_ROOT}/.venv/bin/python" ;;
esac

require_python() {
  test -x "${VENV_PYTHON}" || { echo "Run bash ./install.sh first." >&2; return 1; }
}

# Use the build identity even when a deployment overrides the Nacos service name.
set_process_paths() {
  require_python || return 1
  local project_name record
  project_name="$("${VENV_PYTHON}" -I -c \
    'import sys, tomllib; print(tomllib.load(open(sys.argv[1], "rb"))["project"]["name"])' \
    "${SERVICE_ROOT}/pyproject.toml")" || return 1
  [[ "${project_name}" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || { echo "Invalid project name." >&2; return 1; }
  PID_FILE="${RUNTIME_DIR}/${project_name}.pid"
  PROCESS_LOG_FILE="${RUNTIME_DIR}/${project_name}.log"
  for record in "${RUNTIME_DIR}"/*.pid; do
    if [ -e "${record}" ] && [ "${record}" != "${PID_FILE}" ]; then
      echo "Conflicting process record: ${record}. Stop the original service before renaming." >&2
      return 1
    fi
  done
}

lock_runtime() {
  command -v flock >/dev/null || { echo "flock is required." >&2; return 1; }
  test ! -L "${RUNTIME_DIR}" || { echo "Refusing symlink runtime directory." >&2; return 1; }
  mkdir -p "${RUNTIME_DIR}"
  exec 9>"${RUNTIME_DIR}/control.lock"
  flock -n 9 || { echo "Another lifecycle operation is in progress." >&2; return 1; }
}

process_alive() {
  [[ "$1" =~ ^[1-9][0-9]*$ ]] && kill -0 "$1" 2>/dev/null
}

managed_process() {
  local process_pid="$1"
  process_alive "${process_pid}" || return 1
  test -r "/proc/${process_pid}/environ" || return 1
  tr '\0' '\n' < "/proc/${process_pid}/environ" | grep -Fx "MCP_TEMPLATE_MANAGED_ROOT=${SERVICE_ROOT}" >/dev/null || return 1
  test "$(ps -o sid= -p "${process_pid}" | tr -d '[:space:]')" = "${process_pid}"
}

require_stopped() {
  local record
  for record in "${RUNTIME_DIR}"/*.pid; do
    if [ -f "${record}" ] && process_alive "$(<"${record}")"; then
      echo "PID file points to a live process; use stop.sh before changing runtime files." >&2
      return 1
    fi
  done
}
