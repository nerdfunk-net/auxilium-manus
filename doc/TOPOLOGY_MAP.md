# Topology Map

`/topology-map`: add devices one by one and see how they are connected, as a React Flow map.

**Starting a new session? Read "Status and handover" first.**

## Status and handover (2027-01-02)

- **Redesign like the workflow canvas** (`2ab0433f`, merged into local `main`; not pushed when this was written): the
  right panel has **Add new Item** and the device fields; labels, lines and frames come from the item library; the
  canvas is always there. Lines run at any angle (saved field `rising`: a running backend needs the new code), the
  **Delete** keys remove items, and several items or devices can be aligned. The findings of
  `doc/analysis/REVIEW.md` (2027-01-02) are fixed.
  - Tests at that state: frontend all green (4,238), `tsc` and lint clean, topology map backend tests green. The full
    backend suite was not run.
  - Checked in a browser against a stub backend only: drop positions, library, folded panel, line handles, aligning
    items. Not checked: the review fixes, aligning devices, saving against the real backend (a map of items only,
    a slanted line). The user has not reported a test of the redesign.
  - Known: adding the first device to a map with items hides them under "Drawing the map…" for a moment. Shift-drag
    highlighted panel text in the automated browser; not confirmed by hand.
- **Committed and pushed:** the map, styling, saved maps, the **(+)** on neighbours, and (`3f82ba56`) the Auto layout
  and SVG buttons in the status bar ("Arrange again" is gone), the auto layout (device function rules, Nautobot pickers,
  per-device override, Three-tier and Spine-Leaf templates) and free labels, lines and frames. Dependency
  `@radix-ui/react-popover` (`Combobox` `portal`) is pinned, see "Traps".
- **Tested by the user**
  - 2026-12-31: saved maps; styling, label placement and the grid; Live and Nautobot as source; on the workflow
    canvas, edge drawing, overview panel and grid.
  - 2027-01-01, live: the templates and annotations, including save and reopen.
- **Tests before the redesign:** backend 17,681 (4 skipped), frontend 4,206, `tsc`, lint and ruff clean.
- **Open checks**
  - Not reported: the pickers' list over the dialog (mouse wheel, Escape closing only the list).
  - Not reported: the device function override in a running app, including save and reopen.
  - Not reported: the workflow canvas's **File** menu and its Open, Save As and conflict dialogs since they moved to
    `components/shared/saved-items/` (their tests pass).
  - Not reported: one map that merges a cable and a CDP/LLDP report of the same link.
- **History of the drawing:** version 1 was a Mermaid flowchart; the canvas got too small, so it was replaced by
  React Flow + ELK. Ask the Net still uses Mermaid (`services/topology/mermaid.py`); do not change that for the map.

### The user's decisions
- The source is chosen **per device** (Nautobot cables or live CDP/LLDP); one map mixes both. One SSH login per map.
- **All configuration lives in the right panel**, including adding devices (2027-01-02: the page looks like the
  workflow canvas). On the canvas: pan, zoom, drag, select, dropping **Add new Item**, and the **(+)** that adds
  a neighbour (asked for on 2027-01-01). Several links and devices can be selected and styled at once.
- Per link: no, one or two labels; each level or along its line; a solid or dashed line; a color; and the line
  shape. Per device: a color (more properties may follow). This replaced an earlier per-device port setting, which is removed.
- Label text is always the interface names of the link's ends: no free text, and labels are not dragged.
- All five line shapes stay, chosen per link. The direction is one choice for the map.
- There are **no map-wide link settings**: to style every link, **Select all links** and set them together. A new
  link always starts with the built-in look.
- Line default: smoothstep, 2 px, dark, one boxed label per link (modelled on the Ask the Net Mermaid card).
- Turned labels stay in their box, on the line.
- A level label on an upright line keeps its two rows (decided 2026-12-31 after trying it).
- Reuse what the app already has (edge styles, overview panel); compare with the workflow canvas.
- Layer 2 only for now. Routing (layer 3) is wanted later.
- Saved maps are independent of workflows; only generic code is shared.

