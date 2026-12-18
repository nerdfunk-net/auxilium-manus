"use client";

import { useCallback, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import {
  createReplaceRule,
  type ContentReplaceRule,
  type RegexFlags,
  isKnownReplacementMode,
  selectSourceStep,
  type ReplacementMode,
} from "./update-content-config";
import { CheckboxField } from "../shared/checkbox-field";
import type { UpstreamSourceStep } from "../shared/upstream-source-steps";

const NO_SOURCE_STEPS: UpstreamSourceStep[] = [];

const REPLACEMENT_MODE_OPTIONS: { value: ReplacementMode; label: string }[] = [
  { value: "text", label: "Text / regex template" },
  {
    value: "rendered_template",
    label: "Rendered template (Render Jinja Template step)",
  },
];

function RenderedTemplateFields({
  value,
  sourceSteps,
  onChange,
}: {
  value: ContentReplaceRule;
  sourceSteps: UpstreamSourceStep[];
  onChange: (value: ContentReplaceRule) => void;
}) {
  const selected = sourceSteps.find((step) => step.nodeId === value.source_step_node_id) ?? null;

  const handleSourceSelect = (nodeId: string) => {
    onChange(selectSourceStep(value, nodeId, sourceSteps));
  };

  return (
    <>
      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">source_step</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            step
          </Badge>
        </div>
        {sourceSteps.length > 0 ? (
          <Select value={value.source_step_node_id} onValueChange={handleSourceSelect}>
            <SelectTrigger className="h-8 text-xs">
              <SelectValue placeholder="Choose render step…" />
            </SelectTrigger>
            <SelectContent>
              {sourceSteps.map((step) => (
                <SelectItem key={step.nodeId} value={step.nodeId}>
                  {step.title} ({step.nodeId})
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        ) : (
          <p className="text-[11px] text-warning-foreground">
            Add a Render Jinja Template step before this step first.
          </p>
        )}
        {value.source_step_node_id && !selected && sourceSteps.length > 0 ? (
          <p className="text-[11px] text-warning-foreground">
            Saved node id <span className="font-mono">{value.source_step_node_id}</span> is not on
            this canvas. Pick a step above.
          </p>
        ) : null}
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">parsed_output_key</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            string
          </Badge>
        </div>
        <Input
          value={value.parsed_output_key}
          onChange={(event) => onChange({ ...value, parsed_output_key: event.target.value })}
          placeholder="device_config"
          className="h-8 font-mono text-xs"
        />
        <p className="text-[11px] leading-4 text-muted-foreground">
          The output_key of the render step. The rendered text replaces each match exactly as
          rendered: backslashes are not backrefs, and no line break is added or removed, so end the
          pattern before the last line break of the block.
        </p>
      </div>
    </>
  );
}

function RegexFlagsFields({
  flags,
  fieldId,
  onChange,
}: {
  flags: RegexFlags;
  fieldId: string;
  onChange: (patch: Partial<RegexFlags>) => void;
}) {
  const items: Array<{
    key: keyof RegexFlags;
    label: string;
    description: string;
  }> = [
    {
      key: "case_insensitive",
      label: "case_insensitive",
      description: "Ignore letter case when matching.",
    },
    {
      key: "multiline",
      label: "multiline",
      description: "Treat start/end anchors per line.",
    },
    {
      key: "dotall",
      label: "dotall",
      description: "Let . match newline characters.",
    },
  ];

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1.5">
        <span className="font-mono text-xs font-medium">regex_flags</span>
        <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
          object
        </Badge>
      </div>
      <div className="space-y-2 rounded-lg border p-3">
        {items.map((item) => (
          <CheckboxField
            key={item.key}
            id={`${item.key}-${fieldId}`}
            label={item.label}
            checked={flags[item.key]}
            onCheckedChange={(checked) => onChange({ [item.key]: checked })}
            description={item.description}
          />
        ))}
      </div>
    </div>
  );
}

export interface ContentReplaceRuleEditorProps {
  value: ContentReplaceRule;
  onChange: (value: ContentReplaceRule) => void;
  fieldId?: string;
  /** Render Jinja Template steps upstream of this step. */
  sourceSteps?: UpstreamSourceStep[];
}

export function ContentReplaceRuleEditor({
  value,
  onChange,
  fieldId = "replace-rule-editor",
  sourceSteps = NO_SOURCE_STEPS,
}: ContentReplaceRuleEditorProps) {
  const handleRegexFlagsChange = useCallback(
    (patch: Partial<RegexFlags>) => {
      onChange({
        ...value,
        regex_flags: {
          ...value.regex_flags,
          ...patch,
        },
      });
    },
    [onChange, value],
  );

  const knownMode = isKnownReplacementMode(value.replacement_mode);

  return (
    <div className="flex flex-col gap-4">
      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">pattern</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            string
          </Badge>
        </div>
        <Input
          value={value.pattern}
          onChange={(event) => onChange({ ...value, pattern: event.target.value })}
          placeholder={String.raw`ntp server 192\.168\.1\.10`}
          className="h-8 font-mono text-xs"
        />
        <p className="text-[11px] leading-4 text-muted-foreground">
          Python regular expression matched against the config text.
        </p>
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">replacement_mode</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            string
          </Badge>
        </div>
        <Select
          value={knownMode ? value.replacement_mode : ""}
          onValueChange={(next) =>
            onChange({ ...value, replacement_mode: next as ReplacementMode })
          }
        >
          <SelectTrigger className="h-8 text-xs">
            <SelectValue placeholder="Choose a replacement mode…" />
          </SelectTrigger>
          <SelectContent>
            {REPLACEMENT_MODE_OPTIONS.map((option) => (
              <SelectItem key={option.value} value={option.value}>
                {option.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {knownMode ? null : (
          <p className="text-[11px] text-warning-foreground">
            This rule has the unknown replacement_mode{" "}
            <span className="font-mono">{value.replacement_mode}</span> (from an import). The step
            refuses it at run time: choose a mode above.
          </p>
        )}
      </div>

      {value.replacement_mode === "rendered_template" ? (
        <RenderedTemplateFields value={value} sourceSteps={sourceSteps} onChange={onChange} />
      ) : (
        <div className="space-y-1.5">
          <div className="flex items-center gap-1.5">
            <span className="font-mono text-xs font-medium">replacement</span>
            <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
              string
            </Badge>
          </div>
          <Input
            value={value.replacement}
            onChange={(event) => onChange({ ...value, replacement: event.target.value })}
            placeholder="ntp server 192.168.178.10"
            className="h-8 font-mono text-xs"
          />
          <p className="text-[11px] leading-4 text-muted-foreground">
            Fixed text, or use Python backrefs such as <span className="font-mono">{"\\1"}</span> or{" "}
            <span className="font-mono">{"\\g<name>"}</span> to reuse captured groups.
          </p>
        </div>
      )}

      <CheckboxField
        id={`replace-all-${fieldId}`}
        label="replace_all"
        checked={value.replace_all}
        onCheckedChange={(checked) => onChange({ ...value, replace_all: checked })}
        description="Replace every match. Uncheck to replace only the first match."
      />

      <RegexFlagsFields
        flags={value.regex_flags}
        fieldId={fieldId}
        onChange={handleRegexFlagsChange}
      />
    </div>
  );
}

function validateRuleDraft(draft: ContentReplaceRule): string | null {
  if (!draft.pattern.trim()) {
    return "pattern is required.";
  }
  if (!isKnownReplacementMode(draft.replacement_mode)) {
    return "replacement_mode must be text or rendered_template.";
  }
  if (draft.replacement_mode === "rendered_template" && !draft.source_step_node_id.trim()) {
    return "source_step is required for a rendered template replacement.";
  }
  return null;
}

interface ContentReplaceRuleDialogProps {
  open: boolean;
  mode: "add" | "edit";
  initialValue: ContentReplaceRule | null;
  onClose: () => void;
  onSave: (value: ContentReplaceRule) => void;
  sourceSteps?: UpstreamSourceStep[];
}

function ContentReplaceRuleDialogForm({
  mode,
  initialValue,
  onClose,
  onSave,
  sourceSteps,
}: Omit<ContentReplaceRuleDialogProps, "open">) {
  const [draft, setDraft] = useState<ContentReplaceRule>(() => initialValue ?? createReplaceRule());
  const [error, setError] = useState<string | null>(null);

  const handleSave = useCallback(() => {
    const validationError = validateRuleDraft(draft);
    if (validationError) {
      setError(validationError);
      return;
    }
    onSave(draft);
    setError(null);
  }, [draft, onSave]);

  return (
    <DialogContent className="flex max-h-[85vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-lg">
      <DialogHeader className="shrink-0 border-b step-header px-4 py-3">
        <DialogTitle className="text-base text-step-header-foreground">
          {mode === "add" ? "Add replace rule" : "Edit replace rule"}
        </DialogTitle>
        <DialogDescription className="sr-only">
          Configure the regex pattern, replacement text, and flags for this search/replace rule.
        </DialogDescription>
      </DialogHeader>

      <div className="overflow-y-auto bg-muted p-4">
        <ContentReplaceRuleEditor
          value={draft}
          onChange={(next) => {
            setDraft(next);
            setError(null);
          }}
          fieldId="replace-rule-dialog"
          sourceSteps={sourceSteps}
        />
        {error ? (
          <p className="mt-3 rounded-lg border border-warning-border bg-warning px-3 py-2 text-xs text-warning-foreground">
            {error}
          </p>
        ) : null}
      </div>

      <DialogFooter className="shrink-0 border-t bg-card px-4 py-3">
        <Button type="button" variant="outline" size="sm" onClick={onClose}>
          Cancel
        </Button>
        <Button
          type="button"
          size="sm"
          className="bg-step text-step-foreground hover:bg-step-hover"
          onClick={handleSave}
        >
          {mode === "add" ? "Add" : "Save"}
        </Button>
      </DialogFooter>
    </DialogContent>
  );
}

export function ContentReplaceRuleDialog({
  open,
  mode,
  initialValue,
  onClose,
  onSave,
  sourceSteps,
}: ContentReplaceRuleDialogProps) {
  return (
    <Dialog
      open={open}
      onOpenChange={(isOpen) => {
        if (!isOpen) {
          onClose();
        }
      }}
    >
      {open ? (
        <ContentReplaceRuleDialogForm
          mode={mode}
          initialValue={initialValue}
          onClose={onClose}
          onSave={onSave}
          sourceSteps={sourceSteps}
        />
      ) : null}
    </Dialog>
  );
}
