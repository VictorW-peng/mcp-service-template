#!/usr/bin/env bash
# Local environment and workspace operations for dev.sh.

install_dependencies() {
  command -v uv >/dev/null || { echo "uv is required." >&2; exit 1; }
  mkdir -p "${RUNTIME_DIR}"
  if [ -e "${SERVICE_ROOT}/.venv" ]; then
    if [ ! -x "${VENV_PYTHON}" ] || ! "${VENV_PYTHON}" -c 'import sys; sys.exit(sys.version_info < (3, 13))'; then
      echo "Incompatible .venv; back it up and rebuild on this host with Python >=3.13." >&2; exit 1
    fi
  fi
  cd "${SERVICE_ROOT}"
  if [ "${1:-}" = --refresh-lock ]; then
    uv lock --config-file "${UV_CONFIG}" --no-python-downloads
  fi
  test -f uv.lock || { echo "Missing uv.lock; use bash dev.sh install --refresh-lock after dependency changes." >&2; exit 1; }
  REQUIREMENTS_FILE="${RUNTIME_DIR}/requirements.lock.txt"
  uv export --config-file "${UV_CONFIG}" --offline --frozen --all-groups --no-emit-project \
    --no-header --no-annotate --format requirements.txt --output-file "${REQUIREMENTS_FILE}" --quiet
  if grep -Eq '://| @ |^-e |^[./~]|^--' "${REQUIREMENTS_FILE}"; then
    echo "Only registry dependencies support this index-based installation." >&2; exit 1
  fi
  if [ ! -d .venv ]; then
    uv venv --config-file "${UV_CONFIG}" --no-python-downloads .venv
  fi
  require_python
  SYNC_ARGS=(--require-hashes "${REQUIREMENTS_FILE}")
  if [ -d "${SERVICE_ROOT}/wheels" ]; then
    SYNC_ARGS=(--no-index --find-links "${SERVICE_ROOT}/wheels" "${SYNC_ARGS[@]}")
  fi
  uv pip sync --config-file "${UV_CONFIG}" --python "${VENV_PYTHON}" --no-python-downloads \
    "${SYNC_ARGS[@]}"
  echo "MCP service dependencies installed."
}

verify_service() {
  command -v uv >/dev/null || { echo "uv is required." >&2; exit 1; }
  require_python
  uv lock --check --offline --no-python-downloads
  cd "${SERVICE_ROOT}"
  PYTHONPATH="${SERVICE_ROOT}/src" "${VENV_PYTHON}" -m ruff check src tests scripts
  PYTHONPATH="${SERVICE_ROOT}/src" "${VENV_PYTHON}" -m pytest "$@"
  echo "MCP service verification passed."
}

build_service() {
  command -v uv >/dev/null || { echo "uv is required." >&2; exit 1; }
  require_python
  cd "${SERVICE_ROOT}"
  uv lock --check --offline
  "${VENV_PYTHON}" scripts/build_artifact.py "$1"
}

clean_outputs() {
  # Clean only disposable source artifacts; retain logs, config, venvs and PID diagnostics.
  for name in dist .pytest_cache .ruff_cache; do
    target="${SERVICE_ROOT}/${name}"
    [ ! -L "${target}" ] || { echo "Refusing symlink: ${target}" >&2; exit 1; }
    if [ -d "${target}" ]; then
      [ "$(cd "${target}" && pwd -P)" = "${target}" ] || exit 1
      rm -rf -- "${target}"
    fi
  done
  echo "MCP build and verification caches cleaned; runtime/configuration retained."
}
