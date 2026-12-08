"use client";

import { useMemo, useState } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  answersFor,
  ASK_SCALAR_FIELDS,
  askedCustomFields,
  invalidAnswers,
  invalidAnswersMessage,
  type AskAttributesConfig,
  type AttributeAnswers,
} from "@/components/features/workflows/utils/ask-attributes";
import { useGetNautobotDevicesFieldValuesQuery } from "@/hooks/queries/use-get-nautobot-devices-field-values-query";
import { useInventoryCustomFieldsQuery } from "@/hooks/queries/use-inventory-custom-fields-query";

import { coerceCustomFields } from "./custom-field-coercion";
import { CustomFieldValue } from "./custom-field-value";
import { NautobotListHint } from "./nautobot-list-hint";
import type { CustomFieldValueType } from "./types";
import { ValueChecklist } from "./value-checklist";

interface AttributeAnswersFieldProps {
  config: AskAttributesConfig;
  value: unknown;
  /** The typed answers, or an "invalid" marker that must block the submit. */
  onChange: (value: unknown) => void;
}

function TagsAnswer({
  sourceId,
  selected,
  onChange,
}: {
  sourceId: string;
  selected: string[];
  onChange: (tags: string[]) => void;
}) {
  const { data, isLoading, isError } = useGetNautobotDevicesFieldValuesQuery({
    sourceId,
    field: "tag",
  });
  const options = useMemo(() => data?.values.map((item) => item.value) ?? [], [data]);
  return (
    <div className="space-y-1">
      <Label className="text-[11px] text-muted-foreground">Tags</Label>
      <NautobotListHint
        sourceId={sourceId}
        isLoading={isLoading}
        isError={isError}
        count={options.length}
        what="tags"
      />
      <ValueChecklist
        name="Tag"
        options={options}
        selected={selected}
        disabled={false}
        markUnknown={options.length > 0}
        onChange={onChange}
      />
    </div>
  );
}

function TextAnswer({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="space-y-1">
      <Label className="text-[11px] text-muted-foreground">{label}</Label>
      <Input
        aria-label={`Answer for ${label}`}
        className="h-8 text-xs"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}

/** The questions of one Set Default Attributes step, pre-filled with its saved values. */
export function AttributeAnswersField({ config, value, onChange }: AttributeAnswersFieldProps) {
  const { sourceId, attributes } = config;
  // Text being typed (a half-written number or JSON) stays here; the parent gets typed values.
  const [draft, setDraft] = useState<AttributeAnswers>(() => answersFor(config, value));
  const [problem, setProblem] = useState(() => invalidAnswersMessage(value));
  const customFields = useInventoryCustomFieldsQuery({ sourceId, enabled: true });
  const loaded = customFields.data !== undefined;
  const fields = useMemo(() => customFields.data?.custom_fields ?? [], [customFields.data]);

  const report = (next: AttributeAnswers) => {
    setDraft(next);
    const specs = Object.fromEntries(
      Object.entries(next.custom_fields ?? {}).map(([name, fieldValue]) => [
        name,
        { enabled: true, value: fieldValue as CustomFieldValueType },
      ]),
    );
    const typed = coerceCustomFields(specs, fields, attributes.custom_fields);
    const message = typed.errors.join(" ");
    setProblem(message || null);
    if (message) {
      onChange(invalidAnswers(message, next));
      return;
    }
    if (!next.custom_fields) {
      onChange(next);
      return;
    }
    const custom_fields = Object.fromEntries(
      Object.entries(typed.fields).map(([name, spec]) => [name, spec.value]),
    );
    onChange({ ...next, custom_fields });
  };

  const text = (key: string) => String(draft[key] ?? "");
  const deviceType = draft.device_type;

  return (
    <div className="space-y-2.5 rounded-lg border border-border bg-muted p-2.5">
      {ASK_SCALAR_FIELDS.filter(([key]) => attributes[key].ask).map(([key, label]) => (
        <TextAnswer
          key={key}
          label={label}
          value={text(key)}
          onChange={(next) => report({ ...draft, [key]: next })}
        />
      ))}
      {deviceType ? (
        <div className="grid gap-2 sm:grid-cols-2">
          <TextAnswer
            label="Device type model"
            value={deviceType.model}
            onChange={(model) => report({ ...draft, device_type: { ...deviceType, model } })}
          />
          <TextAnswer
            label="Manufacturer"
            value={deviceType.manufacturer.name ?? ""}
            onChange={(name) =>
              report({
                ...draft,
                device_type: { ...deviceType, manufacturer: name ? { name } : {} },
              })
            }
          />
        </div>
      ) : null}
      {draft.tags ? (
        <TagsAnswer
          sourceId={sourceId}
          selected={draft.tags}
          onChange={(tags) => report({ ...draft, tags })}
        />
      ) : null}
      {askedCustomFields(attributes).map(([name]) => {
        const field = fields.find((item) => item.name === name);
        return (
          <div className="space-y-1" key={name}>
            <Label className="text-[11px] text-muted-foreground">{field?.label || name}</Label>
            <CustomFieldValue
              sourceId={sourceId}
              name={name}
              type={field?.type ?? ""}
              value={(draft.custom_fields?.[name] ?? "") as CustomFieldValueType}
              // Without the field's type a typed value could not be checked.
              disabled={!loaded}
              onChange={(next) =>
                report({ ...draft, custom_fields: { ...draft.custom_fields, [name]: next } })
              }
            />
          </div>
        );
      })}
      {draft.custom_fields ? (
        <NautobotListHint
          sourceId={sourceId}
          isLoading={customFields.isLoading}
          isError={customFields.isError}
          count={fields.length}
          what="custom fields"
        />
      ) : null}
      {problem ? (
        <p className="text-xs text-destructive" role="alert">
          {problem}
        </p>
      ) : null}
    </div>
  );
}
