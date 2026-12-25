# AI tool chain: Nautobot tools

DCIM and IPAM reads, cabling, and finding an interface by MAC address.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 31. Nautobot tools: DCIM and IPAM reads (2026-11-01)

Ask the Net can ask Nautobot what is **documented**: devices, locations, IP addresses, prefixes and the names
around them. The queries are not written twice: they live in the shared library `libs/nautobot_read/`, which
`mcp/nautobot/` (the MCP server) wraps as MCP tools and the backend wraps as assistant tools. Nautobot is one
source among others (§24): the prompt says it can be incomplete or stale and that "is it up" is a Batfish or
live question.

* **Library** `libs/nautobot_read/` (no third-party dependencies, Python 3.12+, 100 % coverage in
  `mcp-ci.yml`): `GraphQLClient` (implement `graphql()`; paging is shared), name vocabularies with "closest /
  available" errors, `LocationDirectory`, address and prefix validation, and one async function per query in
  `queries/{organization,dcim,ipam}.py`. Every name is resolved against a vocabulary before it is sent, because
  Nautobot fails the whole query on an unknown filter value. `EXPECTED_ERRORS` are the errors written for the
  model. `list_all` raises above 5000 rows instead of truncating. The library imports neither `mcp` nor
  `backend`.
* **Large location trees.** The tree (`LocationDirectory`) is loaded whole and gives `Parent → Name` paths. Above
  5000 locations `list_all` raises `TooManyRowsError`; the queries then fall back instead of failing
  (`queries/locations.py`): a location filter is looked up by exact name or id (an ambiguous name lists
  candidates with their ids), a `Parent → Name` path is refused with a clear message, and labels are plain names.
  Tenant, contact and team names fall back the same way (`queries/dcim.py::_canonical_name`, a case-insensitive `name__ie`
  lookup). Any other Nautobot failure while loading the tree still propagates. `get_location` children carry `id`, `name`,
  `location_type` and `path`, so two children with one name can be told apart. Offsets are capped at 100,000.
* **Child locations.** Only the device filter is verified to include them; the prompt, the `location` input and
  the tool description for prefixes say the prefix filter is not (`mcp/nautobot/doc/TODO.md`).
