# TTP shim (optional)

Parses command output with your TTP templates. **Why it is a separate container, and what it can
and cannot reach:** `doc/TTP_INTEGRATION.md`.

## Start

```bash
cd docker/ttp
cp .env.example .env            # set TTP_SHIM_TOKEN: openssl rand -hex 32

# application in Docker (no outbound network for the shim)
docker compose up -d --build
# then attach the app: see ../docker-compose.integrations.example.yml (network manus-ttp)

# application on the host (development; the shim gets outbound network access)
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

## Build behind a proxy

The build downloads the Python packages with `pip`. On a host that reaches the internet only
through a proxy, build with `build-with-proxy.sh` instead of `--build`.

### 1. Let the Docker daemon pull the base image

The script's proxy settings reach the build steps only. `python:3.12-slim` is pulled by the Docker
daemon, which has its own proxy setting. On a Linux host, in `/etc/docker/daemon.json`
(Docker 23.0 or newer):

```json
{
  "proxies": {
    "http-proxy": "http://proxy.corp:3128",
    "https-proxy": "http://proxy.corp:3128",
    "no-proxy": "localhost,127.0.0.1,.corp"
  }
}
```

then `sudo systemctl restart docker` (this restarts running containers). Docker Desktop: Settings →
Resources → Proxies. Check with `docker pull python:3.12-slim`.

### 2. Build the image

From the repository root, with the proxy from the environment:

```bash
export HTTP_PROXY=http://proxy.corp:3128
export HTTPS_PROXY=http://proxy.corp:3128
export NO_PROXY=localhost,127.0.0.1,.corp
./docker/ttp/build-with-proxy.sh
```

or with flags:

```bash
./docker/ttp/build-with-proxy.sh \
    --http-proxy  http://proxy.corp:3128 \
    --https-proxy http://proxy.corp:3128 \
    --no-proxy    localhost,127.0.0.1,.corp
```

| Option | Effect |
|---|---|
| `--http-proxy URL`, `--https-proxy URL`, `--no-proxy LIST` | Override the environment variables |
| `--no-cache` | Rebuild all layers |
| `--allow-no-proxy` | Build without a proxy (otherwise the script stops if none is set) |
| `--help` | Show the usage |

A proxy with authentication is written `http://user:password@proxy.corp:3128` (percent-encode
special characters, `@` is `%40`). The script masks it in its own output, but the value is visible
in the process list while the build runs, and flags also stay in your shell history.

### 3. Start without `--build`

```bash
cd docker/ttp
cp .env.example .env            # once: set TTP_SHIM_TOKEN
docker compose up -d            # application in Docker
# application on the host (development):
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

The proxy is used for the build only. The running shim gets no proxy settings from the script.

### If the build fails

- **Fails at `FROM python:3.12-slim`:** the daemon proxy (step 1) is missing.
- **`pip` cannot connect:** the proxy URL is wrong or not reachable from a build container. A proxy
  on the build host itself is not `localhost` there.
- **`CERTIFICATE_VERIFY_FAILED`:** the proxy inspects TLS. The Dockerfile does not install a
  company CA, so this script alone cannot build through such a proxy.

## Connect the application

1. Credentials: add a global credential of type **token** with the value of `TTP_SHIM_TOKEN`.
2. Settings → Sources → TTP: URL `http://ttp-shim:8101` (app in Docker) or
   `http://localhost:8101` (app on the host, with `ALLOW_LOOPBACK_SOURCE_URLS=true`), and that
   credential. Press **Test connection**.

## Update

`docker compose up -d --build` again (with the same `-f` files). Behind a proxy: run
`build-with-proxy.sh`, then `docker compose up -d` (with the same `-f` files).
