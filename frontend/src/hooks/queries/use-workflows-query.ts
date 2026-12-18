"use client";

import { useQuery } from "@tanstack/react-query";

import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";
import type { WorkflowListResponse } from "@/components/features/workflows/types/workflow-persistence";

interface UseWorkflowsQueryOptions {
  enabled?: boolean;
}

export function useWorkflowsQuery(options: UseWorkflowsQueryOptions = {}) {
  const { enabled = true } = options;
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.workflows.list(),
    queryFn: () => apiCall<WorkflowListResponse>("workflows"),
    enabled,
    staleTime: 30 * 1000,
  });
}