* **Playbooks** may name the Nautobot tools (`known_general_tool_names`).
* **Reader** `services/ai_assistant/nautobot_query_reader.py`: `DbNautobotQueryReader.context()` checks
  `sources.nautobot:read` on every call and binds to the first usable Nautobot source (the pages' convention).
  The transport is the app's `NautobotService.graphql_query(strict=True)`, so the SSRF policy, TLS setting and
  credential handling stay in one place; failures become short fixed sentences (`failure_message`), never
  upstream text. A source whose credentials do not load is skipped and logged with its
  error type (not the message); all sources failing is logged apart from having none configured. The name vocabularies are cached per instance and token for the process (`vocabularies_for`,
  5 minutes, at most 8 instances), not per chat request.
* **Tools** `tools/nautobot_tools.py`, 18 reads (16 with the MCP tool names, `list_interfaces_by_mac` (§46) among them, plus `get_next_free_ip` and `list_interfaces` (§34); `list_virtual_chassis` and `get_virtual_chassis` are MCP tools too, see "Virtual chassis" below) (`list_devices`, `get_device`,
  `list_locations`, `get_location`, `list_location_types`, `list_roles`, `list_statuses`, `list_tags`,
  `list_device_types`, `list_platforms`, `list_ip_addresses`, `list_prefixes`, `list_namespaces`); the
  names are shared on purpose, the library's errors say "use list_devices". A page is 20 rows by default, 100 at
  most. `list_devices` also filters by `tenant`, `contact` and `team` (name; contact and team in any role; resolved like every
  other name, so a miss lists the available ones; all are inventory data, gated with the tool). Each device row carries its
  `tenant`. The MCP `list_devices` offers `tenant`, but not `contact` or `team`. The file comparison
  (§61) has no tenant filter.
  The inventory builder has a `tenant` field and one `contact_team` field. The general session adds them when the router passes `nautobot_reader`: independent of the Batfish
  permission, so a user without it still has these tools.
* **Gating** (no new data class):

  | Data | Needs |
  |---|---|
  | roles, statuses, tags, device types, platforms, namespaces, location types, the location tree | nothing |
  | location description, facility, address, time zone, coordinates | inventory |
  | devices (`list_devices`, `get_device`) | inventory; `primary_ip4/6`, `serial`, `asset_tag`, interfaces (with each interface's `mac_address`) also addresses |
  | `list_interfaces`, `list_interfaces_by_mac` (§46) | addresses (whole tool, checked before any request) |
  | `list_ip_addresses`, `list_prefixes`, `get_next_free_ip` | addresses (whole tool, checked **before** any request, so a count cannot leak) |
  | IP-address and prefix `description` (free text typed by whoever maintains IPAM) | content, on top of addresses (`_IP_RULES` / `_PREFIX_RULES`; every field named, `dns_name` is addresses) |
  | device `comments` | never |

  A field no rule names is never sent (fail closed); `withheld_fields` says which setting releases a field.
  **The inventory surface is stricter on purpose (AT5-06, decided 2026-12-03).** The vocabulary names above are class A
  on the general surface, where they only describe how the instance is organised. On the inventory page, the tools that
  spell a name for a filter (`list_field_values`, the value spelling of `preview_filter` / `propose_inventory`, and
  `get_glossary`) follow the user's inventory switch: with it off they answer `not_shared` or leave the user's own
  spelling. The two surfaces are therefore not the same gate, and no test or guard should make them equal.
  Values are redacted before JSON encoding (a known secret with a quote or backslash would not match after
  `json.dumps`), long text is cut at 500 characters.
* **Virtual chassis** (Cisco stacks; `list_virtual_chassis`, `get_virtual_chassis`, `queries/virtual_chassis.py`): "list
  all stacks" and "which devices belong to the virtual chassis xyz". **One implementation shared with the workflow step
  `get-virtual-chassis`**: the library owns the GraphQL selection, `fetch_virtual_chassis`, `pick_master` and
  `member_record` (the flat member record); the step imports them (`workflow_steps/get_virtual_chassis/stack.py`,
  `executor.py`) and adds only what is workflow-specific (name match modes, `index_regex` / `stack_index`, `DeviceContext`,
  `FAILED` devices for a stack without a master IP). The step reaches Nautobot through `NautobotServiceClient`
  (`services/nautobot/graphql_client.py`, moved out of the assistant reader so a step does not import the assistant).
  `platform_of` (a member's own platform and driver) is also in the library; the step puts it on the member record, not in the bag, and `split-virtual-chassis` restores it, so a mixed-platform stack splits the same at inventory time and later (W6-12); it is not part of the tool output. A change to what a member record holds is made once, in the library. `list_virtual_chassis` returns one compact row
  per stack (name, master, `member_count`, member names in stack order; `name_contains` uses `name__ic`);
  `get_virtual_chassis` takes a name (resolved against the `virtual_chassis` vocabulary, so a miss lists the closest
  and available names) or an id and returns every member (position, priority, device type, `is_master`, and with the
  addresses switch `primary_ip4` and `serial`). A stack without a master address is data (`master_primary_ip4: null`),
  not an error. **Gating:** both tools need inventory (checked before any request); the master address and the
  members' address and serial need addresses; the member records are an allow-list (`_STACK_MEMBER_PLAIN`), so a
  field added to the library is not shown until a rule names it. **Not verified live:** that Nautobot's `virtual_chassis`
  GraphQL root accepts `name__ic` and the `id` filter (the step only used `name`).
* **Totals ("how many").** Every list tool (`list_devices`, `list_locations`, `list_interfaces`, `list_ip_addresses`,
  `list_prefixes`, `list_virtual_chassis`) returns `total`, the number of rows matching the filters in all, so "how many
  devices are tagged Production" is one call with the filters and `limit=1`; there is no separate count tool. One
  implementation: `queries/common.py::list_with_total` (every list query calls it) and `GraphQLClient.count`
  (`client.py`). On the last page `total = offset + returned` costs nothing; otherwise one count request is made.
  `count` asks the REST list endpoint for `?limit=1&depth=0` (never `brief`: Nautobot rejects it as an unknown filter
  field, seen on 3.2.11) and reads `count` (`REST_LIST_ENDPOINTS`, one entry per root; Nautobot's
  GraphQL has no total); a client without REST (`RestNotSupported`), or a 200 whose `count` is null (Nautobot's count
  timeout), pages `id` over GraphQL up to 5000 rows and then reports `total_exact: false` (a lower bound). A count
  that is smaller than the page proves (`has_more` means a row exists beyond `offset + returned`) is a filter applied
  differently and becomes `total_error`; a count that is too *large* (for example `STRICT_FILTERING=false` dropping an
  unknown parameter, which makes the REST count the size of the whole table) cannot be detected, so on such a Nautobot
  remove the roots from `REST_LIST_ENDPOINTS`. Filter values are in the REST URL (a GraphQL POST body does not carry
  them there): the backend adapter drops the exception chain (the service's message holds the endpoint) and the MCP
  server sets the `httpx` logger to WARNING (it logs URLs at INFO). A Nautobot access log or proxy still records them.
  The name lists (`list_roles`, `list_statuses`, `list_tags`, `list_device_types`, `list_platforms`, `list_namespaces`,
  `list_location_types`) return everything and have no `total`; the prompt says so. A failing count never hides the rows: the page comes back with
  `total_error` (a short sentence) and no `total`. The count runs inside the already gated tool, so counting IP
  addresses still needs the addresses switch. Transports: the backend's `NautobotServiceClient.rest_get`, and the MCP
  client's new `rest_get` (GET only, same fixed-sentence errors). **Not verified live:** that each root's REST filters
  match the GraphQL filters the library sends; compare a REST count with a paged count for every filter name before
  relying on it, and delete a root from `REST_LIST_ENDPOINTS` if it differs (it then uses the GraphQL count).
* **Next free IP** (`get_next_free_ip`, `queries/free_ip.py`): the question "Get the next IP address in the
  prefix xyz", the same lookup as the workflow step `get-next-free-ip` (`workflow_steps/get_next_free_ip/`),
  whose code is not imported (the library depends on neither `backend` nor `workflow_steps`); the step and the
  tool must keep the same rules. A prefix in CIDR form (host bits cleared, as in the step) or a bare address
  (the most specific containing prefix); the prefix is found through GraphQL (`prefix` / `contains`, optional
  `namespace` resolved against the vocabulary), then the free addresses come from the REST endpoint
  `ipam/prefixes/{id}/available-ips/` (GraphQL has none), so `GraphQLClient` gained `rest_get`, implemented
  by the backend adapter with a GET through `NautobotService.rest_request` and left unsupported by default
  (the MCP server does not offer this tool). Differences from the step on purpose: no namespace default
  `Global`: a prefix that exists in several namespaces is an error that lists them, because a model
  assuming `Global` would answer for the wrong network; `count` is at most 20; a shortage is an answer
  (`complete: false`, with a note) not an error, and the note tells a full prefix from a read window cut at 1000
  addresses. **It reserves nothing**: the result and the prompt say so, so the model does not present the
  address as allocated. `start_offset` defaults to 1 as in the step. Not verified live: whether Nautobot's
  `available-ips` lists the network and broadcast address.
* **Router.** `can_read_nautobot` = `sources.nautobot:read` and at least one configured Nautobot source; without
  a source the tools are not offered.
* **Tests.** `backend/tests/unit/test_ai_nautobot_tools.py` (gates, errors, redaction, transport, reader,
  session wiring), `libs/nautobot_read/tests/`, `mcp/nautobot/tests/`. Mutation-checked: ungating
  `list_devices`, `list_prefixes` or `list_ip_addresses`, allowing unknown fields, sharing `comments`, an IP or
  prefix description without the content switch, or the location description, removing the redaction or the cap, and turning expected errors into "no access" each
  fail a test.
* **Packaging.** `pip install ../libs/nautobot_read` next to the requirements: `backend-ci.yml`,
  `Dockerfile.basic`, `.worker`, `.all-in-one` (wheelhouse) and the MCP image (named build context
  `nautobot_read`, `mcp/nautobot/Dockerfile`). For local work, from `backend/`: `pip install -e ../libs/nautobot_read
  --config-settings editable_mode=compat` (Pyright does not follow the default editable hook).
* **Open.** Live check with a real model and the dev Nautobot (the library is verified against the MCP tests
  and a fake Nautobot only); several Nautobot sources (the first usable one is used, no `source` argument);
  whether the prompt should mention
  `get_device_attributes` (inventory surface only) is undecided.

## 44. Cabling on Nautobot interfaces (2026-11-04)

**What.** `get_device` (first 100 interfaces) and `list_interfaces` now show the cabling Nautobot documents, so the
model can see which devices are neighbours. This is what `get_documented_neighbors` (§24.3) was meant to be; no
separate tool was built. It lives in the shared library (`libs/nautobot_read/queries/dcim.py`), so the MCP server's
`get_device` gets it too.

* **Selection.** `INTERFACE_SELECTION` adds `cable { id label status { name } }` and
  `connected_endpoint { __typename ... on InterfaceType { name device { name } } }`. One selection for every
  Nautobot version: both fields exist on 3.1 and 3.2 (read from the 3.1.3 and 3.2.4 source). It deliberately does
  **not** use the 3.2-only `Cable.interfaces` (a field unknown to 3.1 fails the whole query, even in a skipped
  `@include`), so there is no version probe here. This differs from the `get-nautobot-attributes` step, which has
  a version-specific selection and an optional normalization (`cable.interfaces`, `cable.far_end`); the assistant
  tools do not use it.
* **Shape.** An interface with a cable has `cable: {id, status, label?}` and, when the far end is an interface,
  `connected_to: {device, device_id, interface}` (the id, because a device name is unique only per location; pass it to `get_device`). An interface **without** a cable has neither key (most of them), so the
  answer stays short; the tool text says that no keys means "no cable documented", not "nothing plugged in".
* **A cable can have no `connected_to`** (circuit, console or power end, no path destination, or a peer the token may not view: Nautobot nulls it). The tool texts and `NAUTOBOT_PROMPT` say so, so the model does not invent a neighbour.
* **`connected_to` is the end of the cable path** (`connected_endpoint`), not the direct peer: through a patch panel
  or circuit it names the interface at the far end, or is absent when the end is not an interface. Multi-lane
  (breakout) cables show one far end: 3.2's `connected_endpoint` is the first cable path's destination, and
  `Cable.interfaces` (all lanes) is not usable on 3.1.
* **`list_interfaces(cabled_only=true)`** keeps only interfaces that have a cable ("the neighbours of this device").
  The lib client gained boolean filters (`list_page` declares a bool as `Boolean`, not `[String]`; `count` sends
  `true` / `false` over REST) because the Nautobot filter `has_cable` is a boolean filter (GraphQL type `Boolean`,
  read from the 3.1.3 and 3.2.4 filter sets). **Not run against a live server**: send
  `{ interfaces(device_id: ["<id>"], has_cable: true) { name } }` once to confirm.
* **Gating.** Unchanged for the tools (`list_interfaces` needs addresses, `get_device` inventory and, for its
  interfaces, addresses). The neighbour (device and interface names) and the cable id and status come with them. A
  **cable label is free text** (a patch note, a ticket number): it is withheld without the content opt-in, like an
  interface description, and `withheld_fields` says `cable_labels: content_data` (only when an interface actually
  had a label).
* **MCP.** The MCP `get_device` returns the library object, so it includes `cable.label` (free text) with no content gate, like interface descriptions already; anyone who can call MCP holds the Nautobot token, so this is a new field in the LLM context, not a new privilege. Left as is on purpose.
* **Tests.** `libs/nautobot_read/tests/` (100 % coverage kept), `backend/tests/unit/test_ai_nautobot_tools.py`.
* **Open.** The live check of `has_cable`; a real device with cabling through a patch panel; whether the
  prompt should push the model towards `cabled_only` for neighbour questions.

## 46. Finding an interface by MAC address: `list_interfaces_by_mac` (2026-11-05)

**Why.** Asked *"On which interface can I find the MAC address AA:BB:CC:00:01:00?"* the assistant answered that none of
its tools reads a device's MAC address table. The MAC was already in the data (§31/§44: the Nautobot attribute query
selects `mac_address` for every interface, so `get_device`, `list_interfaces` and `get_device_attributes` return it, and
so does the `get-nautobot-attributes` bag), but nothing could search **across devices** by MAC (`list_interfaces`
needs a `device`), and nothing told the model that Nautobot documents interface MACs. Verified on the dev Nautobot
3.2 (read-only GraphQL): the stored bags of runs 498 and 499 carry `mac_address` on every interface, and the
step's query was not changed.

**Tool** `list_interfaces_by_mac(mac_address, limit, offset)` (`tools/nautobot_tools.py`, library
`queries/dcim.py::list_interfaces_by_mac`; **also an MCP tool** with the same name and arguments,
`mcp/nautobot/nautobot_mcp/tools/dcim.py`, which, like the other MCP tools, has no per-user data switches: it returns what the
Nautobot token may read and `READ_ONLY` annotates it):

* `mac_address` is a complete MAC in any notation (`aa:bb:cc:00:01:00`, `aabb.cc00.0100`, `aa-bb-cc-00-01-00`, any case,
  or bare hex). `networks.mac_address` turns it into `AA:BB:CC:DD:EE:FF` before the request and rejects anything else with a
  message for the model (a malformed value would otherwise surface as a raw GraphQL error). Nautobot's
  `interfaces(mac_address: [...])` filter matched the same interface for the colon, lower-case and Cisco-dotted forms.
  Partial matches (`mac_address__ic`) work only on the canonical colon form and are not offered.
* Each row: `device`, `device_id`, `interface`, `mac_address`, `type`, `enabled`, `status`, `ip_addresses`, plus the
  usual `total` / `has_more` / `applied_filters`. No description or cabling (no free text to withhold). **Several rows are
  possible**: all-zero and virtual MACs are shared (the dev Nautobot has `00:00:00:00:00:00` on a port-channel), so the
  description tells the model to report every row, and an empty answer means "not documented", not "does not exist".
* **Gating:** data class *addresses*, checked before any request (like `list_interfaces`); MAC addresses are address data,
  the class the Catalyst Center tools already use for `mac_address` (§42).
* **Documented, not learned.** The tool description and the general prompt say this is the MAC recorded on an interface in
  Nautobot, **not** the MAC address table a switch has learned: "which port does host X sit behind" is answered live by
  `show mac address-table`, which the model may propose with `propose_device_command` (§29) when it is offered. The
  prompt also forbids the earlier answer ("no MAC address table, so I cannot look it up") and presenting a documented
  MAC as proof of where a host is plugged in.
* The descriptions of `get_device`, `list_interfaces` and `get_device_attributes` now name `mac_address`.

**Help page.** The Ask the Net help dialog (`frontend/.../ask-the-net/constants/help-content.ts`) lists
`list_interfaces_by_mac` in the Nautobot section with the example questions, says the MAC is the documented one and
needs the addresses opt-in, mentions the MAC on `get_device` / `list_interfaces`, and names `show mac address-table`
(live device commands) for the learned table; `help-content.test.ts` pins these entries.

**Workflow step.** The help and dialog text of `get-nautobot-attributes` name the MAC and its path
(`nautobot.interfaces[name=Ethernet0/0].mac_address`) and point to Update Attribute / Update Device for changing it.

**Tests.** Library: every notation, malformed values (nothing sent), no match, several matches, paging, rows without a
device (`libs/nautobot_read/tests/test_dcim.py`, 100 % coverage kept). Backend: the gate sends nothing without the
addresses switch, canonical filter, bounded inputs, readable error, the description separates documented MAC from the MAC
table (`test_ai_nautobot_tools.py`); `test_nautobot_attribute_bag_query.py` pins `mac_address` in the `interfaces` selection
for every cables layout (mutation-checked); a vitest render test pins the Help tab text.

**Open (not verified).**

* A live run with a real model: whether it now picks `list_interfaces_by_mac` for the question above and phrases the
  documented-vs-learned difference correctly (the tool, its gate and the prompt text are unit-tested only).
* The MCP tool was tested against the fake client of `mcp/nautobot/tests` only (registration, read-only annotation, the
  canonical filter, paging, empty answer, a malformed MAC as a tool error; coverage stays 100 %), not through a real MCP
  client against the dev Nautobot. `list_interfaces` itself is still not an MCP tool.
* A learned-MAC lookup on the device itself (`show mac address-table` through the §29 card, optionally parsed with §43)
  works through the existing proposal tool; there is no dedicated tool or playbook for it yet.
