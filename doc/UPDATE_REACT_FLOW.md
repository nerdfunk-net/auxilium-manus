# Plan: update React Flow 12.12 → 13

Status: **done and merged to `main` (2026-12-15)**: commits `e516ffc5` (the update, with the vendored smart-edge code) and `e08b97f1` (the smart-edge obstacle fix). See "Progress" at the end for what was checked and what is still open.
Sources: release note <https://reactflow.dev/whats-new/2026-11-16> (React Flow **13.0.0**),
migration guide <https://reactflow.dev/learn/troubleshooting/migrate-to-v13>, and a read of
`frontend/src`.

Caveats on the sources:
- The release note is verbatim. The migration guide was read only in part; the rest came from a
  model summary. **Re-read the guide in full before step 1** (especially its sections 2, 3 and 7).
- 13.0.1 and 13.0.2 (2026-11-19, <https://reactflow.dev/whats-new/2026-11-19>) were **not read**.
  Read them and install the newest patch, not 13.0.0.
- The note names no TypeScript or Node requirement. Ours (TS 6, Node >= 26) is very likely fine,
  but `npm install` and `tsc` will tell.

## 1. Where we stand

| Item | Value |
|---|---|
| `@xyflow/react` | `^12.12.0` (installed 12.12.0) |
| React | 19.3.1 (v13 needs >= 18: OK) |
| Zustand | `^5.0.15` (v13 needs Zustand 5 if the app uses it: OK) |
| `@tisoap/react-flow-smart-edge` | `^5.0.1`, peer `@xyflow/react >=12` (declared OK; **see risk R1**) |
| Test runner | vitest 5 (`vi.mock("@xyflow/react")` in `note-node.test.tsx`) |

React Flow is used **only** under `frontend/src/components/features/workflows/` (15 files). The
app does not use `useStore`, `useStoreApi`, `useHandleConnections`, `getHandleConnections`,
`colorMode`, `nodeClickDistance`, `paneClickDistance`, `fitBounds`, `onReconnectEnd`,
`elevateEdgesOnSelect`, `useNodesState`/`useEdgesState`, or the `Handle` type on `ConnectionState`
(all grepped). Most breaking changes therefore do not touch us.

## 2. Impact table

| # | v13 change | Our code | Impact |
|---|---|---|---|
| B1 | `onNodesChange` / `onEdgesChange` receive a `NodeChangeset` / `EdgeChangeset` (not an array); `applyNodeChanges` / `applyEdgeChanges` are no longer exported (use `changes.applyTo(items)`) | `hooks/use-canvas-node-changes.ts:3,44-46` (`applyNodeChanges`), `hooks/use-workflow-canvas-core.ts:3,221-223` (`applyEdgeChanges`). Both handlers also call `.filter()` / `.map()` on `changes` (`:48-50`, `:70-80`, and the edge handler `:225-227`). | **High, the main code change** |
| B2 | Change types renamed: `NodePositionChange` → `PositionChange`, `NodeDimensionChange` → `DimensionChange`, etc. (`NodeChange` / `EdgeChange` unions stay) | `use-canvas-node-changes.ts:4,76` imports `NodePositionChange` | Low (type rename) |
| B3 | `useStore` removed; `useStoreApi` → `useReactFlowStoreApi` | Not used by our code. **Used inside `@tisoap/react-flow-smart-edge`** (`src/SmartEdge/ControlPoint.tsx`: `useReactFlow, useStore`) | **R1, possible blocker** |
| B4 | `colorMode` prop removed. The canvas now follows `data-theme` / `dark` / `light` class, "follows system by default" (new `forceColorMode`) | We never set `colorMode`, so the canvas was always light. `globals.css:121` has `@media (prefers-color-scheme: dark)` tokens for the app. | **Medium, visual regression (R2)** |
| B5 | All library CSS moved into the `xyflow` CSS layer; new import path `@xyflow/react/style.css` (old `dist/style.css` still works, deprecated) | `components/workflow-canvas.tsx:28` imports `@xyflow/react/dist/style.css`. `globals.css` uses Tailwind 4 (`@import "tailwindcss"`) and our code relies on `!` overrides (`collapsible-minimap.tsx:17,38`) | Medium (R3: layer order) |
| B6 | Pane cursor selectors `.react-flow__pane.draggable` / `.dragging` → `::before` | grep found no custom `react-flow__pane` CSS | None |
| B7 | `nodeClickDistance` removed; `paneClickDistance` → `paneDragThreshold` (default 1, all mouse buttons) | Neither prop set. Behaviour change only: tiny pane drags now count as clicks and fire `onPaneClick` (`workflow-canvas.tsx` `handlePaneClick`) | Low, behavioural check |
| B8 | `fitView` / `fitViewOptions.padding`: unitless number is now **pixels**; default padding 5 % | `workflow-canvas.tsx:228-231` (`fitView({ padding: 0.2, duration: 300 })`) and `:440` (`fitViewOptions: { padding: 0.2 }`). 0.2 would become 0.2 px | **Medium, silent layout regression** |
| B9 | Interrupted animated viewport calls resolve `false` instead of pending | `fitView(... duration: 300)` result is not awaited | None |
| B10 | `onConnectEnd` / `onReconnectEnd`: `to` is in flow coordinates | `handleConnectEnd` (`workflow-canvas.tsx:315`) ignores the first arg and reads only `connectionState.isValid` | None (verify `FinalConnectionState.isValid` still exists) |
| B11 | `Handle` type renamed `HandleBounds` | Not used | None |
| B12 | `getHandleConnections` / `useHandleConnections` / `HandleConnection` removed | Not used | None |
| B13 | `elevateEdgesOnSelect` default `true` | We set `zIndex: EDGE_Z_INDEX` in `defaultEdgeOptions` (`workflow-canvas.tsx:~424`), edges are custom (`waypoint`) | Low, visual check of edge stacking |
| B14 | Parents may now come after children in `nodes` | We order parents first | None (could simplify later) |
| B15 | No UMD build; React >= 18 | Next.js bundling | None |

## 3. Risks in detail

### R1. `@tisoap/react-flow-smart-edge` imports `useStore` (blocker candidate)
`waypoint-edge.tsx` imports `getSmartEdge`, `pathfindingJumpPointNoDiagonal` and
`svgDrawSmoothStepLinePath` from the package. The package's `ControlPoint.tsx` imports
`useStore` from `@xyflow/react`, and that export is gone in v13. Its peer range `>=12` does not
protect us. Depending on how Turbopack/webpack treat a missing named export, the build may fail
or only the control-point component may break at runtime. We do not render `SmartEdge` or
`ControlPoint`, only the pure routing functions.
Check first, before any code work:
1. `npm view @tisoap/react-flow-smart-edge versions` / its changelog for a v13-compatible release.
2. If none exists: try the install and `next build`. If it only warns, record it as a known risk.
   If it fails, choose one:
   - a `patch-package` patch removing the `ControlPoint` import,
   - vendoring the three pure functions we use (`getSmartEdge`, the pathfinding presets and
     `svgDrawSmoothStepLinePath`; they have no React dependency, but read their licence),
   - staying on 12.x until the package is updated.
3. The package also uses `useNodes` and `useReactFlow`. The release note does not list their
   removal, but confirm in the migration guide.

### R2. Dark mode now reaches the canvas
In v12 the default `colorMode` was `light`. In v13 it follows the system, and the app only
declares dark tokens through `prefers-color-scheme`. Under an OS in dark mode the canvas, controls
and minimap would switch to React Flow's dark palette, while node cards use our tokens. Decide:
- (a) pin the current look: `<ReactFlow forceColorMode="light" ...>` (recommended for the update
  itself; verify the prop name against the final typings), or
- (b) adopt dark mode deliberately (separate task: also check `Background color="#94a3b8"`, the
  `bg-muted` wrapper and the note/group node colours).

### R3. CSS layer ordering
v13 puts its stylesheet in `@layer xyflow`. Tailwind 4 declares its own layers
(`theme, base, components, utilities`). Unlayered CSS beats layered CSS, and layer order decides
among layered rules. The guide suggests `@layer theme, base, xyflow, components, utilities;`.
Add that statement at the top of `globals.css` (after `@import "tailwindcss"` or before it; test
which order works) so Tailwind utilities still beat xyflow rules. Then check the `!m-3 !p-0`
Panel and `!relative !inset-auto ...` MiniMap overrides in `collapsible-minimap.tsx`; they may
become unnecessary but are harmless.

### R4. `fitView` padding unit
`0.2` meant 20 % of the viewport (legacy). Now unitless = px. Replace with `"20%"`, or use the
guide's mapping table (0.1 ≈ 4.5 %, 0.5 ≈ 16.7 %, 1 ≈ 25 %, 2 ≈ 33 %). The old 0.2 was ~ 8-9 %
under the new scale, so state the intended value explicitly and compare with a before/after
screenshot. Two places: `workflow-canvas.tsx:228-231` and `:440`. Also check
`doc/**/LAYOUT*.md` ("Viewport after layout") if it states a padding.

### R5. Changeset object instead of array
`handleNodesChange` / `handleEdgesChange` use `changes.filter`, `changes.map`, and a `for`-style
inspection. Whether the `NodeChangeset` is iterable or array-like must be read from the v13 typings
(not documented in the pages I read: the note mentions `changes.applyTo`, `getForNode(id)`,
`getByType(type)`). Two implementation options:
- Minimal: keep our logic, but call `changes.applyTo(previousVisible)` for the apply step, and
  convert once at the top (`const list = [...changes]` if iterable, otherwise via the changeset's
  accessors). Our own types `(changes: NodeChange<...>[])` become `NodeChangeset<...>`.
- Cleaner: use `changes.getByType("remove")` and `getByType("position")` instead of our
  `.filter(change.type === ...)`.
`use-canvas-node-changes.test.tsx` builds plain arrays (`apply(...changes)`,
`result.current.handleNodesChange(changes)`). Those tests need a helper that builds a real
changeset (or the test must construct what `onNodesChange` really passes). Do **not** adjust the
production code to accept both array and changeset just to keep the tests unchanged.
Also confirm `ProjectedCanvasNode` + `applyTo` keeps node object identity for unchanged nodes:
the handler relies on `previousById.get(node.id) === node` to skip untouched nodes
(`use-canvas-node-changes.ts` loop, same in the edge handler). If `applyTo` clones unchanged
nodes, every change would be persisted as a diff and `markDirty` would fire. This is the most
important behavioural test.

### R6. Tests that mock `@xyflow/react`
`note-node.test.tsx` mocks the module with only `NodeResizer` and `Handle`; if v13 note/label/
background nodes use a new hook, the mock must follow the production component, not the other way
round. `waypoint-edge.test.tsx` renders inside a real `ReactFlowProvider` and queries
`path.react-flow__edge-path`; re-check the class name against v13 output.

## 4. Steps

Work on a branch (`chore/react-flow-13`). Baseline first.

0. **Baseline** (on main, before touching anything): `npm run lint`, `npx tsc --noEmit`,
   `npm test`, `next build`; take screenshots of the builder (empty canvas, a workflow with
   groups/backgrounds/notes/waypoint edges, minimap open, light and OS-dark mode). Use the isolated
   browser-test stack (ports 3150/8150), not the user's 3000/8000.
1. **Read** the full migration guide and the 13.0.1 / 13.0.2 notes. Resolve R1 (smart-edge) before
   going further; if it blocks, stop and decide with the maintainer.
2. `npm install @xyflow/react@latest` (the newest 13.0.x). Do not bump anything else in the same
   commit. Check `npm ls @xyflow/react` for a duplicate (smart-edge must resolve to the same copy).
3. `npx tsc --noEmit`. Expected errors, to be fixed one by one:
   - `applyNodeChanges` / `applyEdgeChanges` imports (B1),
   - `NodePositionChange` (B2),
   - handler parameter types `NodeChange<...>[]` / `EdgeChange<...>[]` and the `OnNodesChange` /
     `OnEdgesChange` props in `workflow-canvas.tsx:107-108`.
4. Fix B1/B2 in `use-canvas-node-changes.ts` and `use-workflow-canvas-core.ts` (see R5). Keep the
   functions under 50 lines (the repo has a function-length rule; split helpers if needed).
5. Fix B8 (`fitView` padding) and decide R2 (`forceColorMode="light"` recommended).
6. CSS: change the import to `@xyflow/react/style.css` and add the layer-order statement (R3).
7. Update the tests (R5, R6). Add a test for the "unchanged node keeps identity" rule if none
   exists. Mutation-check the new tests (revert the production fix, confirm they fail).
8. `npm run lint`, `npx tsc --noEmit`, `npm test` (watch the coverage ratchet),
   `next build`.
9. **Browser check** (isolated stack), comparing against the step 0 screenshots:
   - drag, multi-select, rubber-band select, delete (Backspace and Delete),
   - resize background/note/label nodes (`NodeResizer`),
   - connect two handles; connect incompatible types (toast from `handleConnectEnd`),
   - move a node into/out of a background and a group (`canvas-containment`,
     `canvas-group-dnd`, drop zone), auto layout with `fitView` animation,
   - waypoint edges: add, drag, remove (uses `useReactFlow().setEdges`, `screenToFlowPosition`),
   - minimap open/close and pan/zoom, controls, grid dots, snap to grid,
   - initial `fitView` for a workflow without saved viewport, saved viewport restore,
   - single click on the pane clears selection (B7), no accidental click after a small drag,
   - edge stacking when selecting an edge (B13),
   - OS light and OS dark mode.
10. Docs: update `doc/WORKFLOW-STEPS-STYLE_GUIDE.md` / `doc/FEATURE-GROUPING.md` /
    `doc/claude/frontend.md` only where they name a React Flow API that changed (grep again after
    the update), and `CHANGELOG.md`. Per the project's completion rule: grep that no reference to
    the removed APIs remains.

## 5. Rollback

A single dependency bump plus a small set of code edits on one branch. Rollback = revert the
branch (`package.json` + lockfile). No data or backend change; persisted canvas JSON is the
backend-owned definition and is independent of React Flow's internals (confirm no React Flow
internal field, e.g. `measured`, `internals`, is persisted beyond what `use-canvas-node-changes.ts`
already stores: width/height of background nodes).

