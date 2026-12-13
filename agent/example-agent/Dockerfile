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
# into agent/example-agent/certs/. If there are none, nothing below is set and the image behaves as before.
# pip.conf makes pip trust the bundle at build time; the marker file makes entrypoint.sh export
# REQUESTS_CA_BUNDLE / SSL_CERT_FILE at run time.
COPY certs/ /tmp/certs/
RUN set -e; \
    found=0; \
    for f in /tmp/certs/*.crt /tmp/certs/*.pem; do \
      [ -f "$f" ] || continue; \
      cp "$f" "/usr/local/share/ca-certificates/$(basename "${f%.*}").crt"; \
      found=1; \
    done; \
    if [ "$found" = 1 ]; then \
      update-ca-certificates; \
      printf '[global]\ncert = /etc/ssl/certs/ca-certificates.crt\n' > /etc/pip.conf; \
      touch /etc/custom-ca-enabled; \
    fi; \
    rm -rf /tmp/certs

COPY --chmod=755 entrypoint.sh /usr/local/bin/entrypoint.sh

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY manus_agent ./manus_agent
# The shipped example handlers; mount your own directory over /app/handlers (see README.md).
COPY handlers ./handlers

# Run unprivileged: the agent holds the shared secret and sees the data it is sent.
RUN useradd --system --create-home agent
USER agent

ENV PYTHONUNBUFFERED=1 \
    MANUS_AGENT_HTTP_HOST=0.0.0.0 \
    MANUS_AGENT_HANDLERS_DIR=/app/handlers
EXPOSE 8080

# MANUS_AGENT_ID, MANUS_AGENT_SECRET and MANUS_AGENT_HTTP_PORT and/or MANUS_AGENT_REDIS_URL
# are required at run time (see .env.example).
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
CMD ["python", "-m", "manus_agent"]
