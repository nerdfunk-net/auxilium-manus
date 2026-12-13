"use client";

import { useMemo } from "react";
import { Label, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";

import type { DashboardDeviceDataGroup } from "@/components/features/dashboard/types/dashboard-api";
import {
  buildDonutSlices,
  formatNumber,
  totalOfGroups,
} from "@/components/features/dashboard/widgets/device-data-utils";

export function DeviceDataDonut({
  groups,
}: {
  groups: readonly DashboardDeviceDataGroup[];
}) {
  const slices = useMemo(() => buildDonutSlices(groups), [groups]);
  const total = useMemo(() => totalOfGroups(groups), [groups]);

  return (
    <div className="flex min-h-0 flex-1 items-center gap-3">
      <div className="h-full min-w-0 flex-1">
        <ResponsiveContainer height="100%" width="100%">
          <PieChart>
            <Pie
              cornerRadius={4}
              data={slices}
              dataKey="value"
              innerRadius="62%"
              nameKey="name"
              outerRadius="85%"
              paddingAngle={2}
              stroke="none"
            >
              <Label
                content={({ viewBox }) => {
                  if (!viewBox || !("cx" in viewBox)) return null;
                  const { cx, cy } = viewBox;
                  return (
                    <text
                      dominantBaseline="middle"
                      textAnchor="middle"
                      x={cx}
                      y={cy}
                    >
                      <tspan
                        className="fill-foreground text-3xl font-semibold"
                        x={cx}
                      >
                        {formatNumber(total)}
                      </tspan>
                      <tspan
                        className="fill-muted-foreground text-xs"
                        dy="1.8em"
                        x={cx}
                      >
                        devices
                      </tspan>
                    </text>
                  );
                }}
                position="center"
              />
            </Pie>
            <Tooltip />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="max-h-full w-2/5 shrink-0 space-y-1 overflow-y-auto text-xs">
        {slices.map((slice) => (
          <li className="flex items-center gap-2" key={slice.id}>
            <span
              className="size-2.5 shrink-0 rounded-sm"
              style={{ backgroundColor: slice.fill }}
            />
            <span className="min-w-0 flex-1 truncate" title={slice.name}>
              {slice.name}
            </span>
            <span className="tabular-nums text-muted-foreground">
              {formatNumber(slice.value)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
