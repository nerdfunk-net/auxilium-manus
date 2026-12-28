#!/bin/bash
# prepare-agent-image.sh - build the checkmk-sync agent image and save it for an air-gapped host.
# Run it on a machine with internet access, then transfer the artifact.
#
# Behind a proxy export it first (a leading http:// is optional, the Dockerfile adds it for apt):
#   export HTTP_PROXY=192.168.178.1:8080
#   export HTTPS_PROXY=192.168.178.1:8080
#   export NO_PROXY=localhost,127.0.0.1      # optional
# Lower-case http_proxy / https_proxy / no_proxy are used when the upper-case variable is not set.
set -euo pipefail

cd "$(dirname "$0")"
IMAGE="manus-agent-checkmk:latest"
ARTIFACT_DIR="airgap-artifacts"
OUTPUT="${ARTIFACT_DIR}/manus-agent-checkmk.tar"

mkdir -p "${ARTIFACT_DIR}"

HTTP_PROXY="${HTTP_PROXY:-${http_proxy:-}}"
HTTPS_PROXY="${HTTPS_PROXY:-${https_proxy:-}}"
NO_PROXY="${NO_PROXY:-${no_proxy:-}}"

# ${arr[@]+...} below: an empty array is "unbound" under set -u in bash < 4.4 (macOS /bin/bash).
proxy_args=()
[ -n "${HTTP_PROXY}" ] && proxy_args+=(--build-arg "HTTP_PROXY=${HTTP_PROXY}")
[ -n "${HTTPS_PROXY}" ] && proxy_args+=(--build-arg "HTTPS_PROXY=${HTTPS_PROXY}")
[ -n "${NO_PROXY}" ] && proxy_args+=(--build-arg "NO_PROXY=${NO_PROXY}")

echo "Building ${IMAGE}"
docker build -t "${IMAGE}" --no-cache ${proxy_args[@]+"${proxy_args[@]}"} .

echo "Saving to ${OUTPUT}.gz"
docker save "${IMAGE}" -o "${OUTPUT}"
gzip -f "${OUTPUT}"

cat <<MSG

Done: ${OUTPUT}.gz ($(du -h "${OUTPUT}.gz" | cut -f1))

On the target host:
  gunzip manus-agent-checkmk.tar.gz && docker load -i manus-agent-checkmk.tar
  copy docker-compose.yml and .env.example (as .env) next to each other, set MANUS_AGENT_SECRET,
  NAUTOBOT_TOKEN and CHECKMK_PASSWORD, plus config.yaml and config/ (README.md "Setup")
  company root CAs: put them as *.crt into certs/ next to docker-compose.yml (no rebuild needed)
  docker compose up -d      # the image is already loaded; add --no-build if the build context is absent
MSG