## 6. Effort and order

Small once R1 is clear: roughly two source files for B1/B2, two lines for B8, one prop for R2,
one CSS statement and one import for R3/B5, plus test updates. R1 and R5 (identity of nodes
after `applyTo`) are the only items that can change the size of the job.

## 7. Open questions for the maintainer

1. If smart-edge has no v13-compatible release: patch, vendor the three functions, or wait?
2. Pin the canvas to light mode (`forceColorMode`) now, or adopt dark mode for the canvas as a
   follow-up feature?
3. Intended `fitView` padding: keep the old look (about 8-9 % ≈ the 5 %-10 % range) or take the new 5 % default?

## 8. Progress (2026-12-15)

Installed `@xyflow/react` **13.1.0** (latest; the release note describes 13.0.0).

Done:
- **R1:** `@tisoap/react-flow-smart-edge` failed the Turbopack build (`useStore` no longer exists)
  and has no newer release. The routing code we use is vendored in
  `frontend/src/lib/smart-edge/` (then under `features/workflows/utils/`) (MIT, with its upstream tests,
  see its `README.md`) and the dependency is removed.
- **B1/B2/R5:** `use-canvas-node-changes.ts` and `use-workflow-canvas-core.ts` take a
  `NodeChangeset` / `EdgeChangeset`, use `changes.applyTo(...)` and `getByType(...)`. Checked in
  the library source: `applyTo` keeps the identity of elements without changes, so the
  `previousById.get(id) === node` skip still works. Tests wrap their arrays in
  `new NodeChangeset(...)` / `new EdgeChangeset(...)`.
