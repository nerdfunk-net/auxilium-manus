# TTP parsing

Command output can be parsed with [TTP](https://github.com/dmulyalin/ttp) templates: parser `ttp` in the steps
**Run Command** (`run-command`) and **Run Command via Catalyst Center** (`run-catalyst-center-command`).
Just want to add a template? [HOWTO_ADD_TEMPLATES.md](HOWTO_ADD_TEMPLATES.md).

## Why TTP runs in its own container

**A TTP template is a program, not a pattern.** This is the one difference to TextFSM, and it decides the design.
In TTP 0.10.1:

- `<macro>` text is executed as Python with all builtins (imports, files, sockets, processes).
- `<vars>`, `<input>`, `<output>` and `<lookup>` bodies are loaded as Python by default.
- The arguments of an ordinary `{{ value | function(...) }}` line are passed to `eval`.
- `<output>` returners can write files and send data over the network.
- There is no safe mode, and filtering templates would be fragile: the code can hide in an ordinary line.

Templates are often downloaded from the internet. If the application ran them, anyone who can push to the templates
repository (or who wrote a template you copied) could read `backend/.env`, the database and the device credentials.

So **TTP is not installed in the application at all**. The application reads the template from git and sends it, with
the command output, as text to `ttp-shim` (`ttp-shim/`, `docker/ttp/`). Full TTP, macros included, works there.

```
run step ── raw output ──┐
git repo ── template ────┴─> ttp-shim (container) ── {parsed, error} ──> device.parsed
```

The pyATS shim was deliberately **not** reused: it holds device credentials while a job runs.

### What the container gives a template

| | |
|---|---|
| Secrets, database, git checkouts, `.env` | none (no volumes; only the shim's own token in the server process) |
| Filesystem | read-only; a small `noexec` `/tmp` |
| Privileges | non-root, no capabilities, `no-new-privileges`; memory, CPU and process limits |
| Network | `internal` Docker network: no route out (see "Development" below) |
| Other requests | a new process per request with an empty environment, killed with its process group; the server and the worker close their `/proc` entries; TTP's pickle cache is built into the image and not writable |

Checked on 2026-12-07 with a hostile template inside the built image: writing the application files or TTP's cache,
reading the server's environment or memory, and reaching the internet, DNS or the Docker host were all refused.

### What it does not protect against

**Use only templates you trust.** The container limits the damage; it does not make a hostile template harmless:

- it can falsify its own results, which workflows then act on;
- it sees the output it is given (a `show running-config` contains secrets);
- it can disturb or stop the shim (it restarts), and should be assumed able to learn the shim's token, which only
  lets its holder parse on this shim;
- it can reach other containers on the `manus-ttp` network, including the application containers attached to it;
- a process that detaches itself can survive until the container restarts;
- **in development** it can send data out (below).

### Development

A backend on the host needs a published port, and Docker cannot publish a port from an internal network.
`docker/ttp/docker-compose.dev.yml` adds an ordinary network, **so outbound traffic is not blocked** there.

## Setup

1. Start the shim: `docker/ttp/README.md`.
2. Add a global **token** credential holding `TTP_SHIM_TOKEN`.
3. Settings → Sources → TTP: URL and credential, then **Test connection**.
4. Put templates (`.ttp` or `.txt`, plain file names, up to 256 KB) in the `ttp/` folder of the Git repository of
   category **Templates** (the same one as custom TextFSM templates; the `index` file is not needed for TTP).
   Push, then press **Sync** on Settings → Git Repositories.
5. In the step choose parser `ttp`, the source and the template.

## Behaviour

- The template is chosen **per step** and applied to the output of **every command** of that step. Use two steps for
  two templates. There is no per-platform or per-command selection.
- Result: `parsed.<parsed_output_key>.<command> = {"parsed": ..., "error": ...}`, as with the other parsers. `parsed`
  is the data of the template, **without** the two lists TTP and Netmiko wrap around it: a dict when the template has
  named groups, a list of matches for a template without groups.
- A wrong source or template name fails the step before any device is contacted. A template that matches nothing, or a
  shim that is unreachable, is an `error` on that command; it never fails a command that ran.
- Netmiko's `use_ttp` is not used. TTP's `<input>` tags get no files or devices: the shim only parses the text it is
  sent. Templates that `<extend>` other templates or load `ttp://` references are not supported.
- Not available (yet) in Ask the Net, the template editor preview or the fixed-schema steps.

## Code

| Part | Where |
|---|---|
| Shim | `ttp-shim/app/` (`worker.py` runs the template), tests in `ttp-shim/tests/` |
| Container | `docker/ttp/` |
| Source, client | `backend/services/ttp/`, `backend/routers/sources/ttp/` |
| Template files | `backend/services/parsing/ttp_template_files.py` |
| Steps | `backend/workflow_steps/common/ttp_parse.py` |

Permissions: `sources.ttp:read|write|delete` (writes are admin-only like every source; `read` also lists template
names; the `viewer` role has none).
