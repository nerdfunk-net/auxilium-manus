import type { HandleSide } from "../types/workflow-canvas";

const COLUMNS = 4;
const COLUMN_GAP = 70;
const ROW_GAP = 57;

export interface SnakeItem {
  id: string;
  width: number;
  height: number;
}

export interface SnakeEdge {
  source: string;
  target: string;
  /** False for failure connections: they stay off the main line when possible. */
  preferred: boolean;
}

export interface SnakePlacement {
  x: number;
  y: number;
  income: HandleSide;
  outcome: HandleSide;
}

interface Cell {
  /** Which row of the main line this cell belongs to. */
  band: number;
  /** 0 is the main line, 1+ are the side rows opened below it. */
  lane: number;
  column: number;
  /** The cell the handles point back to. */
  from?: string;
  /** The main line drops from here into the next row. */
  turns?: boolean;
}

/** Column step of the main line in a band: left to right, then right to left. */
const direction = (band: number) => (band % 2 === 0 ? 1 : -1);

function parentsOf(id: string, edges: SnakeEdge[]): string[] {
  return edges.filter((e) => e.target === id).map((e) => e.source);
}

function childrenOf(id: string, edges: SnakeEdge[]): string[] {
  return edges.filter((e) => e.source === id).map((e) => e.target);
}

/** Drops the edges that close a cycle, so every walk below terminates. */
function acyclic(ids: string[], edges: SnakeEdge[]): SnakeEdge[] {
  const state = new Map<string, "open" | "done">();
  const back = new Set<SnakeEdge>();
  const visit = (id: string) => {
    state.set(id, "open");
    for (const edge of edges.filter((e) => e.source === id)) {
      if (state.get(edge.target) === "open") back.add(edge);
      else if (!state.has(edge.target)) visit(edge.target);
    }
    state.set(id, "done");
  };
  ids.filter((id) => !state.has(id)).forEach(visit);
  return edges.filter((e) => !back.has(e));
}

/** The path with the most preferred connections, then the most steps. */
function mainLine(ids: string[], edges: SnakeEdge[]): string[] {
  const memo = new Map<string, { score: number; path: string[] }>();
  const best = (id: string): { score: number; path: string[] } => {
    const known = memo.get(id);
    if (known) return known;
    let result = { score: 1, path: [id] };
    for (const edge of edges.filter((e) => e.source === id)) {
      const next = best(edge.target);
      // A preferred connection outweighs any number of extra steps.
      const score = next.score + 1 + (edge.preferred ? ids.length : 0);
      if (score > result.score) result = { score, path: [id, ...next.path] };
    }
    memo.set(id, result);
    return result;
  };
  return ids
    .filter((id) => parentsOf(id, edges).length === 0)
    .map(best)
    .reduce((a, b) => (b.score > a.score ? b : a), { score: 0, path: [] as string[] }).path;
}

function isFree(cells: Map<string, Cell>, band: number, lane: number, column: number) {
  if (column < 0 || column >= COLUMNS) return false;
  return ![...cells.values()].some(
    (c) => c.band === band && c.lane === lane && c.column === column,
  );
}

/**
 * Nearest free cell below the anchor. A side chain first runs on sideways, the
 * way it came; below a turning step it keeps out of the main line's drop.
 */
function sideCell(cells: Map<string, Cell>, anchorId: string): Cell {
  const anchor = cells.get(anchorId)!;
  const { band, column } = anchor;
  const flow = direction(band);
  const came = Math.sign(column - (cells.get(anchor.from ?? "")?.column ?? column));
  const step = anchor.lane > 0 && came !== 0 ? came : flow;
  if (anchor.lane > 0) {
    const beside = [column + step, column - step].find((c) => isFree(cells, band, anchor.lane, c));
    if (beside !== undefined) return { band, lane: anchor.lane, column: beside, from: anchorId };
  }
  const columns = anchor.turns
    ? [column - flow, column - 2 * flow, column]
    : [column, column + step, column - step];
  for (let lane = anchor.lane + 1; ; lane += 1) {
    const free = columns.find((c) => isFree(cells, band, lane, c));
    if (free !== undefined) return { band, lane, column: free, from: anchorId };
  }
}

/** Orders cells along the flow, so a merge can hang off its last input. */
function progress(cell: Cell): number {
  return cell.band * 10000 + cell.lane * 100 + cell.column * direction(cell.band);
}

