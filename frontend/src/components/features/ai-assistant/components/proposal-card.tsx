"use client";

import type {
  AssistantProposal,
  DeviceCommandResult,
  InventoryProposal,
  ProposalState,
  QueryProposal,
  ReportOutlineProposal,
  ReportRunResult,
  SectionTextProposal,
  WorkflowNotesProposal,
  WorkflowProposal,
  WorkflowRunResult,
} from "../types/ai-assistant";
import { CompareResultCard } from "./compare-result-card";
import { PortPanelCard } from "./port-panel-card";
import { ConfigDownloadCard } from "./config-download-card";
import { DiagramCard } from "./diagram-card";
import { TopologyCard } from "./topology-card";
import { DeviceCommandProposalCard } from "./device-command-proposal-card";
import { InventoryProposalCard } from "./inventory-proposal-card";
import { QueryProposalCard } from "./query-proposal-card";
import { ReportOutlineCard, SectionTextCard } from "./report-proposal-cards";
import { ReportRunProposalCard } from "./report-run-proposal-card";
import { TemplateProposalCard } from "./template-proposal-card";
import { WorkflowNotesProposalCard } from "./workflow-notes-proposal-card";
import { WorkflowProposalCard } from "./workflow-proposal-card";
import { WorkflowRunProposalCard } from "./workflow-run-proposal-card";

/** Where a template proposal is applied: the editor's unsaved buffer. */
export interface TemplateProposalTarget {
  currentContent: string;
  onApply: (content: string) => void;
}

/** Where a workflow proposal is applied: the builder canvas, as unsaved state. */
export interface WorkflowProposalTarget {
  currentFingerprint: string;
  /** The arrangement Apply runs when the proposal names none (a canvas without steps). */
  defaultLayout?: "snake" | null;
  onApply: (proposal: WorkflowProposal) => void;
}

/** Where wiki notes are shown and saved (the open workflow's notes). */
export interface WorkflowNotesTarget {
  /** The saved notes right now. */
  currentNotes: string;
  /** Saves the notes as the user; true when saved (a failure is reported by the target). */
  onApply: (proposal: WorkflowNotesProposal) => Promise<boolean>;
}

/** Where report drafts are applied: the report editor on the Reports tab. */
export interface ReportProposalTarget {
  onApplyOutline: (proposal: ReportOutlineProposal) => void;
  onApplySectionText: (proposal: SectionTextProposal) => void;
}

/** Where an inventory proposal is applied: the inventory builder, as unsaved state. */
export interface InventoryProposalTarget {
  /** Fingerprint of the builder's filter right now (see `filterTreeFingerprint`). */
  currentFingerprint: string;
  onApply: (proposal: InventoryProposal) => void;
}

/** Where a query proposal is applied: the Explore query builder. */
export interface QueryProposalTarget {
  onApply: (proposal: QueryProposal) => void;
}

/** The places a surface lets proposals be applied; a card whose target is missing is not drawn. */
export interface ProposalTargets {
  template?: TemplateProposalTarget;
  workflow?: WorkflowProposalTarget;
  notes?: WorkflowNotesTarget;
  query?: QueryProposalTarget;
  report?: ReportProposalTarget;
  inventory?: InventoryProposalTarget;
}

/** What the panel does with a card's outcome. */
export interface ProposalActions {
  setState: (messageId: string, state: ProposalState) => void;
  onDeviceResult: (messageId: string, result: DeviceCommandResult) => void;
  onWorkflowRunStarted: (messageId: string, result: WorkflowRunResult) => void;
  onReportGenerated: (messageId: string, result: ReportRunResult) => void;
  onAskRunResult: (result: WorkflowRunResult, workflowName: string) => void;
}

interface ProposalCardProps {
  messageId: string;
  proposal: AssistantProposal;
  /** True while the message is still streaming: a confirmation card waits for the whole answer. */
  held: boolean;
  /** An answer is streaming: the signed cards then disable their Run button. */
  busy: boolean;
  targets: ProposalTargets;
  actions: ProposalActions;
}

/** The card for one proposal: one switch over its kind (the parsers are in `proposal-parsers`). */
export function ProposalCard({
  messageId,
  proposal,
  held,
  busy,
  targets,
  actions,
}: ProposalCardProps) {
  const reject = () => actions.setState(messageId, "rejected");
  const applied = () => actions.setState(messageId, "applied");

  switch (proposal.kind) {
    case "device_command":
      return held ? null : (
        <DeviceCommandProposalCard
          proposal={proposal}
          busy={busy}
          onResult={(result) => actions.onDeviceResult(messageId, result)}
          onReject={reject}
        />
      );
    case "config_download":
      return <ConfigDownloadCard proposal={proposal} />;
    case "port_panel":
      return <PortPanelCard proposal={proposal} />;
    case "diagram":
      return <DiagramCard proposal={proposal} />;
    case "topology":
      return <TopologyCard proposal={proposal} />;
    case "compare_result":
      return <CompareResultCard proposal={proposal} />;
    case "workflow_run":
      return (
        <WorkflowRunProposalCard
          proposal={proposal}
          busy={busy}
          onResult={(result) => actions.onWorkflowRunStarted(messageId, result)}
          onAskResult={actions.onAskRunResult}
          onReject={reject}
        />
      );
    case "report_run":
      return (
        <ReportRunProposalCard
          proposal={proposal}
          busy={busy}
          onResult={(result) => actions.onReportGenerated(messageId, result)}
          onReject={reject}
        />
      );
    case "template": {
      const target = targets.template;
      return target ? (
        <TemplateProposalCard
          proposal={proposal}
          currentContent={target.currentContent}
          onApply={() => {
            target.onApply(proposal.content);
            applied();
          }}
          onReject={reject}
        />
      ) : null;
    }
    case "workflow": {
      const target = targets.workflow;
      return target ? (
        <WorkflowProposalCard
          proposal={proposal}
          currentFingerprint={target.currentFingerprint}
          defaultLayout={target.defaultLayout}
          onApply={() => {
            target.onApply(proposal);
            applied();
          }}
          onReject={reject}
        />
      ) : null;
    }
    case "workflow_notes": {
      const target = targets.notes;
      return target ? (
        <WorkflowNotesProposalCard
          proposal={proposal}
          currentNotes={target.currentNotes}
          onApply={async () => {
            const saved = await target.onApply(proposal);
            if (saved) {
              applied();
            }
            return saved;
          }}
          onReject={reject}
        />
      ) : null;
    }
    case "inventory": {
      const target = targets.inventory;
      return target ? (
        <InventoryProposalCard
          proposal={proposal}
          currentFingerprint={target.currentFingerprint}
          onApply={() => {
            target.onApply(proposal);
            applied();
          }}
          onReject={reject}
        />
      ) : null;
    }
    case "query": {
      const target = targets.query;
      return target ? (
        <QueryProposalCard
          proposal={proposal}
          onApply={() => {
            target.onApply(proposal);
            applied();
          }}
          onReject={reject}
        />
      ) : null;
    }
    case "report_outline": {
      const target = targets.report;
      return target ? (
        <ReportOutlineCard
          proposal={proposal}
          onApply={() => {
            target.onApplyOutline(proposal);
            applied();
          }}
          onReject={reject}
        />
      ) : null;
    }
    case "section_text": {
      const target = targets.report;
      return target ? (
        <SectionTextCard
          proposal={proposal}
          onApply={() => {
            target.onApplySectionText(proposal);
            applied();
          }}
          onReject={reject}
        />
      ) : null;
    }
  }
}
