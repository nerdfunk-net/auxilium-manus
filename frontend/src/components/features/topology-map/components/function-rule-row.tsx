"use client";

import { ArrowDown, ArrowUp, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";

import type { DraftRule, RuleSource } from "../types/device-functions";
import { OptionSelect } from "./option-select";
import { RuleValue } from "./rule-value";

const SOURCES = [
  { value: "tag", label: "Nautobot tag" },
  { value: "custom_field", label: "Custom field" },
  { value: "role", label: "Nautobot role" },
  { value: "name", label: "Device name" },
] as const;

interface FunctionRuleRowProps {
  rule: DraftRule;
  position: number;
  count: number;
  functions: string[];
  disabled: boolean;
  onChange: (patch: Partial<DraftRule>) => void;
  onMove: (step: -1 | 1) => void;
  onRemove: () => void;
}

export function FunctionRuleRow({
  rule,
  position,
  count,
  functions,
  disabled,
  onChange,
  onMove,
  onRemove,
}: FunctionRuleRowProps) {
  const name = `Rule ${position}`;
  return (
    <li aria-label={name}>
      <fieldset className="flex items-start gap-1.5" disabled={disabled}>
        <span className="w-5 shrink-0 pt-2.5 text-right text-xs text-muted-foreground">
          {position}
        </span>
        <OptionSelect
          label={`${name} source`}
          className="w-36 shrink-0"
          value={rule.source}
          options={SOURCES}
          // A tag is not a role: what was chosen goes with the source it was chosen for.
          onChange={(source) =>
            onChange({ source: source as RuleSource, field: "", value: "" })
          }
        />
        <RuleValue name={name} rule={rule} onChange={onChange} />
        <span aria-hidden className="pt-1.5 text-muted-foreground">
          →
        </span>
        <OptionSelect
          label={`${name} function`}
          className="w-36 shrink-0"
          value={rule.function}
          options={functions.map((value) => ({ value, label: value }))}
          onChange={(value) => onChange({ function: value })}
        />
        <Button
          aria-label={`Move ${name} up`}
          disabled={position === 1}
          onClick={() => onMove(-1)}
          size="icon"
          type="button"
          variant="ghost"
        >
          <ArrowUp className="h-4 w-4" />
        </Button>
        <Button
          aria-label={`Move ${name} down`}
          disabled={position === count}
          onClick={() => onMove(1)}
          size="icon"
          type="button"
          variant="ghost"
        >
          <ArrowDown className="h-4 w-4" />
        </Button>
        <Button
          aria-label={`Delete ${name}`}
          onClick={onRemove}
          size="icon"
          type="button"
          variant="ghost"
        >
          <Trash2 className="h-4 w-4" />
        </Button>
      </fieldset>
    </li>
  );
}
