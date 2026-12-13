FROM python:3.12-slim

# Build-time proxy (optional), the same in every agent: `export HTTP_PROXY=192.168.178.1:8080` and
# `export HTTPS_PROXY=192.168.178.1:8080` (a leading http:// is optional), then `docker compose build`
# or ./prepare-agent-image.sh. apt and pip use it while the image is built. Build args are not kept in
# the image: the running container gets its proxy only from its own environment.
ARG HTTP_PROXY
ARG HTTPS_PROXY
ARG NO_PROXY

WORKDIR /app

# Optional company root CAs (TLS-inspecting proxy / private PKI): put PEM files named *.crt (or *.pem)
# into agent/checkmk-sync/certs/. Without any, nothing below is set and the image behaves as before.
COPY certs/ /tmp/certs/
RUN set -e; \
    with_scheme() { case "$1" in *://*) echo "$1" ;; *) echo "http://$1" ;; esac; }; \
    if [ -n "$HTTP_PROXY" ]; then echo "Acquire::http::Proxy \"$(with_scheme "$HTTP_PROXY")\";" > /etc/apt/apt.conf.d/01proxy; fi; \
    if [ -n "$HTTPS_PROXY" ]; then echo "Acquire::https::Proxy \"$(with_scheme "$HTTPS_PROXY")\";" >> /etc/apt/apt.conf.d/01proxy; fi; \
    found=0; \
    for f in /tmp/certs/*.crt /tmp/certs/*.pem; do \
      [ -f "$f" ] || continue; \
      mkdir -p /usr/local/share/ca-certificates; \
      cp "$f" "/usr/local/share/ca-certificates/$(basename "${f%.*}").crt"; \
      found=1; \
    done; \
    if [ "$found" = 1 ]; then \
      apt-get update && apt-get install -y --no-install-recommends ca-certificates && update-ca-certificates; \
      rm -rf /var/lib/apt/lists/*; \
      printf '[global]\ncert = /etc/ssl/certs/ca-certificates.crt\n' > /etc/pip.conf; \
      touch /etc/custom-ca-enabled; \
    fi; \
    rm -rf /tmp/certs /etc/apt/apt.conf.d/01proxy

COPY --chmod=755 entrypoint.sh /usr/local/bin/entrypoint.sh

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY manus_agent ./manus_agent
COPY checkmk_sync ./checkmk_sync
COPY handlers ./handlers
# Example config and mapping files; mount your own (README.md).
COPY config.example.yaml ./config.yaml
COPY config.example/ ./config/

# Unprivileged: the agent holds the shared secret and the CheckMK / Nautobot credentials.
RUN useradd --system --create-home agent
USER agent

ENV PYTHONUNBUFFERED=1 \
    MANUS_AGENT_HTTP_HOST=0.0.0.0 \
    MANUS_AGENT_HANDLERS_DIR=/app/handlers \
    MANUS_AGENT_CONFIG=/app/config.yaml
EXPOSE 6669

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["python", "-m", "manus_agent"]
