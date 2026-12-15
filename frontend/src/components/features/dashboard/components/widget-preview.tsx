import type { WidgetId } from "@/components/features/dashboard/types/dashboard";

type PreviewKind = "kpi" | "bars" | "area" | "donut" | "calendar" | "list";

/** Which illustration represents a card. A Record, so a new card cannot be added without one. */
const PREVIEW_KIND: Record<WidgetId, PreviewKind> = {
  "kpi-runs": "kpi",
  "kpi-success-rate": "kpi",
  "kpi-failed": "kpi",
  "kpi-workflows": "kpi",
  "kpi-schedules": "kpi",
  "runs-over-time": "bars",
  "runs-by-status": "area",
  "job-statistics": "donut",
  "device-data": "donut",
  "report-data": "bars",
  "schedule-calendar": "calendar",
  schedules: "list",
  "recent-runs": "list",
  notifications: "list",
};

export function previewKindOf(id: WidgetId): PreviewKind {
  return PREVIEW_KIND[id];
}

const SERIES = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)"];

function Kpi() {
  return (
    <div className="flex h-full flex-col items-center justify-center gap-0.5">
      <span className="text-xs font-medium text-success-foreground">+6% ↑</span>
      <span className="text-3xl font-semibold tabular-nums">43</span>
      <span className="h-1.5 w-14 rounded-full bg-muted-foreground/25" />
    </div>
  );
}

function Bars() {
  const columns = [
    [3, 2, 1],
    [4, 1, 2],
    [2, 3, 1],
    [5, 2, 2],
    [3, 1, 3],
    [4, 3, 1],
  ];
  return (
    <svg aria-hidden className="h-full w-full" viewBox="0 0 120 70">
      {columns.map((stack, column) => {
        let y = 64;
        return stack.map((value, series) => {
          const height = value * 8;
          y -= height;
          return (
            <rect
              fill={SERIES[series]}
              height={height}
              key={`${column}-${series}`}
              rx={1}
              width={13}
              x={8 + column * 18}
              y={y}
            />
          );
        });
      })}
    </svg>
  );
}

function Area() {
  return (
    <svg aria-hidden className="h-full w-full" viewBox="0 0 120 70">
      <path d="M0 64 L0 34 C20 28 30 40 50 30 S85 14 120 24 L120 64 Z" fill="var(--chart-2)" opacity={0.35} />
      <path d="M0 34 C20 28 30 40 50 30 S85 14 120 24" fill="none" stroke="var(--chart-2)" strokeWidth={2} />
      <path d="M0 64 L0 52 C25 50 40 56 60 50 S95 44 120 48 L120 64 Z" fill="var(--chart-6)" opacity={0.45} />
      <path d="M0 52 C25 50 40 56 60 50 S95 44 120 48" fill="none" stroke="var(--chart-6)" strokeWidth={2} />
    </svg>
  );
}

function Donut() {
  return (
    <svg aria-hidden className="h-full w-full" viewBox="0 0 70 70">
      <circle cx={35} cy={35} fill="none" r={22} stroke="var(--chart-6)" strokeWidth={9} />
      <circle
        cx={35}
        cy={35}
        fill="none"
        r={22}
        stroke="var(--chart-2)"
        strokeDasharray="105 138"
        strokeLinecap="round"
        strokeWidth={9}
        transform="rotate(-90 35 35)"
      />
      <text className="fill-foreground text-[13px] font-semibold" textAnchor="middle" x={35} y={39}>
        24
      </text>
    </svg>
  );
}

function CalendarGrid() {
  const marked = new Map<number, string>([
    [3, "var(--chart-2)"],
    [8, "var(--chart-6)"],
    [10, "var(--chart-2)"],
    [17, "var(--chart-1)"],
    [22, "var(--chart-1)"],
  ]);
  return (
    <div className="grid h-full grid-cols-7 grid-rows-4 gap-1">
      {Array.from({ length: 28 }, (_, index) => (
        <span
          className="rounded-sm border border-border/70"
          key={index}
          style={marked.has(index) ? { background: marked.get(index), opacity: 0.8 } : undefined}
        />
      ))}
    </div>
  );
}

function List() {
  return (
    <div className="flex h-full flex-col justify-center gap-2">
      {[0, 1, 2].map((row) => (
        <div className="flex items-center gap-2" key={row}>
          <span className="size-2.5 shrink-0 rounded-full" style={{ background: SERIES[row] }} />
          <span className="flex flex-1 flex-col gap-1">
            <span className="h-1.5 w-4/5 rounded-full bg-foreground/35" />
            <span className="h-1.5 w-3/5 rounded-full bg-muted-foreground/25" />
          </span>
        </div>
      ))}
    </div>
  );
}

const PREVIEWS: Record<PreviewKind, () => React.JSX.Element> = {
  kpi: Kpi,
  bars: Bars,
  area: Area,
  donut: Donut,
  calendar: CalendarGrid,
  list: List,
};

/** A small, static illustration of what a card looks like (not live data). */
export function WidgetPreview({ id }: { id: WidgetId }) {
  const Preview = PREVIEWS[PREVIEW_KIND[id]];
  return (
    <div
      aria-hidden
      className="h-28 w-44 rounded-lg border bg-card p-3 shadow-sm"
      data-preview={PREVIEW_KIND[id]}
    >
      <Preview />
    </div>
  );
}
