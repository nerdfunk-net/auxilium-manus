"use client";

import type { ReportOutlineProposal, SectionTextProposal } from "../types/ai-assistant";
import { describeQuery } from "../utils/describe-query";
import { ProposalDecision } from "./proposal-card-parts";

interface CardActions {
  onApply: () => void;
  onReject: () => void;
}

/** A drafted report: its sections and their queries in words. Applying opens the report editor. */
export function ReportOutlineCard({
  proposal,
  onApply,
  onReject,
}: { proposal: ReportOutlineProposal } & CardActions) {
  return (
    <div className="space-y-2 rounded-md border bg-card p-3" data-testid="report-outline-proposal">
      <p className="text-sm font-medium">{proposal.summary || `Proposed report: ${proposal.name}`}</p>
      <p className="text-xs text-muted-foreground">Report name: {proposal.name}</p>
      <ol className="space-y-1.5 text-xs">
        {proposal.sections.map((section) => (
          <li key={section.id} className="rounded border bg-muted/30 p-2">
            <p className="font-medium">
              {section.title} <span className="font-normal text-muted-foreground">({section.presentation})</span>
            </p>
            <ul className="font-mono">
              {describeQuery(section.query).map((line) => (
                <li key={line} className="break-all">
                  {line}
                </li>
              ))}
            </ul>
            {section.text ? <p className="mt-1 text-muted-foreground">{section.text}</p> : null}
          </li>
        ))}
      </ol>
      <ProposalDecision
        state={proposal.state}
        applyLabel="Open in report editor"
        appliedText="Opened in the report editor on the Reports tab."
        hint="You review and save it yourself."
        onApply={onApply}
        onReject={onReject}
      />
    </div>
  );
}

/** New text for one section of a saved report. Applying opens that report's editor with it filled in. */
export function SectionTextCard({
  proposal,
  onApply,
  onReject,
}: { proposal: SectionTextProposal } & CardActions) {
  return (
    <div className="space-y-2 rounded-md border bg-card p-3" data-testid="section-text-proposal">
      <p className="text-sm font-medium">{proposal.summary || "Proposed section text"}</p>
      <p className="text-xs text-muted-foreground">Section: {proposal.sectionTitle}</p>
      <p className="whitespace-pre-wrap rounded border bg-muted/30 p-2 text-xs">{proposal.text}</p>
      <ProposalDecision
        state={proposal.state}
        applyLabel="Open in report editor"
        appliedText="Opened in the report editor on the Reports tab."
        hint="You review and save it yourself."
        onApply={onApply}
        onReject={onReject}
      />
    </div>
  );
}
