import { RESULT_HANDLE } from "./result-handle";

export type PortState = "up" | "down" | "disabled" | "unknown";

export interface PortBlock {
  prefix: string;
  first: number;
  count: number;
  rows: number;
  size: number;
  gap: number;
  x: number;
  y: number;
  /** Set for a generic switch: the sockets' ports, in order. Further sockets are empty. */
  names: string[] | null;
}

export interface PortLayout {
  padding: number;
  blocks: PortBlock[];
}

export interface PortInfo {
  name: string;
  state: PortState;
  detail: string;
  description: string;
  speed: string;
}

export interface PortPanelData {
  device: string;
  layout: PortLayout;
  layoutOrigin: string;
  partial: boolean;
  ports: PortInfo[];
}

export interface PlacedPort {
  /** Null for an empty socket. */
  name: string | null;
  number: number | null;
  x: number;
  y: number;
  size: number;
  /** The number goes above the top row and below every other port. */
  labelAbove: boolean;
}

export type PortPanelProposalData = {
  handle: string;
  device: string;
  counts: Record<"up" | "down" | "disabled", number>;
};

/** Ports fill a block column by column: with two rows, odd on top and even below. */
export function computePorts(layout: PortLayout): PlacedPort[] {
  return layout.blocks.flatMap((block) =>
    Array.from({ length: block.count }, (_, index) => {
      const column = Math.floor(index / block.rows);
      const row = index % block.rows;
      const step = block.size + block.gap;
      const name = block.names
        ? (block.names[index] ?? null)
        : `${block.prefix}${block.first + index}`;
      // The last number of the name: 3 for GigabitEthernet1/0/3.
      const trailing = name?.match(/\d+$/)?.[0];
      return {
        name,
        number: trailing === undefined ? null : Number(trailing),
        x: block.x + column * step,
        y: block.y + row * step,
        size: block.size,
        labelAbove: block.rows > 1 && row === 0,
      };
    }),
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function whole(value: unknown, minimum: number): number | null {
  return typeof value === "number" && Number.isInteger(value) && value >= minimum
    ? value
    : null;
}

/** The server's limits; a larger block would only come from a broken answer. */
const MAX_BLOCK_PORTS = 1000;
const MAX_BLOCK_ROWS = 4;
/** The server sets no limit on a socket's size; this keeps the drawing a sane size. */
const MAX_SOCKET_SIZE = 64;

function toBlock(raw: unknown): PortBlock | null {
  if (!isRecord(raw)) {
    return null;
  }
  const first = whole(raw.first, 0);
  const count = whole(raw.count, 1);
  const rows = whole(raw.rows, 1);
  const size = whole(raw.size, 1);
  const gap = whole(raw.gap, 0);
  const x = whole(raw.x, 0);
  const y = whole(raw.y, 0);
  if (
    first === null || count === null || rows === null || size === null ||
    gap === null || x === null || y === null ||
    count > MAX_BLOCK_PORTS || rows > MAX_BLOCK_ROWS || size > MAX_SOCKET_SIZE
  ) {
    return null;
  }
  const names = Array.isArray(raw.names) ? raw.names.map(text) : null;
  return { prefix: text(raw.prefix), first, count, rows, size, gap, x, y, names };
}

function toState(value: unknown): PortState {
  return value === "up" || value === "down" || value === "disabled" ? value : "unknown";
}

/** The server's answer, or null when the panel cannot be drawn from it. */
export function parsePortPanelResponse(raw: unknown): PortPanelData | null {
  if (!isRecord(raw) || !isRecord(raw.layout) || !Array.isArray(raw.ports)) {
    return null;
  }
  const blocks = Array.isArray(raw.layout.blocks)
    ? raw.layout.blocks.map(toBlock).filter((block): block is PortBlock => block !== null)
    : [];
  if (blocks.length === 0) {
    return null;
  }
  return {
    device: text(raw.device),
    layout: { padding: whole(raw.layout.padding, 0) ?? 16, blocks },
    layoutOrigin: text(raw.layout_origin),
    partial: raw.partial === true,
    ports: raw.ports.filter(isRecord).map((port) => ({
      name: text(port.name),
      state: toState(port.state),
      detail: text(port.detail),
      description: text(port.description),
      speed: text(port.speed),
    })),
  };
}

/** The proposal payload of a port panel, or null when the card cannot be built from it. */
export function parsePortPanelProposal(source: object): PortPanelProposalData | null {
  const payload = source as Record<string, unknown>;
  const { handle, counts } = payload;
  if (typeof handle !== "string" || !RESULT_HANDLE.test(handle) || !isRecord(counts)) {
    return null;
  }
  return {
    handle,
    device: text(payload.device),
    counts: {
      up: whole(counts.up, 0) ?? 0,
      down: whole(counts.down, 0) ?? 0,
      disabled: whole(counts.disabled, 0) ?? 0,
    },
  };
}
