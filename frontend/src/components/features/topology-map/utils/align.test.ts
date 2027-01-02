import { describe, expect, it } from "vitest";

import { newAnnotation } from "./annotations";
import { alignAnnotations, alignDevices } from "./align";
import { lineBetween, lineEnds } from "./line";

const box = (id: string, x: number, y: number) => ({
  ...newAnnotation("box", { x: 0, y: 0 }, id),
  x,
  y,
});

describe("aligning on the map", () => {
  it("lines up frames by their left edges", () => {
    const places = alignAnnotations(
      [box("a", 10, 0), box("b", 200, 300)],
      "align-left",
      () => null,
    );

    expect(places).toEqual({ a: { x: 10, y: 0 }, b: { x: 10, y: 300 } });
  });

  it("goes by the drawn line, not by the room around it", () => {
    const upright = {
      ...newAnnotation("line", { x: 0, y: 0 }, "l"),
      ...lineBetween({ x: 500, y: 0 }, { x: 500, y: 100 })!,
    };

    const places = alignAnnotations(
      [box("a", 10, 0), upright],
      "align-left",
      () => null,
    );

    const moved = { ...upright, ...places.l };
    expect(lineEnds(moved)[0].x).toBe(10);
  });

  it("takes the size a label is drawn with", () => {
    const label = {
      ...newAnnotation("label", { x: 0, y: 0 }, "t"),
      x: 0,
      y: 400,
    };

    const places = alignAnnotations(
      [box("a", 100, 0), label],
      "align-right",
      (id) => (id === "t" ? { width: 50, height: 20 } : null),
    );

    expect(places.t).toEqual({ x: 370, y: 400 });
  });

  it("lines up devices", () => {
    const places = alignDevices(
      { n1: { x: 0, y: 5 }, n2: { x: 300, y: 90 }, n3: { x: 7, y: 7 } },
      ["n1", "n2"],
      "align-top",
    );

    expect(places).toEqual({ n1: { x: 0, y: 5 }, n2: { x: 300, y: 5 } });
  });
});
