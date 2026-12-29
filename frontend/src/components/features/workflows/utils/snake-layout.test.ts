import { describe, expect, it } from "vitest";

import { placeSnake, type SnakeEdge } from "./snake-layout";

const items = (...ids: string[]) => ids.map((id) => ({ id, width: 320, height: 128 }));
const link = (source: string, target: string, preferred = true): SnakeEdge => ({
  source,
  target,
  preferred,
});
const chain = (...ids: string[]) => ids.slice(1).map((id, i) => link(ids[i], id));

/** Grid cell (column, row) of a placed node: 390 px columns, 185 px rows. */
function cells(placed: ReturnType<typeof placeSnake>) {
  return Object.fromEntries(
    [...placed].map(([id, p]) => [id, [p.x / 390, p.y / 185] as const]),
  );
}

describe("placeSnake", () => {
  it("wraps a chain after four steps and runs the next row right to left", () => {
    const ids = ["a", "b", "c", "d", "e", "f", "g", "h", "i"];
    expect(cells(placeSnake(items(...ids), chain(...ids)))).toEqual({
      a: [0, 0],
      b: [1, 0],
      c: [2, 0],
      d: [3, 0],
      e: [3, 1],
      f: [2, 1],
      g: [1, 1],
      h: [0, 1],
      i: [0, 2],
    });
  });

  it("turns the handles with the flow", () => {
    const ids = ["a", "b", "c", "d", "e", "f"];
    const placed = placeSnake(items(...ids), chain(...ids));
    const sides = (id: string) => [placed.get(id)?.income, placed.get(id)?.outcome];
    expect(sides("a")).toEqual(["left", "right"]);
    expect(sides("d")).toEqual(["left", "bottom"]);
    expect(sides("e")).toEqual(["top", "left"]);
    expect(sides("f")).toEqual(["right", "left"]);
  });

  it("puts a side branch below its source and opens a row for it", () => {
    const ids = ["a", "b", "c", "d", "e", "notify"];
    const placed = cells(
      placeSnake(items(...ids), [
        ...chain("a", "b", "c", "d", "e"),
        link("b", "notify", false),
      ]),
    );
    expect(placed.notify).toEqual([1, 1]);
    expect(placed.e).toEqual([3, 2]);
  });

  it("keeps a branch off the drop below a turning step", () => {
    const placed = cells(
      placeSnake(items("a", "b", "c", "turn", "e", "f", "side", "after"), [
        ...chain("a", "b", "c", "turn", "e", "f"),
        ...chain("turn", "side", "after"),
      ]),
    );
    expect(placed.e).toEqual([3, 2]);
    expect(placed.side).toEqual([2, 1]);
    expect(placed.after).toEqual([1, 1]);
  });

  it("follows the success connections even when a failure path is as long", () => {
    const placed = cells(
      placeSnake(items("a", "bad", "good"), [link("a", "bad", false), link("a", "good")]),
    );
    expect(placed.good).toEqual([1, 0]);
    expect(placed.bad[1]).toBe(1);
  });

  it("places a second entry next to the step it feeds, and a merge after its inputs", () => {
    const placed = cells(
      placeSnake(items("a", "b", "merge", "other"), [
        ...chain("a", "b", "merge"),
        link("other", "merge"),
      ]),
    );
    expect(placed.merge).toEqual([2, 0]);
    expect(placed.other).toEqual([2, 1]);
  });

  it("stacks unconnected chains without overlap", () => {
    const placed = cells(placeSnake(items("a", "b", "x", "y"), [...chain("a", "b"), link("x", "y")]));
    expect(placed.a).toEqual([0, 0]);
    expect(placed.x).toEqual([0, 1]);
  });

  it("survives a cycle", () => {
    const placed = placeSnake(items("a", "b"), [link("a", "b"), link("b", "a")]);
    expect(placed.size).toBe(2);
  });
});
