"use client";

import { Alert, AlertDescription } from "@/components/ui/alert";

import { useTopologyQuery } from "../hooks/use-topology-query";
import type { TopologyProposal } from "../types/ai-assistant";
import { DiagramView } from "./diagram-card";

/**
 * Who is connected to whom. The assistant knows the counts; the drawing is read here as the
 * signed-in user.
 */
export function TopologyCard({ proposal }: { proposal: TopologyProposal }) {
  const query = useTopologyQuery(proposal.handle);
  const { counts } = proposal;

  return (
    <div
      className="space-y-2 rounded-md border bg-card p-3"
      data-testid="topology-card"
    >
      <p className="text-xs text-muted-foreground">
        Devices: {counts.devices} · Links: {counts.links}
      </p>
      {query.isLoading && (
        <p className="text-xs text-muted-foreground">Loading the diagram…</p>
      )}
      {query.error && (
        <Alert variant="destructive">
          <AlertDescription>{query.error.message}</AlertDescription>
        </Alert>
      )}
      {query.data && (
        <>
          <DiagramView title={proposal.title} source={query.data.source} />
          {query.data.notes.map((note) => (
            <p key={note} className="text-xs text-muted-foreground">
              {note}
            </p>
          ))}
        </>
      )}
    </div>
  );
}
