# AI tool chain: Client data and DNS

Where a host is connected (the Collect Client Data step's tables) and DNS lookups.

Section numbers are the ones used in code comments and documents (`doc/AI_TOOL_CHAIN.md` is the index). A remark about what is "open" or "still to do" inside a section was true on its date; `doc/OPEN_AI_TODOS.md` is the list of what is open now.

## 48. Client data tools: `find_client`, `list_clients`, `get_client_history`, `get_client_data_coverage` (2026-11-07)

Where was a MAC address, IP address or hostname seen? The tools read the tables the `collect-client-data` workflow step fills
(`doc/CLIENT_DATA.md`): ARP and MAC address tables of the collected switches and routers, with the DNS name of the address when
collected. They read **stored observations, not the live network**; every row carries `collected_at` and `age_seconds`, and the prompt
(`CLIENT_DATA_PROMPT`) tells the model to give the age and never to call an answer current without it.

* **Tools** (`tools/client_data_tools.py`, reader `client_data_reader.py::DbClientDataReader`):
  * `find_client(address)`: one MAC (any notation), IPv4 / IPv6 address (any notation) or hostname, matched as a **whole value** (`exact`:
    `10.0.0.5` does not find `10.0.0.50`). A hostname without a dot also matches the first label of the stored name (reverse DNS stores the FQDN: `pc1` finds `pc1.example.net`, not `pc10.example.net`; `_hostname_equals` in the query repository, also used by the history; 2026-11-16). It asks the repository for `likely_first` ordering, so the likely location is on the first page
    even when 60 switches saw the host on an uplink (a test runs the real repository through the tool). Twelve hex digits without a
    separator are tried as a MAC and, if nothing is found, as a hostname (`query.kind` says which matched). Returns every device that saw it, ordered `likely_location` first, then access ports, then uplinks, with a top-level
    `likely_location` (device, port, VLAN, VRF, IP, hostname) or `null`. A value that is neither an address nor a hostname (`10.0.0.999`) is an
    error without a read. An empty `rows` is an answer, never "does not exist": the note sends the model to `get_client_data_coverage`.
  * `list_clients(device, port, vlan, vrf, mac_contains, ip_prefix, ip_contains, hostname_contains, hide_uplinks=true, page)` (ordered by address, numerically on PostgreSQL): substring filters
    (`ip_contains` is text only: `10.1.` also matches `110.1.2.3`; `ip_prefix` is the start of the address and rejects a CIDR), 20 rows
    per page with the true `total_rows` and a "continue with page=N" note. The preview size is a constant (§12.6 rule 2); `page` is the only
    way on.
  * Every observation carries `age_seconds` (the port or ARP entry) and `ip_age_seconds` (the ARP data the IP came from; they differ because
    ARP and the MAC table are collected separately). The notes tell the model to quote both when they differ.
  * `get_client_history`: exactly one of `mac_address`, `ip_address`, `hostname` (it asks for one row more than it shows, so `truncated` and
    `total_rows_exact` are true when the list was cut); the retained collections only (a device keeps its last
    `CLIENT_DATA_KEEP_SESSIONS` runs), newest first; the note says it is short, not a timeline.
  * `get_client_data_coverage` is an envelope of device rows (whole rows are dropped to fit the output limit, `offset` continues) with a
    `summary` (devices, tables not collected, MAC tables not supported): per device, when ARP and the MAC table were each last collected (`arp_age_seconds`, `mac_age_seconds`; they can come
    from different runs, `skipped` = never collected), the status of its ARP, MAC and VRF commands (`ok`, `not_supported`, `no_template`,
    `skipped`), the entry counts and `vrf_results` (per VRF: ARP status and rows, so an empty VRF (`ok`, 0 rows) is told from an unreadable one;
    `null` = VRFs not discovered). `not_supported` is "table missing", not "table empty"; a device not listed was never
    collected.
* **Uplinks:** the repository computes, from the current data, `macs_on_port` (distinct MACs a device learned on that port), `is_uplink`,
  `uplink_reason`, `uplink_to` and `likely_location`. A port is an uplink when LLDP/CDP saw a switch, router or wireless access point on it or
  on a member of its port-channel (`uplink_reason` `neighbor`, `uplink_to` names it; collected only where the step's `collect_neighbors` was on)
  or when it learned more MACs than `CLIENT_DATA_UPLINK_MAC_THRESHOLD` (default 10, `mac_count`, a guess: a busy hypervisor can pass it).
  `likely_location` is, per MAC, the observation on a non-uplink port with the fewest MACs (ties by device name and port); an uplink never beats
  an access port. The tool notes and `CLIENT_DATA_PROMPT` tell the model that `neighbor` is certain and `mac_count` a guess;
  `list_clients` hides uplink rows by default. Coverage has the neighbour table as a third table (`neighbor_status`, `neighbor_entries`,
  `neighbor_age_seconds`; `summary.neighbours_not_collected`). `doc/CLIENT_DATA.md` "Uplinks and the likely location".
* **Speed of the lookups (2026-11-13):** the correlated view was built for the whole network before the filter cut it, which was quadratic (61 s and 176 million discarded join rows for one IP on 9,800 MAC rows, so `find_client` ran into the 120 s budget). A lookup now correlates only the MACs its filters can match, and PostgreSQL runs it without nested loops; 0.1-0.5 s with 29,000 MAC rows and 17,400 hostnames, also without a filter. The answer is unchanged (compared with the full view in `test_client_data_narrowing.py`). `doc/CLIENT_DATA.md` "Cost of a lookup".
* **`find_host` (removed 2026-12-01, D7-b).** From 2026-11-08 a merged tool asked the client data and the ACI fabric in one call
  when both were offered (with `HOST_LOOKUP_PROMPT`). It was taken off the surface: "where is this address" is one route, the playbook
  `where-is-this-host`, which asks `find_client` and `find_aci_endpoint` separately (in an order that follows the user's words since 2026-12-07, see the update at the end) and reports each source
  with its own age (the client data is stored, the fabric live). Every check of both tools is unchanged.
* **Gates:** the inventory **and** the addresses switch for the three address tools (device names and addresses), checked before any read so
  existence cannot leak (mutation-checked); coverage lists device names only and needs the inventory switch. `client_data:read` is checked
  on **every call** by the reader (a revoked grant stops the tools at once, tested) and decides whether the router offers the tools at all.
  The permission is not part of the seeded `viewer` role. A `ClientDataAccessError` is a fixed sentence naming the permission; any other
  failure is the generic "failed unexpectedly" of the choke point, with the stack in the log only.
* **REST:** the same queries are `GET /client-data`, `/client-data/history` and `/client-data/devices` (`routers/client_data.py`, permission
  `client_data:read`, bucket `client-data-read` 120 per minute; `page_size` at most 500, `limit` at most 1000). There is no UI page yet
  (`doc/OPEN_WORKFLOW_STEPS.md`).
* **Wiring:** `build_general_session(readers={"client_data_reader": ...})` (offered with the permission alone, like ACI), `routers/ai_assistant/chat.py`
  (`can_read_client_data`), `known_general_tool_names()` (playbooks may name the tools), the "no tools" sentence lists "client data".
* **Checked live (2026-11-08):** the maintainer ran the LLDP/CDP uplinks, `find_host` (since removed, above) and the playbook/prompt change in their lab and report that they work. The lab is IOS only and has no port-channel, so NX-OS and port-channel uplinks are still unverified.
* **Not verified:** a run with a real model (the maintainer does it with their own key; record the result here, as §42 and §47 do), the tools
  against real collected data from a larger network, and the quality of `likely_location` on topologies with port-channels, VPC, wireless or
  hypervisors. The built-in playbook `where-is-this-host` (sources in the order client data, Nautobot, Batfish, ACI, DNS as of 2026-11-08; since 2026-12-07 Catalyst Center live and ACI move first by the user's words, §64; coverage when the client data is empty; data class A) fixes the order and the age/uplink wording (it is not verified with a real model). A live question "Find the IP address 192.168.180.2" was answered from Batfish and Nautobot alone ("not configured on any device, unassigned in Nautobot") without `find_client`; `CLIENT_DATA_PROMPT` and the playbook now say that Nautobot stays part of the answer (a network device's address is documented there) and that `find_client` is always called as well, because those sources only know devices. Checked again live by the maintainer on 2026-11-08: works. Open: a per-user rate bucket like
  `ai-aci-read` (the data is local, so it is not needed for load).

* **Playbook `where-is-this-network`** (2026-11-16): "Where is the prefix 192.168.178.0/24 configured?", "Where do you see the network X?", "Where is the xxx network configured?". Fixed order for a small local model: Nautobot (`list_prefixes`, a name first resolved by role, tag, location), Batfish (`get_ip_owners` with the prefix, `get_routes` with `prefix_match_type=exact`), the git config backups (one `search_config_backups` over the octets the mask fixes, never `get_config_backup` per device), ACI (`list_aci_subnets`); one table. The system prompt points to it. The config-backup tools are still offered only with the Batfish tools, the content switch and `git.files:read` (§30); without them the playbook writes "config backups: not available" and goes on. Not verified with a real model.

* **Interface spellings** (2026-11-16, reviewed and fixed the same day): `Po51` (client data, MAC table), `Port-channel51` (Nautobot, configs), `Port-Channel51` (Batfish) and "port-channel 51" are one interface, but Nautobot's `name_contains` and the config `starts_with` match as text, so `Po51` found nothing and the model reported "not documented". `services/network/interface_names.py` has `interface_name_variants` (as typed, canonical long name, short forms; IOS `Et` and NX-OS `Eth` for Ethernet; only for a string that is one whole interface name) and `is_complete_interface_name` (`Po51` yes, `Gi1/0/` no). A **whole name** lists only the interface that is the same port under any spelling (`list_interfaces`: the spellings are tried one after the other and only rows whose name canonicalises to the typed one are kept, so `Gi1/0/1` never returns `Gi1/0/10` and a stored `Po510` does not hide `Port-channel51`; `get_config_section(starts_with='interface ...')` returns the identical interface or nothing, never the prefix fallback). **Part of a name** stays a text match: as typed, then the other spellings, with a note that the rows are a text match. The Batfish `interface` argument is not retried (its name matching is not verified); its description and the prompt say to copy the spelling the snapshot lists. Not verified with a real model or a live Nautobot.

## 50. DNS lookups: `get_dns_lookup` (2026-11-10)

"Which name belongs to 1.1.1.1?" and "What IP address has LAB.local.zz in DNS?" had no tool: Nautobot and Batfish show what is
documented or configured, not what a resolver answers. **Built 2026-11-10, unit-tested only; not run with a real model or against
the lab's DNS.**

* **Tool** (`tools/dns_tools.py`, name `get_dns_lookup` because reads start with `get_`, `test_ai_hardening`): one input, `query`.
  An IP literal is a **reverse** lookup (names), anything else a **forward** lookup (addresses, `canonical_name`). The result has
  `kind`, `asked` (the normalised name or address), `status` (`found`, `not_found`, `unavailable`, `not_allowed`), `resolver`
  and a `note`: live answer of the **backend host's system resolver**, not stored, not necessarily what the device gets from its own
  DNS server, no TTL, `not_found` is never proof that a host does not exist, compare with Nautobot.
* **Resolver** (`dns_resolver.py`): standard library only (`getaddrinfo` with `AI_CANONNAME`, `gethostbyaddr`) in a thread with a
  3 s timeout and at most 8 lookups at once (a timed-out thread lives until the OS gives up). It never raises: NXDOMAIN / no data is
  `not_found`; a timeout, `EAI_AGAIN` or any other error is `unavailable`. A reverse answer that is the address itself is `not_found`.
  There is no `dnspython` and no way to choose the DNS server: it is whatever the backend host uses (`/etc/hosts` and search
  domains included). A different server or record types (CNAME chain, TTL, MX) would need `dnspython`; not done.
* **Exfiltration guard** (`dns_policy.py`, `core/dns_names.py`): a DNS query leaves the building, so a prompt-injected model could
  send data out in a name such as `<secret>.attacker.example`. A forward lookup is therefore allowed only for a fully qualified name
  under a suffix in **`AI_DNS_ALLOWED_SUFFIXES`** (comma separated, label-boundary match: `xlocal.zz` is not under `local.zz`; the
  suffix itself and single-label names are refused, because the resolver's search domains would step around the check). An empty
  list refuses every name lookup. The refusal is `not_allowed` with the allowed suffixes, and **nothing reaches the resolver**.
  A reverse lookup sends an address (at most 128 bits), so it needs no list; loopback, link-local (the cloud metadata address),
  unspecified, multicast and reserved addresses, a scope id and an IPv4-mapped form of those are refused. Public addresses
  are allowed (the `1.1.1.1` example).
* **Gates:** operator switch `AI_DNS_LOOKUP_ENABLED` (default off; `core/config.py`, docker compose, both `.env.example` files,
  `doc/claude/development.md`); the user's **inventory and addresses switches**, checked before any lookup (mutation-checked: without
  them the resolver is not called); output through the redactor. **No RBAC permission**: any user of Ask the Net with the switches on
  may use it. The `dns` entry of `general_capabilities.py` builds `SystemDnsResolver` on the switch alone, the surface adds
  `DNS_PROMPT` and lists "DNS" in the "no Batfish" sentence. A startup warning is logged for the switch on with an empty suffix list;
  a malformed suffix refuses to start.
* **Not done / open:** a per-user rate bucket (the chat budget and the concurrency cap bound it today); a playbook that compares DNS
  with Nautobot for a device (`DNS_PROMPT` asks for the comparison); a run with a real model; a check against the lab DNS
  (`AI_DNS_LOOKUP_ENABLED=true`, `AI_DNS_ALLOWED_SUFFIXES=local.zz`: "Which name belongs to 1.1.1.1?", "What IP does LAB.local.zz
  resolve to?", and a name outside the suffix must come back `not_allowed`).

**Update 2026-12-07 (§64).** `where-is-this-host` now asks by the user's words: a client, a bare address or "now" asks Catalyst Center live (`find_catalyst_center_client`) before the stored client data; an explicit server asks ACI first. See `controllers.md` §64.
