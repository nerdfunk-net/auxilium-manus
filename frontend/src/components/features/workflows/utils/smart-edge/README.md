# Vendored smart-edge routing

Copied from `@tisoap/react-flow-smart-edge` 5.0.1 (MIT, see `LICENSE`, source:
<https://github.com/tisoap/react-flow-smart-edge>), the pure routing code only: grid
construction, jump-point pathfinding, corridor cropping and the smooth-step SVG path drawer.

Why: the package imports `useStore` from `@xyflow/react` (in a component we never render),
and React Flow 13 removed that export, so the whole package failed to bundle. It has no
newer release. We only need `getSmartEdge`, `pathfindingJumpPointNoDiagonal` and
`svgDrawSmoothStepLinePath`; the React components, worker, hop drawing and floating-edge code
are not copied.

Rules:
- Upstream file names and code are kept as they are (camelCase names too) so a future diff
  against upstream stays readable. `get-smart-edge/` is the one renamed directory
  (`getSmartEdge/` upstream) and `functions/index.ts` is trimmed to what is used.
- Do not refactor these files for style. Fix bugs here, and note them below.
- The upstream tests were copied with the code.

Local changes:
- `pathfinding/flatTurnAStar.ts` (new, no upstream counterpart): orthogonal A* over (cell, direction)
  states with `TURN_COST` (6 cells) per turn, so smart edges take the route with the fewest turns, leave
  the source and enter the target perpendicular. JPS only minimised length and picked an arbitrary one of
  the equally short staircases (a jog next to the target handle).
- `functions/generatePath.ts`: `pathfindingTurnAStar`, and `PathFindingFunction` takes an optional 4th
  argument `{ startDirection, endDirection }` (other finders ignore it). `get-smart-edge/index.ts`
  passes it from the handle sides in `routeOnBoxes`.
