"use client";

import { Check, X } from "lucide-react";

import { Button } from "@/components/ui/button";

import type { ProposalState } from "../types/ai-assistant";

interface ProposalDecisionProps {
  state: ProposalState;
  applyLabel: string;
  /** What the card says once the user applied it. */
  appliedText: string;
  /** Next to the buttons: what the user still has to do (save, run). */
  hint: string;
  onApply: () => void;
  onReject: () => void;
  /** Let the row wrap (cards with a long hint). */
  wrap?: boolean;
}

/**
 * The Apply / Reject footer of the editor proposals: the two buttons and a hint while the card is
 * pending, one line about the outcome afterwards. The texts are props, the rule is shared.
 */
export function ProposalDecision({
  state,
  applyLabel,
  appliedText,
  hint,
  onApply,
  onReject,
  wrap = false,
}: ProposalDecisionProps) {
  if (state !== "pending") {
    return (
      <p className="text-xs text-muted-foreground">
        {state === "applied" ? appliedText : "Rejected."}
      </p>
    );
  }
  return (
    <div
      className={
        wrap ? "flex flex-wrap items-center gap-2" : "flex items-center gap-2"
      }
    >
      <Button type="button" size="sm" onClick={onApply}>
        <Check className="size-4" />
        {applyLabel}
      </Button>
      <Button type="button" size="sm" variant="outline" onClick={onReject}>
        <X className="size-4" />
        Reject
      </Button>
      <span className="text-xs text-muted-foreground">{hint}</span>
    </div>
  );
}
