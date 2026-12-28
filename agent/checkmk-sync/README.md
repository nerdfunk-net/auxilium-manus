# checkmk-sync agent

Compares a Nautobot device with CheckMK and synchronises it to CheckMK, for the **Route to Agent**
step (`doc/AGENT_INTEGRATION.md`). The logic is extracted from cockpit-ng
(`backend/services/checkmk/`): the same normalisation (`checkmk.yaml`, `snmp_mapping.yaml`, priority
rule files), the same compare and the same update-else-add sync, without FastAPI, Celery or a database.

Nautobot is the source of truth; CheckMK is the target. One agent, four handlers: `compare_device` and `sync_device` (Route to Agent), `is_in_checkmk`
(Route to Agent) and `get_from_checkmk` (Get from Agent).

## What the workflow sends

The device id only, as the one attribute of the step (input path `nautobot.id`). The agent reads the
device itself from Nautobot (GraphQL, the query is `checkmk/checkmk_queries.yaml`), so the normalisation
is identical to cockpit and no secrets or `config_context` travel through the workflow.

```
Get from Nautobot -> Route to Agent (compare_device) -> Route on Attribute (agent.checkmk.status)
                                                          |- equal   -> done
                                                          |- diff    -> Route to Agent (sync_device)
                                                          '- missing -> Route to Agent (sync_device)
```

### `compare_device`

Step settings: `handler: compare_device`, `input_paths: [nautobot.id]`, `destination_path: agent.checkmk`,
`output_keys`: **all** of `status, diff, diff_count, truncated, folder_nautobot, folder_checkmk, hostname, site`
(every one is returned for `equal`, `diff` and `missing`, so `allow_missing_outputs` is not needed). The step rejects an answer that
contains a key you did not declare (`output_rejected`), so a key you do not need is still declared.

| key | meaning |
|---|---|
| `status` | `equal`, `diff`, `missing` (host not in CheckMK; not an error) |
| `diff` | list of readable lines (the SNMP secrets `community`, `auth_password` and `privacy_password` are not compared, see below); the values of secret-looking attributes (`*password*`, `*secret*`, `*community*`, `*token*`, `*key*`) are shown as `<hidden>` |
| `diff_count`, `truncated` | number of differences (`1` for `missing`: the "not found" line); `true` when `diff` was cut to stay below the app's output limit |
| `folder_nautobot`, `folder_checkmk`, `hostname`, `site` | for routing and reports |

Real problems (Nautobot or CheckMK unreachable, unknown device, no usable host name, broken mapping files)
fail the device with a short message.

### `sync_device`

Updates the host (moving it to a new folder if needed), or creates it when CheckMK does not have it.
Safe to repeat. `params` (all optional booleans): `start_discovery` (default `true`), `activate_changes`
(default `false`), `dry_run` (default `false`: only says what it would do).
`output_keys`: **all** of `status` (`synced` or `added`), `message`, `folder`, `folder_changed`,
`discovery_started`, `activated`, `hostname`, `dry_run`, with `allow_missing_outputs` on (`folder_changed`
only appears on an update, `dry_run` only in a dry run). A refusal by CheckMK fails the device with CheckMK's reason (title, detail and
the names of the fields, never the values), so Route on Attribute can take the `failure` outcome.

**Activation is global in CheckMK.** `activate_changes: true` on a step that runs once per device in a
fan-out activates the whole site for every device. Prefer one activation after the batch.

**SNMP secrets are not compared.** CheckMK does not return `community`, `auth_password` and `privacy_password` when a host
is read, so `compare_device` removes these three keys from the `snmp_community` dict on both sides and compares the rest
(`type`, `security_name`, `auth_protocol`, `privacy_protocol`, ...). A changed community or password in Nautobot therefore
shows as `equal`; `sync_device` always writes them. If the whole `snmp_community` attribute is missing on one side, that is
still a difference.

