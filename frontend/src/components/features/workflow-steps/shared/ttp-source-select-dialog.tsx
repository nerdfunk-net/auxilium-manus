"use client";

import { useTtpSourcesQuery } from "@/hooks/queries/use-ttp-sources-query";

import { SourceSelectDialog } from "./source-select-dialog";

interface TtpSourceSelectDialogProps {
  open: boolean;
  selectedSourceId: string;
  onClose: () => void;
  onSave: (sourceId: string) => void;
}

const DESCRIPTION =
  "A configured TTP shim source is required. Choose which saved source (from Settings → Sources) this step should use. Only the source ID is stored on the step; the shim URL and token are resolved from settings at runtime.";

export function TtpSourceSelectDialog(props: TtpSourceSelectDialogProps) {
  const { data, isLoading } = useTtpSourcesQuery();
  const sources = (data?.sources ?? []).map((source) => ({
    id: source.source_id,
    detail: source.url,
  }));

  return (
    <SourceSelectDialog
      {...props}
      title="TTP source"
      description={DESCRIPTION}
      sourceLabel="TTP"
      idPrefix="ttp"
      sources={sources}
      isLoading={isLoading}
    />
  );
}
