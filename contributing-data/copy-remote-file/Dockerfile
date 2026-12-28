FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# The user ID needs an entry in /etc/passwd, ssh refuses to run without one
ARG APP_UID=1000
ARG APP_GID=1000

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
    && { getent group "$APP_GID" || groupadd --gid "$APP_GID" app; } \
    && useradd --no-log-init --no-create-home --non-unique --uid "$APP_UID" --gid "$APP_GID" app

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY ssh_fetch.py key_agent.py git_repo.py errors.py ./
COPY --chmod=755 askpass.sh git_askpass.sh ./

USER app
ENTRYPOINT ["python", "/app/ssh_fetch.py", "-c", "/app/config.toml"]
