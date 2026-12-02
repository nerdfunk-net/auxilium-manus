"use client";

import { useMemo } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";

import type { TemplateProposal } from "../types/ai-assistant";
import { buildLineDiff } from "../utils/line-diff";
import { LineDiffView } from "./line-diff-view";
import { ProposalDecision } from "./proposal-card-parts";

interface TemplateProposalCardProps {
  proposal: TemplateProposal;
  /** The editor's content right now, so the diff is always against what the user sees. */
  currentContent: string;
  onApply: () => void;
  onReject: () => void;
}

export function TemplateProposalCard({
  proposal,
  currentContent,
  onApply,
  onReject,
}: TemplateProposalCardProps) {
  const diff = useMemo(
    () => buildLineDiff(currentContent, proposal.content),
    [currentContent, proposal.content],
  );
  const pending = proposal.state === "pending";
  const bufferChanged = pending && proposal.baseContent !== currentContent;

  return (
    <div
      className="space-y-2 rounded-md border bg-card p-3"
      data-testid="template-proposal"
    >
      <div className="flex items-start justify-between gap-2">
        <p className="text-sm font-medium">
          {proposal.summary || "Proposed change"}
        </p>
        <div className="flex shrink-0 items-center gap-1 text-xs">
          <Badge variant="outline">+{diff.added}</Badge>
          <Badge variant="outline">-{diff.removed}</Badge>
        </div>
      </div>

      {proposal.warnings.map((warning) => (
        <Alert key={warning}>
          <AlertDescription>{warning}</AlertDescription>
        </Alert>
      ))}
      {bufferChanged && (
        <Alert>
          <AlertDescription>
            The editor changed after this proposal was made. Applying replaces
            the whole template, including those edits.
          </AlertDescription>
        </Alert>
      )}

      <LineDiffView rows={diff.rows} label="Proposed changes" />

      <ProposalDecision
        state={proposal.state}
        applyLabel="Apply to editor"
        appliedText="Applied to the editor. Review it, then save the template."
        hint="Not saved until you save."
        onApply={onApply}
        onReject={onReject}
      />
    </div>
  );
}
