"use client";

import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { toPickerHex } from "@/components/features/workflows/utils/decoration-config";

export interface ColorFieldProps {
  name: string;
  value: string;
  /** Shown by the picker while the text is not a `#rrggbb` / `#rgb` color. */
  placeholder: string;
  ariaLabel: string;
  onChange: (value: string) => void;
}

/** Color picker plus hex text for a decoration config key (label, note). */
export function ColorField({
  name,
  value,
  placeholder,
  ariaLabel,
  onChange,
}: ColorFieldProps) {
  // The picker only holds #rrggbb; binding it to free text would reset it to black and the next
  // picker change would write #000000. Show the typed color when it is one, else the default.
  const pickerValue = toPickerHex(value) ?? placeholder;
  return (
    <div className="space-y-1.5">
      <div className="flex items-center gap-1.5">
        <span className="font-mono text-xs font-medium">{name}</span>
        <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
          hex
        </Badge>
      </div>
      <div className="flex items-center gap-2">
        <Input
          type="color"
          value={pickerValue}
          onChange={(event) => onChange(event.target.value)}
          className="h-8 w-12 cursor-pointer p-1"
          aria-label={ariaLabel}
        />
        <Input
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className="h-8 font-mono text-xs focus-visible:ring-step/40"
          placeholder={placeholder}
        />
      </div>
    </div>
  );
}
