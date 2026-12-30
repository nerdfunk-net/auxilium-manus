# AI assistant tool chain: index

This file used to hold the whole design and implementation log of the assistant's tool chain (4 500 lines). It is now an index: **the section numbers did not change**, so a reference such as `doc/AI_TOOL_CHAIN.md` §49 still names the right text; the table below says which file holds it.

Where to read:

- **What is true now:** `doc/ai_toolchain/REFERENCE.md` (rules, surfaces, gates, budgets and the generated catalogue of every tool).
- **How a feature works and what was verified when:** its family file in the table below.
- **Flowcharts of the built-in playbooks:** `doc/ai_toolchain/PLAYBOOK_FLOWCHARTS.md` (generated, see §68).
- **How the design came about:** `doc/ai_toolchain/LOG.md` (frozen).
- **What is open:** `doc/OPEN_AI_TODOS.md`. The assistant itself is described in `doc/ai_integration/AI_ASSISTANT.md`; the permissions in `doc/claude/auth.md`.

Original status line and purpose, as written when the file was a log of one design:

> Status (2026-12-01): **built**, about 135 tools (§27 onwards). The file grew as a log: §1-§26 are the design notes of
> 2026-10-28 to 2026-10-31, and a section whose design was changed says so in a banner at its top; §27 onwards record
> what was built, newest last. For the state of a feature read its newest section and `doc/OPEN_AI_TODOS.md`; for the
> gates of a tool, `doc/claude/auth.md`. Originally: this file records the reasoning behind letting the
> in-app AI assistant run device tasks (run a command, fetch configs, parse them with TextFSM) and
> how to keep the door open for (a) chains longer than eight steps over many devices and (b) a later
> switch to PydanticAI. Read `doc/ai_integration/AI_ASSISTANT.md` first; this file extends it and
> names the invariants it would change.
>

