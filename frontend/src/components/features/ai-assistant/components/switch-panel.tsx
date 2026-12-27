import { computePorts, type PlacedPort, type PortLayout, type PortState } from "../utils/port-panel";

const COLORS: Record<PortState, string> = {
  up: "#2e9e5b",
  down: "#d64545",
  disabled: "#8a8a85",
  unknown: "#c9c7bd",
};
const PANEL_FILL = "#2b2b2b";
const EMPTY_STROKE = "#5a5a57";
const LABEL_FILL = "#d8d8d4";
const MARK_STROKE = "#ffffff";
const LABEL_HEIGHT = 12;

/** A mark per state, so the state is readable without the colour. */
function Mark({ state, x, y, size }: { state: PortState; x: number; y: number; size: number }) {
  const inset = size * 0.3;
  const near = { x: x + inset, y: y + inset };
  const far = { x: x + size - inset, y: y + size - inset };
  if (state === "down") {
    return (
      <path
        d={`M${near.x} ${near.y}L${far.x} ${far.y}M${far.x} ${near.y}L${near.x} ${far.y}`}
        stroke={MARK_STROKE}
        strokeWidth={2}
        data-mark="down"
      />
    );
  }
  if (state === "disabled") {
    return (
      <path
        d={`M${near.x} ${y + size / 2}H${far.x}`}
        stroke={MARK_STROKE}
        strokeWidth={2}
        data-mark="disabled"
      />
    );
  }
  return null;
}

function EmptySocket({ port }: { port: PlacedPort }) {
  return (
    <rect
      x={port.x}
      y={port.y}
      width={port.size}
      height={port.size}
      rx={3}
      fill="none"
      stroke={EMPTY_STROKE}
      data-socket="empty"
      aria-hidden
    />
  );
}

interface PortProps {
  port: PlacedPort & { name: string };
  state: PortState;
  selected: boolean;
  onSelect?: (name: string) => void;
}

function Port({ port, state, selected, onSelect }: PortProps) {
  const label = `${port.name}: ${state}`;
  return (
    <g
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-pressed={selected}
      className="cursor-pointer"
      onClick={() => onSelect?.(port.name)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect?.(port.name);
        }
      }}
    >
      <title>{label}</title>
      <rect
        x={port.x}
        y={port.y}
        width={port.size}
        height={port.size}
        rx={3}
        fill={COLORS[state]}
        stroke={selected ? MARK_STROKE : "none"}
        strokeWidth={2}
        strokeDasharray={state === "unknown" ? "3 2" : undefined}
      />
      <Mark state={state} x={port.x} y={port.y} size={port.size} />
      <text
        x={port.x + port.size / 2}
        y={port.labelAbove ? port.y - 3 : port.y + port.size + 10}
        textAnchor="middle"
        fontSize={9}
        fill={LABEL_FILL}
        aria-hidden
      >
        {port.number}
      </text>
    </g>
  );
}

interface SwitchPanelProps {
  layout: PortLayout;
  /** By port name; a port of the layout without an entry is "unknown". */
  status: Readonly<Record<string, PortState>>;
  selected?: string | null;
  onPortClick?: (name: string) => void;
}

/** The front panel as SVG: the layout gives the geometry, the status map the colours. */
export function SwitchPanel({ layout, status, selected, onPortClick }: SwitchPanelProps) {
  const ports = computePorts(layout);
  const width = Math.max(...ports.map((port) => port.x + port.size)) + layout.padding;
  const height =
    Math.max(...ports.map((port) => port.y + port.size)) + LABEL_HEIGHT + layout.padding / 2;

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      width="100%"
      // Never drawn larger than designed, so a device with few ports does not fill the chat.
      style={{ maxWidth: width }}
      role="group"
      aria-label="Front panel"
    >
      <rect width={width} height={height} rx={6} fill={PANEL_FILL} />
      {ports.map((port) => {
        const { name } = port;
        return name === null ? (
          <EmptySocket key={`${port.x}:${port.y}`} port={port} />
        ) : (
          <Port
            key={name}
            port={{ ...port, name }}
            state={status[name] ?? "unknown"}
            selected={selected === name}
            onSelect={onPortClick}
          />
        );
      })}
    </svg>
  );
}
