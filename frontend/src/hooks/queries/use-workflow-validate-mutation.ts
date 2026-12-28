"use client";

import { useMutation } from "@tanstack/react-query";

import type { StaticAttributeDef } from "@/components/features/workflows/types/workflow-persistence";
import type { WorkflowValidationResult } from "@/components/features/workflows/types/workflow-validation";
import { useApi } from "@/hooks/use-api";

interface ValidateDraft {
  canvasNodes: Record<string, unknown>[];
  canvasEdges: Record<string, unknown>[];
  staticAttributes: StaticAttributeDef[];
}

export function useWorkflowValidateMutation(workflowId: number | null) {
  const { apiCall } = useApi();

  return useMutation({
    mutationFn: ({ canvasNodes, canvasEdges, staticAttributes }: ValidateDraft) =>
      apiCall<WorkflowValidationResult>(`workflows/${workflowId}/validate`, {
        method: "POST",
        body: JSON.stringify({
          canvas_nodes: canvasNodes,
          canvas_edges: canvasEdges,
          static_attributes: staticAttributes,
        }),
      }),
  });
}
