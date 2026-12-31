# Topology Map

`/topology-map`: add devices one by one and see how they are connected, as a React Flow map.

**Starting a new session? Read "Status and handover" first.**

## Status and handover (2026-12-31)

- **Saved maps are built** (see "Saved maps"), not committed. Tests green (backend 17,634 unit; frontend topology map,
  workflow and lib tests); checked in a browser with a stub backend and the real map routes on SQLite, **not** against
  PostgreSQL or a real Nautobot.
- **Committed on `feature/topology-map`** (`30fb3b34`, `ccc141ba`, `4a4f4994`); not merged into `main`, and there
  is no remote branch (not pushed). Merge or push only when asked.
- **The link and node styling plan is complete** (model, selection and panel, line and color, labels, curves,
  documentation), followed by: line shape per link, no map-wide link settings, better label placement, port
  order by line direction, the fixes of the code review (`doc/analysis/REVIEW.md`), grid and snap switches.
- **Tests green at handover:** frontend 4,162, `tsc` clean, lint clean on the map, `npm run build` ok. Backend
  unit 17,621.
- **Open checks**
  - Two-row port labels on upright lines are a **trial**: the user has not said whether to keep them. The
    alternative offered is to turn such a label along the line.
  - Styling, label placement and the grid switches were checked in a browser with a stub backend only, not with
    the user's lab devices.
  - The review fixes were not checked in a browser or against a real Nautobot or device.
  - The workflow canvas was not looked at in a browser after its edge drawing, overview panel and grid switches
    moved to shared components (its tests pass).
  - Not recorded: whether Live (SSH) reads and the merge of cable and CDP links were tried.
- **History of the drawing:** version 1 was a Mermaid flowchart; the canvas got too small, so it was replaced by
  React Flow + ELK. Ask the Net still uses Mermaid (`services/topology/mermaid.py`); do not change that for the map.

### The user's decisions
- The source is chosen **per device** (Nautobot cables or live CDP/LLDP); one map mixes both. One SSH login per map.
- **All configuration lives in the right panel.** On the canvas: pan, zoom, drag, select. Several links and
  devices can be selected and styled at once.
- Per link: no, one or two labels; each level or along its line; a solid or dashed line; a color; and the line
  shape. Per device: a color (more properties may follow). This replaced an earlier per-device port setting, which is removed.
- Label text is always the interface names of the link's ends: no free text, and labels are not dragged.
- All five line shapes stay, chosen per link. The direction is one choice for the map.
- There are **no map-wide link settings**: to style every link, **Select all links** and set them together. A new
  link always starts with the built-in look.
- Line default: smoothstep, 2 px, dark, one boxed label per link (modelled on the Ask the Net Mermaid card).
- Turned labels stay in their box, on the line.
- Reuse what the app already has (edge styles, overview panel); compare with the workflow canvas.
- Layer 2 only for now. Routing (layer 3) is wanted later.
- Saved maps are independent of workflows; only generic code is shared.

### Wanted later
- **Automatic colors** (Port-channel, interface up or down). Neither reader collects that data today; the rule
  goes between the built-in look and the user's setting (`utils/link-style.ts`).
- Routing (layer 3).

### Ideas offered, not decided
- **Own node graphics** (icons by Nautobot role: router, switch, firewall, AP, server, unknown). Needs role /
  device type in the API answer (CDP/LLDP capabilities are read but dropped for unknown neighbours), the fixed
  box size in `utils/geometry.ts`, and `utils/export-svg.ts`. Images must ship with the app (CSP).
- **Arrange best-connected devices first:** today the device added first tends to end up far left, which can
  make a map very wide.
- Re-centre the map when the panel is folded; editable bend points.
- A lighter selection ring: on a selected label it partly covers the label's own color.

## What it does

1. The user picks a device with the Nautobot name search (from 3 characters) and a **Source** for it:
   **Nautobot** (the cables documented there) or **Live** (CDP and LLDP read over SSH).
