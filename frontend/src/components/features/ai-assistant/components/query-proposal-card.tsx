"use client";



import type { QueryProposal } from "../types/ai-assistant";
import { describeQuery } from "../utils/describe-query";
import { ProposalDecision } from "./proposal-card-parts";

interface QueryProposalCardProps {
  proposal: QueryProposal;
  onApply: () => void;
  onReject: () => void;
}

/** A checked report query. Applying only fills the query builder; nothing runs or is saved. */
export function QueryProposalCard({ proposal, onApply, onReject }: QueryProposalCardProps) {
  return (
    <div className="space-y-2 rounded-md border bg-card p-3" data-testid="query-proposal">
      <p className="text-sm font-medium">{proposal.summary || "Proposed query"}</p>
      <ul className="space-y-0.5 rounded border bg-muted/30 p-2 font-mono text-xs">
        {describeQuery(proposal.query).map((line) => (
          <li key={line} className="break-all">
            {line}
          </li>
        ))}
      </ul>
      <ProposalDecision
        state={proposal.state}
        applyLabel="Apply to Explore"
        appliedText="Applied to the query builder on the Explore tab."
        hint="You still run it yourself."
        onApply={onApply}
        onReject={onReject}
      />
    </div>
  );
}
