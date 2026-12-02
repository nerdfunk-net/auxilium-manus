"use client";

import { Check, Loader2, Play, X } from "lucide-react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

import type { ProposalState } from "../types/ai-assistant";
import { PROPOSAL_EXPIRED_TEXT } from "../utils/proposal-expiry";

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

/** The notice a signed proposal card shows once its token has run out. */
export function ExpiredAlert() {
  return (
    <Alert>
      <AlertDescription>{PROPOSAL_EXPIRED_TEXT}</AlertDescription>
    </Alert>
  );
}

interface ConfirmFooterProps {
  /** "Run" or "Generate". */
  runLabel: string;
  /** What the button says while the request is out ("Running…"). */
  pendingLabel: string;
  /** "run it" / "generate it": the end of "Wait until the assistant has finished answering, then …". */
  busyAction: string;
  expired: boolean;
  /** The assistant is still answering. */
  busy: boolean;
  isPending: boolean;
  /** Anything else that keeps the button off (no login chosen yet). */
  blocked?: boolean;
  error: string | null;
  onRun: () => void;
  onReject: () => void;
}

/**
 * The footer of the three signed-token proposals (device command, workflow run, report run): the
 * wait note, the error, and the Run / Reject row. The expired notice is separate
 * (`ExpiredAlert`) because the cards place it differently.
 */
export function ConfirmFooter({
  runLabel,
  pendingLabel,
  busyAction,
  expired,
  busy,
  isPending,
  blocked = false,
  error,
  onRun,
  onReject,
}: ConfirmFooterProps) {
  return (
    <>
      {busy && !isPending && (
        <p className="text-xs text-muted-foreground">
          Wait until the assistant has finished answering, then {busyAction}.
        </p>
      )}
      {error && !expired && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="sm"
          onClick={onRun}
          disabled={expired || busy || isPending || blocked}
        >
          {isPending ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <Play className="size-4" />
          )}
          {isPending ? pendingLabel : runLabel}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={onReject}
          disabled={isPending}
        >
          <X className="size-4" />
          Reject
        </Button>
      </div>
    </>
  );
}
