"use client";

import { Search } from "lucide-react";
import { useCallback, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  useUpdateAttributeTimestampProbeMutation,
  type UpdateAttributeTimestampProbeResult,
} from "@/hooks/queries/use-update-attribute-mutations";

import { CheckboxField } from "../shared/checkbox-field";
import type { AttributeUpdate, OnUnparseable } from "./update-attribute-config";

const OUTPUT_PRESETS: ReadonlyArray<{ value: string; label: string }> = [
  { value: "%Y-%m-%d", label: "Nautobot date (2026-12-21)" },
  {
    value: "%Y-%m-%dT%H:%M:%S",
    label: "ISO date and time (2026-12-21T15:39:00)",
  },
  { value: "%d.%m.%Y", label: "German date (21.12.2026)" },
];

function FieldLabel({ name, type }: { name: string; type: string }) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="font-mono text-xs font-medium">{name}</span>
      <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
        {type}
      </Badge>
    </div>
  );
}

interface PreviewOutcome {
  /** The request the outcome answers; an outcome of an older request is never shown. */
  signature: string;
  result: UpdateAttributeTimestampProbeResult | null;
  error: string | null;
}

function TimestampPreview({ value }: { value: AttributeUpdate }) {
  const [sample, setSample] = useState("21-Dec-2026");
  const [outcome, setOutcome] = useState<PreviewOutcome | null>(null);
  const { mutateAsync: probe, isPending } =
    useUpdateAttributeTimestampProbeMutation();

  // Every input of the preview in one key: change the sample or any option and the shown outcome
  // no longer matches, so it disappears instead of describing a value that is no longer configured.
  const signature = useMemo(
    () =>
      JSON.stringify([
        sample,
        value.output_format,
        value.dayfirst,
        value.yearfirst,
        value.input_formats,
      ]),
    [
      sample,
      value.output_format,
      value.dayfirst,
      value.yearfirst,
      value.input_formats,
    ],
  );

  const handlePreview = useCallback(async () => {
    try {
      const result = await probe({
        sample_text: sample,
        output_format: value.output_format,
        dayfirst: value.dayfirst,
        yearfirst: value.yearfirst,
        input_formats: value.input_formats,
      });
      setOutcome({ signature, result, error: null });
    } catch (probeError) {
      setOutcome({
        signature,
        result: null,
        error:
          probeError instanceof Error ? probeError.message : "Preview failed.",
      });
    }
  }, [
    probe,
    sample,
    signature,
    value.dayfirst,
    value.input_formats,
    value.output_format,
    value.yearfirst,
  ]);

  const current = outcome?.signature === signature ? outcome : null;

  return (
    <div className="space-y-1.5 rounded-lg border p-3">
      <FieldLabel name="preview" type="try a value" />
      <div className="flex items-center gap-1.5">
        <Input
          value={sample}
          onChange={(event) => setSample(event.target.value)}
          placeholder="21-Dec-2026 or now() + 30d"
          maxLength={64}
          className="h-8 font-mono text-xs"
          aria-label="Sample timestamp"
        />
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="h-8 shrink-0"
          onClick={handlePreview}
          disabled={isPending || !sample.trim()}
        >
          Preview
        </Button>
      </div>
      {current?.error ? (
        <p className="text-[11px] text-destructive">{current.error}</p>
      ) : null}
      {current?.result ? (
        <p className="font-mono text-[11px]">
          {current.result.parsed
            ? `${current.result.source_text} → ${current.result.destination_value}`
            : "Not a timestamp: this value would be skipped or fail the device."}
        </p>
      ) : null}
    </div>
  );
}

export interface TimestampFieldsProps {
  value: AttributeUpdate;
  onChange: (value: AttributeUpdate) => void;
  fieldId: string;
  onBrowseSource?: () => void;
}