**Environment.** `environment:` in `config.yaml` (read at start): `production` (default) shows values of secret-looking
attributes (SNMP community and passwords, ...) as `<hidden>` in diffs, in the step's `debug` output and in the
container log. `development` hides nothing, so a diff reads `auth_password: Nautobot='...' vs CheckMK='...'`. The
values then also appear in the workflow's run view and in `docker logs`: use it only with test credentials. The agent
logs a warning at start when it runs in development.

**Logs.** `docker logs -f manus-checkmk-agent` shows, per request and before the call can fail:
```
compare_device NAUTOBOT normalized host=... rule=... folder=... attributes={...}   what would be sent to CheckMK
compare_device NAUTOBOT raw device={...}   the device as Nautobot returned it (INFO in development, else DEBUG)
compare CHECKMK host=... folder=... attributes={...}                               what CheckMK has (compare only)
```
Comparing the `NAUTOBOT normalized` and `CHECKMK` lines shows the difference. Secret-looking values are
`<hidden>` in production (see Environment). The normaliser's section banners are only logged with
`MANUS_AGENT_LOGLEVEL=DEBUG`.

**Debugging the mapping.** Set `params: {"debug": true}` on either handler and add `debug` to `output_keys`.
The answer then carries `debug`: `matched_rule`, `folder`, `checkmk_attributes` (what is sent to CheckMK),
`checkmk_attribute_names` and `nautobot_device` (the device exactly as the GraphQL query returned it: the
fields `checkmk.yaml` patterns such as `{location.name}` or `{_custom_field_data.net}` can use). Values under
secret-looking keys are `<hidden>`. A mapping that finds nothing shows up as a missing field in
`nautobot_device`: add it to `config/checkmk/checkmk_queries.yaml` (`get_device_normalized`). Use
`sync_device` with `dry_run: true` plus `debug` to see the result without writing to CheckMK.

Both handlers read `params.device_id_attribute` if the step sends more than one attribute.

## Setup

1. Copy the files and fill them in (both must exist before the first `docker compose up`):
   ```
   cp config.example.yaml config.yaml
   cp -R config.example config        # or copy cockpit's config/ directory here
   cp .env.example .env               # MANUS_AGENT_SECRET, NAUTOBOT_TOKEN, CHECKMK_PASSWORD, NAUTOBOT_DOCKER_NETWORK
   ```
2. `config.yaml` holds the connections; secrets come from the environment variables it names.
   `sync.enabled: false` (the default) makes `sync_device` refuse, so a read-only deployment is one switch.
3. `config/` is cockpit's layout: `snmp_mapping.yaml` and `checkmk/{checkmk.yaml, checkmk_queries.yaml,
   priority_rules.yaml, <rule files>}`. It is mounted read-only and **re-read on every request**: edit
   it, no restart. `config.yaml` is read at start.
4. **Priority rules** lived in cockpit's database. Here they are `checkmk/priority_rules.yaml`
   (the first matching rule picks the config file; no match uses `checkmk.yaml`). See the comments in
   `config.example/checkmk/priority_rules.yaml`.
5. `docker compose up -d --build` (behind a proxy first `export HTTP_PROXY=192.168.178.1:8080 HTTPS_PROXY=192.168.178.1:8080`, the `http://` prefix is optional; `./prepare-agent-image.sh` builds the image the same way and saves `airgap-artifacts/manus-agent-checkmk.tar.gz` for a host without internet access); in manus add an agent source (id `checkmk-agent`, URL
   `http://127.0.0.1:6669` or `http://manus-checkmk-agent:6669` on the `data` network) and press
   **Test connection**.

### Company root certificates

For CheckMK or Nautobot behind a private PKI, put the root (and intermediate) certificates into `certs/`
next to `docker-compose.yml`, as PEM files named `*.crt`, readable by everyone (`chmod 644`), then
`docker compose restart` (`docker compose up -d` after first adding the volume). No rebuild is needed: the
directory is mounted at `/usr/local/share/ca-certificates/`, and the entrypoint runs `update-ca-certificates`
into `/tmp` at every start. The log says `Installing CA certificates from ...` when it found any.

