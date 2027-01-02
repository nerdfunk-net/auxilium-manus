"use client";

import { Plus } from "lucide-react";

import { Button } from "@/components/ui/button";

import {
  type DraftRule,
  type DraftSettings,
  MAX_RULES,
  UNKNOWN_FUNCTION,
} from "../types/device-functions";
import { allFunctions, moved } from "../utils/device-functions";
import { CustomFunctions } from "./custom-functions";
import { FunctionRuleRow } from "./function-rule-row";

interface FunctionSettingsProps {
  draft: DraftSettings;
  disabled: boolean;
  onChange: (draft: DraftSettings) => void;
}

const newRule = (): DraftRule => ({
  id: crypto.randomUUID(),
  source: "tag",
  field: "",
  value: "",
  function: "Core",
});

/** The ordered rules that give a device its function. */
export function FunctionSettings({
  draft,
  disabled,
  onChange,
}: FunctionSettingsProps) {
  const { rules, custom_functions: custom } = draft;
  const functions = allFunctions(custom);
  const setRules = (next: DraftRule[]) => onChange({ ...draft, rules: next });

  return (
    <div className="space-y-6">
      <section className="space-y-2">
        <h3 className="text-sm font-semibold">Device functions</h3>
        <p className="text-xs text-muted-foreground">
          The first rule that matches a device decides. A device no rule matches
          is “{UNKNOWN_FUNCTION}”. Name rules ignore case and match anywhere in
          the name. These rules hold for all maps and all users.
        </p>
        <ol className="space-y-1.5">
          {rules.map((rule, index) => (
            <FunctionRuleRow
              key={rule.id}
              rule={rule}
              position={index + 1}
              count={rules.length}
              functions={functions}
              disabled={disabled}
              onChange={(patch) =>
                setRules(
                  rules.map((r) => (r.id === rule.id ? { ...r, ...patch } : r)),
                )
              }
              onMove={(step) => setRules(moved(rules, index, step))}
              onRemove={() => setRules(rules.filter((r) => r.id !== rule.id))}
            />
          ))}
        </ol>
        <Button
          disabled={disabled || rules.length >= MAX_RULES}
          onClick={() => setRules([...rules, newRule()])}
          size="sm"
          type="button"
          variant="outline"
        >
          <Plus className="h-4 w-4" />
          Add rule
        </Button>
      </section>
      <CustomFunctions
        functions={custom}
        used={new Set(rules.map((rule) => rule.function))}
        disabled={disabled}
        onChange={(next) => onChange({ ...draft, custom_functions: next })}
      />
    </div>
  );
}
