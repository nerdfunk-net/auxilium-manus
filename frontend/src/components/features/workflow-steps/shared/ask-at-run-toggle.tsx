"use client";

import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";

interface AskAtRunToggleProps {
  /** The field's name, for the accessible label. */
  field: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (ask: boolean) => void;
}

export function AskAtRunToggle({ field, checked, disabled, onChange }: AskAtRunToggleProps) {
  return (
    <Label className="ml-auto flex items-center gap-1.5 text-[11px] font-normal text-muted-foreground">
      <Checkbox
        aria-label={`Ask at run: ${field}`}
        checked={checked}
        disabled={disabled}
        onCheckedChange={(next) => onChange(next === true)}
      />
      Ask at run
    </Label>
  );
}