### Wanted later
- **Item library:** the **Device** category is still empty, and **Visuals** is to get further items.
- **Distribute** (as on the workflow canvas) was left out: the user asked for the six **Align** buttons.
- **Device icons** (router, switch, firewall, server) instead of plain boxes, as our own drawings; images must ship
  with the app (CSP). Not decided: which icon a device gets (suggested: from its function, a neutral one for
  "Unknown"). Touches the device box, its fixed size (`utils/geometry.ts`), the layout spacing and
  `utils/export-svg.ts`.
- **Pure WAN layouts:** **WAN** only has the campus template with its WAN edge.
- **Automatic colors** (Port-channel, interface up or down). Neither reader collects that data today; the rule
  goes between the built-in look and the user's setting (`utils/link-style.ts`).
- Routing (layer 3).

### Ideas offered, not decided
- **Arrange best-connected devices first:** today the device added first tends to end up far left, which can
  make a map very wide.
- Re-centre the map when the panel is folded; editable bend points.
- A lighter selection ring: on a selected label it partly covers the label's own color.

## What it does

1. The user picks a device in the right panel with the Nautobot name search (from 3 characters) and a **Source** for it:
   **Nautobot** (the cables documented there) or **Live** (CDP and LLDP read over SSH).
2. The device and its neighbours are drawn. A neighbour that was not added is dashed. One that is in Nautobot has a
   **(+)** on its box, which adds it as picking it in the device search does (current **Source** and SSH login; by
   `inventory_name`). It is greyed, with the reason as tooltip, while nothing can be added, and is not in the SVG.
3. The canvas pans, zooms, fits the view and has a collapsible **Overview** (minimap); devices can be dragged.
4. The right panel (resizable, collapsible) always has **Add new Item** and, below it, the device search, **Source**
   and SSH login; under those it follows what is selected (see "Selection and the right panel"). Folded, it keeps a
   small **Add new Item** button.
5. **SVG** (status bar) saves the map as arranged, with the same lines, labels and colors.
6. The status bar at the bottom shows how many devices and links are drawn. It has **Auto layout** (see "Auto layout"),
   **SVG**, and two switches, both off at first: **Show the alignment grid** and **Snap to the grid while dragging** (22 px). They are the workflow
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

## Auto layout

**Auto layout** opens a dialog built like the Steps library: **Campus** (three-tier), **Datacenter** (spine-leaf),
**WAN** and **Settings**.

**Templates** (`utils/templates.ts`, `TEMPLATES`). **Apply** moves the devices once, sets the direction to top to
bottom and draws straight lines (a line shape set on a link wins). The places stay draggable and are saved with the
map. **Apply** also creates the row labels and dashed dividers as annotations (see "Labels, lines and frames").
**Back to automatic layout** returns to ELK.

