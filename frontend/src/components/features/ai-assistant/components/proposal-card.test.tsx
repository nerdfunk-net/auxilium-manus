import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AssistantProposal } from "../types/ai-assistant";
import {
  ProposalCard,
  type ProposalActions,
  type ProposalTargets,
} from "./proposal-card";

/** A stand-in for a real card: buttons that call the props the panel passes in. */
function stub(name: string) {
  return function Stub(props: Record<string, unknown>) {
    const call = (key: string, ...args: unknown[]) => {
      const fn = props[key];
      if (typeof fn === "function") {
        void (fn as (...a: unknown[]) => unknown)(...args);
      }
    };
    return (
      <div data-testid={name}>
        <span>{String(props.busy)}</span>
        <button onClick={() => call("onApply")}>{name} apply</button>
        <button onClick={() => call("onReject")}>{name} reject</button>
        <button onClick={() => call("onResult", { id: name })}>
          {name} result
        </button>
        <button onClick={() => call("onAskResult", { runId: 1 }, "WF")}>
          {name} ask
        </button>
      </div>
    );
  };
}

vi.mock("./compare-result-card", () => ({
  CompareResultCard: stub("compare"),
}));
vi.mock("./port-panel-card", () => ({
  PortPanelCard: stub("ports"),
}));
vi.mock("./topology-card", () => ({
  TopologyCard: () => <div data-testid="topology" />,
}));
vi.mock("./diagram-card", () => ({
  DiagramCard: () => <div data-testid="diagram" />,
}));
vi.mock("./config-download-card", () => ({
  ConfigDownloadCard: stub("download"),
}));
vi.mock("./device-command-proposal-card", () => ({
  DeviceCommandProposalCard: stub("device"),
}));
vi.mock("./inventory-proposal-card", () => ({
  InventoryProposalCard: stub("inventory"),
}));
vi.mock("./query-proposal-card", () => ({ QueryProposalCard: stub("query") }));
vi.mock("./report-proposal-cards", () => ({
  ReportOutlineCard: stub("outline"),
  SectionTextCard: stub("section"),
}));
vi.mock("./report-run-proposal-card", () => ({
  ReportRunProposalCard: stub("report"),
}));
vi.mock("./template-proposal-card", () => ({
  TemplateProposalCard: stub("template"),
}));
vi.mock("./workflow-notes-proposal-card", () => ({
  WorkflowNotesProposalCard: stub("notes"),
}));
vi.mock("./workflow-proposal-card", () => ({
  WorkflowProposalCard: stub("workflow"),
}));
vi.mock("./workflow-run-proposal-card", () => ({
  WorkflowRunProposalCard: stub("run"),
}));

afterEach(cleanup);

const proposal = (kind: string, extra: object = {}) =>
  ({
    kind,
    summary: "s",
    state: "pending",
    content: "body",
    ...extra,
  }) as unknown as AssistantProposal;

function setup(
  p: AssistantProposal,
  overrides: Partial<ProposalTargets> = {},
  held = false,
) {
  const actions: ProposalActions = {
    setState: vi.fn(),
    onDeviceResult: vi.fn(),
    onWorkflowRunStarted: vi.fn(),
    onReportGenerated: vi.fn(),
    onAskRunResult: vi.fn(),
  };
  const targets = {
    template: { currentContent: "", onApply: vi.fn() },
    workflow: { currentFingerprint: "", onApply: vi.fn() },
    notes: { currentNotes: "", onApply: vi.fn().mockResolvedValue(true) },
    query: { onApply: vi.fn() },
    report: { onApplyOutline: vi.fn(), onApplySectionText: vi.fn() },
    inventory: { currentFingerprint: "", onApply: vi.fn() },
    ...overrides,
  };
  render(
    <ProposalCard
      messageId="m1"
      proposal={p}
      held={held}
      busy={true}
      targets={targets as ProposalTargets}
      actions={actions}
    />,
  );
  return { actions, targets };
}

const click = (name: string) => fireEvent.click(screen.getByText(name));

