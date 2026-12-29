FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# ssh refuses to run for a user ID without an entry in /etc/passwd. The ID is only known at
# start, so /etc/passwd is a link into the writable /tmp and entrypoint.sh writes it there.
#
# Build-time proxy (optional): HTTP_PROXY, HTTPS_PROXY, NO_PROXY, a leading http:// is optional.
# Docker passes them to the build steps without an ARG line, which also keeps them (and a proxy
# password) out of the image history. apt gets them in a file that is removed again.
RUN set -e; \
    with_scheme() { case "$1" in *://*) echo "$1" ;; *) echo "http://$1" ;; esac; }; \
    if [ -n "$HTTP_PROXY" ]; then echo "Acquire::http::Proxy \"$(with_scheme "$HTTP_PROXY")\";" > /etc/apt/apt.conf.d/01proxy; fi; \
    if [ -n "$HTTPS_PROXY" ]; then echo "Acquire::https::Proxy \"$(with_scheme "$HTTPS_PROXY")\";" >> /etc/apt/apt.conf.d/01proxy; fi; \
    apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates git openssh-client \
    && rm -rf /var/lib/apt/lists/* /etc/apt/apt.conf.d/01proxy \
    && cp /etc/passwd /etc/passwd.base \
    && ln -sf /tmp/passwd /etc/passwd

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY ssh_fetch.py key_agent.py git_repo.py jobs.py transfer.py errors.py ./
COPY --chmod=755 askpass.sh git_askpass.sh entrypoint.sh ./

# Default only, so that it never runs as root; docker-compose.yml sets the real IDs
USER 1000:1000
ENTRYPOINT ["/app/entrypoint.sh", "python", "/app/ssh_fetch.py", "-c", "/app/config.toml"]
