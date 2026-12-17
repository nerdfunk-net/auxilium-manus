/**
 * Public surface of the vendored smart-edge routing code (see README.md).
 * Only what `edges/waypoint-edge.tsx` uses is exported.
 */
export { getSmartEdge } from "./get-smart-edge";
export {
  pathfindingJumpPointNoDiagonal,
  pathfindingTurnAStar,
  svgDrawSmoothStepLinePath,
} from "./functions";
