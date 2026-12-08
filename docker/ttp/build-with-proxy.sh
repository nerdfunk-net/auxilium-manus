#!/usr/bin/env bash
# build-with-proxy.sh - Build the TTP shim image behind an HTTP(S) proxy.
#
# The image (ttp-shim/Dockerfile) runs `pip install -r requirements.txt` during
# the build. The proxy settings are forwarded as Docker's predefined proxy build
# args (HTTP_PROXY / HTTPS_PROXY / NO_PROXY, both cases): no `ARG` line is needed
# in the Dockerfile, they are not part of the build cache key and they are not
# set in the final image. They apply to the build only, not to the running shim.
#
# Usage:
#   # take the proxy from the shell environment (http_proxy / HTTPS_PROXY / ...)
#   ./docker/ttp/build-with-proxy.sh
#
#   # or pass it explicitly
#   ./docker/ttp/build-with-proxy.sh \
#       --http-proxy  http://proxy.corp:3128 \
#       --https-proxy http://proxy.corp:3128 \
#       --no-proxy    localhost,127.0.0.1,.corp
#
#   --no-cache         rebuild all layers
#   --allow-no-proxy   build with direct internet access
#
# After a successful build, start WITHOUT --build (see README.md).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COMPOSE_FILE="${SCRIPT_DIR}/docker-compose.yml"

# Command line flags override the environment.
HTTP_PROXY_VALUE="${HTTP_PROXY:-${http_proxy:-}}"
HTTPS_PROXY_VALUE="${HTTPS_PROXY:-${https_proxy:-}}"
NO_PROXY_VALUE="${NO_PROXY:-${no_proxy:-}}"

NO_CACHE=""
ALLOW_NO_PROXY="false"

require_value() {
    # $1 = flag, $2 = number of remaining arguments
    if [ "$2" -lt 2 ]; then
        echo "Missing value for $1" >&2
        exit 2
    fi
}

while [ $# -gt 0 ]; do
    case "$1" in
        --http-proxy)     require_value "$1" $#; HTTP_PROXY_VALUE="$2";  shift 2 ;;
        --https-proxy)    require_value "$1" $#; HTTPS_PROXY_VALUE="$2"; shift 2 ;;
        --no-proxy)       require_value "$1" $#; NO_PROXY_VALUE="$2";    shift 2 ;;
        --no-cache)       NO_CACHE="--no-cache";  shift ;;
        --allow-no-proxy) ALLOW_NO_PROXY="true";  shift ;;
        -h|--help)
            # The comment header of this file, without the shebang.
            awk 'NR > 1 { if (!/^#/) exit; sub(/^# ?/, ""); print }' "${BASH_SOURCE[0]}"
            exit 0
            ;;
        *)
            echo "Unknown argument: $1" >&2
            exit 2
            ;;
    esac
done

if [ -z "${HTTP_PROXY_VALUE}" ] && [ -z "${HTTPS_PROXY_VALUE}" ]; then
    if [ "${ALLOW_NO_PROXY}" != "true" ]; then
        echo "No proxy configured. Set HTTP_PROXY / HTTPS_PROXY, pass --http-proxy /" >&2
        echo "--https-proxy, or use --allow-no-proxy to build with direct access." >&2
        exit 1
    fi
    echo "Building without a proxy (--allow-no-proxy given)."
fi

BUILD_ARGS=()
add_proxy_arg() {
    # $1 = base name (HTTP_PROXY), $2 = value; tools differ in the spelling they read
    [ -z "$2" ] && return 0
    BUILD_ARGS+=(--build-arg "$1=$2")
    BUILD_ARGS+=(--build-arg "$(echo "$1" | tr '[:upper:]' '[:lower:]')=$2")
}
add_proxy_arg "HTTP_PROXY"  "${HTTP_PROXY_VALUE}"
add_proxy_arg "HTTPS_PROXY" "${HTTPS_PROXY_VALUE}"
add_proxy_arg "NO_PROXY"    "${NO_PROXY_VALUE}"

# Never print the user and password of a proxy URL.
mask() { printf '%s' "$1" | sed -E 's#^([A-Za-z][A-Za-z0-9+.-]*://)?.*@#\1***@#'; }

echo "Building the TTP shim image"
echo "   Compose file : ${COMPOSE_FILE}"
[ -n "${HTTP_PROXY_VALUE}" ]  && echo "   HTTP_PROXY   : $(mask "${HTTP_PROXY_VALUE}")"
[ -n "${HTTPS_PROXY_VALUE}" ] && echo "   HTTPS_PROXY  : $(mask "${HTTPS_PROXY_VALUE}")"
[ -n "${NO_PROXY_VALUE}" ]    && echo "   NO_PROXY     : ${NO_PROXY_VALUE}"
[ -n "${NO_CACHE}" ]          && echo "   Cache        : disabled (--no-cache)"
echo ""

# Compose interpolates the whole file, also for `build`, so the runtime-only
# ${TTP_SHIM_TOKEN:?} guard needs a value here. `up` still needs the real one.
export TTP_SHIM_TOKEN="${TTP_SHIM_TOKEN:-build-time-placeholder}"

if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
else
    echo "Neither 'docker compose' nor 'docker-compose' is available." >&2
    exit 1
fi

# The ${array[@]+...} form keeps `set -u` quiet for an empty array in bash 3.2 (macOS).
"${COMPOSE[@]}" -f "${COMPOSE_FILE}" build ${NO_CACHE} ${BUILD_ARGS[@]+"${BUILD_ARGS[@]}"}

echo ""
echo "TTP shim image built. Start it (without --build):"
echo "   cd \"${SCRIPT_DIR}\" && ${COMPOSE[*]} up -d"
