import { describe, expect, it } from "vitest";
import { blockCellRange, createFlatGrid } from "./flatGrid";
import { findPathTurnAStar, TURN_COST } from "./flatTurnAStar";

const countTurns = (path: number[][]): number => {
  let turns = 0;
  for (let index = 1; index < path.length - 1; index++) {
    const [ax, ay] = path[index - 1];
    const [bx, by] = path[index];
    const [cx, cy] = path[index + 1];
    const horizontalIn = ay === by;
    const horizontalOut = by === cy;
    if (horizontalIn !== horizontalOut) turns++;
    expect([ax === bx || ay === by, bx === cx || by === cy]).toEqual([
      true,
      true,
    ]);
  }
  return turns;
};

describe("findPathTurnAStar", () => {
  it("returns a Z shape (2 turns) between a start above and an end below", () => {
    const grid = createFlatGrid(30, 30);
    const path = findPathTurnAStar(grid, 3, 2, 20, 25, "down", "down");
    expect(path[0]).toEqual([3, 2]);
    expect(path[path.length - 1]).toEqual([20, 25]);
    expect(countTurns(path)).toBe(2);
    // leaves and enters vertically
    expect(path[1][0]).toBe(3);
    expect(path[path.length - 2][0]).toBe(20);
  });

  it("returns a straight two-point path when aligned", () => {
    const grid = createFlatGrid(10, 10);
    expect(findPathTurnAStar(grid, 4, 1, 4, 8, "down", "down")).toEqual([
      [4, 1],
      [4, 8],
    ]);
  });

  it("returns the single cell when start equals end", () => {
    const grid = createFlatGrid(3, 3);
    expect(findPathTurnAStar(grid, 1, 1, 1, 1, "down", "down")).toEqual([
      [1, 1],
    ]);
  });

  it("routes around a wall and never crosses blocked cells", () => {
    const grid = createFlatGrid(12, 12);
    blockCellRange(grid, 5, 0, 6, 10); // gap at rows 10..11
    const path = findPathTurnAStar(grid, 1, 1, 10, 1, "right", "right");
    expect(path.length).toBeGreaterThan(0);
    for (let index = 1; index < path.length; index++) {
      const [ax, ay] = path[index - 1];
      const [bx, by] = path[index];
      for (let x = Math.min(ax, bx); x <= Math.max(ax, bx); x++) {
        for (let y = Math.min(ay, by); y <= Math.max(ay, by); y++) {
          expect(grid.blocked[y * grid.width + x]).toBe(0);
        }
      }
    }
  });

  it("returns [] when walled off or an endpoint is blocked", () => {
    const grid = createFlatGrid(8, 8);
    blockCellRange(grid, 4, 0, 5, 8);
    expect(findPathTurnAStar(grid, 0, 0, 7, 0, "right", "right")).toEqual([]);
    const blocked = createFlatGrid(3, 3);
    blockCellRange(blocked, 0, 0, 1, 1);
    expect(findPathTurnAStar(blocked, 0, 0, 2, 2, "down", "down")).toEqual([]);
  });

  it("prefers one turn fewer over a slightly longer route (screenshot case)", () => {
    // Target lane at column 20 is the only way down through a padded node
    // (rows 20..29 blocked except column 20); the start is at column 3.
    const grid = createFlatGrid(40, 30);
    blockCellRange(grid, 0, 20, 20, 30);
    blockCellRange(grid, 21, 20, 40, 30);
    const path = findPathTurnAStar(grid, 3, 2, 20, 21, "down", "down");
    expect(countTurns(path)).toBe(2);
    expect(TURN_COST).toBeGreaterThan(1);
  });

  it("charges a turn when the end must be entered from another direction", () => {
    const grid = createFlatGrid(10, 10);
    const path = findPathTurnAStar(grid, 1, 1, 8, 1, "right", "down");
    // must arrive moving down: go right, down below, ... ends vertically
    expect(path[path.length - 1]).toEqual([8, 1]);
    expect(path[path.length - 2][0]).toBe(8);
  });
});