/** Fields of mode "timestamp": parse a date of unknown format, write it in the chosen one. */
export function TimestampFields({
  value,
  onChange,
  fieldId,
  onBrowseSource,
}: TimestampFieldsProps) {
  // The textarea keeps its own text so a trailing newline survives while the list is filtered.
  const [inputFormatsText, setInputFormatsText] = useState(() =>
    value.input_formats.join("\n"),
  );

  const handleInputFormats = useCallback(
    (text: string) => {
      setInputFormatsText(text);
      onChange({
        ...value,
        input_formats: text
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean),
      });
    },
    [onChange, value],
  );

  return (
    <>
      <div className="space-y-1.5">
        <FieldLabel name="source_path" type="string" />
        <div className="flex items-center gap-1.5">
          <Input
            value={value.source_path}
            onChange={(event) =>
              onChange({ ...value, source_path: event.target.value })
            }
            placeholder="csv.warranty_end"
            className="h-8 font-mono text-xs"
          />
          {onBrowseSource ? (
            <Button
              type="button"
              variant="outline"
              size="icon"
              className="size-8 shrink-0"
              onClick={onBrowseSource}
              title="Browse attributes"
              aria-label="Browse attributes"
            >
              <Search className="size-3.5" />
            </Button>
          ) : null}
        </div>
        <p className="text-[11px] leading-4 text-muted-foreground">
          The attribute holding the date, in any common format (21-Dec-2026,
          2026/12/21 15:39, 21.12.2026). Month names must be English. The update
          is skipped for a device when the attribute is missing. Enter{" "}
          <span className="font-mono">now()</span> to write the current date or
          time (UTC) instead of reading an attribute, with an offset if you
          like: <span className="font-mono">now() + 30d</span>,{" "}
          <span className="font-mono">now() - 1w</span>,{" "}
          <span className="font-mono">now() + 1y - 2d</span> (units s, min, h,
          d, w, mo, y).
        </p>
      </div>

      <div className="space-y-1.5">
        <FieldLabel name="output_format" type="string" />
        <div className="flex items-center gap-1.5">
          <Input
            value={value.output_format}
            onChange={(event) =>
              onChange({ ...value, output_format: event.target.value })
            }
            placeholder="%Y-%m-%d"
            className="h-8 font-mono text-xs"
          />
          <Select
            value=""
            onValueChange={(preset) =>
              onChange({ ...value, output_format: preset })
            }
          >
            <SelectTrigger
              className="h-8 w-32 shrink-0 text-xs"
              aria-label="Output format preset"
            >
              <SelectValue placeholder="Preset" />
            </SelectTrigger>
            <SelectContent>
              {OUTPUT_PRESETS.map((preset) => (
                <SelectItem key={preset.value} value={preset.value}>
                  {preset.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <p className="text-[11px] leading-4 text-muted-foreground">
          A strftime format: <span className="font-mono">%Y</span> year,{" "}
          <span className="font-mono">%m</span> month,{" "}
          <span className="font-mono">%d</span> day,{" "}
          <span className="font-mono">%H:%M:%S</span> time. Nautobot date fields
          want <span className="font-mono">%Y-%m-%d</span>. No timezone is
          converted.
        </p>
      </div>

      <div className="space-y-2 rounded-lg border p-3">
        <FieldLabel name="parsing" type="options" />
        <CheckboxField
          id={`dayfirst-${fieldId}`}
          label="dayfirst"
          checked={value.dayfirst}
          onCheckedChange={(checked) =>
            onChange({ ...value, dayfirst: checked })
          }
          description="Read 03/04/2026 as 3 April. Off reads it as March 4."
        />
        <CheckboxField
          id={`yearfirst-${fieldId}`}
          label="yearfirst"
          checked={value.yearfirst}
          onCheckedChange={(checked) =>
            onChange({ ...value, yearfirst: checked })
          }
          description="Read a leading two-digit number as the year (26-12-21)."
        />
      </div>

      <div className="space-y-1.5">
        <FieldLabel name="input_formats" type="list" />
        <Textarea
          value={inputFormatsText}
          onChange={(event) => handleInputFormats(event.target.value)}
          placeholder={"%m/%d/%Y\n%d %b, %Y"}
          className="min-h-16 font-mono text-xs"
          aria-label="Input formats"
        />
        <p className="text-[11px] leading-4 text-muted-foreground">
          Optional, one strptime format per line. They are tried first, in
          order; anything they do not match is parsed by guessing.
        </p>
      </div>

      <div className="space-y-1.5">
        <FieldLabel name="on_unparseable" type="string" />
        <Select
          value={value.on_unparseable}
          onValueChange={(next) =>
            onChange({ ...value, on_unparseable: next as OnUnparseable })
          }
        >
          <SelectTrigger className="h-8 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="skip">
              Skip: leave the destination unchanged
            </SelectItem>
            <SelectItem value="fail">
              Fail the device (failure output)
            </SelectItem>
          </SelectContent>
        </Select>
      </div>

      <TimestampPreview value={value} />
    </>
  );
}
