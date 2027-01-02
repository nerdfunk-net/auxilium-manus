"use client";

import { Button } from "@/components/ui/button";

import { useMapFunctions } from "../hooks/use-map-functions";
import { useTopologyMapStore } from "../stores/topology-map-store";
import { UNKNOWN_FUNCTION } from "../types/device-functions";
import type { Diagram } from "../types/topology-map";
import { applyTemplate, type Template, TEMPLATES } from "../utils/templates";
import { TemplatePreview } from "./template-preview";

interface TemplatePaneProps {
  category: string;
  diagram: Diagram;
  /** Rules that were edited and not saved: the map would be arranged by the old ones. */
  unsaved: boolean;
  onApplied: () => void;
}

/** "2 Core, 1 Unknown": what the rules found, to see whether they are right. */
function summary(functions: Record<string, string>): string {
  const counts = new Map<string, number>();
  for (const name of Object.values(functions)) {
    counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  return [...counts].map(([name, count]) => `${count} ${name}`).join(", ");
}

/** The function `template` cannot do without and no device has. */
const lacking = (template: Template, functions: Record<string, string>) =>
  template.arrangement === "blocks" &&
  !Object.values(functions).includes(template.needs)
    ? template.needs
    : null;

/** The layout templates of one category. */
export function TemplatePane({
  category,
  diagram,
  unsaved,
  onApplied,
}: TemplatePaneProps) {
  const templates = TEMPLATES.filter((t) =>
    t.categories.some((c) => c === category),
  );
  const { data, error, isFetching } = useMapFunctions(diagram);
  const overrides = useTopologyMapStore((state) => state.deviceFunctions);
  const arranged = useTopologyMapStore((state) => state.positions !== null);
  const applyLayout = useTopologyMapStore((state) => state.applyLayout);
  const resetLayout = useTopologyMapStore((state) => state.resetLayout);

  // Without the rules, what the user set by hand is still enough to arrange by.
  const byHand =
    error && diagram.nodes.some((n) => overrides[n.name.toLowerCase()])
      ? Object.fromEntries(
          diagram.nodes.map((n) => [
            n.name,
            overrides[n.name.toLowerCase()] ?? UNKNOWN_FUNCTION,
          ]),
        )
      : null;
  // A refresh may bring other answers, right after the rules were saved for one.
  const functions = unsaved || isFetching ? null : (data?.functions ?? byHand);

  const apply = (template: Template) => {
    if (!functions) return;
    const arranged = applyTemplate(template, diagram, functions);
    applyLayout(arranged.positions, arranged.layout, arranged.annotations);
    onApplied();
  };

  return (
    <div className="flex min-h-0 flex-col">
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-5">
        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {error.message}
          </p>
        ) : null}
        {unsaved ? (
          <p role="alert" className="text-sm text-destructive">
            The device functions have unsaved changes. Save them under Settings,
            or close this window to discard them.
          </p>
        ) : null}
        {byHand && !data ? (
          <p className="text-sm text-muted-foreground">
            Applying uses only the functions set by hand.
          </p>
        ) : null}
        {data?.warnings.map((warning) => (
          <p key={warning} className="text-sm text-destructive">
            {warning}
          </p>
        ))}
        {templates.length === 0 ? (
          <p className="text-sm text-muted-foreground">No layouts yet.</p>
        ) : (
          <>
            <p className="text-xs text-muted-foreground">
              {data
                ? `On this map: ${summary(data.functions)}.`
                : error
                  ? null
                  : "Reading the device functions…"}
            </p>
            <ul className="grid grid-cols-2 gap-3">
              {templates.map((template) => {
                const missing = functions ? lacking(template, functions) : null;
                return (
                  <li
                    key={template.id}
                    className="space-y-2 rounded-lg border p-3"
                  >
                    <TemplatePreview template={template} />
                    <h3 className="text-sm font-semibold">{template.name}</h3>
                    <p className="text-xs text-muted-foreground">
                      {template.description}
                    </p>
                    {missing ? (
                      <p className="text-xs text-destructive">
                        No device has the function {missing}.
                      </p>
                    ) : null}
                    <Button
                      aria-label={`Apply ${template.name}`}
                      disabled={!functions || missing !== null}
                      onClick={() => apply(template)}
                      size="sm"
                    >
                      Apply
                    </Button>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </div>
      {arranged ? (
        <div className="flex shrink-0 justify-end border-t px-5 py-3">
          <Button
            variant="outline"
            onClick={() => {
              resetLayout();
              onApplied();
            }}
          >
            Back to automatic layout
          </Button>
        </div>
      ) : null}
    </div>
  );
}
