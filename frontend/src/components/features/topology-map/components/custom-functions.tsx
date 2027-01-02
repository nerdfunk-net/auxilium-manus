"use client";

import { X } from "lucide-react";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

import { MAX_CUSTOM_FUNCTIONS } from "../types/device-functions";
import { isNewFunction } from "../utils/device-functions";

interface CustomFunctionsProps {
  functions: string[];
  /** Functions a rule uses; they cannot be removed. */
  used: Set<string>;
  disabled: boolean;
  onChange: (functions: string[]) => void;
}

export function CustomFunctions({
  functions,
  used,
  disabled,
  onChange,
}: CustomFunctionsProps) {
  const [entry, setEntry] = useState("");
  const name = entry.trim();
  const canAdd =
    functions.length < MAX_CUSTOM_FUNCTIONS && isNewFunction(name, functions);

  const add = (event: FormEvent) => {
    event.preventDefault();
    if (!canAdd) return;
    onChange([...functions, name]);
    setEntry("");
  };

  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold">Your own functions</h3>
      <ul className="flex flex-wrap gap-1.5">
        {functions.map((value) => (
          <li
            key={value}
            className="flex items-center gap-1 rounded-full border py-0.5 pr-1 pl-2.5 text-xs"
          >
            {value}
            <button
              aria-label={`Remove function ${value}`}
              className="rounded-full p-0.5 hover:bg-accent disabled:opacity-40"
              disabled={disabled || used.has(value)}
              onClick={() => onChange(functions.filter((f) => f !== value))}
              title={used.has(value) ? "A rule uses it" : undefined}
              type="button"
            >
              <X className="size-3" aria-hidden />
            </button>
          </li>
        ))}
      </ul>
      <form className="flex gap-2" onSubmit={add}>
        <Input
          aria-label="New function"
          className="w-56"
          disabled={disabled}
          maxLength={40}
          placeholder="New function"
          value={entry}
          onChange={(event) => setEntry(event.target.value)}
        />
        <Button disabled={disabled || !canAdd} type="submit" variant="outline">
          Add function
        </Button>
      </form>
    </section>
  );
}
