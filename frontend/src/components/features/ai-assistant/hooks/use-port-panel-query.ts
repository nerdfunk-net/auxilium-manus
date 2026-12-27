"use client";

import { useQuery } from "@tanstack/react-query";

import { ApiError, useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

import { parsePortPanelResponse, type PortPanelData } from "../utils/port-panel";
import { RESULT_HANDLE } from "../utils/result-handle";
import { shouldRetryCompare } from "./use-compare-result-query";

export const PORT_PANEL_EXPIRED_MESSAGE =
  "This drawing is no longer available: results are kept for a few hours. " +
  "Ask for the ports again.";

/** The panel of a port card, read once from the server's short-lived result store. */
export function usePortPanelQuery(handle: string) {
  const { apiCall } = useApi();

  return useQuery<PortPanelData, Error>({
    queryKey: queryKeys.ai.portPanel(handle),
    enabled: RESULT_HANDLE.test(handle),
    // The same rule as the comparison card: retry a transient failure once, never a 4xx.
    retry: shouldRetryCompare,
    staleTime: Infinity,
    gcTime: 10 * 60 * 1000,
    refetchOnWindowFocus: false,
    queryFn: async () => {
      try {
        const response = await apiCall<unknown>(`ai/results/${handle}/ports`, {
          method: "GET",
        });
        const data = parsePortPanelResponse(response);
        if (!data) {
          throw new Error("The port panel could not be read.");
        }
        return data;
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) {
          throw new ApiError(PORT_PANEL_EXPIRED_MESSAGE, 404);
        }
        throw error;
      }
    },
  });
}