The same directory is also read at build time (the certificates are then baked into the image, for a build
behind a TLS-inspecting proxy). The mount replaces the baked-in ones at run time, so keep them in `certs/`.

## Configuring the Route to Agent step

Add the agent first: Settings -> Sources -> Agents (agent id `checkmk-agent`, the URL of this container
and the shared secret), then **Test connection**. Then put a **Route to Agent** step after the step that
produces the devices (for example *Get from Nautobot*). The step runs once per device. Fields not listed
here stay empty or at their default.

Every setting below is a field of the step. The step only accepts the keys you declare in **Output keys**:
declare all keys of the table, even those you do not use, or the device fails with `output_rejected`.

### a) Compare a device

| Field | Value |
|---|---|
| Agent | the `checkmk-agent` source |
| Handler | `compare_device` |
| Params | `{}` (for debugging: `{"debug": true}`) |
| Input paths | `nautobot.id` (the Nautobot device id; this must be the only path) |
| Content inputs | none |
| Destination path | `agent.checkmk` |
| Output keys | `status`, `diff`, `diff_count`, `truncated`, `folder_nautobot`, `folder_checkmk`, `hostname`, `site` (add `debug` when you use it) |
| Allow missing outputs | off (the default) |
| Timeout (seconds) | `30` (the default); it must not exceed the agent source's maximum |

The answer is written under `agent.checkmk`, so a later step reads `agent.checkmk.status`
(`equal`, `diff` or `missing`), `agent.checkmk.diff` (a list of lines) and so on. To branch on the result,
follow the step with **Route on Attribute**: attribute `agent.checkmk.status`; send `diff` and `missing`
to the sync step and `equal` to the end. A device that fails (Nautobot or CheckMK unreachable, unknown
device) leaves the step through its `failure` outcome.

### b) Sync a device

| Field | Value |
|---|---|
| Agent | the `checkmk-agent` source |
| Handler | `sync_device` |
| Params | `{"start_discovery": true, "activate_changes": false, "dry_run": false}` (all optional; these are the defaults) |
| Input paths | `nautobot.id` |
| Content inputs | none |
| Destination path | `agent.checkmk_sync` (a different name than the compare step, so both answers stay) |
| Output keys | `status`, `message`, `folder`, `folder_changed`, `discovery_started`, `activated`, `hostname`, `dry_run` (add `debug` when you use it) |
| Allow missing outputs | **on** (`folder_changed` only appears on an update, `dry_run` only in a dry run) |
| Timeout (seconds) | `60` (adding a host also creates folders and starts discovery) |

The agent updates the host (and moves it if its folder changed) or creates it when CheckMK does not have
it; `agent.checkmk_sync.status` is `synced` or `added`. If CheckMK refuses (for example an invalid
attribute), the device leaves through `failure` and the run view shows CheckMK's reason (title, detail and
the names of the attributes, never their values). The agent must have `sync.enabled: true` in
`config.yaml`, otherwise every call fails with "sync is disabled on this agent".

Before the first real sync, run the step with `{"dry_run": true, "debug": true}` and `debug` in the output
keys: nothing is written, and `agent.checkmk_sync.debug` shows the folder and attributes that would be sent.

`sync_device` merges: it sends `update_attributes`, so settings the mapping does not emit (parents, labels,
`tag_agent`, ...) stay on the host, and `ignore_attributes` never goes into the write. Folders are looked up
first and created only when missing; an HTTP 400 on create is taken as "already exists" (as in cockpit),
any other folder error stops the sync with CheckMK's reason. A device
without a primary IPv4 is synced without `ipaddress`; a primary address that is not an IP address, or is
loopback, link-local (cloud metadata), multicast or unspecified, is refused before anything reaches CheckMK
(it would be polled with the SNMP credentials of the mapping file).

With `activate_changes: true` the agent activates the site that monitors the host (`attributes.site` from the
mapping, not necessarily the site in `config.yaml`) and waits for CheckMK to finish. `activated` is `true` only
when CheckMK confirmed it, and `false` when nothing was pending.

