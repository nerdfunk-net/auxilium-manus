"use client";

import { useCallback, useMemo, useState } from "react";

import { useWorkflowValidateMutation } from "@/hooks/queries/use-workflow-validate-mutation";

import type { PersistedCanvasNode, WorkflowCanvasEdge } from "../types/workflow-canvas";
import type { StaticAttributeDef } from "../types/workflow-persistence";
import type { WorkflowValidationResult } from "../types/workflow-validation";
import { mergeRunInputAttributes } from "../utils/run-input-attributes";

export interface NodeValidationSummary {
  errorCount: number;
  warningCount: number;
}

interface UseWorkflowValidationOptions {
  workflowId: number | null;
  allNodes: PersistedCanvasNode[];
  allEdges: WorkflowCanvasEdge[];
  staticAttributes?: StaticAttributeDef[];
}

const EMPTY_STATIC_ATTRIBUTES: StaticAttributeDef[] = [];

interface ValidationState {
  workflowId: number | null;
  result: WorkflowValidationResult;
}

export function useWorkflowValidation({
  workflowId,
  allNodes,
  allEdges,
  staticAttributes = EMPTY_STATIC_ATTRIBUTES,
}: UseWorkflowValidationOptions) {
  const [validationState, setValidationState] = useState<ValidationState | null>(null);
  const [isDialogOpen, setIsDialogOpen] = useState(false);
  const validateMutation = useWorkflowValidateMutation(workflowId);
  // useMutation returns a new object every render; only `mutate` is stable.
  const { mutate: validate, isPending: isValidating, error: validateError } = validateMutation;

  // A result recorded for a different (or no longer current) workflow says
  // nothing about the one now open — derived during render (not reset via an
  // effect) so it never lags a workflow switch by a frame.
  const result = validationState?.workflowId === workflowId ? validationState.result : null;

  const handleValidate = useCallback(() => {
    if (workflowId == null) return;
    validate(
      {
        canvasNodes: allNodes as unknown as Record<string, unknown>[],
        canvasEdges: allEdges as unknown as Record<string, unknown>[],
        staticAttributes: mergeRunInputAttributes(allNodes, staticAttributes),
      },
      {
        onSuccess: (data) => {
          setValidationState({ workflowId, result: data });
          setIsDialogOpen(true);
        },
      },
    );
  }, [workflowId, allNodes, allEdges, staticAttributes, validate]);

  // Shows findings that came from elsewhere (a run the server validation blocked).
  const showResult = useCallback(
    (blocked: WorkflowValidationResult) => {
      setValidationState({ workflowId, result: blocked });
      setIsDialogOpen(true);
    },
    [workflowId],
  );

  const validationByNodeId = useMemo(() => {
    const map: Record<string, NodeValidationSummary> = {};
    if (!result) return map;
    for (const finding of result.findings) {
      if (!finding.node_id) continue;
      const entry = map[finding.node_id] ?? { errorCount: 0, warningCount: 0 };
      if (finding.severity === "error") {
        entry.errorCount += 1;
      } else {
        entry.warningCount += 1;
      }
      map[finding.node_id] = entry;
    }
    return map;
  }, [result]);

  return useMemo(
    () => ({
      result,
      validationByNodeId,
      isValidating,
      validateError,
      isDialogOpen,
      setIsDialogOpen,
      handleValidate,
      showResult,
    }),
    [
      result,
      validationByNodeId,
      isValidating,
      validateError,
      isDialogOpen,
      handleValidate,
      showResult,
    ],
  );
}
