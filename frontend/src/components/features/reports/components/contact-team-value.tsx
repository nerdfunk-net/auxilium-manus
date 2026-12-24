"use client";

import { Combobox } from "@/components/ui/combobox";
import {
  useGetNautobotDevicesFieldValuesQuery,
  type FieldValueOption,
} from "@/hooks/queries/use-get-nautobot-devices-field-values-query";
import { useNautobotConfiguredSourcesQuery } from "@/hooks/queries/use-nautobot-configured-sources-query";

import { CONTACT_TEAM_FIELD } from "../../inventory/utils/field-operators";

interface ContactTeamValueProps {
  value: string;
  onChange: (value: string) => void;
  ariaLabel: string;
}

const EMPTY_OPTIONS: FieldValueOption[] = [];

/** Picks a contact or team of Nautobot, offering the same values as the inventory builder. */
export function ContactTeamValue({
  value,
  onChange,
  ariaLabel,
}: ContactTeamValueProps) {
  const sources = useNautobotConfiguredSourcesQuery();
  // The report source reads the first usable Nautobot source; offer the names of that one.
  const sourceId =
    sources.data?.find((s) => s.token_configured)?.source_id ?? "";
  const names = useGetNautobotDevicesFieldValuesQuery({
    sourceId,
    field: CONTACT_TEAM_FIELD,
  });
  const failed = sources.isError || names.isError;

  return (
    <div className="min-w-0 flex-1">
      <Combobox
        inline
        className="h-8 text-xs"
        aria-label={ariaLabel}
        value={value}
        onValueChange={onChange}
        options={
          (names.data?.values as FieldValueOption[] | undefined) ??
          EMPTY_OPTIONS
        }
        disabled={sources.isLoading || names.isLoading}
        placeholder="Choose contact or team..."
        searchPlaceholder="Search contacts and teams..."
        emptyText={
          failed ? "Contacts and teams could not be loaded." : "No results."
        }
      />
    </div>
  );
}