Leave `activate_changes` at `false` when the step runs for many devices: activation applies **all** pending
changes of the CheckMK site, so every device would trigger one. Activate once after the batch (in CheckMK
or with a final single-device run that sets `activate_changes: true`).

### c) List CheckMK hosts (`get_from_checkmk`, Get from Agent step)

Builds the workflow's devices from the hosts CheckMK has configured. Filters are **attributes** of the
step; all are optional and all given ones must match. CheckMK's REST API cannot filter this list, so the
agent filters it itself (one list call per request).

| Attribute | Matches |
|---|---|
| `name` | glob on the host name, case-insensitive: `ber-*` |
| `ip_address` | the host's `ipaddress` attribute (an IPv6-only host has none): exact (`10.1.0.11`, compared as an address, so IPv6 spellings are equal), CIDR (`10.1.0.0/16`) or glob (`10.1.*`); a host without an IP address never matches. A CIDR must be a network address (`10.1.0.0/24`, not `10.1.0.11/24`) and a malformed one fails the step with a message instead of matching nothing. In a glob `*` also crosses dots: `10.1.*` matches `10.1.0.12` but not `10.199.1.1`, while `10.1*` matches both |
| `folder` | folder prefix at a folder boundary: `/europe` includes `/europe/berlin`, not `/europe2`; case-sensitive like CheckMK's folder paths (the `name` glob ignores case) |

