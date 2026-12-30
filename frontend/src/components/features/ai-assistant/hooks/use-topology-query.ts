"use client";

import { useQuery } from "@tanstack/react-query";

import { ApiError, useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

import { RESULT_HANDLE } from "../utils/result-handle";
import { parseTopologyResponse, type TopologyData } from "../utils/topology";
import { shouldRetryCompare } from "./use-compare-result-query";

export const TOPOLOGY_EXPIRED_MESSAGE =
  "This diagram is no longer available: results are kept for a few hours. " +
  "Ask for the topology again.";

/** The diagram of a topology card, read once from the server's short-lived result store. */
export function useTopologyQuery(handle: string) {
  const { apiCall } = useApi();

  return useQuery<TopologyData, Error>({
    queryKey: queryKeys.ai.topology(handle),
    enabled: RESULT_HANDLE.test(handle),
    retry: shouldRetryCompare,
    staleTime: Infinity,
    gcTime: 10 * 60 * 1000,
    refetchOnWindowFocus: false,
    queryFn: async () => {
      try {
        const response = await apiCall<unknown>(
          `ai/results/${handle}/topology`,
          { method: "GET" },
        );
        const data = parseTopologyResponse(response);
        if (!data) {
          throw new Error("The diagram could not be read.");
        }
        return data;
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          throw new ApiError(TOPOLOGY_EXPIRED_MESSAGE, 404);
        }
        throw error;
      }
    },
  });
}
