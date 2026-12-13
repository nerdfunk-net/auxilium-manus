"use client";

import { Check, Loader2, Settings2 } from "lucide-react";
import { useMemo, useState } from "react";

import type { WidgetComponentProps } from "@/components/features/dashboard/types/dashboard";
import type { DashboardDeviceDataResponse } from "@/components/features/dashboard/types/dashboard-api";
import { DeviceDataConfig } from "@/components/features/dashboard/widgets/device-data-config";
import { DeviceDataDonut } from "@/components/features/dashboard/widgets/device-data-donut";
import {
  describeResult,
  formatNumber,
  parseDeviceDataSettings,
} from "@/components/features/dashboard/widgets/device-data-utils";
import { Button } from "@/components/ui/button";
import { useDashboardDeviceDataQuery } from "@/hooks/queries/use-dashboard-device-data-query";

function BigText({ text }: { text: string }) {
  return (
    <p
      className="max-w-full truncate text-center text-4xl font-semibold tabular-nums"
      title={text}
    >
      {text}
    </p>
  );
}

function Note({ children }: { children: string }) {
  return <p className="text-sm text-muted-foreground">{children}</p>;
}

function ValueBody({ data }: { data: DashboardDeviceDataResponse }) {
  if (data.device_name === null) {
    return <Note>No device with this name stored under this key.</Note>;
  }
  if (data.value === null) {
    return (
      <Note>{`${data.device_name} has no single value at this attribute path.`}</Note>
    );
  }
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-1">
      <BigText text={data.value} />
      <p className="text-xs text-muted-foreground">
        {data.device_name}
        {data.updated_at
          ? ` · ${new Date(data.updated_at).toLocaleString()}`
          : ""}
      </p>
    </div>
  );
}

function ResultBody({ data }: { data: DashboardDeviceDataResponse }) {
  if (data.total_records === 0) {
    return <Note>No stored data under this key.</Note>;
  }
  if (data.mode === "value") {
    return <ValueBody data={data} />;
  }
  if (data.mode === "count_by_value" && data.matched === null) {
    return data.groups.length === 0 ? (
      <Note>No device has a single value at this attribute path.</Note>
    ) : (
      <DeviceDataDonut groups={data.groups} />
    );
  }
  if (data.number === null) {
    return <Note>No numeric values to calculate.</Note>;
  }
  return (
    <div className="flex flex-1 items-center justify-center">
      <BigText text={formatNumber(data.number)} />
    </div>
  );
}

export function DeviceDataWidget({
  settings,
  onSettingsChange,
}: WidgetComponentProps) {
  const params = useMemo(() => parseDeviceDataSettings(settings), [settings]);
  const configured = params.storageKey !== "";
  // The form stays open until the user closes it: picking the first key must not replace it with a
  // result before the path and mode are set. Closing is only offered once a key exists.
  const [editing, setEditing] = useState(!configured);
  const { data, isLoading, error } = useDashboardDeviceDataQuery(
    params,
    !editing,
  );

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex shrink-0 items-center justify-between gap-2">
        <p className="min-w-0 truncate text-xs text-muted-foreground">
          {configured ? params.storageKey : "Not configured"}
        </p>
        {configured ? (
          <Button
            aria-label={editing ? "Done" : "Open settings"}
            className="size-7"
            onClick={() => setEditing((open) => !open)}
            size="icon"
            variant="ghost"
          >
            {editing ? (
              <Check className="size-4" />
            ) : (
              <Settings2 className="size-4" />
            )}
          </Button>
        ) : null}
      </div>

      {editing ? (
        <div className="min-h-0 flex-1 overflow-y-auto">
          <DeviceDataConfig
            onChange={(patch) => onSettingsChange?.(patch)}
            params={params}
          />
        </div>
      ) : isLoading ? (
        <div className="flex flex-1 items-center justify-center text-muted-foreground">
          <Loader2 className="size-5 animate-spin" />
        </div>
      ) : error ? (
        <p className="text-sm text-destructive">
          Failed to load stored data: {error.message}
        </p>
      ) : data ? (
        <>
          <div className="flex min-h-0 flex-1 flex-col">
            <ResultBody data={data} />
          </div>
          <p className="shrink-0 text-xs text-muted-foreground">
            {describeResult(params, data)}
          </p>
        </>
      ) : null}
    </div>
  );
}
