import { useState } from "react";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useTtpTemplatesQuery } from "@/hooks/queries/use-ttp-templates-query";

import { FieldHeader } from "./field-header";
import { SourceRow } from "./source-row";
import { TTP_SOURCE_ID_KEY, TTP_TEMPLATE_KEY } from "./ttp-source-config";
import { TtpSourceSelectDialog } from "./ttp-source-select-dialog";

interface TtpFieldsProps {
  sourceId: string;
  template: string;
  onPatch: (patch: Record<string, unknown>) => void;
}

const NO_TEMPLATES: string[] = [];

/** The TTP source and template of a step whose parser is "ttp". */
export function TtpFields({ sourceId, template, onPatch }: TtpFieldsProps) {
  const [dialogOpen, setDialogOpen] = useState(false);
  const { data, isLoading, isError } = useTtpTemplatesQuery();
  const templates = data?.templates ?? NO_TEMPLATES;
  // A saved name that is no longer in the repository stays visible instead of vanishing.
  const missing = Boolean(template) && !isLoading && !templates.includes(template);
  const options = missing ? [template, ...templates] : templates;
  const problem = isError ? "The template list could not be loaded." : data?.problem;

  return (
    <div className="space-y-2">
      <SourceRow
        label={TTP_SOURCE_ID_KEY}
        badge="ttp"
        sourceId={sourceId}
        onOpen={() => setDialogOpen(true)}
      />
      <TtpSourceSelectDialog
        open={dialogOpen}
        selectedSourceId={sourceId}
        onClose={() => setDialogOpen(false)}
        onSave={(next) => onPatch({ [TTP_SOURCE_ID_KEY]: next })}
      />

      <div className="space-y-1.5">
        <FieldHeader name={TTP_TEMPLATE_KEY} type="string" />
        <Select
          value={template}
          onValueChange={(value) => onPatch({ [TTP_TEMPLATE_KEY]: value })}
        >
          <SelectTrigger className="h-8 text-xs" aria-label="TTP template">
            <SelectValue placeholder={isLoading ? "Loading…" : "Choose a template"} />
          </SelectTrigger>
          <SelectContent>
            {options.map((name) => (
              <SelectItem key={name} value={name}>
                {name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <p className="text-[11px] text-muted-foreground">
          Applied to the output of every command of this step. Files come from the{" "}
          <span className="font-mono">ttp/</span> folder of your Templates repository.
        </p>
        {problem ? <p className="text-[11px] text-destructive">{problem}</p> : null}
        {missing && !problem ? (
          <p className="text-[11px] text-destructive">
            This template is not in the repository. Press Sync on Git Repositories.
          </p>
        ) : null}
      </div>
    </div>
  );
}
