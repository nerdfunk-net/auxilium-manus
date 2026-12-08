# TTP Shim

A small HTTP service that parses text with a [TTP](https://github.com/dmulyalin/ttp) template. It
runs in its own container because **a TTP template is code**: read `doc/TTP_INTEGRATION.md` at the
repo root before changing anything here. How to run it: `docker/ttp/README.md`.

## Endpoints

- `GET /health` — liveness only.
- `GET /v1/info` (Bearer token) — the TTP version; used by the app's test-connection.
- `POST /v1/parse` (Bearer token) — `{"template": str, "outputs": [str]}` →
  `{"results": [{"parsed": ..., "error": str|null}]}`, one per output.

## Rules for changing the worker

Nothing may outlive a request or be left for the next one: the worker may not create a process or write a file, and
it talks to the server over a socket, never a pipe. The compose file gives it nowhere to write. `tests/test_worker.py`
checks these; a change that needs to relax one needs a new answer for how requests stay apart.

## Tests

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m pytest -q
```

## Configuration (env vars)

| Variable                       | Default | Purpose                                 |
|--------------------------------|---------|-----------------------------------------|
| `TTP_SHIM_TOKEN`               | —       | Required, 32+ characters.               |
| `TTP_SHIM_MAX_CONCURRENT_JOBS` | `4`     | Parse processes at once.                |
| `TTP_SHIM_JOB_TIMEOUT_SECONDS` | `60`    | One request; the process is then killed. |