function placeComponent(ids: string[], edges: SnakeEdge[]): Map<string, Cell> {
  const cells = new Map<string, Cell>();
  const line = mainLine(ids, edges);
  line.forEach((id, index) => {
    const band = Math.floor(index / COLUMNS);
    const offset = index % COLUMNS;
    const column = direction(band) === 1 ? offset : COLUMNS - 1 - offset;
    const turns = offset === COLUMNS - 1 && index < line.length - 1;
    cells.set(id, { band, lane: 0, column, from: line[index - 1], turns });
  });

  let open = ids.filter((id) => !cells.has(id));
  while (open.length > 0) {
    const ready = open.find((id) => {
      const parents = parentsOf(id, edges);
      return parents.length > 0 && parents.every((p) => cells.has(p));
    });
    // Otherwise a side entry: it goes next to the step it feeds.
    const next = ready ?? open.find((id) => childrenOf(id, edges).some((c) => cells.has(c)));
    const id = next ?? open[0];
    const neighbours = ready ? parentsOf(id, edges) : childrenOf(id, edges);
    const anchor = neighbours
      .filter((n) => cells.has(n))
      .sort((a, b) => progress(cells.get(b)!) - progress(cells.get(a)!))[0];
    cells.set(id, sideCell(cells, anchor ?? line[0]));
    open = open.filter((other) => other !== id);
  }
  return cells;
}

/** Connected groups of steps, in the order their first step appears. */
function components(ids: string[], edges: SnakeEdge[]): string[][] {
  const seen = new Set<string>();
  return ids.flatMap((start) => {
    if (seen.has(start)) return [];
    const found = [start];
    seen.add(start);
    for (const id of found) {
      for (const other of [...parentsOf(id, edges), ...childrenOf(id, edges)]) {
        if (!seen.has(other)) {
          seen.add(other);
          found.push(other);
        }
      }
    }
    return [ids.filter((id) => found.includes(id))];
  });
}

function sideTowards(from: Cell, to: Cell): HandleSide {
  if (from.band === to.band && from.lane === to.lane) {
    return to.column > from.column ? "right" : "left";
  }
  const below = to.band > from.band || (to.band === from.band && to.lane > from.lane);
  return below ? "bottom" : "top";
}

function handleSides(id: string, cells: Map<string, Cell>, edges: SnakeEdge[]) {
  const cell = cells.get(id)!;
  const forward = direction(cell.band) === 1 ? "right" : "left";
  const back = forward === "right" ? "left" : "right";
  const children = childrenOf(id, edges);
  const next = children.find((c) => cells.get(c)?.from === id) ?? children[0];
  const previous = cell.from ?? parentsOf(id, edges)[0];
  const income = previous ? sideTowards(cell, cells.get(previous)!) : back;
  const wanted = next ? sideTowards(cell, cells.get(next)!) : forward;
  const outcome = wanted !== income ? wanted : income === "bottom" ? forward : "bottom";
  return { income, outcome };
}

/**
 * Places steps as a snake: the main line fills rows of four, alternating
 * direction, and every other step goes into a side row below its neighbour.
 * Positions are top-left corners with the whole drawing starting near (0, 0).
 */
export function placeSnake(
  items: SnakeItem[],
  allEdges: SnakeEdge[],
): Map<string, SnakePlacement> {
  const ids = items.map((item) => item.id);
  const edges = acyclic(ids, allEdges);
  const columnWidth = Math.max(0, ...items.map((i) => i.width));
  const rowHeight = Math.max(0, ...items.map((i) => i.height));
  const byId = new Map(items.map((item) => [item.id, item]));
  const placed = new Map<string, SnakePlacement>();
  let firstRow = 0;

  for (const component of components(ids, edges)) {
    const cells = placeComponent(component, edges);
    const rowKey = (c: Cell) => c.band * 1000 + c.lane;
    const rows = [...new Set([...cells.values()].map(rowKey))].sort((a, b) => a - b);
    for (const [id, cell] of cells) {
      const { width, height } = byId.get(id)!;
      const row = firstRow + rows.indexOf(rowKey(cell));
      placed.set(id, {
        x: cell.column * (columnWidth + COLUMN_GAP) + (columnWidth - width) / 2,
        y: row * (rowHeight + ROW_GAP) + (rowHeight - height) / 2,
        ...handleSides(id, cells, edges),
      });
    }
    firstRow += rows.length;
  }
  return placed;
}
