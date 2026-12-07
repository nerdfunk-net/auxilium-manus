"use client";

import { useQuery } from "@tanstack/react-query";

import type { TtpTemplateListResponse } from "@/components/features/settings/types/settings-api";
import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

/** The template file names in the `ttp/` folder of the templates repository. */
export function useTtpTemplatesQuery() {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.sourcesTtp.templates(),
    queryFn: async () =>
      apiCall<TtpTemplateListResponse>("sources/ttp/templates/list", { method: "GET" }),
    staleTime: 0, // a Sync on the Git page changes the list
  });
}
