#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -eq 0 ]; then
  cat <<'HELP'
Usage: bash service.sh <action> [arguments]
  install [--refresh-lock]         Install locked dependencies in .venv
  run [local|test]                Run in foreground (Ctrl+C stops the service)
  start | restart [local|test]    Start or restart in background
  stop | status                   Manage the background service
  logs                            Follow the service log in .runtime/ (Ctrl+C exits)
  test <pytest selectors>         Run selected tests without stopping
  verify [--nacos|--all]          Run Ruff and tests (default excludes Nacos)
  clean                            Clean verification caches while stopped
Linux lifecycle: check production | run/start/restart production
Configuration: .env.local (default) or .env.test. Do not commit local credentials.
HELP
  exit 0
fi

if [ "$(uname -s)" != Linux ]; then
  echo "service.sh requires Linux; Windows uses service.ps1." >&2
  exit 1
fi

SERVICE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
source "$SERVICE_ROOT/scripts/linux/service.sh"
source "$SERVICE_ROOT/scripts/linux/project.sh"

usage_error() {
  echo "Invalid arguments. Run bash service.sh for help." >&2
  exit 2
}

action=$1
shift
if [ ! -d "$SERVICE_ROOT/tests" ]; then
  case "$action" in
    stop|status|logs) ;;
    install|run|start|restart|check) [[ ${1:-} == production ]] || usage_error ;;
    *) echo "Use a full development checkout for development commands." >&2; exit 2 ;;
  esac
fi
case "$action" in
  check)
    [[ $# == 1 && $1 == production ]] || usage_error
    production_check ;;
  run|start|restart)
    prepare_start "$@"
    if [ "$action" = run ]; then
      exec "${SERVER_COMMAND[@]}"
    fi
    if [ "$action" = restart ]; then
      stop_service
    fi
    start_service ;;
  stop)
    [ "$#" -eq 0 ] || usage_error
    lock_runtime
    set_process_paths
    stop_service ;;
  status|logs)
    [ "$#" -eq 0 ] || usage_error
    [ ! -L "$RUNTIME_DIR" ] || { echo "Refusing symlink runtime directory." >&2; exit 1; }
    if [ "$action" = logs ]; then show_logs; else show_status; fi ;;
  test)
    [ "$#" -gt 0 ] || usage_error
    cd "$SERVICE_ROOT"
    require_python
    export PYTHONPATH="${SERVICE_ROOT}/src"
    exec "$VENV_PYTHON" -m pytest "$@" ;;
  install)
    [[ $# -eq 0 || ( $# -eq 1 && ( "$1" = --refresh-lock || "$1" = production ) ) ]] || usage_error
    lock_runtime
    require_stopped
    cd "$SERVICE_ROOT"
    install_dependencies "$@" ;;
  verify)
    [[ $# -eq 0 || ( $# -eq 1 && ( "$1" = --nacos || "$1" = --all ) ) ]] || usage_error
    lock_runtime
    require_stopped
    verify_service "$@" ;;
  clean)
    [ "$#" -eq 0 ] || usage_error
    lock_runtime
    require_stopped
    clean_outputs ;;
  *) usage_error ;;
esac
