import { describe, expect, it } from "vitest";

import { annotationSvg } from "./annotation-svg";
import { newAnnotation } from "./annotations";
import { flatten, lineBetween, lineEnds } from "./line";

const line = (box: object) => ({
  ...newAnnotation("line", { x: 0, y: 0 }, "l"),
  ...box,
});

describe("lines", () => {
  it("runs at any angle between two points, in either direction", () => {
    const falling = line(lineBetween({ x: 0, y: 0 }, { x: 300, y: 200 })!);
    const rising = line(lineBetween({ x: 0, y: 200 }, { x: 300, y: 0 })!);

    expect(lineEnds(falling)).toEqual([
      { x: 0, y: 0 },
      { x: 300, y: 200 },
    ]);
    expect(lineEnds(rising)).toEqual([
      { x: 0, y: 200 },
      { x: 300, y: 0 },
    ]);
    // The same line, whichever end was the fixed one.
    expect(lineBetween({ x: 300, y: 0 }, { x: 0, y: 200 })).toEqual(
      lineBetween({ x: 0, y: 200 }, { x: 300, y: 0 }),
    );
  });

  it("snaps to flat near the axes, keeping the fixed end", () => {
    const flat = line(lineBetween({ x: 100, y: 50 }, { x: 0, y: 55 })!);
    const upright = line(lineBetween({ x: 100, y: 50 }, { x: 95, y: 250 })!);

    expect(lineEnds(flat)).toEqual([
      { x: 0, y: 50 },
      { x: 100, y: 50 },
    ]);
    expect(lineEnds(upright)).toEqual([
      { x: 100, y: 50 },
      { x: 100, y: 250 },
    ]);
  });

  it("is never shorter than the least length", () => {
    expect(lineBetween({ x: 0, y: 0 }, { x: 20, y: 20 })).toBeNull();
  });

  it("flattens around its middle, keeping its length", () => {
    const slanted = line(lineBetween({ x: 0, y: 0 }, { x: 300, y: 400 })!);

    expect(flatten(slanted, false)).toMatchObject({
      x: -100,
      y: 194,
      width: 500,
      height: 12,
    });
    expect(flatten(slanted, true)).toMatchObject({
      x: 144,
      y: -50,
      width: 12,
      height: 500,
    });
  });

  it("is drawn in the SVG from end to end", () => {
    const rising = line(lineBetween({ x: 0, y: 200 }, { x: 300, y: 0 })!);

    expect(annotationSvg(rising, String)).toContain('d="M 0 200 L 300 0"');
  });
});
