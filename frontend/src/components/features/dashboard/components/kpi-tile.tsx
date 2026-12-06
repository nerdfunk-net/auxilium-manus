import { ArrowDown, ArrowUp, Minus } from "lucide-react";

import { cn } from "@/lib/utils";

export type KpiTrend = "good" | "bad" | "neutral";

export interface KpiDelta {
  /** Text next to the arrow, e.g. "+6%" or "-2 pts". */
  text: string;
  direction: "up" | "down" | "flat";
  trend: KpiTrend;
}

const TREND_CLASS: Record<KpiTrend, string> = {
  good: "text-success-foreground",
  bad: "text-error-foreground",
  neutral: "text-muted-foreground",
};

/** Percent change of a count; null when there is no previous value to compare with. */
export function percentDelta(
  current: number,
  previous: number,
  upIsGood: boolean,
): KpiDelta | null {
  if (previous === 0) {
    return current === 0
      ? null
      : { text: "new", direction: "up", trend: "neutral" };
  }
  const change = Math.round(((current - previous) / previous) * 100);
  return toDelta(change, "%", upIsGood);
}

/** Percentage-point change, for rates. */
export function pointsDelta(
  current: number,
  previous: number,
): KpiDelta | null {
  return toDelta(Math.round(current - previous), " pts", true);
}

function toDelta(change: number, unit: string, upIsGood: boolean): KpiDelta {
  if (change === 0)
    return { text: `0${unit}`, direction: "flat", trend: "neutral" };
  const up = change > 0;
  return {
    text: `${up ? "+" : ""}${change}${unit}`,
    direction: up ? "up" : "down",
    trend: up === upIsGood ? "good" : "bad",
  };
}

interface KpiTileProps {
  label: string;
  value: string;
  delta?: KpiDelta | null;
  caption?: string;
  isLoading?: boolean;
}

export function KpiTile({
  label,
  value,
  delta,
  caption,
  isLoading,
}: KpiTileProps) {
  const Arrow =
    delta?.direction === "up"
      ? ArrowUp
      : delta?.direction === "down"
        ? ArrowDown
        : Minus;
  return (
    <div className="relative flex h-full flex-col items-center justify-center text-center">
      {delta ? (
        <span
          className={cn(
            "absolute right-0 top-0 flex items-center gap-0.5 text-xs font-medium",
            TREND_CLASS[delta.trend],
          )}
        >
          {delta.text}
          <Arrow aria-hidden className="size-3" />
        </span>
      ) : null}
      <p
        className={cn(
          "text-4xl font-semibold tabular-nums tracking-tight",
          isLoading && "text-muted-foreground",
        )}
      >
        {isLoading ? "–" : value}
      </p>
      <p className="mt-1 text-sm text-muted-foreground">{label}</p>
      {caption ? (
        <p className="text-xs text-muted-foreground/80">{caption}</p>
      ) : null}
    </div>
  );
}
