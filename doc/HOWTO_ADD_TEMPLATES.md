# How to add templates (TextFSM and TTP)

Your own **parser templates** turn command output into structured data. They live in one git repository that you
maintain; the application reads them from its local copy.

> Not to be confused with the **Templates** page of the application, which holds Jinja templates for *rendering*
> configurations. The templates here *parse* output.

| | TextFSM | TTP |
|---|---|---|
| Needed to use it | nothing extra (ntc-templates is built in) | the TTP shim container and a TTP source |
| Which template is used | chosen automatically from platform + command (`index` file) | you pick the file in the step |
| Where in the repository | root (or `templates/`), with an `index` | `ttp/` folder |
| Available in | Run Command, Run Command via Catalyst Center, Collect Client Data, Discover Network, template editor preview, Ask the Net | Run Command, Run Command via Catalyst Center |

## 1. Set up the repository (once)

There is **one** repository for both kinds. A second active one of category Templates is refused.

```
my-templates/
├── index                                # TextFSM: which template for which command
├── cisco_ios_show_version.textfsm       # TextFSM templates, beside the index
└── ttp/
    └── interfaces.ttp                   # TTP templates
```

Both parts are optional: use only `index` and `.textfsm` files, only `ttp/`, or both.

1. Create the repository on your git server and push at least one template.
2. In the application: **Settings → Git Repositories → Add**, category **Templates (TextFSM, TTP)**, with its URL,
   branch and credential.
3. Press **Sync**.

**After every push, press Sync again.** Nothing is pulled while a workflow runs.

## 2. Add a TextFSM template

You only add the templates you write or change. Every other command keeps using the built-in
[ntc-templates](https://github.com/networktocode/ntc-templates).

1. Put the template beside the `index`, for example `cisco_ios_show_version.textfsm`:

   ```
   Value HOSTNAME (\S+)
   Value UPTIME (.+)

   Start
     ^${HOSTNAME}\s+uptime\s+is\s+${UPTIME} -> Record
   ```

2. Add a line for it in `index`. The first line of the file is the header:

   ```
   Template, Hostname, Platform, Command

   cisco_ios_show_version.textfsm, .*, cisco_ios, sh[[ow]] ver[[sion]]$
   ```

3. Commit, push, **Sync**.
4. In Run Command, set parser **TextFSM** and run `show version`. The rows are at
   `parsed.<parsed_output_key>."show version".parsed`.

### The `index` columns

| Column | What to write |
|---|---|
| `Template` | The file name (no folders). Several files for one command: `a.textfsm:b.textfsm`. |
| `Hostname` | Always `.*`. Templates cannot be limited to one device; anything else is refused. |
| `Platform` | The Netmiko device type: `cisco_ios`, `cisco_nxos`, `arista_eos`, ... A `cisco_ios` line also applies to `cisco_xe` devices. |
| `Command` | A regular expression, matched from the start of the command. `sh[[ow]]` also accepts `sh` and `sho`. End it with `$`, or it also matches longer commands that start the same way (`show version \| include ...`). |

### Rules

- **The first matching line wins.** Put specific commands above general ones.
- **Your template replaces the built-in one** for that command. If it matches no output or is broken, the command
  reports an error; the built-in template is not tried.
- **Changing a built-in template:** copy it from `.venv/lib/python3.14/site-packages/ntc_templates/templates/` into your
  repository, edit it, and add its `index` line.
- **Keep the column names** when you override a command that the application itself reads: `show ip arp`,
  `show mac address-table`, `show vrf`, CDP / LLDP neighbours, port-channel summaries and `show interfaces`.
  Renamed or missing columns fail the device in Collect Client Data and Discover Network.
- A full copy of the ntc-templates directory works but is not needed: later upgrades of the built-in templates would
  then no longer reach you, and your own `index` lines must be **above** the copied ones.

## 3. Add a TTP template

A TTP template looks like the output, with `{{ }}` where the values are. TTP has no built-in templates here and no
`index`.

> **A TTP template can run Python code.** Read a downloaded template before you add it, and only use templates you
> trust. This is why TTP runs in its own container: [TTP_INTEGRATION.md](TTP_INTEGRATION.md).

### Once: start the shim and add the source

1. Start the container (see [docker/ttp/README.md](../docker/ttp/README.md)). For a backend running on your machine:

   ```bash
   cd docker/ttp
   cp .env.example .env        # set TTP_SHIM_TOKEN: openssl rand -hex 32
   docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
   ```

   Set `ALLOW_LOOPBACK_SOURCE_URLS=true` in `backend/.env` and restart the backend and workers. This development setup
   gives the container network access; the Docker deployment does not.
2. **Settings → Credentials:** a global credential of type **token** holding `TTP_SHIM_TOKEN`.
3. **Settings → Sources → TTP:** URL `http://localhost:8101` (`http://ttp-shim:8101` when the app runs in Docker) and
   that credential. Press **Test connection**.

### Each template

1. Put a `.ttp` or `.txt` file directly in `ttp/` (subfolders are not read), for example `ttp/interfaces.ttp`:

   ```
   <group name="interfaces*">
   interface {{ interface }}
    description {{ description | ORPHRASE }}
    ip address {{ ip }} {{ mask }}
   </group>
   ```

2. Commit, push, **Sync**.
3. In Run Command, set parser **TTP**, choose the source and the template, and run for example
   `show running-config`.

The result of that template:

```json
{"interfaces": [{"interface": "GigabitEthernet1", "description": "uplink to core",
                 "ip": "10.0.0.1", "mask": "255.255.255.0"}]}
```

- One template per step, applied to the output of **every** command of the step.
- Use named `<group>`s: the result is then a dictionary. Without a group it is a list of matches.
- `<extend>` and `ttp://` references to other templates are not supported.
- A template cannot start programs or write files; one that needs to will fail.

## 4. Using the result

Both parsers store the same shape, so later steps do not care which one produced it:

```
parsed.<parsed_output_key>."<command>" = {"parsed": ..., "error": ...}
```

Read it in Route on Attribute, Jinja templates or Log Attributes, for example
`parsed.parsed."show version".parsed`.

## Troubleshooting

| Message | What to do |
|---|---|
| Only one repository of category 'templates' can be active | Use the existing repository; TTP files go in its `ttp/` folder. |
| The templates repository has no 'index' file | Add `index` at the root or in `templates/` (not needed if you only have `ttp/`). |
| TextFSM template file '...' cannot be read | The `index` names a file that is not beside it (or is a link). Push it and Sync. |
| The Hostname column of the TextFSM index must be '.*' | Replace the host name by `.*`. |
| The custom TextFSM template ... did not match the output | Your `index` line matched the command, but the template's rules did not match the text. |
| My TextFSM template seems to be ignored | Check the platform, an earlier `index` line for the same command, and that you pressed Sync. |
| The templates repository has no 'ttp/' folder | Create the folder, add a template, push, Sync. |
| TTP is missing in the parser list | Add a TTP source first (Settings → Sources). |
| TTP template matched nothing | The placeholders and spacing must match the real output; compare with the stored command output. |
| The TTP shim could not parse this output | Check the container (`docker ps`, `docker logs ttp-shim`) and **Test connection** on the source. |