| § | Title | File |
|---|---|---|
| 1 | Goal | `ai_toolchain/LOG.md` |
| 1a | Guiding principle: tools first | `ai_toolchain/LOG.md` |
| 2 | Facts about the current code (verified by reading) | `ai_toolchain/LOG.md` |
| 3 | Invariants this feature touches (decision required) | `ai_toolchain/LOG.md` |
| 4 | Execution path | `ai_toolchain/LOG.md` |
| 5 | Why not PydanticAI as a replacement right now | `ai_toolchain/LOG.md` |
| 6 | Designing so that long chains and many devices stay possible | `ai_toolchain/LOG.md` |
| 7 | Loop-agnostic structure (the "do not block PydanticAI" rules) | `ai_toolchain/LOG.md` |
| 8 | When to reconsider PydanticAI (triggers) | `ai_toolchain/LOG.md` |
| 9 | Worked examples | `ai_toolchain/LOG.md` |
| 10 | Implementation order (tools §12, security §13, run shell §14; step 0 in §10a; layout §17) | `ai_toolchain/LOG.md` |
| 11 | Open questions | `ai_toolchain/LOG.md` |
| 12 | Tools (deep dive) | `ai_toolchain/LOG.md` |
| 13 | Security (deep dive) | `ai_toolchain/LOG.md` |
| 14 | Run shell (deep dive) | `ai_toolchain/LOG.md` |
| 15 | Reference study: the Batfish MCP server | `ai_toolchain/LOG.md` |
| 16 | Starting released workflows | `ai_toolchain/runs-and-workflows.md` |
| 17 | Code layout | `ai_toolchain/LOG.md` |
| 18 | Pre-checks before implementation (plan item 0.3), facts by reading the code | `ai_toolchain/LOG.md` |
| 19 | Decisions (proposal accepted 2026-10-28) | `ai_toolchain/LOG.md` |
| 20 | Handover: continuing locally | `ai_toolchain/LOG.md` |
| 21 | Playbook tools (proposal for the tool list) | `ai_toolchain/playbooks.md` |
| 22 | Baseline comparison tools (Git-based) | `ai_toolchain/LOG.md` |
| 23 | Baseline tool: plan, open points, workflows | `ai_toolchain/LOG.md` |
| 24 | Connectivity tool: neighbours of a device (Layer 2 and Layer 3) | `ai_toolchain/device-commands.md` |
| 25 | Local, organisation-specific playbooks | `ai_toolchain/playbooks.md` |
| 26 | Naming in the UI: "Ask the Net" | `ai_toolchain/LOG.md` |
| 27 | Implementation status, 2026-11-01 | `ai_toolchain/LOG.md` |
| 28 | Handover for the next session (2026-11-01, end of day) | `ai_toolchain/LOG.md` |
| 29 | Phase 3 start: device commands from Ask the Net (2026-11-01) | `ai_toolchain/device-commands.md` |
| 30 | Device configs from the git backup (2026-11-01) | `ai_toolchain/config-and-files.md` |
| 31 | Nautobot tools: DCIM and IPAM reads (2026-11-01) | `ai_toolchain/nautobot.md` |
| 32 | Snapshot parse diagnostics: `get_snapshot_parse_issues` (2026-11-02) | `ai_toolchain/batfish.md` |
| 33 | Device names: Batfish hostname vs Nautobot full name (2026-11-02) | `ai_toolchain/batfish.md` |
| 34 | Devices with hundreds of interfaces (2026-11-02) | `ai_toolchain/batfish.md` |
| 35 | Review fixes, 2026-11-02 | `ai_toolchain/LOG.md` |
| 35a | Token budget per user and token diagnostics (2026-11-09) | `ai_toolchain/platform.md` |
| 36 | Time budget and the timing log (2026-11-02) | `ai_toolchain/platform.md` |
| 37 | Listing the devices and IPs of a snapshot (2026-11-02) | `ai_toolchain/batfish.md` |
| 38 | Review fixes for §37, 2026-11-02 | `ai_toolchain/LOG.md` |
| 39 | `get_device_facts` on one `nodeProperties` question (2026-11-02) | `ai_toolchain/batfish.md` |
| 40 | Run explanations in Ask the Net (2026-11-02) | `ai_toolchain/runs-and-workflows.md` |
| 41 | Searching the config backups: `search_config_backups` (2026-11-03) | `ai_toolchain/config-and-files.md` |
| 42 | Catalyst Center tools: `find_catalyst_center_device`, `get_catalyst_center_device_details` (2026-11-03) | `ai_toolchain/controllers.md` |
| 43 | Parsing device output: TextFSM and Genie (2026-11-03) | `ai_toolchain/device-commands.md` |
| 44 | Cabling on Nautobot interfaces (2026-11-04) | `ai_toolchain/nautobot.md` |
| 45 | Neighbour discovery tools (2026-11-05) | `ai_toolchain/device-commands.md` |
| 46 | Finding an interface by MAC address: `list_interfaces_by_mac` (2026-11-05) | `ai_toolchain/nautobot.md` |
| 47 | ACI tools: 14 tools, phases 1-4 (2026-11-07) | `ai_toolchain/controllers.md` |
| 48 | Client data tools: `find_client`, `list_clients`, `get_client_history`, `get_client_data_coverage` (2026-11-07) | `ai_toolchain/client-data-and-dns.md` |
| 49 | Feature learn: "learn OSPF of X" (2026-11-08) | `ai_toolchain/device-commands.md` |
| 50 | DNS lookups: `get_dns_lookup` (2026-11-10) | `ai_toolchain/client-data-and-dns.md` |
| 51 | Ping and traceroute from a device: `propose_ping_traceroute` (2026-11-12) | `ai_toolchain/device-commands.md` |
| 52 | Walking through the network: playbook `walk-the-network` (2026-11-12) | `ai_toolchain/device-commands.md` |
| 53 | Reports from Ask the Net: `propose_report` (2026-11-13) | `ai_toolchain/runs-and-workflows.md` |
| 54 | Interface errors: `summarize_interface_errors` and the playbook `interface-errors-of-a-device` (2026-11-17) | `ai_toolchain/device-commands.md` |
| 55 | Devices by IPv4 address in every device tool (2026-11-17) | `ai_toolchain/device-commands.md` |
| 56 | Interface utilization: `summarize_interface_utilization` and the playbook `interface-utilization-of-a-device` (2026-11-17) | `ai_toolchain/device-commands.md` |
| 57 | SD-Access overlay / underlay: `list_catalyst_center_fabric` (2026-11-18) | `ai_toolchain/controllers.md` |
| 58 | Catalyst Center health: `get_catalyst_center_device_health`, `list_catalyst_center_site_health` (2026-11-18) | `ai_toolchain/controllers.md` |
| 59 | SD-Access virtual networks: `list_catalyst_center_virtual_networks` (2026-11-18) | `ai_toolchain/controllers.md` |
| 60 | SD-Access border handoffs: `list_catalyst_center_border_handoffs` (2026-11-18) | `ai_toolchain/controllers.md` |
| 61 | Compare a file with Nautobot: `compare_file_with_nautobot` and the playbook `compare-file-with-nautobot` (2026-11-19) | `ai_toolchain/config-and-files.md` |
| 62 | Per-user read budgets of the remaining readers (2026-12-01) | `ai_toolchain/platform.md` |
| 63 | Reader contracts and import direction (2026-12-01) | `ai_toolchain/platform.md` |
| 64 | Live client lookup: `find_catalyst_center_client` (2026-12-07) | `ai_toolchain/controllers.md` |
| 65 | Scheduled workflows and reports: `list_workflow_schedules`, `list_report_schedules` (2026-12-25) | `ai_toolchain/runs-and-workflows.md` |
| 66 | Generic dataset query: datasets instead of one tool per question (phase 1 tested by the maintainer, phase 2 `devices` tested by the maintainer, phase 3 `runs` tested by the maintainer, `device_data` §66.26, tested by the maintainer; config search over selected devices §66.20; custom fields of device types and locations §66.22; `prefixes` and `ip_addresses` §66.24, tested by the maintainer; note on a failed backup run §66.25, tested by the maintainer before the review fixes; 2026-12-27) | `ai_toolchain/GENERIC_QUERY.md` |
| 67 | Port panel: `render_port_panel` (2026-12-27) | `ai_toolchain/device-commands.md` |
| 68 | Playbook flowcharts in Ask the Net: `render_playbook_flowchart` (2026-12-29) | `ai_toolchain/playbooks.md` |
| 69 | Topology diagrams: `render_topology`, `render_walk_topology` (2026-12-30) | `ai_toolchain/device-commands.md` |
