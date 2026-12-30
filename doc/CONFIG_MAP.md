# Config Map

`/config-map`: pick one device, see its backed-up configuration as a collapsible mind map,
export it as SVG.

## What it does

1. The user picks a device with the Nautobot name search (and a source, repository and
   running / startup, where there is more than one).
2. The backend finds the backup file with the reader of the Ask the Net config tools
   (`services/ai_assistant/config_backup.py`): the path comes from the repository's
   `config_path_running` / `config_path_startup` template, never from the request.
3. The text is redacted, then nested by indentation and grouped.
4. The browser draws it with markmap. A node with lines below it (or a banner) has a page icon
   that opens a small window with that section as text.

## API

| Route | Result |
|---|---|
| `GET /config-map/repositories?source_id=` | Repositories with a backup path template |
| `GET /config-map?source_id=&device_name=&kind=&repository=` | `{title, repository, committed_at, groups}` |

Both need `git.files:read` **and** `sources.nautobot:read`. The map route has its own per-user
budget (`config-map`, 20 per minute). No AI setting applies: nothing is sent to a model.

## Rules

- **Nothing is dropped.** Only blank lines and `!` separators are left out. A config over
  `MAX_CONFIG_CHARS` is refused, never cut. Certificate hex lines become one
  "(certificate data hidden)" line.
- **Do not build the map from `parse-cisco-config` / `cisco-config-parser`:** its structured
  result silently leaves out blocks (seen with `policy-map` and `crypto pki`).
- **Secrets** are removed on the server by the shared `Redactor`
  (`services/ai_assistant/redaction.py`); it is best effort. A new secret syntax goes there,
  with a case in `tests/unit/test_redaction_device_config.py`. Braces are hidden from the
  redactor first, because it skips Jinja spans and a banner could shield later lines.
- **Config text is untrusted.** markmap draws labels as SVG text and the section window shows a
  sanitized code block. Never pass config text as Markdown or HTML.
- **Groups** (`services/config_map/tree.py`): first match wins; what matches nothing is "Other".
- **Subsections** (`_SUBSECTIONS`, same file): top-level lines collected under a heading inside a
  group, such as "Static routes" (`ip route`, `ipv6 route`)
  and, in Management, "AAA" (`aaa`), "SNMP" (`snmp-server`), "Line" (`line`) and "Service" (`service`). A heading has `heading: true`.

The selection, search and expanded branches survive a visit to another page
(`stores/config-map-store.ts`, memory only, cleared on logout). Zoom and position are fitted anew.

## Interface colors

Green: up. Red: the interface has its own `shutdown` line. No such line (or `no shutdown`) counts
as up. This is the configuration, not the live state; on platforms where ports are down by
default and the config does not say so (some NX-OS ports), green can be wrong.

## Platforms

IOS, IOS-XE, NX-OS, IOS-XR and EOS (indented configs). Junos is not supported. An EOS banner
(`banner motd` ... `EOF`) appears as separate lines, and so does a banner that is never closed.

## Frontend

`components/features/config-map/`. All markmap imports are in `utils/markmap-engine.ts`, loaded
when a map is shown. `@markmap/*` is young and pinned to an exact version: check the page and
the export by hand before raising it. The export (`utils/export-svg.ts`) writes the colors into
the file and hides the section icon.
