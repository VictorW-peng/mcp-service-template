#!/usr/bin/env bash
set -euo pipefail
caller=$PWD
cd "$(dirname "$0")"
root=$(pwd -P)
stage=manifest
fail() { echo "$stage failed. $1" >&2; exit 1; }
usage() { echo 'Usage: bash deploy.sh prepare (--pull | --load FILE) | check | activate' >&2; exit 2; }
case "$*" in
  "prepare --pull"|check|activate) ;;
  *) [[ $# == 3 && $1 == prepare && $2 == --load && -n $3 ]] || usage ;;
esac
keys="RELEASE_NAME RELEASE_VERSION RELEASE_COMMIT RELEASE_IMAGE RELEASE_PLATFORM RELEASE_IMAGE_ID BASELINE_NAME BASELINE_VERSION BASELINE_SOURCE BASELINE_COMMIT"
for key in $keys; do unset "$key"; done
unset COMPOSE_FILE COMPOSE_PROFILES COMPOSE_ENV_FILES COMPOSE_PROJECT_NAME
for path in release.env compose.yaml; do
  [[ -f $path && ! -L $path ]] || fail "Restore the version directory."
done
while IFS= read -r line || [[ -n $line ]]; do
  key=${line%%=*}
  value=${line#*=}
  [[ $line == *=* && $key =~ ^[A-Z_]+$ && " $keys " == *" $key "* && -n $value && -z ${!key-} ]] || fail "Check keys."
  export "$key=$value"
done < release.env
for key in $keys; do [[ -n ${!key-} ]] || fail "Incomplete release.env."; done
component='[a-z0-9]+(([._]|__|-+)[a-z0-9]+)*'
sha='^[a-fA-F0-9]{40}([a-fA-F0-9]{24})?$'
[[ $RELEASE_NAME != *.* && $RELEASE_NAME =~ ^$component$ && $RELEASE_VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ &&
   $RELEASE_COMMIT =~ $sha && $BASELINE_COMMIT =~ $sha &&
   $BASELINE_NAME =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ &&
   $BASELINE_VERSION =~ ^[0-9][a-zA-Z0-9.+_-]*$ &&
   $BASELINE_SOURCE =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9_][A-Za-z0-9._-]*)+$ &&
   $RELEASE_PLATFORM =~ ^linux/(amd64|arm64)$ && $RELEASE_IMAGE_ID =~ ^sha256:[0-9a-f]{64}$ ]] || fail "Check release identity."
arch=${RELEASE_PLATFORM#linux/}
suffix="/$arch/$RELEASE_NAME:$RELEASE_VERSION"
registry=${RELEASE_IMAGE%"$suffix"}
host=${registry%%/*}
[[ $RELEASE_IMAGE == "$registry$suffix" && $registry =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[1-9][0-9]{0,4})?(/$component)*$ &&
   $host != *..* && $host != *.-* && $host != *-.* ]] || fail "Invalid image reference."
if [[ $host == *:* ]]; then (( ${host##*:} <= 65535 )) || fail "Invalid registry port."; fi

engine=$(docker info --format '{{.OSType}}/{{.Architecture}}' 2>/dev/null) || fail "Check Docker Engine."
case "$engine" in linux/x86_64) engine=linux/amd64 ;; linux/aarch64) engine=linux/arm64 ;; esac
[[ $engine == "$RELEASE_PLATFORM" ]] || fail "Wrong Docker platform."

verify_image() {
  local format actual expected label
  format='{{.Id}}|{{.Os}}|{{.Architecture}}'
  for label in org.opencontainers.image.{title,version,revision} io.agentos.template.{name,version,revision,source} io.agentos.image.role; do
    format+="|{{index .Config.Labels \"$label\"}}"
  done
  expected="$RELEASE_IMAGE_ID|linux|$arch|$RELEASE_NAME|$RELEASE_VERSION|$RELEASE_COMMIT|$BASELINE_NAME|$BASELINE_VERSION|$BASELINE_COMMIT|$BASELINE_SOURCE|mcp"
  actual=$(docker image inspect --format "$format" "$RELEASE_IMAGE" 2>/dev/null) || fail "Prepare the image first."
  [[ $actual == "$expected" ]] || fail "Image identity mismatch. Restore the matching delivery."
}

prepare() {
  stage=prepare
  if [[ $2 == --pull ]]; then
    docker pull --platform "$RELEASE_PLATFORM" "$RELEASE_IMAGE" >/dev/null 2>&1 || fail "Check registry and login."
  else
    local archive=$3 checksum actual loaded
    if [[ $archive != /* ]]; then archive="$caller/$archive"; fi
    checksum="$archive.sha256"
    [[ -f $archive && ! -L $archive && -f $checksum && ! -L $checksum &&
       ${archive##*/} == "$RELEASE_NAME-$RELEASE_VERSION-$arch.tar.gz" ]] || fail "Check archive and checksum paths."
    actual=$(sha256sum -- "$archive") || fail "Cannot calculate SHA-256."
    [[ $(cat -- "$checksum") == "${actual%% *}  ${archive##*/}" ]] || fail "Checksum mismatch."
    loaded=$(docker load -i "$archive" 2>/dev/null) || fail "Check offline archive."
    [[ $loaded == "Loaded image: $RELEASE_IMAGE" ]] || fail "Unexpected imported image."
  fi
  verify_image
}

export MCP_ENV_FILE="${MCP_ENV_FILE-$root/../.env.production.local}"
compose() {
  docker compose -p "$RELEASE_NAME" --env-file /dev/null -f "$root/compose.yaml" "$@" 2>/dev/null
}
check() {
  stage=check
  verify_image
  [[ $MCP_ENV_FILE == /* && -f $MCP_ENV_FILE && -r $MCP_ENV_FILE ]] || fail "Set an absolute readable MCP_ENV_FILE."
  awk '/^[[:space:]]*(export[[:space:]]+)?APP_ENV[[:space:]]*([=:]|$)/ && !/^[[:space:]]*APP_ENV=production[[:space:]]*$/ {exit 1}' "$MCP_ENV_FILE" || fail "Remove conflicting APP_ENV."
  compose config --quiet >/dev/null || fail "Check production Compose configuration."
  compose run --rm --no-deps -T --pull never mcp .venv/bin/python -m app.core.preflight >/dev/null ||
    fail "Check production credentials and module configuration. Current service unchanged."
}
activate() {
  check
  stage=activate
  verify_image
  compose up -d --no-build --pull never --force-recreate --wait --wait-timeout 120 mcp >/dev/null ||
    fail "Inspect logs and readiness. Restore the previous version and configuration if necessary."
  local id running
  id=$(compose ps -q mcp) || fail "Check container status."
  [[ -n $id ]] || fail "Missing container."
  running=$(docker inspect --format '{{.Image}}|{{.State.Health.Status}}' "$id" 2>/dev/null) || fail "Check container health."
  [[ $running == "$RELEASE_IMAGE_ID|healthy" ]] || fail "Check live image and readiness."
}
case "$1" in prepare) prepare "$@" ;; check) check ;; activate) activate ;; *) usage ;; esac
echo "$stage passed: $RELEASE_IMAGE"
