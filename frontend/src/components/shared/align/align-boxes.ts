/** Aligning boxes, for the workflow canvas and the topology map. */
export type EdgeAlignment =
  | "align-left"
  | "align-right"
  | "align-top"
  | "align-bottom"
  | "align-center-horizontal"
  | "align-center-vertical";

export interface AlignBox {
  id: string;
  x: number;
  y: number;
  width: number;
  height: number;
}

const average = (values: number[]) =>
  values.reduce((sum, value) => sum + value, 0) / values.length;

/** The new top-left corner of every box. */
export function alignBoxes(
  boxes: AlignBox[],
  alignment: EdgeAlignment,
): Map<string, { x: number; y: number }> {
  const horizontal =
    alignment === "align-left" ||
    alignment === "align-right" ||
    alignment === "align-center-horizontal";
  const start = (box: AlignBox) => (horizontal ? box.x : box.y);
  const size = (box: AlignBox) => (horizontal ? box.width : box.height);

  let place: (box: AlignBox) => number;
  if (alignment === "align-left" || alignment === "align-top") {
    const first = Math.min(...boxes.map(start));
    place = () => first;
  } else if (alignment === "align-right" || alignment === "align-bottom") {
    const last = Math.max(...boxes.map((box) => start(box) + size(box)));
    place = (box) => last - size(box);
  } else {
    const middle = average(boxes.map((box) => start(box) + size(box) / 2));
    place = (box) => middle - size(box) / 2;
  }

  return new Map(
    boxes.map((box) => [
      box.id,
      horizontal ? { x: place(box), y: box.y } : { x: box.x, y: place(box) },
    ]),
  );
}
