"use client";

import { Plus, Trash2 } from "lucide-react";
import { type FormEvent, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

import { useTopologyMapStore } from "../stores/topology-map-store";
import {
  type ManualLink,
  MAX_MANUAL_LINKS,
  sameDevice,
} from "../types/topology-map";
import { OptionSelect } from "./option-select";

const MAX_PORT = 100;

function PortInput({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Input
      aria-label={label}
      placeholder={label}
      className="h-8"
      maxLength={MAX_PORT}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

function ManualLinkRow({ link, device }: { link: ManualLink; device: string }) {
  const update = useTopologyMapStore((state) => state.updateManualLink);
  const remove = useTopologyMapStore((state) => state.removeManualLink);
  const here = sameDevice(link.a, device);
  const other = here ? link.b : link.a;
  const ownPort = here ? link.aPort : link.bPort;
  const farPort = here ? link.bPort : link.aPort;
  const save = (own: string, far: string) =>
    update(
      link.id,
      here ? { aPort: own, bPort: far } : { aPort: far, bPort: own },
    );

  return (
    <li className="space-y-1 rounded-md border p-2">
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-sm">Manual link to {other}</span>
        <Button
          variant="ghost"
          size="sm"
          aria-label={`Delete the manual link to ${other}`}
          onClick={() => remove(link.id)}
        >
          <Trash2 className="h-4 w-4" />
        </Button>
      </div>
      <div className="flex gap-1">
        <PortInput
          label={`Port on ${device}`}
          value={ownPort}
          onChange={(value) => save(value, farPort)}
        />
        <PortInput
          label={`Port on ${other}`}
          value={farPort}
          onChange={(value) => save(ownPort, value)}
        />
      </div>
    </li>
  );
}

/** Links of one device that only the user knows about. They stay on the map. */
export function ManualLinks({
  device,
  others,
}: {
  device: string;
  others: string[];
}) {
  const links = useTopologyMapStore((state) => state.manualLinks);
  const add = useTopologyMapStore((state) => state.addManualLink);
  const [other, setOther] = useState("");
  const [ownPort, setOwnPort] = useState("");
  const [farPort, setFarPort] = useState("");
  const mine = links.filter(
    (l) => sameDevice(l.a, device) || sameDevice(l.b, device),
  );
  const chosen = others.includes(other) ? other : "";
  const full = links.length >= MAX_MANUAL_LINKS;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!chosen || full) return;
    add({ a: device, aPort: ownPort.trim(), b: chosen, bPort: farPort.trim() });
    setOther("");
    setOwnPort("");
    setFarPort("");
  };

  return (
    <div className="space-y-2">
      <ul className="space-y-2">
        {mine.map((link) => (
          <ManualLinkRow key={link.id} link={link} device={device} />
        ))}
      </ul>
      <form className="space-y-1" onSubmit={submit}>
        <OptionSelect
          label="Link to device"
          className="h-8 w-full"
          value={chosen}
          options={others.map((name) => ({ value: name, label: name }))}
          onChange={setOther}
        />
        <div className="flex gap-1">
          <PortInput
            label="Own port (optional)"
            value={ownPort}
            onChange={setOwnPort}
          />
          <PortInput
            label="Far port (optional)"
            value={farPort}
            onChange={setFarPort}
          />
        </div>
        <Button
          type="submit"
          size="sm"
          variant="secondary"
          disabled={!chosen || full}
        >
          <Plus className="h-4 w-4" />
          Add link
        </Button>
        {full ? (
          <p className="text-xs text-muted-foreground">
            A map holds at most {MAX_MANUAL_LINKS} manual links.
          </p>
        ) : null}
      </form>
    </div>
  );
}
