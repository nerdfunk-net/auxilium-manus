"use client";

import { Plus, Trash2 } from "lucide-react";
import { useCallback } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type {
  PersistedCanvasNode,
  WorkflowCanvasEdge,
} from "@/components/features/workflows/types/workflow-canvas";

import { PlaceholderField } from "../shared/placeholder-field";

export interface WebhookHeader {
  name: string;
  value: string;
}

interface HeadersEditorProps {
  headers: WebhookHeader[];
  onChange: (headers: WebhookHeader[]) => void;
  nodeId: string;
  workflowNodes: PersistedCanvasNode[];
  workflowEdges: WorkflowCanvasEdge[];
}

/** Add / edit / remove request headers; values accept `{path}` placeholders. */
export function HeadersEditor({
  headers,
  onChange,
  nodeId,
  workflowNodes,
  workflowEdges,
}: HeadersEditorProps) {
  const update = useCallback(
    (index: number, patch: Partial<WebhookHeader>) =>
      onChange(
        headers.map((header, i) =>
          i === index ? { ...header, ...patch } : header,
        ),
      ),
    [headers, onChange],
  );
  const remove = useCallback(
    (index: number) => onChange(headers.filter((_, i) => i !== index)),
    [headers, onChange],
  );
  const add = useCallback(
    () => onChange([...headers, { name: "", value: "" }]),
    [headers, onChange],
  );

  return (
    <div className="space-y-1.5">
      <span className="font-mono text-xs font-medium">headers</span>
      {headers.map((header, index) => (
        <div key={index} className="space-y-1 rounded-lg border bg-card p-2">
          <div className="flex items-center gap-1.5">
            <Input
              className="h-8 font-mono text-xs focus-visible:ring-step/40"
              placeholder="X-Device"
              aria-label={`Header ${index + 1} name`}
              value={header.name}
              onChange={(event) => update(index, { name: event.target.value })}
            />
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-8 shrink-0"
              title="Remove header"
              aria-label={`Remove header ${index + 1}`}
              onClick={() => remove(index)}
            >
              <Trash2 className="size-3.5" aria-hidden />
            </Button>
          </div>
          <PlaceholderField
            hideLabel
            optional
            configKey={`headers[${index}].value`}
            placeholder="{device.name}"
            value={header.value}
            onValueChange={(value) => update(index, { value })}
            nodeId={nodeId}
            workflowNodes={workflowNodes}
            workflowEdges={workflowEdges}
          />
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-7 w-full gap-1.5 text-xs"
        onClick={add}
      >
        <Plus className="size-3.5" aria-hidden />
        Add header
      </Button>
    </div>
  );
}
