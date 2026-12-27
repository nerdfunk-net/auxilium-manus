"use client";

import { useMemo, useState } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";

import { usePortPanelQuery } from "../hooks/use-port-panel-query";
import type { PortPanelProposal } from "../types/ai-assistant";
import type { PortPanelData, PortState } from "../utils/port-panel";
import { SwitchPanel } from "./switch-panel";

function PortDetails({ data, selected }: { data: PortPanelData; selected: string }) {
  const port = data.ports.find((candidate) => candidate.name === selected);
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 text-xs" data-testid="port-details">
      <dt className="text-muted-foreground">Interface</dt>
      <dd className="font-mono">{selected}</dd>
      <dt className="text-muted-foreground">Status</dt>
      <dd>{port ? `${port.state} (${port.detail})` : "unknown (not in the device output)"}</dd>
      {port?.description && (
        <>
          <dt className="text-muted-foreground">Description</dt>
          <dd>{port.description}</dd>
        </>
      )}
      {port?.speed && (
        <>
          <dt className="text-muted-foreground">Speed</dt>
          <dd>{port.speed}</dd>
        </>
      )}
    </dl>
  );
}

function Panel({ data }: { data: PortPanelData }) {
  const [selected, setSelected] = useState<string | null>(null);
  const status = useMemo(
    () =>
      Object.fromEntries(data.ports.map((port) => [port.name, port.state])) as Record<
        string,
        PortState
      >,
    [data.ports],
  );
  return (
    <div className="space-y-2">
      <SwitchPanel
        layout={data.layout}
        status={status}
        selected={selected}
        onPortClick={setSelected}
      />
      {selected ? (
        <PortDetails data={data} selected={selected} />
      ) : (
        <p className="text-xs text-muted-foreground">Click a port for its details.</p>
      )}
      {data.layoutOrigin === "generic" && (
        <p className="text-xs text-muted-foreground">
          There is no template for this device model: the ports are shown on a generic switch, in
          the order of their names.
        </p>
      )}
      {data.partial && (
        <p className="text-xs text-muted-foreground">
          The device output was cut for size: ports may be missing.
        </p>
      )}
    </div>
  );
}

/**
 * The front panel of a device. The assistant knows the counts; the drawing is read here as the
 * signed-in user. Everything shown is plain text (never markup).
 */
export function PortPanelCard({ proposal }: { proposal: PortPanelProposal }) {
  const query = usePortPanelQuery(proposal.handle);
  const { counts } = proposal;

  return (
    <div className="space-y-2 rounded-md border bg-card p-3" data-testid="port-panel-card">
      <p className="text-sm font-medium">
        Ports of <span className="font-semibold">{proposal.device || "the device"}</span>
      </p>
      <div className="flex flex-wrap gap-1.5">
        <Badge variant="outline">■ Up: {counts.up}</Badge>
        <Badge variant="outline">✕ Down: {counts.down}</Badge>
        <Badge variant="outline">— Disabled: {counts.disabled}</Badge>
      </div>
      {query.isLoading && <p className="text-xs text-muted-foreground">Loading the drawing…</p>}
      {query.error && (
        <Alert variant="destructive">
          <AlertDescription>{query.error.message}</AlertDescription>
        </Alert>
      )}
      {query.data && <Panel data={query.data} />}
      <p className="text-xs text-muted-foreground">
        The state at the time of the run. Ask again for a new reading.
      </p>
    </div>
  );
}
