import { describe, expect, it } from "vitest";

import { pathPoints, pointAt, pathLength } from "./path-points";

describe("pathPoints", () => {
  it("reads lines, with and without spaces between the commands", () => {
    expect(pathPoints("M0 0L 95,0L200 100")).toEqual([
      { x: 0, y: 0 },
      { x: 95, y: 0 },
      { x: 200, y: 100 },
    ]);
  });

  it("follows cubic and quadratic curves to their ends", () => {
    const cubic = pathPoints("M0,0 C100,0 100,100 200,100");
    const quadratic = pathPoints("M 0,0 Q 100,0 100,100");

    expect(cubic.length).toBeGreaterThan(10);
    expect(cubic.at(-1)).toEqual({ x: 200, y: 100 });
    // Symmetric: its middle is half way both ways.
    const middle = pointAt(cubic, pathLength(cubic) / 2);
    expect(middle.x).toBeCloseTo(100, 0);
    expect(middle.y).toBeCloseTo(50, 0);
    expect(quadratic.at(-1)).toEqual({ x: 100, y: 100 });
  });

  it("gives the direction of travel at a distance", () => {
    const corner = pathPoints("M0,0 L10,0 L10,20");

    expect(pointAt(corner, 5)).toMatchObject({
      x: 5,
      y: 0,
      way: { x: 1, y: 0 },
    });
    expect(pointAt(corner, 15)).toMatchObject({
      x: 10,
      y: 5,
      way: { x: 0, y: 1 },
    });
    expect(pointAt(corner, 99)).toMatchObject({ x: 10, y: 20 });
  });
});