2. The device and its neighbours are drawn. A neighbour that was not added is dashed.
3. The canvas pans, zooms, fits the view and has a collapsible **Overview** (minimap); devices can be dragged.
4. The right panel (resizable, collapsible) holds everything else and follows what is selected (see "Selection
   and the right panel").
5. **SVG** saves the map as arranged, with the same lines, labels and colors.
6. The status bar at the bottom shows how many devices and links are drawn and has two switches, both off at
   first: **Show the alignment grid** and **Snap to the grid while dragging** (22 px). They are the workflow
   canvas's own (`components/shared/canvas-grid.tsx`) and are not part of a map; a reload resets them.

An unsaved map is kept in memory only (a reload or logout clears it).

## Saved maps

The top bar is the workflow canvas's: the map's name (`●` = unsaved changes) and a **File** menu with **New**,
**Open…** (Ctrl+O), **Manage…**, **Save** (Ctrl+S) and **Save As…** (Ctrl+Shift+S); menu and shortcuts are shared
(`components/shared/saved-items/`). A map has a name, description, folder and visibility (private by default), with a
unique name per folder, as a workflow has. Rename, move, change the visibility or delete under **Manage…**.

- **Saved:** source, devices with the links as read, manual links, view, positions and styles
  (`models/topology_maps.py::MapContent`, table `topology_maps`). **Not saved:** the SSH credential and the selection.
- **Opening** draws the stored links without reading Nautobot or a device; "read again" per device refreshes them.
  The map is brought into view once.
- **Rights:** `topology_maps:read` / `write` / `delete`, always with `sources.nautobot:read`; `viewer` reads. Only the
  creator or an administrator changes or deletes a map; anyone else saves it as a new one.
- **A public map shows its stored neighbour names and addresses, also from live reads, to everyone who may read maps.**
- A save or rename of a map that was changed meanwhile is refused (409); a save offers reload, save as new, or
  overwrite. On PostgreSQL the writers of maps are taken one at a time (advisory lock), so the name and version checks
  hold between concurrent requests (`tests/integration/test_topology_maps_pg.py`).
- Choosing another Nautobot source starts an empty map; unsaved changes are asked about first.
- A private map of someone else reads as "not found". An administrator who knows its id can still change or delete it
  (as for workflows, so that a leaver's map can be cleaned up).
- The server stores the links the browser sends and does not read them again, so a public map is only as trustworthy
  as its last writer.
- Deleting a user hands their maps to the acting administrator.
- Not there: Git versioning, change history, import and export.
- In the store, `generation` grows whenever another map takes the place of the shown one, so that a late read or
  drawing does not land on it.

## Data flow

1. `hooks/use-read-device.ts` calls `neighbors/nautobot` or `neighbors/live` for one device and puts its links in
   the store (a late, outdated answer is dropped).
2. `hooks/use-diagram-query.ts` posts **all** devices, their links and the manual links to `diagram`, which
   answers with nodes (`n1`…, name, added, in_inventory, inventory_name, inventory_note) and merged links (ids, names, ports, short labels, `via`).
3. `hooks/use-map-layout.ts` arranges the nodes with ELK (`utils/layout.ts`).
4. `components/map-canvas.tsx` draws them; `utils/geometry.ts::linkShapes` computes every line and label from
   the positions on screen (also used by the SVG export, so both look the same). How each link looks comes
   from `utils/link-style.ts`.

## Selection and the right panel

Click selects one device or link (a label selects its link); Cmd-, Ctrl- or Shift-click adds or takes away; a
click on the background clears. Shift-drag on the background draws a box that selects devices (not links),
which then move together.

| Selected | The panel shows |
|---|---|
| Nothing | Device list, **Select all links**, **View** (hide neighbours, direction) |
| One link | Its two ends; line shape; labels; direction (per end with two labels); line; color; "Reset to default" |
| Several links | The same, with one direction for all their labels; "(mixed)" where they differ |
| One device | Source, read again, remove (or "Add this device"), links, "Select all its links", manual links, color |
| Several devices | Color |
| Devices and links | Color |

The device search stays above the map.

## Link and device styles

- A link's look has layers: **built-in look (smoothstep, one level label,
  solid, dark) → automatic rule → the user's setting**. Only the user's settings are stored (`linkStyles`, `nodeStyles`), so a rule cannot overwrite them. The one automatic
  rule today: a link added by hand is dotted until a line is picked. `utils/link-style.ts` resolves this for
  canvas, SVG export and panel alike.
- The line shape is per link too (`LinkStyle.shape`). Smart lines avoid
  devices, not other lines, so a map that mixes shapes may have more overlaps.
- A color applies to a link's line and label border; a device gets a pale fill with a matching border. A dashed
  device border keeps meaning "not added". The palette is `utils/colors.ts`.
- **Which setting belongs to which link** (`utils/link-identity.ts`): the server builds the links anew for every
  change, so a link is known by device and port at its ends, in either order. A far port learned later keeps the
  setting (one common device and port between the same two devices is enough). Label directions are kept per
  end, not as "a" and "b".
  - Weak cases: links without any port name are told apart only by their order, and a neighbour whose name
    changes on a re-read (short to qualified) loses its settings.
- Removing a device drops its settings and those of its links; reading it again keeps them.

## API

| Route | Needs | Budget per user and minute |
|---|---|---|
| `POST /topology-map/neighbors/nautobot` | `sources.nautobot:read` | `topology-map-read`, 60 |
| `POST /topology-map/neighbors/live` | also `netmiko:execute` | `topology-map-live`, 20 |
| `POST /topology-map/diagram` | `sources.nautobot:read` | `topology-map-draw`, 120 |
| `GET /topology-map/maps`, `/maps/{id}`, `/maps/check-name` | also `topology_maps:read` | none |
| `POST /topology-map/maps`, `PUT /maps/{id}` | also `topology_maps:write` | `topology-map-save`, 60 |
| `DELETE /topology-map/maps/{id}` | also `topology_maps:delete` | none |

No AI setting applies: nothing is sent to a model.

## Where the code is

Backend (`backend/`):
- `routers/topology_map.py`, `models/topology_map.py`
- `services/topology_map/neighbors.py` (both readers), `diagram.py` (graph from all devices)
- Saved maps: `routers/topology_maps.py`, `models/topology_maps.py`, `services/topology_map/saved_maps.py`,
  `repositories/topology_map_repository.py`, `core/models/topology_maps.py`; rules shared with workflows in
  `services/saved_items.py` and `repositories/saved_items.py`. Tests: `tests/unit/test_topology_maps.py`
- `services/topology/graph.py`, `services/neighbors/` (catalogue, records, matching, `inventory_lookup.py`):
  moved out of `services/ai_assistant/`, shared with Ask the Net
- `services/ai_assistant/device_access.py::SourceDeviceResolver` (shared with Config Map)
- Tests: `tests/unit/test_topology_map_{api,diagram,neighbors}.py`

Frontend (`frontend/src/`):
- `components/features/topology-map/`: page, `components/`, `hooks/`, `stores/`, `types/`, `utils/`
  - Panel: `selection-panel.tsx`, `device-view.tsx`, `style-controls.tsx`, `view-options.tsx`
  - Drawing: `utils/geometry.ts` (lines and label places), `labels.ts` (no overlaps), `path-points.ts`
    (places on curves), `export-svg.ts`
- Shared with the workflow canvas: `components/shared/flow-edges/` (styles, path drawing), `lib/smart-edge/`,
  `components/shared/collapsible-minimap.tsx`, `components/shared/canvas-grid.tsx` (grid dots and switches)
- Saved maps: `components/map-{topbar,dialogs,open-dialog}.tsx`, `hooks/use-map-persistence.ts`,
  `utils/saved-map.ts`, `hooks/queries/use-topology-maps.ts`
- Shared with the workflow builder: `components/shared/saved-items/` (File menu and its shortcuts, folders, Open, Save As,
  conflict and discard dialogs)
- Also shared: `components/shared/device-picker.tsx` (Config Map), `hooks/use-resizable-width.ts`
  (panel width)
- `lib/auth-store.ts` resets the map store on logout and session expiry
- Tests: `topology-map-page.test.tsx` (the canvas is replaced by a stub) and `utils/*.test.ts`

## Rules

- **The browser never sends a host or a command.** A device is named; address, platform and driver come
  from the chosen Nautobot source. Commands come from `services/neighbors/catalogue.py` (layer 2 only). The
  user's own choice of device type counts only when the inventory's platform is unknown.
- **No device output leaves the server**, only parsed neighbour fields, cut and cleaned.
- **The server builds the graph, the browser arranges it.** Device text is shown as React text and escaped in
  the SVG export, since CDP and LLDP are not authenticated.
- **One link per cable** (`services/topology/graph.py`): a link reported by several sources, or also added by
  hand, is one edge when device and port match. A manual link without a matching port is its own line.
- **Manual links are not written to Nautobot.** Removing a device removes its manual links and styles.
- **Names:** a live neighbour is matched to the inventory by name, then management address
  (`neighbors/matching.match_inventory`, at most its lookup cap per device). Only a matched neighbour can be
  added. A name and address that match nothing can make one device appear twice.
  An unclear verdict (not looked up past the cap, ambiguous, failed) travels with the link as `inventory_note`
  and is shown as such, not as "not in Nautobot". A node keeps the matched `inventory_name` even when it is drawn
  under a longer name, and **Add this device** uses it.

## View settings and store

`stores/topology-map-store.ts` holds plain data only (no device output, no secret):
`sourceId`, `nextOrigin`, `credentialId`, `devices`, `manualLinks`, `selection`, `linkStyles`, `nodeStyles`,
`positions` (`null` = ELK arranges), `panelCollapsed` (the panel width is remembered per browser by
`hooks/use-resizable-width.ts`), `overviewOpen`, and `view`:

| `view` field | Values (default first) |
|---|---|
| `hideNeighbors` | false, true |
| `direction` | `LR`, `TD` |

## Arrangement, lines and labels

- ELK arranges until the user drags a device. From then on every device stays put, a new one goes beside a
  neighbour, and **Arrange again** returns to ELK. Positions are kept by device name.
- The gap between columns or rows is fixed (`utils/layout.ts::LAYER_GAP`), so **styling never moves a device**.
  A long label along a vertical line may be tight in a top-to-bottom map; drag the device apart then.
- Links of one device are spread along its sides, so parallel links stay apart. Bend points remain a workflow
  canvas feature.
- Every label tries places in small steps along its own line and never one that covers a device
  (`utils/geometry.ts`): a port label from its device to the middle of the line, a single label outwards from the
  middle (elbow lines try the straight pieces by the devices first).
- `utils/labels.ts` keeps labels off each other. A label that finds no place is placed first in another round, so
  that one with more places makes way; only if that fails too is it moved down, off its line. This can still happen
  on a crowded map.
- Labels are placed on the path itself (`utils/path-points.ts` reads the absolute `M`, `L`, `Q`, `C` commands),
  and "along" follows the slope there. On elbow lines "along" looks like "level" wherever the piece of line is
  horizontal, as next to every device in a left-to-right map.
- **Each port name is on the side of its own device** (user's rule: from a port name you can follow the line to its
  device without passing the other name). The order of a single label comes from the way the line runs under it,
  not from where the devices are or the map direction (`utils/labels.ts::middleText`). A level label on an upright
  piece has its ports in two rows, the upper device's on top. Trial: the user wants to see how it looks.
- Smart lines to the same device may share a stretch, where they are hard to tell apart.
- Device boxes have a fixed size (`NODE_WIDTH` 180, `NODE_HEIGHT` 44); layout, links, dragging and SVG rely on it.

## Traps (each cost a round)

- A selected (raised) node raises its edges over the labels: `elevateNodesOnSelect={false}`.
- A label is a portal of its edge: its click must `stopPropagation`, or React Flow handles it twice.
- The box React Flow leaves around box-selected nodes covers their links; it is hidden. Tailwind reads `_`
  in an arbitrary selector as a space, so match `[class*=nodesselection]`.
- `@xyflow/react/style.css` must be imported by the canvas component itself.
- The app's global border colour beats Tailwind border classes: mark them important (`border-foreground!`).
- React Flow 13: `fitView` padding is `"8%"` (a number means pixels); node changes are a changeset, so use
  `useNodesState`, not `applyNodeChanges`. Edge data must be a `type`, not an `interface`.
- `saveTextFile(fileName, text, mime)`: the name comes first.
- Tests: no jest-dom (use `toBeTruthy()`); `*.test.ts` runs in node, add `// @vitest-environment jsdom` for DOM.

## Checking it in a browser without Nautobot

The dashboard layout asks the backend for the session on the server, so browser-side stubs are not enough. Used
so far: a small throwaway HTTP stub on port 8151 answering `auth/me` (`permissions` as `"resource:action"`
strings), `sources/nautobot/configured-sources` (`{sources: [...]}`), `devices/search`, the two neighbour routes
(made-up links) and `diagram` (through the real `build_diagram`); then `npm run build` and
`BACKEND_URL=http://127.0.0.1:8151 npx next start -p 3150`, with any value in the `auxilium_auth_token` cookie.
The stub was not kept in the repository. Ports 3000 / 8000 are the user's own servers.

## Limits

100 added devices; 500 links per device; 150 drawn devices and 300 drawn links (what is left out is said).
Cables that do not end on an interface (circuits, for example) are not shown.

One diagram request takes at most 10,000 links over all devices (422 above that) and 200 manual links (the panel
stops there). The graph is built in a thread, off the event loop, and compares a report only with links that share
one of its ports. A refused request leaves the last drawing on screen.
