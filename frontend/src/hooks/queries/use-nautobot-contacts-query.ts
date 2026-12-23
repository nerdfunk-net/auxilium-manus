import { useQuery } from "@tanstack/react-query";

import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";

export interface NautobotNamedObject {
  id: string;
  name: string;
}

export interface NautobotContacts {
  contacts: NautobotNamedObject[];
  teams: NautobotNamedObject[];
}

export function useNautobotContactsQuery(sourceId: string) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.sourcesNautobot.contacts(sourceId),
    queryFn: async () => {
      const params = new URLSearchParams({ source_id: sourceId });
      return apiCall<NautobotContacts>(
        `sources/nautobot/contacts?${params.toString()}`,
        {
          method: "GET",
        },
      );
    },
    enabled: Boolean(sourceId),
    staleTime: 5 * 60 * 1000,
  });
}

/** The roles Nautobot offers for contact associations. */
export function useNautobotContactRolesQuery(sourceId: string) {
  const { apiCall } = useApi();

  return useQuery({
    queryKey: queryKeys.sourcesNautobot.contactRoles(sourceId),
    queryFn: async () => {
      const params = new URLSearchParams({ source_id: sourceId });
      const response = await apiCall<{ roles: NautobotNamedObject[] }>(
        `sources/nautobot/contact-roles?${params.toString()}`,
        { method: "GET" },
      );
      return response.roles;
    },
    enabled: Boolean(sourceId),
    staleTime: 5 * 60 * 1000,
  });
}
