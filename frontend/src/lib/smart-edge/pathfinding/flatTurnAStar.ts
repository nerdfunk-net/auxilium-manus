// Local addition (not in upstream): orthogonal A* over (cell, direction)
// states that charges a penalty for every change of direction, so routes
// have as few turns as possible instead of an arbitrary one of the many
// equally short staircases.

import { createMinHeap } from "./binaryHeap";
import { isWalkable } from "./flatGrid";
import type { FlatGrid } from "./flatGrid";

/** Direction of travel on the grid. */
export type MoveDirection = "up" | "right" | "down" | "left";

/** Cost of one turn, in cells (one cell = `gridRatio` px). A step costs 1. */
export const TURN_COST = 6;

// Index = direction id; opposite of `d` is `(d + 2) % 4`.
const DIRECTION_IDS: Record<MoveDirection, number> = {
  up: 0,
  right: 1,
  down: 2,
  left: 3,
};
const STEP_X = [0, 1, 0, -1] as const;
const STEP_Y = [-1, 0, 1, 0] as const;

interface TurnScratch {
  g: Float64Array;
  parent: Int32Array;
  closed: Uint8Array;
  mark: Int32Array;
  generation: number;
}

let scratch: TurnScratch = {
  g: new Float64Array(0),
  parent: new Int32Array(0),
  closed: new Uint8Array(0),
  mark: new Int32Array(0),
  generation: 0,
};

const acquire = (size: number): TurnScratch => {
  if (scratch.g.length < size) {
    scratch = {
      g: new Float64Array(size),
      parent: new Int32Array(size),
      closed: new Uint8Array(size),
      mark: new Int32Array(size),
      generation: scratch.generation,
    };
  }
  scratch.generation += 1;
  return scratch;
};

const touch = (buffers: TurnScratch, state: number): void => {
  if (buffers.mark[state] === buffers.generation) return;
  buffers.mark[state] = buffers.generation;
  buffers.g[state] = Number.POSITIVE_INFINITY;
  buffers.parent[state] = -1;
  buffers.closed[state] = 0;
};

/** Cell sequence of the state chain, reduced to start, corners and end. */
const reconstructCorners = (
  buffers: TurnScratch,
  endState: number,
  width: number,
): number[][] => {
  const cells: number[][] = [];
  for (let state = endState; state !== -1; state = buffers.parent[state]) {
    const cell = state >> 2;
    const column = cell % width;
    const row = Math.floor(cell / width);
    const last = cells[cells.length - 1];
    if (!last || last[0] !== column || last[1] !== row) {
      cells.push([column, row]);
    }
  }
  cells.reverse();

  return cells.filter((point, index) => {
    if (index === 0 || index === cells.length - 1) return true;
    const [prevX, prevY] = cells[index - 1];
    const [nextX, nextY] = cells[index + 1];
    return !(
      (prevX === point[0] && point[0] === nextX) ||
      (prevY === point[1] && point[1] === nextY)
    );
  });
};

/**
 * Finds the cheapest orthogonal path where cost = steps + `TURN_COST` per
 * turn. The search leaves `start` heading `startDirection` (no turn charged
 * for that) and must arrive at `end` heading `endDirection`. Returns the corner points only (start, every turn,
 * end), or `[]` when unreachable.
 */
export const findPathTurnAStar = (
  grid: FlatGrid,
  startColumn: number,
  startRow: number,
  endColumn: number,
  endRow: number,
  startDirection: MoveDirection,
  endDirection: MoveDirection,
): number[][] => {
  if (
    !isWalkable(grid, startColumn, startRow) ||
    !isWalkable(grid, endColumn, endRow)
  ) {
    return [];
  }

  const { width } = grid;
  const buffers = acquire(width * grid.height * 4);
  const open = createMinHeap();
  const startCell = startRow * width + startColumn;
  const endCell = endRow * width + endColumn;
  const endDirId = DIRECTION_IDS[endDirection];
  const goalState = (endCell << 2) | endDirId;

  const relax = (
    state: number,
    cost: number,
    parent: number,
    column: number,
    row: number,
  ): void => {
    touch(buffers, state);
    if (buffers.closed[state] === 1 || cost >= buffers.g[state]) return;
    buffers.g[state] = cost;
    buffers.parent[state] = parent;
    open.push(
      state,
      cost + Math.abs(column - endColumn) + Math.abs(row - endRow),
    );
  };

  if (startCell === endCell) return [[startColumn, startRow]];

  const startState =
    (startCell << 2) | DIRECTION_IDS[startDirection];
  relax(startState, 0, -1, startColumn, startRow);

  while (open.size > 0) {
    const state = open.pop();
    if (buffers.closed[state] === 1) continue; // stale duplicate
    buffers.closed[state] = 1;
    if (state === goalState) return reconstructCorners(buffers, state, width);

    const cell = state >> 2;
    const direction = state & 3;
    const column = cell % width;
    const row = Math.floor(cell / width);
    const cost = buffers.g[state];

    for (let next = 0; next < 4; next++) {
      if (next === ((direction + 2) & 3)) continue; // no U-turn
      const nextColumn = column + STEP_X[next];
      const nextRow = row + STEP_Y[next];
      if (!isWalkable(grid, nextColumn, nextRow)) continue;
      relax(
        (((nextRow * width + nextColumn) << 2) | next),
        cost + 1 + (next === direction ? 0 : TURN_COST),
        state,
        nextColumn,
        nextRow,
      );
    }
  }

  return [];
};