describe("ProposalCard: editor proposals are applied, then marked applied", () => {
  it.each([
    [
      "template",
      "template",
      (t: ProposalTargets) => t.template!.onApply,
      "body",
    ],
    [
      "workflow",
      "workflow",
      (t: ProposalTargets) => t.workflow!.onApply,
      undefined,
    ],
    [
      "inventory",
      "inventory",
      (t: ProposalTargets) => t.inventory!.onApply,
      undefined,
    ],
    ["query", "query", (t: ProposalTargets) => t.query!.onApply, undefined],
    [
      "report_outline",
      "outline",
      (t: ProposalTargets) => t.report!.onApplyOutline,
      undefined,
    ],
    [
      "section_text",
      "section",
      (t: ProposalTargets) => t.report!.onApplySectionText,
      undefined,
    ],
  ])("%s", (kind, name, target, arg) => {
    const p = proposal(kind);
    const { actions, targets } = setup(p);

    click(`${name} apply`);

    expect(target(targets as ProposalTargets)).toHaveBeenCalledWith(arg ?? p);
    expect(actions.setState).toHaveBeenCalledWith("m1", "applied");
  });

  it.each([
    ["template", "template"],
    ["workflow", "workflow"],
    ["workflow_notes", "notes"],
    ["inventory", "inventory"],
    ["query", "query"],
    ["report_outline", "outline"],
    ["section_text", "section"],
    ["device_command", "device"],
    ["workflow_run", "run"],
    ["report_run", "report"],
  ])("rejecting a %s card marks it rejected", (kind, name) => {
    const { actions } = setup(proposal(kind));

    click(`${name} reject`);

    expect(actions.setState).toHaveBeenCalledWith("m1", "rejected");
  });
});

describe("ProposalCard: notes are applied only once saved", () => {
  it("marks them applied when the target saved", async () => {
    const { actions } = setup(proposal("workflow_notes"));
    click("notes apply");
    await vi.waitFor(() =>
      expect(actions.setState).toHaveBeenCalledWith("m1", "applied"),
    );
  });

  it("leaves them pending when the save failed", async () => {
    const notes = {
      currentNotes: "",
      onApply: vi.fn().mockResolvedValue(false),
    };
    const { actions } = setup(proposal("workflow_notes"), { notes });
    click("notes apply");
    await vi.waitFor(() => expect(notes.onApply).toHaveBeenCalled());
    expect(actions.setState).not.toHaveBeenCalled();
  });
});

describe("ProposalCard: no target, no card", () => {
  it.each([
    ["template", "template"],
    ["workflow", "workflow"],
    ["workflow_notes", "notes"],
    ["inventory", "inventory"],
    ["query", "query"],
    ["report_outline", "outline"],
    ["section_text", "section"],
  ])("%s", (kind, name) => {
    setup(proposal(kind), {
      template: undefined,
      workflow: undefined,
      notes: undefined,
      inventory: undefined,
      query: undefined,
      report: undefined,
    });
    expect(screen.queryByTestId(name)).toBeNull();
  });
});

describe("ProposalCard: the cards that run something", () => {
  it("routes a device command result and waits for a streaming answer", () => {
    const { actions } = setup(proposal("device_command"));
    click("device result");
    expect(actions.onDeviceResult).toHaveBeenCalledWith("m1", { id: "device" });
    expect(screen.getByText("true")).toBeTruthy(); // busy reaches the card
    cleanup();
    setup(proposal("device_command"), {}, true);
    expect(screen.queryByTestId("device")).toBeNull();
  });

  it.each(["device_command", "workflow_run", "report_run"])(
    "tells a %s card that an answer is streaming",
    (kind) => {
      setup(proposal(kind));
      expect(screen.getByText("true")).toBeTruthy();
    },
  );

  it("holds only the device command card, not the others", () => {
    setup(proposal("workflow_run"), {}, true);
    expect(screen.getByTestId("run")).toBeTruthy();
  });

  it("routes a workflow run to its own handlers", () => {
    const { actions } = setup(proposal("workflow_run"));
    click("run result");
    click("run ask");
    expect(actions.onWorkflowRunStarted).toHaveBeenCalledWith("m1", {
      id: "run",
    });
    expect(actions.onAskRunResult).toHaveBeenCalledWith({ runId: 1 }, "WF");
    expect(actions.onReportGenerated).not.toHaveBeenCalled();
  });

  it("routes a report result to its own handler", () => {
    const { actions } = setup(proposal("report_run"));
    click("report result");
    expect(actions.onReportGenerated).toHaveBeenCalledWith("m1", {
      id: "report",
    });
    expect(actions.onWorkflowRunStarted).not.toHaveBeenCalled();
  });

  it("draws the display-only cards without any target", () => {
    setup(proposal("config_download"), {
      template: undefined,
      report: undefined,
    });
    expect(screen.getByTestId("download")).toBeTruthy();
    cleanup();
    setup(proposal("compare_result"));
    expect(screen.getByTestId("compare")).toBeTruthy();
    cleanup();
    setup(proposal("port_panel"));
    expect(screen.getByTestId("ports")).toBeTruthy();
    cleanup();
    setup(proposal("diagram"));
    expect(screen.getByTestId("diagram")).toBeTruthy();
  });

  it("shows a topology card", () => {
    setup(proposal("topology"));
    expect(screen.getByTestId("topology")).toBeTruthy();
  });
});
