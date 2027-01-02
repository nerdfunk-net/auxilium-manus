"use client";

import { Plus } from "lucide-react";

import { Button } from "@/components/ui/button";

import { useTopologyMapStore } from "../stores/topology-map-store";
import {
  type Diagram,
  type DiagramLink,
  type LinkOrigin,
  type ReadOrigin,
  sameDevice,
} from "../types/topology-map";
import { DeviceFunctionControl } from "./device-function";
import { DeviceRow } from "./device-list";
import { ManualLinks } from "./manual-links";

export const ORIGIN_LABELS: Record<LinkOrigin, string> = {
  cable: "cable",
  cdp: "CDP",
  lldp: "LLDP",
  manual: "manual",
};
const EMPTY_LINKS: DiagramLink[] = [];

function describe(link: DiagramLink, device: string): string {
  const here = sameDevice(link.a, device);
  const [own, other, far] = here
    ? [link.a_port, link.b, link.b_port]
    : [link.b_port, link.a, link.a_port];
  return `${own || "?"} to ${other} ${far}`.trim();
}

export interface DeviceViewProps {
  name: string;
  diagram: Diagram;
  canReadLive: boolean;
  canAdd: boolean;
  onAdd: (name: string) => void;
  onRead: (name: string, origin: ReadOrigin, driver?: string) => void;
}

/** Everything about the one selected device. */
export function DeviceView({
  name,
  diagram,
  canReadLive,
  canAdd,
  onAdd,
  onRead,
}: DeviceViewProps) {
  const device = useTopologyMapStore((state) =>
    state.devices.find((d) => sameDevice(d.name, name)),
  );
  const selectLinksOf = useTopologyMapStore((state) => state.selectLinksOf);
  const node = diagram.nodes.find((n) => sameDevice(n.name, name));
  const links = node
    ? diagram.links.filter((l) => l.a === node.name || l.b === node.name)
    : EMPTY_LINKS;
  // A link only the user reported is listed with its editor below.
  const found = links.filter((l) =>
    l.via.some((origin) => origin !== "manual"),
  );
  const others = [
    ...new Set(
      diagram.nodes.map((n) => n.name).filter((n) => n !== node?.name),
    ),
  ];

  return (
    <section className="space-y-2">
      {device ? (
        <ul>
          <DeviceRow
            device={device}
            canReadLive={canReadLive}
            onRead={onRead}
          />
        </ul>
      ) : null}
      {node ? (
        <DeviceFunctionControl diagram={diagram} names={[node.name]} />
      ) : null}
      {!device && node ? (
        node.in_inventory ? (
          <Button
            size="sm"
            disabled={!canAdd}
            onClick={() => onAdd(node.inventory_name ?? node.name)}
          >
            <Plus className="h-4 w-4" />
            Add this device
          </Button>
        ) : (
          <p className="text-xs text-muted-foreground">
            {node.inventory_note
              ? `This neighbour was not matched to Nautobot: ${node.inventory_note}. If it is there, add it with the device search.`
              : "This neighbour is not in Nautobot, so its links cannot be read."}
          </p>
        )
      ) : null}
      <h3 className="truncate text-sm font-semibold">Links of {name}</h3>
      <ul className="space-y-1">
        {found.map((link, index) => (
          <li key={`${index}-${describe(link, name)}`} className="text-sm">
            {describe(link, name)}{" "}
            <span className="text-xs text-muted-foreground">
              ({link.via.map((origin) => ORIGIN_LABELS[origin]).join(", ")})
            </span>
          </li>
        ))}
      </ul>
      {links.length > 0 ? (
        <Button
          size="sm"
          variant="secondary"
          onClick={() => selectLinksOf(diagram.links, [name])}
        >
          Select all its links
        </Button>
      ) : null}
      {node ? (
        <ManualLinks key={node.name} device={node.name} others={others} />
      ) : null}
    </section>
  );
}
