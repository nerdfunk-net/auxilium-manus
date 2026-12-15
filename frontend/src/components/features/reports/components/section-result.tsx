"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { Presentation } from "../types/report-definition";
import type { QueryResult } from "../types/report-query";
import { chartData, singleNumber } from "../utils/report-sections";
import { ResultTable } from "./result-table";

// Existing theme tokens (the app defines no chart palette); they follow light and dark mode.
const SERIES_COLORS = [
  "var(--primary)",
  "var(--info-foreground)",
  "var(--success-foreground)",
  "var(--warning-foreground)",
  "var(--error-foreground)",
];

interface SectionResultProps {
  result: QueryResult;
  presentation: Presentation;
  /** Fill the height of the parent (dashboard card) instead of using a fixed chart height. */
  fill?: boolean;
}

/** One query result drawn the way its section asks. Falls back to a table when a chart cannot be drawn. */
export function SectionResult({
  result,
  presentation,
  fill = false,
}: SectionResultProps) {
  if (presentation === "number") {
    const value = singleNumber(result);
    if (value) {
      return (
        <div className="py-2">
          <p className="text-4xl font-semibold tabular-nums">
            {value.value.toLocaleString()}
          </p>
          <p className="text-sm text-muted-foreground">{value.label}</p>
        </div>
      );
    }
  }
  if (presentation === "bar" || presentation === "line") {
    const data = chartData(result);
    // Every column after the first must be a series: a second group column would be dropped.
    const drawable =
      data.seriesKeys.length === result.columns.length - 1 &&
      data.seriesKeys.length > 0 &&
      data.points.length > 0;
    if (drawable) {
      return <SectionChart kind={presentation} data={data} fill={fill} />;
    }
  }
  return (
    <div
      className={
        fill
          ? "h-full overflow-hidden rounded-md border"
          : "max-h-96 overflow-hidden rounded-md border"
      }
    >
      <div className={fill ? "h-full" : "max-h-96"}>
        <ResultTable result={result} />
      </div>
    </div>
  );
}

function SectionChart({
  kind,
  data,
  fill,
}: {
  kind: "bar" | "line";
  data: ReturnType<typeof chartData>;
  fill: boolean;
}) {
  const Chart = kind === "bar" ? BarChart : LineChart;
  return (
    <div className={fill ? "h-full min-h-0 w-full" : "h-72 w-full"}>
      <ResponsiveContainer width="100%" height="100%">
        <Chart data={data.points}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} />
          <XAxis dataKey={data.labelKey} tick={{ fontSize: 12 }} />
          <YAxis tick={{ fontSize: 12 }} allowDecimals />
          <Tooltip />
          {data.seriesKeys.length > 1 ? <Legend /> : null}
          {data.seriesKeys.map((key, index) =>
            kind === "bar" ? (
              <Bar
                key={key}
                dataKey={key}
                fill={SERIES_COLORS[index % SERIES_COLORS.length]}
              />
            ) : (
              <Line
                key={key}
                dataKey={key}
                type="monotone"
                stroke={SERIES_COLORS[index % SERIES_COLORS.length]}
                dot={false}
              />
            ),
          )}
        </Chart>
      </ResponsiveContainer>
    </div>
  );
}