Attributes may be fixed text or `{run_input.<name>}`. Any other attribute name fails the step. Handler
`get_from_checkmk`, timeout `60` (a large site). The answer is `{"devices": [{"name", "ip_address"?}]}`:
a host without an IP address becomes a row with the name only; the folder is not part of a row (filter by
it instead); `network_driver` is the step's default. **Get from Agent fails the whole step on one row it
rejects**, so the agent applies the app's host policy first: an `ipaddress` that is loopback (a CheckMK server
on `127.0.0.1`), link-local, multicast, unspecified or not a plain IP address (a DNS name, `10.1.0.1/24`) is left
out of the row, a name that is such an address, a metadata name or `localhost` is replaced by the IP address, and a
host with neither is skipped; the agent log says how many (`get_from_checkmk: N matching host(s) left out`).
The list is one request for all hosts, so the agent waits for it at least 120 s (`checkmk.timeout_seconds` is the
floor); the step's timeout still applies, so set it to `60` or more for a large site. A CheckMK that does not
answer in time fails with `CheckMK could not be read (Request failed: ReadTimeout)`. **No match fails the step** ("the agent returned no
devices", Get from Agent never runs on an empty inventory), and so does a match of more than 5000 hosts
(narrow the filter).

**Step settings** (Get from Agent):

| Field | Value |
|---|---|
| Agent | the `checkmk-agent` source |
| Handler | `get_from_checkmk` |
| Attributes | the filters you need (rows of name / value), see the examples below; none = all hosts |
| Timeout (seconds) | `60` (must not exceed the agent source's maximum) |

**Filter examples** (attributes of the step; rows not listed are simply not sent):

| Goal | Attributes |
|---|---|
| Every host of CheckMK | none |
| All hosts whose name starts with `ber-` | `name = ber-*` |
| One host | `name = ber-sw01` |
| Everything in the folder `/europe` and its subfolders | `folder = /europe` |
| Only the folder `/europe/berlin` and below | `folder = /europe/berlin` |
| One subnet | `ip_address = 10.1.0.0/16` |
| Addresses by pattern | `ip_address = 10.1.*` |
| Switches in Berlin | `name = *-sw*`, `folder = /europe/berlin` (both must match) |
| Choose the folder per run | `folder = {run_input.folder}` (an operator or a schedule supplies `folder`) |

Leaving a filter out means "do not filter on this"; a filter with an empty value fails the step. The
reference `{run_input.<name>}` must be the whole value.

### d) Is the device in CheckMK? (`is_in_checkmk`, Route to Agent step)

Same step settings as compare (input path `nautobot.id`, the only one; the host name is derived with
the same mapping as `compare_device`). Destination path `agent.checkmk_exists`, output keys `found`, `hostname`,
`folder`, `ip_address`, `attributes`, **allow missing outputs on** (only `found` and `hostname` come back for a
missing host). `found` is `true` with the host's folder, IP address and attributes (`meta_data` removed;
`{"truncated": true}` if too large), or `false`: not an error. The answer does not depend on the device's
primary IP address (a loopback or link-local one, which `compare_device` and `sync_device` refuse, still gets
`found`). **The attributes stay on the device for the rest of the run**: values under secret-looking keys
(`password`, `passphrase`, `secret`, `community`, `token`, `key`, `credential`, also inside lists) are `<hidden>`
in `production`, but not in `development`, and a secret under a name that does not look like one is not found.
The step rejects an answer with a key you did not declare, so `attributes` must be listed; do not copy it into reports or templates. Branch on
`agent.checkmk_exists.found` with Route on Attribute.

### Typical workflow

```
Get from Nautobot
  -> Route to Agent    compare_device   -> agent.checkmk
  -> Route on Attribute  agent.checkmk.status
        equal   -> (end)
        diff    -> Route to Agent  sync_device -> agent.checkmk_sync
        missing -> Route to Agent  sync_device -> agent.checkmk_sync

Get from Agent  get_from_checkmk  (folder=/europe, name=ber-*)   -> devices of the workflow

Get from Nautobot
  -> Route to Agent    is_in_checkmk    -> agent.checkmk_exists
  -> Route on Attribute  agent.checkmk_exists.found
```

## Security

- The agent holds the CheckMK automation user's secret and the Nautobot token: run it like any credential
  holder. Use a Nautobot token with read access only; CheckMK's user decides what a sync may change.
- Secrets only from environment variables (or `config.yaml` if you insist; the variable wins). They are
  never in a log line, `repr`, error text or answer. Request bodies (host attributes carry SNMP
  credentials) are never logged and never echoed in errors.
- Nautobot and CheckMK URLs are checked at start (no link-local / metadata hosts, no credentials in the
  URL); Nautobot redirects are not followed (they would forward the token); the device id is validated
  as a UUID and sent as a GraphQL variable.
- The CheckMK client does not follow redirects, ignores proxy variables of the process environment, and checks
  on every request that the host name does not resolve to a link-local, metadata, multicast or unspecified
  address. (A name that changes between that check and the connection is not covered; use an IP address or a
  trusted DNS.) A company CA bundle from `certs/` is still used.
- Error text from CheckMK holds status, title and detail only; the response body and the request are never in
  an exception, and validation messages (which can echo a value) are logged at DEBUG, field names at ERROR.
- Nautobot custom fields: names are logged at INFO, values only at DEBUG and masked like every secret-looking key.
- Container: unprivileged user, read-only root, all capabilities dropped, `no-new-privileges`.

## Differences from cockpit

- No job tables, Celery, progress or UI: manus runs, steps and Route on Attribute replace them.
- Priority rules from YAML instead of the database.
- One sync algorithm (cockpit had two copies, one per entry point).
- Diff output masks secret-looking values; CheckMK error details drop the echoed request.
- Not ported: host groups, tag groups, problems, monitoring, bulk compare of all devices (the workflow
  fans out over devices instead).

## Verified / not verified

Verified: unit suites; the built image called over the real encrypted HTTP protocol against fake Nautobot
and CheckMK servers (add, compare equal/diff/missing, update, activation, error answers, secret masking).
**Not yet verified:** a real Nautobot and a real CheckMK, the Redis transport, Route on Attribute in a
real workflow, and golden-file parity with cockpit on real device data.

## Development

```
pip install -r requirements-dev.txt && ruff check . && python -m pytest
```
`manus_agent/envelope.py` is the generated copy of `backend/services/agents/envelope.py`: never edit it or
run `ruff --fix` on it. `checkmk_sync/` is ported cockpit code; keep it close to the original.
