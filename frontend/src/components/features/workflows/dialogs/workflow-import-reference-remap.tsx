"use client";

import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

export interface WorkflowImportReferenceOption {
  value: string;
  label: string;
}

export interface WorkflowImportReferenceRequirement {
  /** Old value (git_repository_id as a string, or a source_id). */
  key: string;
  label: string;
  /** Extra line under the label, for example "matched by name". */
  hint?: string;
}

interface WorkflowImportReferenceRemapProps {
  title: string;
  description: string;
  requirements: WorkflowImportReferenceRequirement[];
  options: WorkflowImportReferenceOption[];
  value: Record<string, string>;
  onChange: (oldKey: string, newValue: string) => void;
  isLoading?: boolean;
  /** The list of available targets could not be fetched (for example a 403). */
  loadFailed?: boolean;
  emptyMessage: string;
  /** Offer "Leave empty, set later" as a choice (value `LEAVE_EMPTY_VALUE`). */
  allowEmpty?: boolean;
}

export const LEAVE_EMPTY_VALUE = "__leave_empty__";

/** Generic "pick a replacement for this reference" section, reused for
 * git_repository_id and every nautobot/mattermost/batfish/pyats
 * `*_source_id` field during workflow import — same shape as
 * WorkflowImportCredentialRemap, minus the visibility/owner badge that only
 * applies to credentials. */
export function WorkflowImportReferenceRemap({
  title,
  description,
  requirements,
  options,
  value,
  onChange,
  isLoading = false,
  loadFailed = false,
  emptyMessage,
  allowEmpty = false,
}: WorkflowImportReferenceRemapProps) {
  return (
    <div className="grid gap-3 rounded-md border p-3">
      <div className="grid gap-1">
        <Label>{title}</Label>
        <p className="text-xs text-muted-foreground">{description}</p>
      </div>
      {isLoading ? (
        <p className="text-xs text-muted-foreground">Loading…</p>
      ) : loadFailed || (options.length === 0 && !allowEmpty) ? (
        <div className="grid gap-1.5">
          <p className="text-xs text-warning-foreground">
            {loadFailed ? "The list could not be loaded, probably because you don't have permission to view it. Ask an administrator for access." : emptyMessage}
          </p>
          {/* Say which references cannot be answered, so the user knows what to ask for. */}
          {loadFailed
            ? requirements.map((requirement) => (
                <span key={requirement.key} className="font-mono text-xs font-medium">
                  {requirement.label}
                </span>
              ))
            : null}
        </div>
      ) : (
        requirements.map((requirement) => (
          <div key={requirement.key} className="grid gap-1.5">
            <span className="font-mono text-xs font-medium">
              {requirement.label}
            </span>
            {requirement.hint ? (
              <span className="text-xs text-muted-foreground">{requirement.hint}</span>
            ) : null}
            <Select
              value={value[requirement.key] ?? ""}
              onValueChange={(selected: string) =>
                onChange(requirement.key, selected)
              }
            >
              <SelectTrigger className="h-8 text-xs">
                <SelectValue placeholder="Select replacement" />
              </SelectTrigger>
              <SelectContent>
                {allowEmpty ? (
                  <SelectItem value={LEAVE_EMPTY_VALUE}>Leave empty, set later</SelectItem>
                ) : null}
                {options.map((option) => (
                  <SelectItem key={option.value} value={option.value}>
                    {option.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ))
      )}
    </div>
  );
}
