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

## Connect the application

1. Credentials: add a global credential of type **token** with the value of `TTP_SHIM_TOKEN`.
2. Settings → Sources → TTP: URL `http://ttp-shim:8101` (app in Docker) or
   `http://localhost:8101` (app on the host, with `ALLOW_LOOPBACK_SOURCE_URLS=true`), and that
   credential. Press **Test connection**.

## Update

`docker compose up -d --build` again (with the same `-f` files).