- **Campus with WAN edge** (`campus-edge`, under **Campus** and **WAN**; from the user's picture): WAN routers,
  firewalls, core, distribution, access. Titled frames instead of labels and dividers ("WAN / Edge" holds routers and
  firewalls). An "Unknown" neighbour of a WAN router goes above it (the provider), whatever else it is linked to. What an access
  switch has hangs below it. Anything else outside the five tiers stands beside its neighbour's row, in that zone. "Server" devices linked to a
  firewall stand in one column in a dashed **DMZ** frame beside the firewalls; what hangs off each access switch gets a dashed frame.
  The picture's link colors, legend, ISP clouds and device icons are not drawn.
- **High availability campus** (`ha-campus`, under **Campus**; `utils/block-layout.ts`): the core in the middle.
  A block is what stays connected once the core is removed. Nearest to the core is what is cabled to it (of that,
  the Distribution switches and their peers, if any). It needs a Core device, else **Apply** is off. A block
  with a WAN router is "WAN", else with a Firewall "Internet", else with a Server or Leaf "Data Center"; these stand
  below the core, every other one ("Distribution Block") above it. **A data center of Access switches only is
  therefore drawn as a Distribution Block.** Blocks linked to each other past the core become one.
- Three-tier: Core, Distribution, Access. Any other device goes next to its neighbour: below it, a WAN router above.
- Spine-leaf: Spine, then Leaf and Border. Everything else that hangs off them goes into one row below.
- A device no link leads to goes to the bottom. Devices with the same neighbours form a block under them; more than
  `MAX_BLOCK_COLUMNS` (6) wrap into further lines, whose links then run behind the boxes above.
- Applying again replaces the template's labels and lines; **Back to automatic layout** and changing the direction
  remove them. The user's own annotations stay.
- A device added later goes beside a neighbour until the template is applied again.
- A template is data plus the shared arrangement; the dialog's preview is the template arranging a sample.

**Settings: device functions.** An ordered list of rules; the first that matches a device decides, and a device no
rule matches is "Unknown". A rule is a source (Nautobot tag, custom field with its name, Nautobot role, device name),
a value and a function. Tag, role, custom field and its value are picked from what the map's Nautobot source has
(`components/rule-value.tsx`, the inventory builder's `field-values` endpoint); a value is typed where there is nothing to
choose from (a field without choices, a source that cannot be read). A name value is a regular expression that
ignores case and matches anywhere. Functions: Core, Distribution, Access, WAN router, Firewall, Spine, Leaf, Border,
Server, AP, and the user's own.

- **One list for the installation**, not per user or map: the row `topology_map.device_functions` of `settings`.
  Everyone who reads maps sees it; changing it needs `settings:write`. The last save wins.
- A stored value that is not valid reads as an empty list (the generic settings API can write any row).
- Applied by `POST /topology-map/device-functions/resolve` (`services/topology_map/function_resolver.py`): name
  expressions run in the killable regex child; Nautobot is asked only if a tag, role or custom field rule exists; a
  neighbour that is not in Nautobot has only its name. A name that several Nautobot devices have gets only name
  rules, and a name rule that takes too long is left out; both are said on screen. **Apply** waits for unsaved rule
  edits to be saved or dropped; if the rules cannot be applied it uses the functions set by hand. The right panel shows a selected device's function and the
  rule that gave it.
- **By hand:** the right panel's **Function** sets one or several devices' function for this map (also a neighbour
  that is not added); "Automatic" gives them back to the rules. It is saved with the map (`device_functions`, by drawn
  name), dropped when the device is removed, and used the next time a template is applied.

## Labels, lines and frames

Free annotations, apart from the link labels (which stay interface names only and are not dragged).

- **Add new Item** opens the item library (`dialogs/item-library-dialog.tsx`, built like the Steps library; categories
  **Device**, still empty, and **Visuals**: Label, Line, Frame). Clicked, the new item appears in the middle of the
  view; dragged onto the map, where it was dropped. It works on an empty map, and a map of annotations only can be saved
  and exported as SVG.
- They are dragged (grid and snap apply); a selected line or frame has handles at its ends or corners. A line runs at
  any angle: drag an end to turn and stretch it (near level or upright it snaps flat; `utils/line.ts`). A frame is
  grabbed by its border or title, so that clicks inside reach what lies in it. Lines and frames are drawn behind
  devices and links, labels above.
- The right panel sets text, text size, solid or dashed, color, a line's direction (Horizontal or Vertical makes it flat), and
  deletes. The **Delete** and **Backspace** keys remove the selected ones too, as on the workflow canvas (never devices). Several can be selected and styled at once. Devices and links can be selected together with them (Cmd-, Ctrl- or Shift-click; the Shift-drag box takes no links). The panel then offers **Align** only.
- With several selected, the panel has the six **Align** buttons of the workflow canvas (`components/shared/align/`);
  several selected devices have them too, and devices and annotations selected together are aligned with each other (`components/map-align.tsx`). Lines are aligned by their drawn ends. No distribute.
- Plain text only. At most 200. Saved with the map (`annotations`) and drawn in the SVG.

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
click on the background clears. Shift-drag on the background draws a box that selects devices and annotations
(not links), which then move together. It takes only what lies wholly inside the box.

| Selected | The panel shows |
|---|---|
| Nothing | Device list, **Select all links**, **View** (hide neighbours, direction) |
| One link | Its two ends; line shape; labels; direction (per end with two labels); line; color; "Reset to default" |
| Several links | The same, with one direction for all their labels; "(mixed)" where they differ |
| One device | Source, read again, remove (or "Add this device"), links, "Select all its links", manual links, color |
| Several devices | Color |
| Devices and links | Color |
| Annotations with devices or links | Align |

The device search stays in the panel, above what is selected.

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
| `GET /topology-map/device-functions` | also `topology_maps:read` | none |
| `PUT /topology-map/device-functions` | also `settings:write` | `topology-map-save`, 60 |
| `POST /topology-map/device-functions/resolve` | also `topology_maps:read` | `topology-map-functions`, 60 |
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
- Device functions: `routers/topology_map_functions.py`, `models/topology_map_functions.py`,
  `services/topology_map/device_functions.py`. Tests: `tests/unit/test_topology_map_functions.py`
- `services/topology/graph.py`, `services/neighbors/` (catalogue, records, matching, `inventory_lookup.py`):
  moved out of `services/ai_assistant/`, shared with Ask the Net
- `services/ai_assistant/device_access.py::SourceDeviceResolver` (shared with Config Map)
- Tests: `tests/unit/test_topology_map_{api,diagram,neighbors}.py`

Frontend (`frontend/src/`):
- `components/features/topology-map/`: page, `components/`, `hooks/`, `stores/`, `types/`, `utils/`
  - Status bar: `status-bar.tsx`, `map-actions.tsx` (Auto layout, SVG)
  - Item library: `dialogs/item-library-dialog.tsx`, `utils/item-library.ts`; the button is
    `components/shared/add-item-button.tsx` (also the workflow canvas's **Add new Step**)
  - Panel: `side-panel.tsx`, `add-device-bar.tsx`, `selection-panel.tsx`, `device-view.tsx`, `style-controls.tsx`, `view-options.tsx`
  - Drawing: `utils/geometry.ts` (lines and label places), `labels.ts` (no overlaps), `path-points.ts`
    (places on curves), `export-svg.ts`
- Shared with the workflow canvas: `components/shared/flow-edges/` (styles, path drawing), `lib/smart-edge/`,
  `components/shared/collapsible-minimap.tsx`, `components/shared/canvas-grid.tsx` (grid dots and switches)
- Auto layout: `dialogs/auto-layout-dialog.tsx`, `components/template-{pane,preview}.tsx`,
  `device-function.tsx`, `utils/templates.ts`, `components/function-*.tsx`, `rule-value.tsx`, `custom-functions.tsx`,
  `hooks/use-device-function-draft.ts`; `components/shared/category-button.tsx` (with the Steps library)
- Annotations: `types/annotations.ts`, `components/annotation-{node,controls}.tsx`,
  `hooks/use-annotation-nodes.ts`, `utils/annotations.ts`, `utils/annotation-svg.ts`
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

- ELK arranges until the user drags a device. From then on every device stays put and a new one goes beside a
  neighbour. **Back to automatic layout** (in **Auto layout**, see there) returns to ELK. Positions are kept by device name.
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
  piece has its ports in two rows, the upper device's on top.
- Smart lines to the same device may share a stretch, where they are hard to tell apart.
- Device boxes have a fixed size (`NODE_WIDTH` 180, `NODE_HEIGHT` 44); layout, links, dragging and SVG rely on it.

## Traps (each cost a round)

- `@radix-ui/react-popover` is pinned to `1.3.1`: a newer one brings its own copy of the dismissable layer, and then
  Escape on a picker's list also closes the dialog around it. Check `npm ls @radix-ui/react-dismissable-layer` after
  updating any Radix package.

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
