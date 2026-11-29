"use client";

import { useCallback, type ChangeEvent } from "react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import { LIMIT_KEY, OFFSET_KEY, parseDeviceWindow } from "./utils/device-window";

type WindowKey = typeof LIMIT_KEY | typeof OFFSET_KEY;

interface DeviceWindowFieldsProps {
  config: Record<string, unknown>;
  onChange: (config: Record<string, unknown>) => void;
}

const PLAIN_INT = /^[+-]?\d+$/;

function inputValue(raw: unknown): string {
  return typeof raw === "number" || typeof raw === "string" ? String(raw) : "";
}

/**
 * Value stored for the typed text. Only an empty field removes the key ("all devices").
 * Plain whole numbers are stored as numbers; any other text is stored as typed, so an
 * unfinished value ("5e", "-") shows an error and fails the run instead of silently
 * becoming "all devices" (REVIEW R-01). A text input is used on purpose: a
 * `type="number"` input reports "" for such text, which would delete the limit.
 */
export function storedWindowValue(text: string): number | string | undefined {
  const trimmed = text.trim();
  if (trimmed === "") return undefined;
  return PLAIN_INT.test(trimmed) ? Number(trimmed) : text;
}

/** Optional limit / offset of the resolved devices; empty fields mean all devices. */
export function DeviceWindowFields({ config, onChange }: DeviceWindowFieldsProps) {
  const update = useCallback(
    (key: WindowKey, text: string) => {
      // eslint-disable-next-line @typescript-eslint/no-unused-vars
      const { [key]: _removed, ...rest } = config;
      const stored = storedWindowValue(text);
      onChange(stored === undefined ? rest : { ...rest, [key]: stored });
    },
    [config, onChange],
  );

  const handleLimit = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => update(LIMIT_KEY, event.target.value),
    [update],
  );
  const handleOffset = useCallback(
    (event: ChangeEvent<HTMLInputElement>) => update(OFFSET_KEY, event.target.value),
    [update],
  );

  const parsed = parseDeviceWindow(config);
  const errors = parsed.ok ? [] : parsed.errors;
  const limitInvalid = errors.some((message) => message.startsWith("Limit"));
  const offsetInvalid = errors.some((message) => message.startsWith("Offset"));

  return (
    <div className="space-y-1.5">
      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1">
          <Label className="font-mono text-xs font-medium" htmlFor="nautobot-devices-limit">
            {LIMIT_KEY}
          </Label>
          <Input
            aria-invalid={limitInvalid}
            className="h-7 font-mono text-xs"
            id="nautobot-devices-limit"
            inputMode="numeric"
            placeholder="All"
            type="text"
            value={inputValue(config[LIMIT_KEY])}
            onChange={handleLimit}
          />
        </div>
        <div className="space-y-1">
          <Label className="font-mono text-xs font-medium" htmlFor="nautobot-devices-offset">
            {OFFSET_KEY}
          </Label>
          <Input
            aria-invalid={offsetInvalid}
            className="h-7 font-mono text-xs"
            id="nautobot-devices-offset"
            inputMode="numeric"
            placeholder="0"
            type="text"
            value={inputValue(config[OFFSET_KEY])}
            onChange={handleOffset}
          />
        </div>
      </div>
      {errors.length > 0 ? (
        <p className="text-[11px] text-destructive" role="alert">
          {errors.join(" ")} The run fails until this is fixed.
        </p>
      ) : null}
      <p className="text-[11px] text-muted-foreground">
        Empty = all devices. With a limit or offset, devices are sorted by name before the
        subset is taken.
      </p>
    </div>
  );
}
