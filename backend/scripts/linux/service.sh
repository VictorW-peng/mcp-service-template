#!/usr/bin/env bash
# Process management for the top-level service.sh entry point.
SERVICE_ROOT="${SERVICE_ROOT:?The entry point must set SERVICE_ROOT before sourcing scripts/linux/service.sh}"
RUNTIME_DIR="${SERVICE_ROOT}/.runtime"
UV_CONFIG="${SERVICE_ROOT}/uv.toml"
VENV_PYTHON="${SERVICE_ROOT}/.venv/bin/python"
export UV_PROJECT_ENVIRONMENT="${SERVICE_ROOT}/.venv"
unset PYTHONPATH VIRTUAL_ENV
SYSTEM=$(uname -s)
DARWIN_SESSION="$SERVICE_ROOT/scripts/macos/session.py"

require_python() {
  test -x "${VENV_PYTHON}" || { echo "Run bash service.sh install first." >&2; return 1; }
}

# Use the build identity even when a deployment overrides the Nacos service name.
resolve_process_paths() {
  require_python || return 1
  local project_name
  project_name="$("${VENV_PYTHON}" -I -B "${SERVICE_ROOT}/scripts/template.py" project-name)" || return 1
  [[ "${project_name}" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || { echo "Invalid project name." >&2; return 1; }
  PID_FILE="${RUNTIME_DIR}/${project_name}.pid"
  PROCESS_LOG_FILE="${RUNTIME_DIR}/${project_name}.log"
  WAIT_RECORD="${RUNTIME_DIR}/${project_name}.wait-seconds"
}

set_process_paths() {
  resolve_process_paths
  check_process_records "${PID_FILE}"
}

check_process_records() {
  local record
  for record in "${RUNTIME_DIR}"/*.pid "${RUNTIME_DIR}"/*.pid.next "${RUNTIME_DIR}"/windows/service*.json; do
    [ -e "${record}" ] || [ -L "${record}" ] || continue
    if [ -L "${record}" ] || [ "${record}" != "${1:-}" ] || [ ! -f "${record}" ] ||
       ! [[ "$(<"${record}")" =~ ^[1-9][0-9]*$ ]]; then
      echo "Conflicting or invalid process record: ${record}. Use its original lifecycle entrypoint." >&2
      return 1
    fi
  done
}

lock_runtime() {
  test ! -L "${RUNTIME_DIR}" || { echo "Refusing symlink runtime directory." >&2; return 1; }
  mkdir -p "${RUNTIME_DIR}"
  test ! -L "${RUNTIME_DIR}/control.lock" || { echo "Refusing linked control lock." >&2; return 1; }
  if [ "$SYSTEM" = Darwin ]; then
    exec 9>>"$RUNTIME_DIR/control.lock"
    python3 -I -c 'import fcntl; fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)' 2>/dev/null ||
      { echo "Cannot acquire lifecycle lock. Check Python and concurrent operations." >&2; return 1; }
  elif command -v flock >/dev/null; then
    exec 9>>"${RUNTIME_DIR}/control.lock"
    flock -n 9 || { echo "Another lifecycle operation is in progress." >&2; return 1; }
  else
    echo "flock is required." >&2; return 1
  fi
}

process_alive() {
  [[ "$1" =~ ^[1-9][0-9]*$ ]] && { kill -0 "$1" 2>/dev/null || [ -d "/proc/$1" ]; }
}

managed_process() {
  local process_pid="$1"
  process_alive "${process_pid}" || return 1
  if [ "$SYSTEM" = Darwin ]; then
    "$VENV_PYTHON" -I "$DARWIN_SESSION" "$process_pid" >/dev/null
    return
  fi
  test -r "/proc/${process_pid}/environ" || return 1
  process_settings "$process_pid" | grep -Fx "MCP_TEMPLATE_MANAGED_ROOT=${SERVICE_ROOT}" >/dev/null || return 1
  test "$(ps -o sid= -p "${process_pid}" | tr -d '[:space:]')" = "${process_pid}"
}

require_stopped() {
  check_process_records
}

service_ready() {
  [[ "$(curl -q --noproxy '*' -s --max-time 1 -o /dev/null -w '%{http_code}' -- "$1")" = 200 ]]
}

process_settings() {
  if [ "$SYSTEM" = Darwin ]; then
    "$VENV_PYTHON" -I "$DARWIN_SESSION" "$1"
  else
    local entry
    while IFS= read -r -d '' entry; do
      case "$entry" in
        APP_ENV=*|MCP_TEMPLATE_MANAGED_LISTENER=*|MCP_TEMPLATE_MANAGED_ROOT=*)
          [[ $entry != *$'\n'* ]] || return 1
          printf '%s\n' "$entry" ;;
      esac
    done < "/proc/$1/environ"
  fi
}

report_readiness() {
  local pid="$1" entry env_name='' listener='' url
  while IFS= read -r entry; do
    case "$entry" in
      APP_ENV=*) env_name="${entry#*=}" ;;
      MCP_TEMPLATE_MANAGED_LISTENER=*) listener="${entry#*=}" ;;
    esac
  done < <(process_settings "$pid")
  url="${listener#* }"
  [[ "$env_name" =~ ^(local|test|production)$ && "$url" =~ ^http://[^[:space:]/?#@]+:[0-9]+(/[A-Za-z0-9_-]+)+$ ]] ||
    { echo "Invalid listener record. Use restart." >&2; exit 1; }
  if service_ready "$url"; then
    echo "MCP service ready: PID $pid, $env_name, $url"
  else
    echo "MCP service running but not ready: PID $pid, $env_name, $url" >&2
    exit 1
  fi
}

show_logs() {
  resolve_process_paths
  [ -f "$PROCESS_LOG_FILE" ] && [ ! -L "$PROCESS_LOG_FILE" ] ||
    { echo "No regular log file: $PROCESS_LOG_FILE" >&2; exit 1; }
  exec tail -n 100 -f -- "$PROCESS_LOG_FILE"
}

show_status() {
  local pid
  local -a records=("$RUNTIME_DIR"/*.pid)
  if [ ! -e "${records[0]}" ]; then
    check_process_records
    echo "Service is not running."; exit 3
  fi
  set_process_paths
  pid="$(<"$PID_FILE")"
  process_alive "$pid" || { echo "Stale process record. Run bash service.sh stop." >&2; exit 1; }
  managed_process "$pid" || { echo "PID identity mismatch." >&2; exit 1; }
  report_readiness "$pid"
}

stop_service() {
  if [ ! -f "${PID_FILE}" ]; then echo "MCP service is not running."; return 0; fi
  local process_pid="$(<"${PID_FILE}")"
  [[ "${process_pid}" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid PID file; refusing to stop." >&2; exit 1; }
  if ! process_alive "${process_pid}"; then
    rm -f -- "${PID_FILE}" "$WAIT_RECORD" "${WAIT_RECORD}.next"
    echo "Removed stale MCP PID file."; return 0
  fi
  managed_process "${process_pid}" || { echo "PID identity mismatch; refusing to signal process." >&2; exit 1; }
  local WAIT_SECONDS=45
  if [ -e "${WAIT_RECORD}" ] || [ -L "${WAIT_RECORD}" ]; then
    if [ -L "${WAIT_RECORD}" ] || [ ! -f "${WAIT_RECORD}" ]; then
      echo "Invalid shutdown budget record; refusing to stop." >&2; exit 1
    fi
    WAIT_SECONDS="$(<"${WAIT_RECORD}")"
    [[ "${WAIT_SECONDS}" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid shutdown budget record; refusing to stop." >&2; exit 1; }
  fi
  # Signal the isolated session so uv, the ASGI process can exit together.
  kill -TERM -- "-${process_pid}"
  local deadline=$((SECONDS + WAIT_SECONDS))
  while kill -0 -- "-${process_pid}" 2>/dev/null; do
    if (( SECONDS >= deadline )); then
      echo "Process group still exists after ${WAIT_SECONDS} seconds; retained PID file for diagnosis." >&2
      exit 1
    fi
    sleep 1
  done
  rm -f -- "${PID_FILE}" "$WAIT_RECORD" "${WAIT_RECORD}.next"
  echo "MCP service and its process group stopped."; return 0
}

production_check() {
  require_python
  cd "$SERVICE_ROOT"
  APP_ENV=production PYTHONPATH="$SERVICE_ROOT/src" "$VENV_PYTHON" -m app.core.preflight
}

prepare_start() {
  APP_ENV=local
  if [[ "${1:-}" = local || "${1:-}" = test || ( "$SYSTEM" = Linux && "${1:-}" = production ) ]]; then APP_ENV="$1"; shift; fi
  if [ "$#" -ne 0 ]; then
    echo "Usage: bash service.sh $action [local|test|production on Linux]" >&2; exit 2
  fi
  lock_runtime
  if [ "$action" = run ]; then
    require_python
    require_stopped
    cd "${SERVICE_ROOT}"
  else
    if [ "$SYSTEM" = Linux ]; then command -v setsid >/dev/null || exit 1; fi
    for cmd in ps tr grep curl stat tail cat; do
      command -v "$cmd" >/dev/null || { echo "$cmd is required." >&2; exit 1; }
    done
    set_process_paths
    cd "${SERVICE_ROOT}"
  fi
  test -f "${SERVICE_ROOT}/.env.${APP_ENV}" ||
    { echo "Required environment file is missing; restore the tracked template and inject credentials." >&2; exit 1; }
  export APP_ENV
  if [ "$APP_ENV" = production ]; then production_check; fi
  LISTENER=()
  while IFS= read -r value; do LISTENER+=("$value"); done < <(PYTHONPATH="${SERVICE_ROOT}/src" "${VENV_PYTHON}" -c \
    'import math; from app.core.config import load_settings; s=load_settings(); grace=math.ceil(s.mcp_shutdown_timeout_seconds); print(s.server_host); print(s.server_port); print(grace); print(math.ceil(grace + s.mcp_shutdown_timeout_seconds + s.observability_audit_drain_timeout_seconds + 15))')
  [ "${#LISTENER[@]}" -eq 4 ] || { echo "Invalid environment configuration." >&2; exit 1; }
  SERVER_COMMAND=("${VENV_PYTHON}" -u -m uvicorn app.main:app --app-dir "${SERVICE_ROOT}/src" \
    --host "${LISTENER[0]}" --port "${LISTENER[1]}" --no-access-log \
    --timeout-graceful-shutdown "${LISTENER[2]}")
  local ready_host="${LISTENER[0]}"
  if [ "$ready_host" = "0.0.0.0" ] || [ "$ready_host" = "::" ]; then ready_host=127.0.0.1; fi
  if [[ "$ready_host" == *:* ]]; then ready_host="[${ready_host}]"; fi
  READY_URL="http://${ready_host}:${LISTENER[1]}/health/readiness"
  LISTENER_MARK="${LISTENER[0]} ${READY_URL}"
}

start_service() {
  local pid offset
  if [ -f "${PID_FILE}" ]; then
    pid="$(<"${PID_FILE}")"
    managed_process "${pid}" || { echo "PID identity mismatch or stale record. Run bash service.sh stop." >&2; exit 1; }
    process_settings "$pid" | grep -Fx "APP_ENV=${APP_ENV}" >/dev/null ||
      { echo "Use restart to switch environment." >&2; exit 1; }
    process_settings "$pid" | grep -Fx "MCP_TEMPLATE_MANAGED_LISTENER=${LISTENER_MARK}" >/dev/null ||
      { echo "Use restart to switch listener." >&2; exit 1; }
    report_readiness "${pid}"
    return
  fi
  [ ! -L "${PROCESS_LOG_FILE}" ] || { echo "Refusing linked log file." >&2; exit 1; }
  : >>"${PROCESS_LOG_FILE}"
  local -a session
  if [ "$SYSTEM" = Darwin ]; then
    offset=$(stat -f %z "$PROCESS_LOG_FILE")
    session=("$VENV_PYTHON" -I "$DARWIN_SESSION" start)
  else
    offset=$(stat -c %s "$PROCESS_LOG_FILE")
    session=(setsid)
  fi
  [ ! -L "$WAIT_RECORD.next" ] || { echo "Refusing linked wait record." >&2; exit 1; }
  MCP_TEMPLATE_MANAGED_ROOT="${SERVICE_ROOT}" MCP_TEMPLATE_MANAGED_LISTENER="${LISTENER_MARK}" \
    "${session[@]}" "${SERVER_COMMAND[@]}" >>"${PROCESS_LOG_FILE}" 2>&1 < /dev/null 9>&- &
  pid="$!"
  printf '%s\n' "${pid}" > "${PID_FILE}.next"
  mv "${PID_FILE}.next" "${PID_FILE}"
  printf '%s\n' "${LISTENER[3]}" > "${WAIT_RECORD}.next"
  mv "${WAIT_RECORD}.next" "${WAIT_RECORD}"
  wait_for_start "${pid}" "${offset}" <"${PROCESS_LOG_FILE}"
}

wait_for_start() {
  local pid="$1" offset="$2" deadline=$((SECONDS+90))
  # Keep a single read position. Each cat drains only newly appended bytes.
  tail -c "+$((offset+1))"
  while (( SECONDS < deadline )); do
    sleep 0.3
    cat
    managed_process "${pid}" || break
    if service_ready "${READY_URL}"; then
      cat
      echo "MCP service ready: PID ${pid}, ${APP_ENV}, ${READY_URL}"
      echo "Log: ${PROCESS_LOG_FILE}"
      echo "Running in background. Follow with bash service.sh logs. Stop with bash service.sh stop"
      return 0
    fi
  done
  cat
  echo "Startup failed. Inspect ${PROCESS_LOG_FILE} and run bash service.sh stop." >&2
  exit 1
}
