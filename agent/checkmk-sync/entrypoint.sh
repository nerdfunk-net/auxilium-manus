#!/bin/sh
# Marker written by the Dockerfile only when company root certificates were baked into the image.
# Without it the environment stays untouched and the default CA bundle is used.
if [ -f /etc/custom-ca-enabled ]; then
  export REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt
  export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
fi

# Company root certificates mounted at run time (docker-compose.yml: ./certs, PEM, *.crt). The agent is
# unprivileged and its root filesystem is read-only, so the bundle is written to /tmp (a tmpfs) instead
# of /etc/ssl/certs. It holds the public CAs plus every *.crt below the mounted directory.
if [ -n "$(find -L /usr/local/share/ca-certificates -type f -name '*.crt' 2>/dev/null)" ]; then
  echo "Installing CA certificates from /usr/local/share/ca-certificates..."
  mkdir -p /tmp/ca-certs
  update-ca-certificates --etccertsdir /tmp/ca-certs
  export REQUESTS_CA_BUNDLE=/tmp/ca-certs/ca-certificates.crt
  export SSL_CERT_FILE=/tmp/ca-certs/ca-certificates.crt
fi
exec "$@"
