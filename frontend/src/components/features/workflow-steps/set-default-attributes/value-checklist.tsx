"use client";

import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Label } from "@/components/ui/label";

interface ValueChecklistProps {
  /** Prefix for the accessible names, e.g. the field name. */
  name: string;
  options: string[];
  selected: string[];
  disabled: boolean;
  /** True once Nautobot returned options, so a selected value it lacks can be marked. */
  markUnknown: boolean;
  onChange: (selected: string[]) => void;
}

/** Pick several values. Saved values missing from `options` stay listed. */
export function ValueChecklist({
  name,
  options,
  selected,
  disabled,
  markUnknown,
  onChange,
}: ValueChecklistProps) {
  const extra = selected.filter((value) => !options.includes(value));
  const toggle = (value: string, checked: boolean) => {
    onChange(
      checked ? [...selected, value] : selected.filter((item) => item !== value),
    );
  };

  return (
    <div className="grid max-h-40 gap-1.5 overflow-y-auto sm:grid-cols-2">
      {[...options, ...extra].map((value) => (
        <Label className="flex items-center gap-2 text-xs font-normal" key={value}>
          <Checkbox
            aria-label={`${name}: ${value}`}
            checked={selected.includes(value)}
            disabled={disabled}
            onCheckedChange={(checked) => toggle(value, checked === true)}
          />
          <span className="truncate">{value}</span>
          {markUnknown && !options.includes(value) ? (
            <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
              not in Nautobot
            </Badge>
          ) : null}
        </Label>
      ))}
    </div>
  );
}
