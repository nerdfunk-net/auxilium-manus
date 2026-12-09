FROM python:3.12-slim

WORKDIR /app

# Optional company root CAs (TLS-inspecting proxy / private PKI): put PEM files named *.crt (or *.pem)
# into agent/checkmk-sync/certs/. Without any, nothing below is set and the image behaves as before.
COPY certs/ /tmp/certs/
RUN set -e; \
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
    rm -rf /tmp/certs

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
