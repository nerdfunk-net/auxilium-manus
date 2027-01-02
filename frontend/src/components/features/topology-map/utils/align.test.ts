import { describe, expect, it } from "vitest";

import { newAnnotation } from "./annotations";
import { alignItems } from "./align";
import { NODE_HEIGHT } from "./geometry";
import { lineBetween, lineEnds } from "./line";

const box = (id: string, x: number, y: number) => ({
  ...newAnnotation("box", { x: 0, y: 0 }, id),
  x,
  y,
});

const annotationPlaces = (
  annotations: Parameters<typeof alignItems>[0]["annotations"],
  alignment: Parameters<typeof alignItems>[1],
  drawnSize: Parameters<typeof alignItems>[2] = () => null,
) =>
  alignItems({ annotations, positions: {}, keys: [] }, alignment, drawnSize)
    .annotations;

describe("aligning on the map", () => {
  it("lines up frames by their left edges", () => {
    const places = annotationPlaces(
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

    const places = annotationPlaces(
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

    const places = annotationPlaces(
      [box("a", 100, 0), label],
      "align-right",
      (id) => (id === "t" ? { width: 50, height: 20 } : null),
    );

    expect(places.t).toEqual({ x: 370, y: 400 });
  });

  it("lines up devices", () => {
    const places = alignItems(
      {
        annotations: [],
        positions: {
          n1: { x: 0, y: 5 },
          n2: { x: 300, y: 90 },
          n3: { x: 7, y: 7 },
        },
        keys: ["n1", "n2"],
      },
      "align-top",
      () => null,
    );

    expect(places.devices).toEqual({
      n1: { x: 0, y: 5 },
      n2: { x: 300, y: 5 },
    });
  });

  it("lines up devices and labels together", () => {
    const label = {
      ...newAnnotation("label", { x: 0, y: 0 }, "t"),
      x: 600,
      y: 200,
    };

    const places = alignItems(
      {
        annotations: [label],
        positions: { n1: { x: 0, y: 0 }, n2: { x: 300, y: 0 } },
        keys: ["n1", "n2"],
      },
      "align-bottom",
      () => ({ width: 50, height: 20 }),
    );

    const bottom = 220;
    expect(places.devices).toEqual({
      n1: { x: 0, y: bottom - NODE_HEIGHT },
      n2: { x: 300, y: bottom - NODE_HEIGHT },
    });
    expect(places.annotations).toEqual({ t: { x: 600, y: 200 } });
  });
});

describe("ids of devices and annotations", () => {
  it("never mix them up", () => {
    const places = alignItems(
      {
        annotations: [box("x", 500, 0)],
        positions: { "note:x": { x: 10, y: 90 } },
        keys: ["note:x"],
      },
      "align-left",
      () => null,
    );

    expect(places.devices).toEqual({ "note:x": { x: 10, y: 90 } });
    expect(places.annotations).toEqual({ x: { x: 10, y: 0 } });
  });
});
