"use client";

import { type FocusEvent, useRef, useState } from "react";

import { Input } from "@/components/ui/input";
import { useNetmikoDeviceSearchQuery } from "@/hooks/queries/use-netmiko-device-search-query";
import { cn } from "@/lib/utils";

export interface PickedDevice {
  id: string;
  name: string;
}

interface DevicePickerProps {
  sourceId: string;
  selected: PickedDevice | null;
  onSelect: (device: PickedDevice) => void;
  className?: string;
}

/** Type-ahead search by name for exactly one Nautobot device. */
export function DevicePicker({ sourceId, selected, onSelect, className = "w-72" }: DevicePickerProps) {
  const [term, setTerm] = useState("");
  const [open, setOpen] = useState(false);
  const search = useNetmikoDeviceSearchQuery({
    sourceId,
    searchTerm: term,
    enabled: open && sourceId !== "",
  });
  const devices = search.data?.devices;
  const searching = open && term.trim().length >= 3;
  const containerRef = useRef<HTMLDivElement>(null);
  // Close when focus leaves the field and its list, not when it moves between them.
  const closeOnLeave = (event: FocusEvent) => {
    if (!containerRef.current?.contains(event.relatedTarget)) setOpen(false);
  };

  return (
    <div ref={containerRef} className={cn("relative", className)}>
      <Input
        aria-label="Device"
        placeholder="Device name (at least 3 characters)"
        value={open ? term : (selected?.name ?? "")}
        onFocus={() => {
          setTerm("");
          setOpen(true);
        }}
        onChange={(event) => {
          setTerm(event.target.value);
          setOpen(true);
        }}
        onBlur={closeOnLeave}
        onKeyDown={(event) => {
          if (event.key === "Escape") setOpen(false);
        }}
      />
      {searching && devices ? (
        <ul className="absolute z-20 mt-1 max-h-64 w-full overflow-auto rounded-md border bg-popover p-1 shadow-md">
          {devices.length === 0 ? (
            <li className="px-2 py-1 text-sm text-muted-foreground">No device found</li>
          ) : (
            devices.map((device) => (
              <li key={device.id}>
                <button
                  type="button"
                  className="w-full rounded px-2 py-1 text-left text-sm hover:bg-accent"
                  onBlur={closeOnLeave}
                  // Safari does not focus a clicked button: keep the field focused.
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => {
                    onSelect({ id: device.id, name: device.name ?? "" });
                    setOpen(false);
                  }}
                >
                  {device.name}
                </button>
              </li>
            ))
          )}
        </ul>
      ) : null}
      {searching && search.isError ? (
        <p className="mt-1 text-sm text-destructive">The device search failed</p>
      ) : null}
    </div>
  );
}
