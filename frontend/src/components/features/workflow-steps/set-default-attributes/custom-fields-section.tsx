"use client";

import { Trash2 } from "lucide-react";
import { useMemo } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { AskAtRunToggle } from "@/components/features/workflow-steps/shared/ask-at-run-toggle";
import { useInventoryCustomFieldsQuery } from "@/hooks/queries/use-inventory-custom-fields-query";

import { CustomFieldValue } from "./custom-field-value";
import { NautobotListHint } from "./nautobot-list-hint";
import { askPatch } from "./set-default-attributes-config";
import type { CustomFieldSpec } from "./types";

interface CustomFieldsSectionProps {
  sourceId: string;
  values: Record<string, CustomFieldSpec>;
  /** `null` removes the saved entry. */
  onChange: (name: string, spec: CustomFieldSpec | null) => void;
}

const UNTICKED: CustomFieldSpec = { enabled: false, value: "" };

export function CustomFieldsSection({ sourceId, values, onChange }: CustomFieldsSectionProps) {
  const { data, isLoading, isError } = useInventoryCustomFieldsQuery({
    sourceId,
    enabled: true,
  });
  // Only a successful read says which fields exist; until then saved values are read-only.
  const loaded = data !== undefined;
  const fields = useMemo(() => data?.custom_fields ?? [], [data]);
  const rows = useMemo(() => {
    const known = new Set(fields.map((field) => field.name));
    const saved = Object.keys(values)
      .filter((name) => !known.has(name))
      .map((name) => ({ name, label: name, type: "" }));
    return [...fields, ...saved];
  }, [fields, values]);

  return (
    <section className="space-y-3 rounded-xl border border-border bg-card p-3 shadow-sm">
      <span className="font-mono text-xs font-medium">custom_fields</span>
      <NautobotListHint
        sourceId={sourceId}
        isLoading={isLoading}
        isError={isError}
        count={fields.length}
        what="custom fields"
      />
      {rows.map(({ name, label, type }) => {
        const spec = values[name] ?? UNTICKED;
        const isGone = loaded && type === "";
        return (
          <div className="space-y-1.5 rounded-lg border border-border bg-muted p-2.5" key={name}>
            <div className="flex items-center gap-2">
              <Checkbox
                aria-label={`Enable custom field ${name}`}
                checked={spec.enabled}
                disabled={!loaded}
                onCheckedChange={(checked) =>
                  onChange(
                    name,
                    checked === true
                      ? { ...spec, enabled: true }
                      : { ...spec, enabled: false, ask: undefined },
                  )
                }
              />
              <span className="text-xs font-medium">{label}</span>
              <span className="font-mono text-[10px] text-muted-foreground">{name}</span>
              {isGone ? (
                <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
                  not in Nautobot
                </Badge>
              ) : null}
              <AskAtRunToggle
                field={name}
                checked={spec.ask === true}
                disabled={!loaded}
                onChange={(ask) => onChange(name, { ...spec, ...askPatch(ask) })}
              />
              {isGone ? (
                <Button
                  aria-label={`Remove custom field ${name}`}
                  className="h-6 px-2 text-destructive hover:text-destructive"
                  size="sm"
                  type="button"
                  variant="ghost"
                  onClick={() => onChange(name, null)}
                >
                  <Trash2 className="size-3.5" />
                </Button>
              ) : null}
            </div>
            <CustomFieldValue
              sourceId={sourceId}
              name={name}
              type={type}
              value={spec.value}
              disabled={!loaded || !spec.enabled}
              onChange={(value) => onChange(name, { ...spec, value })}
            />
          </div>
        );
      })}
    </section>
  );
}