- **B8/R4:** `fitView` padding `0.2` → `"8%"` (the old value's equivalent, `p / (2(1+p))`).
- **R2:** `forceColorMode="light"` on `<ReactFlow>` keeps the canvas light on a dark OS.
- **B13:** `elevateEdgesOnSelect={false}`. In v13 the default is `true`, which painted an edge
  above every step while one of its end steps was selected (seen in the browser; v12 never did
  that, steps have `zIndex` 1 and edges 0).
- **R3/B5:** import `@xyflow/react/style.css`; `@layer theme, base, xyflow, components, utilities;`
  is declared in `globals.css` *before* the Tailwind import (after it, `xyflow` would land
  above `utilities`). The built CSS has the intended order.

Results: `tsc` clean, 327 test files / 3481 tests pass (3347 before, the rest are the vendored
upstream tests), `next build` passes. Lint: only the existing `report-data-widget.tsx` error.

Browser check (isolated stack: own database, Redis db 5, fake Hatchet, scratch copy of the
frontend on port 3150, Playwright; torn down afterwards). Passed: step, note, label, background
and group nodes render; auto layout and `fitView`; drag; connect two handles; edge select; Delete
(edge) and Backspace (node); pane click clears selection; smart edge routes around a step (0 of 41
sampled path points inside it) with the vendored code; waypoint add, drag, remove on a straight
edge; step attaches to a background and moves with it; note resize; minimap pan, zoom, collapse,
expand; fit-view control; OS dark mode (React Flow chrome stays light); save, reload, reopen.
No React or React Flow error in the console.

Not covered by my browser run: Wait-and-Run and the run pages, and the saved-viewport restore
path (could not tell it apart from the `fitView` path). The "Incompatible step types" toast was
checked afterwards by the maintainer and works. The 13.0.1 / 13.0.2 / 13.1.0 release notes were
read in the code review (`doc/analysis/REVIEW.md`): no further breaking changes.

Observed, not explained: in the first browser session a second "Get from User" step disappeared
from the canvas between two steps of my test script. A replay of every action with a node-list
checkpoint after each one did not reproduce it. If a step vanishes again, suspect the
interaction first (it happened while testing waypoints on an edge that ran over that step).

Notes for whoever tests this by script: the waypoint circle is only clickable on its 2 px ring
(React Flow sets `pointer-events: visibleStroke` on edges) and the double-click handler sits on a
20 px transparent path under the visible stroke, so click a few pixels off the line.

## 9. Code review follow-up (2026-12-15)

Review: `doc/analysis/REVIEW.md`.

- Finding 1 (selected edges over steps): fixed earlier, `elevateEdgesOnSelect={false}`, seen and
  fixed in the browser check.
- Finding 2 (smart edge obstacles used the parent-relative position): fixed.
  `utils/smart-edge-obstacles.ts` turns the internal node (`useInternalNodes`) into the node the
  router reads: absolute position, size from `measured` with `width` / `height` as the fallback.
  The vendored files are unchanged. Tests: the helper, and a `WaypointEdge` test where a step
  inside a background must block the route exactly like a top-level one (red before the fix);
  both fail when the helper is changed back to `node.position`. The maintainer checked in a
  browser that the route follows when the background is moved.
- Finding 3 (stored canvas JSON spread onto the DOM): not fixed, not part of this update, written
  to `doc/OPEN_TODOS.md`.
- Finding 4 (resize-end test did not match the event React Flow sends): fixed. The test now
  sends the live event (`resizing: true`, `setAttributes: true`) and then the release event
  (`resizing: false`, no `setAttributes`) on the result of the first, and fails when the label
  size write is broken. Production code unchanged: the live events already store the size.

Final state of the branch: `tsc` clean, 328 test files / 3486 tests pass, `next build` passes,
lint only the existing `report-data-widget.tsx` error.
