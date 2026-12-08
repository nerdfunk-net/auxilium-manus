"use client";

import { useMemo } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { AskAtRunToggle } from "@/components/features/workflow-steps/shared/ask-at-run-toggle";
import { useGetNautobotDevicesFieldValuesQuery } from "@/hooks/queries/use-get-nautobot-devices-field-values-query";

import { NautobotListHint } from "./nautobot-list-hint";
import { askPatch } from "./set-default-attributes-config";
import type { ListFieldSpec } from "./types";
import { ValueChecklist } from "./value-checklist";

interface TagsSectionProps {
  sourceId: string;
  spec: ListFieldSpec;
  onChange: (spec: ListFieldSpec) => void;
}

export function TagsSection({ sourceId, spec, onChange }: TagsSectionProps) {
  const { data, isLoading, isError } = useGetNautobotDevicesFieldValuesQuery({
    sourceId,
    field: "tag",
  });
  const options = useMemo(() => data?.values.map((item) => item.value) ?? [], [data]);

  return (
    <section className="space-y-2 rounded-xl border border-border bg-card p-3 shadow-sm">
      <div className="flex items-center gap-2">
        <Checkbox
          aria-label="Enable tags"
          checked={spec.enabled}
          onCheckedChange={(checked) =>
            onChange(
              checked === true
                ? { ...spec, enabled: true }
                : { ...spec, enabled: false, ask: undefined },
            )
          }
        />
        <span className="font-mono text-xs font-medium">tags</span>
        <AskAtRunToggle
          field="tags"
          checked={spec.ask === true}
          onChange={(ask) => onChange({ ...spec, ...askPatch(ask) })}
        />
      </div>
      <NautobotListHint
        sourceId={sourceId}
        isLoading={isLoading}
        isError={isError}
        count={options.length}
        what="tags"
      />
      <ValueChecklist
        name="Tag"
        options={options}
        selected={spec.value}
        disabled={!spec.enabled}
        markUnknown={options.length > 0}
        onChange={(value) => onChange({ ...spec, value })}
      />
    </section>
  );
}
