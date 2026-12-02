"use client";


import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";

import type { InventoryProposal } from "../types/ai-assistant";
import { describeConditionTree } from "../utils/describe-condition-tree";
import { ProposalDecision } from "./proposal-card-parts";

interface InventoryProposalCardProps {
  proposal: InventoryProposal;
  /** Fingerprint of the builder's filter right now, to warn when it changed since the proposal. */
  currentFingerprint: string;
  onApply: () => void;
  onReject: () => void;
}

/** A checked inventory filter. Applying only fills the builder; nothing is saved. */
export function InventoryProposalCard({
  proposal,
  currentFingerprint,
  onApply,
  onReject,
}: InventoryProposalCardProps) {
  const pending = proposal.state === "pending";
  const builderChanged = pending && proposal.baseFingerprint !== currentFingerprint;
  return (
    <div className="space-y-2 rounded-md border bg-card p-3" data-testid="inventory-proposal">
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-medium">{proposal.summary || "Proposed inventory"}</p>
        {proposal.totalCount !== null && (
          <Badge variant="outline" className="shrink-0">
            {proposal.totalCount} device{proposal.totalCount === 1 ? "" : "s"}
          </Badge>
        )}
      </div>
      <ul className="space-y-0.5 rounded border bg-muted/30 p-2 font-mono text-xs">
        {describeConditionTree(proposal.tree).map((line, index) => (
          <li key={`${index}-${line}`} className="break-all whitespace-pre-wrap">
            {line}
          </li>
        ))}
      </ul>
      {proposal.warnings.map((warning) => (
        <Alert key={warning}>
          <AlertDescription>{warning}</AlertDescription>
        </Alert>
      ))}
      {builderChanged && (
        <Alert>
          <AlertDescription>
            The filter in the builder changed after this proposal was made. Applying replaces it,
            including those edits.
          </AlertDescription>
        </Alert>
      )}
      <ProposalDecision
        wrap
        state={proposal.state}
        applyLabel="Apply to builder"
        appliedText="Applied to the inventory builder."
        hint="Nothing is saved: review it, then use Save."
        onApply={onApply}
        onReject={onReject}
      />
    </div>
  );
}
