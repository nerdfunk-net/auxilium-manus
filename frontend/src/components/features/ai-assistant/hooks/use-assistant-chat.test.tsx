import { QueryClient } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/lib/auth-store";

import { useAssistantSessionStore } from "../store/assistant-session-store";

import type {
  AssistantContext,
  TemplateProposal,
  WorkflowProposal,
} from "../types/ai-assistant";
import { canvasFingerprint } from "../utils/canvas-fingerprint";
import { filterTreeFingerprint } from "../utils/filter-tree-fingerprint";
import { useAssistantChat } from "./use-assistant-chat";

const KEY = "test_session";
const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

const queryClient = new QueryClient();
vi.mock("@tanstack/react-query", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-query")>()),
  useQueryClient: () => queryClient,
}));

const fetchMock = vi.fn();

/** `event: x\ndata: {...}\n\n` frame as the backend emits it. */
const frame = (event: string, data: unknown) =>
  `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

const encoder = new TextEncoder();

function sseResponse(chunks: string[], status = 200): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
  return new Response(body, {
    status,
    headers: { "Content-Type": "text/event-stream" },
  });
}

/** A stream that stays open until the request is aborted, like a slow model. */
function hangingResponse(signal: AbortSignal, first?: string): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      if (first) {
        controller.enqueue(encoder.encode(first));
      }
      signal.addEventListener("abort", () =>
        controller.error(new DOMException("Aborted", "AbortError")),
      );
    },
  });
  return new Response(body, { status: 200 });
}

const jsonResponse = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

function lastRequestBody(): Record<string, unknown> {
  const calls = fetchMock.mock.calls;
  return JSON.parse(calls[calls.length - 1][1].body as string);
}

async function send(
  result: { current: ReturnType<typeof useAssistantChat> },
  text: string,
) {
  await act(async () => {
    await result.current.send(text);
  });
}

beforeEach(() => {
  useAssistantSessionStore.getState().resetAll();
  fetchMock.mockReset();
  replace.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

const NOUNS = {
  template: "a template",
  workflow_notes: "workflow notes",
  device_command: "a device command",
  config_download: "a config download",
  compare_result: "a file comparison",
  workflow_run: "a workflow run",
  report_run: "a report",
  inventory: "an inventory filter",
  query: "a report query",
  report_outline: "a report outline",
  section_text: "report section text",
  workflow: "a workflow change",
};

describe("useAssistantChat", () => {
  it("streams text into the assistant message and posts the history", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("text", { text: "Hel" }),
        frame("text", { text: "lo" }),
        frame("usage", { input_tokens: 1, output_tokens: 1 }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "  hi  ");

    expect(result.current.messages.map((m) => [m.role, m.content])).toEqual([
      ["user", "hi"],
      ["assistant", "Hello"],
    ]);
    expect(result.current.messages[1].error).toBeUndefined();
    expect(result.current.isStreaming).toBe(false);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/proxy/ai/chat");
    expect(lastRequestBody()).toEqual({
      messages: [{ role: "user", content: "hi" }],
    });
  });

  it("reassembles a frame that arrives split across chunks", async () => {
    const whole = frame("text", { text: "split" });
    fetchMock.mockResolvedValue(
      sseResponse([whole.slice(0, 12), whole.slice(12), frame("done", {})]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].content).toBe("split");
    expect(result.current.messages[1].error).toBeUndefined();
  });

  it("ignores blank messages", async () => {
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "   ");

    expect(fetchMock).not.toHaveBeenCalled();
    expect(result.current.messages).toEqual([]);
  });

  it("keeps the label the backend sent with a tool event", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("tool", {
          id: "t1",
          name: "list_devices",
          label: "Looking through Nautobot devices",
          status: "running",
        }),
        frame("tool", {
          id: "t1",
          name: "list_devices",
          label: "Looking through Nautobot devices",
          status: "done",
        }),
        frame("tool", { id: "t2", name: "get_run", label: 5, status: "done" }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].tools).toEqual([
      expect.objectContaining({
        id: "t1",
        label: "Looking through Nautobot devices",
        status: "done",
      }),
      expect.not.objectContaining({ label: expect.anything() }),
    ]);
  });

  it("updates a tool chip in place by id", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("tool", { id: "t1", name: "list_steps", status: "running" }),
        frame("tool", {
          id: "t1",
          name: "list_steps",
          status: "done",
          truncated: true,
          withheld: ["content_data"],
        }),
        frame("tool", { id: "t2", name: "get_run", status: "error" }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].tools).toEqual([
      {
        id: "t1",
        name: "list_steps",
        status: "done",
        truncated: true,
        withheld: ["content_data"],
      },
      {
        id: "t2",
        name: "get_run",
        status: "error",
        truncated: false,
        withheld: [],
      },
    ]);
  });

  it("sends the fresh surface context and keeps the editor content a template proposal was based on", async () => {
    const context: AssistantContext = {
      surface: "template_editor",
      name: "t",
      description: null,
      template_type: "jinja2",
      content: "hostname {{ x }}",
      variables: [],
    };
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "template",
          content: "hostname {{ y }}",
          summary: "rename",
          warnings: ["w"],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() =>
      useAssistantChat({ sessionKey: KEY, getContext: () => context }),
    );

    await send(result, "change it");

    expect(lastRequestBody().context).toEqual(context);
    expect(result.current.messages[1].proposal).toEqual<TemplateProposal>({
      kind: "template",
      content: "hostname {{ y }}",
      summary: "rename",
      warnings: ["w"],
      baseContent: "hostname {{ x }}",
      state: "pending",
    });
  });

  it("turns a workflow_notes proposal into a pending notes proposal", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "workflow_notes",
          workflow_id: 7,
          summary: "add gotchas",
          notes: "# A\nnew",
          base_notes: "# A",
          warnings: ["w"],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "document it");

    expect(result.current.messages[1].proposal).toEqual({
      kind: "workflow_notes",
      workflowId: 7,
      summary: "add gotchas",
      notes: "# A\nnew",
      baseNotes: "# A",
      warnings: ["w"],
      state: "pending",
    });
  });

  it("shows an error line for a workflow_notes proposal without notes or workflow id", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", { kind: "workflow_notes", summary: "x" }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "document it");

    expect(result.current.messages[1].proposal).toBeUndefined();
    expect(result.current.messages[1].error).toMatch(
      /workflow notes that could not be read/,
    );
  });

  it("fingerprints the canvas as it was when a workflow proposal was requested", async () => {
    const nodes = [{ id: "a", data: { kind: "k", title: "A" } }];
    const edges: Record<string, unknown>[] = [];
    const context: AssistantContext = {
      surface: "workflow_editor",
      workflow_id: null,
      name: "w",
      canvas_nodes: nodes,
      canvas_edges: edges,
      canvas_groups: [],
      static_attributes: [],
    };
    const changes = {
      nodes_added: [],
      nodes_removed: [],
      nodes_changed: [],
      edges_added: [],
      edges_removed: [],
      static_attributes_changed: false,
    };
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "workflow",
          summary: "s",
          canvas_nodes: [{ id: "b" }],
          canvas_edges: [],
          canvas_groups: [],
          static_attributes: [],
          changes,
          warnings: [{ node_id: null, code: "c", message: "m" }],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() =>
      useAssistantChat({ sessionKey: KEY, getContext: () => context }),
    );

    await send(result, "build");

    const proposal = result.current.messages[1].proposal as WorkflowProposal;
    expect(proposal.kind).toBe("workflow");
    expect(proposal.baseFingerprint).toBe(canvasFingerprint(nodes, edges));
    expect(proposal.canvas_nodes).toEqual([{ id: "b" }]);
    expect(proposal.warnings).toHaveLength(1);
    expect(proposal.state).toBe("pending");
  });

  it("keeps a workflow-run proposal with the workflow, inputs and devices it will start", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "workflow_run",
          token: "signed.token",
          expires_at: 1_800_000_600,
          workflow: { id: 5, name: "PyATS Compare" },
          inputs: { features: "ospf" },
          devices: [{ name: "sw1", ip: "10.0.0.1", in_inventory: true }],
          credential_inputs: ["cred"],
          driver_choices: [],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "compare sw1");

    expect(result.current.messages[1].proposal).toEqual({
      kind: "workflow_run",
      summary: "Run PyATS Compare",
      token: "signed.token",
      expiresAt: 1_800_000_600,
      workflow: { id: 5, name: "PyATS Compare" },
      inputs: { features: "ospf" },
      devices: [{ name: "sw1", ip: "10.0.0.1", inInventory: true }],
      credentialInputs: ["cred"],
      driverChoices: [],
      state: "pending",
    });
  });

  it("shows an error for a workflow-run proposal whose payload is malformed", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "workflow_run",
          token: "signed.token",
          expires_at: 1_800_000_600,
          workflow: { id: "5", name: "x" },
          inputs: {},
          devices: [],
          credential_inputs: [],
          driver_choices: [],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "compare");

    expect(result.current.messages[1].proposal).toBeUndefined();
    expect(result.current.messages[1].error).toMatch(/could not be read/);
  });

  it("shows an error for a workflow-run input that is not a string, number or boolean", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "workflow_run",
          token: "signed.token",
          expires_at: 1_800_000_600,
          workflow: { id: 5, name: "x" },
          inputs: { features: ["ospf"] },
          devices: [],
          credential_inputs: [],
          driver_choices: [],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "compare");

    expect(result.current.messages[1].proposal).toBeUndefined();
    expect(result.current.messages[1].error).toMatch(/workflow run/);
  });

  it("keeps a report proposal with its sections and layout, pending", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "report_run",
          token: "signed.token",
          expires_at: 1_800_000_600,
          name: "Serial numbers",
          description: null,
          summary: "All serials",
          template: { id: 4, name: "Inventory layout" },
          sections: [
            {
              id: "s1",
              title: "Serials",
              source: "nautobot",
              dataset: "devices",
              presentation: "table",
            },
          ],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "write a report");

    expect(result.current.messages[1].proposal).toEqual({
      kind: "report_run",
      summary: "Generate Serial numbers",
      token: "signed.token",
      expiresAt: 1_800_000_600,
      name: "Serial numbers",
      description: null,
      template: { id: 4, name: "Inventory layout" },
      sections: [
        {
          id: "s1",
          title: "Serials",
          source: "nautobot",
          dataset: "devices",
          presentation: "table",
        },
      ],
      state: "pending",
    });
  });

  it("shows an error for a report proposal whose payload is malformed", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "report_run",
          token: "signed.token",
          expires_at: 1_800_000_600,
          name: "x",
          template: null,
          sections: [{ id: "s1", title: "no source" }],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "write a report");

    expect(result.current.messages[1].proposal).toBeUndefined();
    expect(result.current.messages[1].error).toMatch(
      /report that could not be read/,
    );
  });

  it("marks a confirmed report as applied with its snapshot", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "report_run",
          token: "signed.token",
          expires_at: 1_800_000_600,
          name: "R",
          template: null,
          sections: [
            {
              id: "s1",
              title: "T",
              source: "nautobot",
              dataset: "devices",
              presentation: "table",
            },
          ],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    await send(result, "write a report");
    const generated = {
      snapshotId: 9,
      name: "R - now",
      status: "complete",
      sectionsFailed: 0,
    };

    act(() =>
      result.current.completeReportRun(
        result.current.messages[1].id,
        generated,
      ),
    );

    expect(result.current.messages[1].proposal).toMatchObject({
      kind: "report_run",
      state: "applied",
      result: generated,
    });
  });

  it("marks a confirmed workflow run as applied with its run id", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "workflow_run",
          token: "signed.token",
          expires_at: 1_800_000_600,
          workflow: { id: 5, name: "Backup" },
          inputs: {},
          devices: [],
          credential_inputs: [],
          driver_choices: [],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    await send(result, "back up");

    act(() =>
      result.current.completeWorkflowRun(result.current.messages[1].id, {
        runId: 7,
        workflowId: 5,
      }),
    );

    expect(result.current.messages[1].proposal).toMatchObject({
      kind: "workflow_run",
      state: "applied",
      result: { runId: 7, workflowId: 5 },
    });
  });

  it("records a result only on a proposal of the kind that was confirmed", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "workflow_run",
          token: "signed.token",
          expires_at: 1_800_000_600,
          workflow: { id: 5, name: "Backup" },
          inputs: {},
          devices: [],
          credential_inputs: [],
          driver_choices: [],
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    await send(result, "back up");

    act(() =>
      result.current.completeReportRun(result.current.messages[1].id, {
        snapshotId: 9,
        name: "R",
        status: "complete",
        sectionsFailed: 0,
      }),
    );

    expect(result.current.messages[1].proposal).toMatchObject({
      kind: "workflow_run",
      state: "pending",
    });
    expect(result.current.messages[1].proposal).not.toHaveProperty("result");
  });

  it("keeps a query proposal with its query, pending", async () => {
    const query = {
      source: "report_data",
      dataset: "inventory",
      scope: { kind: "latest" },
    };
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "query",
          query,
          summary: "Devices per site",
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].proposal).toEqual({
      kind: "query",
      query,
      summary: "Devices per site",
      state: "pending",
    });
  });

  it("keeps an inventory proposal with the tree, count and the builder's fingerprint", async () => {
    const tree = {
      type: "root",
      internalLogic: "AND",
      items: [{ id: "1", field: "role", operator: "equals", value: "Network" }],
    };
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "inventory",
          tree,
          total_count: 12,
          summary: "Network devices",
          warnings: ["unverified"],
        }),
        frame("done", {}),
      ]),
    );
    const context: AssistantContext = {
      surface: "inventory",
      source_id: "nb",
      filter_tree: { type: "root", internalLogic: "AND", items: [] },
    };
    const { result } = renderHook(() =>
      useAssistantChat({ sessionKey: KEY, getContext: () => context }),
    );

    await send(result, "go");

    expect(result.current.messages[1].proposal).toEqual({
      kind: "inventory",
      tree,
      totalCount: 12,
      summary: "Network devices",
      warnings: ["unverified"],
      baseFingerprint: filterTreeFingerprint(context.filter_tree!),
      state: "pending",
    });
  });

  it("keeps an inventory proposal without a count when the server withheld it", async () => {
    const tree = { type: "root", internalLogic: "AND", items: [] };
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "inventory",
          tree,
          total_count: null,
          summary: "x",
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].proposal).toMatchObject({
      kind: "inventory",
      totalCount: null,
    });
  });

  describe("config download proposals", () => {
    const payload = {
      kind: "config_download",
      handle: "res_0123456789ab",
      device: "LAB",
      config_kind: "running",
      repository: "backups",
      committed_at: "2026-11-01T10:00:00+00:00",
      size_chars: 40000,
      line_count: 1500,
      partial: false,
    };

    it("keeps the handle and the facts for the download card", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([frame("proposal", payload), frame("done", {})]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: KEY }),
      );

      await send(result, "Download the config of LAB");

      expect(result.current.messages[1].proposal).toEqual({
        kind: "config_download",
        summary: "Download running config of LAB",
        handle: "res_0123456789ab",
        device: "LAB",
        configKind: "running",
        repository: "backups",
        committedAt: "2026-11-01T10:00:00+00:00",
        sizeChars: 40000,
        lineCount: 1500,
        partial: false,
        state: "pending",
      });
    });

    it("shows an error line for a payload with a malformed handle", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([
          frame("proposal", { ...payload, handle: "../res_0123456789ab" }),
          frame("done", {}),
        ]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: `${KEY}-bad` }),
      );

      await send(result, "Download the config of LAB");

      expect(result.current.messages[1].proposal).toBeUndefined();
      expect(result.current.messages[1].error).toMatch(
        /config download that could not be read/,
      );
    });
  });

  describe("compare result proposals", () => {
    const payload = {
      kind: "compare_result",
      handle: "res_0123456789ab",
      repository: "Gitea CSV",
      file: "data/compare.csv",
      key_column: "serial",
      nautobot_field: "serial",
      match_mode: "match",
      case_insensitive: false,
      filters: {},
      counts: { only_in_file: 2, only_in_nautobot: 1 },
      partial: false,
      inline_limit: 50,
    };

    it("keeps the handle and the counts, never any value, for the card", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([frame("proposal", payload), frame("done", {})]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: `${KEY}-compare` }),
      );

      await send(result, "Compare compare.csv with Nautobot");

      expect(result.current.messages[1].proposal).toEqual({
        kind: "compare_result",
        summary: "Compare data/compare.csv with the serial number in Nautobot",
        handle: "res_0123456789ab",
        repository: "Gitea CSV",
        file: "data/compare.csv",
        keyColumn: "serial",
        nautobotField: "serial",
        matchMode: "match",
        caseInsensitive: false,
        counts: { only_in_file: 2, only_in_nautobot: 1 },
        partial: false,
        inlineLimit: 50,
        state: "pending",
      });
    });

    it("shows an error line for a payload with a malformed handle", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([
          frame("proposal", { ...payload, handle: "../res_0123456789ab" }),
          frame("done", {}),
        ]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: `${KEY}-compare-bad` }),
      );

      await send(result, "Compare compare.csv with Nautobot");

      expect(result.current.messages[1].proposal).toBeUndefined();
      expect(result.current.messages[1].error).toMatch(
        /file comparison that could not be read/,
      );
    });
  });

  describe("device command proposals", () => {
    const payload = {
      kind: "device_command",
      token: "signed.token",
      expires_at: 1_800_000_600,
      device: {
        id: "dev-1",
        name: "LAB",
        host: "10.1.2.3",
        platform: "cisco_ios",
      },
      commands: ["show running-config"],
      driver_known: true,
      driver_choices: ["cisco_ios", "cisco_xe"],
    };

    it("keeps the device, the exact commands, the token and the expiry as a pending proposal", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([frame("proposal", payload), frame("done", {})]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: KEY }),
      );

      await send(result, "Get the running config of LAB");

      expect(result.current.messages[1].proposal).toEqual({
        kind: "device_command",
        summary: "show running-config on LAB",
        token: "signed.token",
        expiresAt: 1_800_000_600,
        device: {
          id: "dev-1",
          name: "LAB",
          host: "10.1.2.3",
          platform: "cisco_ios",
        },
        commands: ["show running-config"],
        parser: "none",
        driverKnown: true,
        driverChoices: ["cisco_ios", "cisco_xe"],
        state: "pending",
      });
    });

    it("keeps a known parser and shows anything else as none", async () => {
      const parserOf = async (parser: unknown) => {
        fetchMock.mockResolvedValue(
          sseResponse([
            frame("proposal", { ...payload, parser }),
            frame("done", {}),
          ]),
        );
        const { result } = renderHook(() =>
          useAssistantChat({ sessionKey: `${KEY}-${String(parser)}` }),
        );
        await send(result, "parse it");
        return (result.current.messages[1].proposal as { parser: string })
          .parser;
      };

      expect(await parserOf("textfsm")).toBe("textfsm");
      expect(await parserOf("genie")).toBe("genie");
      expect(await parserOf("regex")).toBe("none");
      expect(await parserOf(undefined)).toBe("none");
    });

    it("keeps an unknown driver, a missing platform and the choices the server offers", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([
          frame("proposal", {
            ...payload,
            device: { id: "dev-1", name: "LAB", host: "10.1.2.3" },
            driver_known: false,
          }),
          frame("done", {}),
        ]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: KEY }),
      );

      await send(result, "go");

      expect(result.current.messages[1].proposal).toMatchObject({
        driverKnown: false,
        driverChoices: ["cisco_ios", "cisco_xe"],
        device: { platform: null },
      });
    });

    it("treats a missing driver flag as unknown so the user is asked, never guessed", async () => {
      const without = { ...payload, driver_known: undefined };
      fetchMock.mockResolvedValue(
        sseResponse([frame("proposal", without), frame("done", {})]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: KEY }),
      );

      await send(result, "go");

      expect(result.current.messages[1].proposal).toMatchObject({
        driverKnown: false,
      });
    });

    it("ignores driver choices that are not a list of text", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([
          frame("proposal", { ...payload, driver_choices: [1, "x"] }),
          frame("done", {}),
        ]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: KEY }),
      );

      await send(result, "go");

      expect(result.current.messages[1].proposal).toMatchObject({
        driverChoices: [],
      });
    });

    it.each([
      ["a missing token", { ...payload, token: undefined }],
      ["a token that is not text", { ...payload, token: 5 }],
      ["no device", { ...payload, device: undefined }],
      ["a null device", { ...payload, device: null }],
      [
        "a device without an id",
        { ...payload, device: { name: "LAB", host: "h" } },
      ],
      [
        "a device without a host",
        { ...payload, device: { id: "x", name: "LAB" } },
      ],
      [
        "a device without a name",
        { ...payload, device: { id: "x", host: "h" } },
      ],
      ["no commands", { ...payload, commands: [] }],
      ["commands that are not text", { ...payload, commands: [1] }],
      ["no expiry", { ...payload, expires_at: undefined }],
    ])("shows an error line for a proposal with %s", async (_label, bad) => {
      fetchMock.mockResolvedValue(
        sseResponse([frame("proposal", bad), frame("done", {})]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: KEY }),
      );

      await send(result, "go");

      expect(result.current.messages[1].proposal).toBeUndefined();
      expect(result.current.messages[1].error).toMatch(
        /device command that could not be read/,
      );
    });

    it("records the result on the proposal and marks it done", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([frame("proposal", payload), frame("done", {})]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: KEY }),
      );
      await send(result, "go");
      const outcome = {
        success: true,
        error: null,
        deviceName: "LAB",
        commands: ["show running-config"],
        output: "$ show running-config\nhostname LAB",
        truncated: false,
        handle: "res_0123456789ab",
        parser: "none" as const,
        parsedHandle: null,
        parsedText: "",
        parseErrors: [],
      };

      act(() => {
        result.current.completeDeviceCommand(
          result.current.messages[1].id,
          outcome,
        );
      });

      expect(result.current.messages[1].proposal).toMatchObject({
        kind: "device_command",
        state: "applied",
        result: outcome,
      });
    });

    it("leaves other proposals alone when a device result arrives for a different message", async () => {
      fetchMock.mockResolvedValue(
        sseResponse([frame("proposal", payload), frame("done", {})]),
      );
      const { result } = renderHook(() =>
        useAssistantChat({ sessionKey: KEY }),
      );
      await send(result, "go");

      act(() => {
        result.current.completeDeviceCommand("no-such-message", {
          success: true,
          error: null,
          deviceName: "LAB",
          commands: [],
          output: "",
          truncated: false,
          handle: null,
          parser: "none",
          parsedHandle: null,
          parsedText: "",
          parseErrors: [],
        });
      });

      expect(result.current.messages[1].proposal).toMatchObject({
        state: "pending",
      });
    });
  });

  it("rejects an inventory proposal whose tree is malformed, with an error", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "inventory",
          tree: { items: "nope" },
          summary: "x",
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].proposal).toBeUndefined();
    expect(result.current.messages[1].error).toMatch(/could not be read/);
  });

  it("keeps report outline and section text proposals, pending", async () => {
    const sections = [
      {
        id: "s1",
        title: "Per site",
        presentation: "table",
        text: null,
        query: {},
      },
    ];
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "report_outline",
          name: "Fleet",
          description: null,
          sections,
          summary: "Outline",
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    await send(result, "go");
    expect(result.current.messages[1].proposal).toEqual({
      kind: "report_outline",
      summary: "Outline",
      name: "Fleet",
      description: null,
      sections,
      state: "pending",
    });

    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "section_text",
          report_id: 1,
          section_id: "s1",
          section_title: "Per site",
          text: "New",
          summary: "Text",
        }),
        frame("done", {}),
      ]),
    );
    await send(result, "again");
    expect(result.current.messages[3].proposal).toEqual({
      kind: "section_text",
      summary: "Text",
      reportId: 1,
      sectionId: "s1",
      sectionTitle: "Per site",
      text: "New",
      state: "pending",
    });
  });

  it("reports every malformed proposal of one turn instead of showing a broken card", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", { kind: "template" }),
        frame("proposal", { kind: "workflow", canvas_nodes: [] }),
        frame("proposal", { kind: "unknown", content: "x" }),
        frame("proposal", { kind: "query", summary: "no query" }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].proposal).toBeUndefined();
  });

  it("reports every malformed proposal of one turn instead of showing a broken card", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", { kind: "template" }),
        frame("proposal", { kind: "workflow", canvas_nodes: [] }),
        frame("proposal", { kind: "unknown", content: "x" }),
        frame("proposal", { kind: "query", summary: "no query" }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].proposal).toBeUndefined();
  });

  // D8-g: the model has already said a card was shown, so a card that cannot be read is an error
  // line, never a silent drop (and never a payload that crashes the panel while rendering).
  it.each([
    ["a template without content", { kind: "template", summary: "s" }],
    [
      "a template whose warnings are not text",
      { kind: "template", content: "x", warnings: [{ a: 1 }] },
    ],
    ["workflow notes without notes", { kind: "workflow_notes", summary: "x" }],
    [
      "workflow notes whose warnings are not a list",
      { kind: "workflow_notes", notes: "n", workflow_id: 1, warnings: "w" },
    ],
    ["a device command without a token", { kind: "device_command" }],
    [
      "a config download with a bad handle",
      {
        kind: "config_download",
        handle: "../res_0123456789ab",
        device: "LAB",
        size_chars: 1,
        line_count: 1,
      },
    ],
    [
      "a comparison with a bad handle",
      { kind: "compare_result", handle: "../res_0123456789ab" },
    ],
    ["a workflow run without a token", { kind: "workflow_run" }],
    ["a report run without a token", { kind: "report_run" }],
    ["an inventory filter with a bad tree", { kind: "inventory", tree: 5 }],
    ["a query without a query", { kind: "query", summary: "no query" }],
    ["a query that is not an object", { kind: "query", query: "x" }],
    ["an outline without sections", { kind: "report_outline", name: "n" }],
    [
      "an outline whose sections are not a list",
      { kind: "report_outline", name: "n", sections: "x" },
    ],
    ["section text without text", { kind: "section_text", report_id: 1 }],
    ["a workflow without changes", { kind: "workflow", canvas_nodes: [] }],
    [
      "a workflow whose changes lack their lists",
      { kind: "workflow", canvas_nodes: [], changes: {} },
    ],
    ["a card of an unknown kind", { kind: "mystery", content: "x" }],
  ])("shows an error line for %s, never a card", async (_label, bad) => {
    fetchMock.mockResolvedValue(
      sseResponse([frame("proposal", bad), frame("done", {})]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    const noun = (NOUNS as Record<string, string>)[
      (bad as { kind: string }).kind
    ];
    expect(result.current.messages[1].proposal).toBeUndefined();
    expect(result.current.messages[1].error).toBe(
      noun
        ? `The assistant sent ${noun} that could not be read.`
        : "The assistant sent a card this page does not know.",
    );
  });

  it("marks the reply failed on an error event and leaves it out of the next history", async () => {
    fetchMock
      .mockResolvedValueOnce(
        sseResponse([
          frame("text", { text: "partial" }),
          frame("error", { code: "provider_auth", message: "Key rejected" }),
          frame("done", {}),
        ]),
      )
      .mockResolvedValueOnce(
        sseResponse([frame("text", { text: "ok" }), frame("done", {})]),
      );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "first");
    expect(result.current.messages[1].error).toBe("Key rejected");

    await send(result, "second");
    expect(lastRequestBody().messages).toEqual([
      { role: "user", content: "first" },
      { role: "user", content: "second" },
    ]);
  });

  it("reports an interrupted reply when the stream ends without done", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([frame("text", { text: "half an ans" })]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].content).toBe("half an ans");
    expect(result.current.messages[1].error).toBe(
      "The response was interrupted",
    );
    expect(result.current.isStreaming).toBe(false);
  });

  it("redirects to login on 401", async () => {
    fetchMock.mockResolvedValue(new Response(null, { status: 401 }));
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(replace).toHaveBeenCalledWith("/login");
    // The session is over: stored conversations are dropped with it.
    expect(result.current.messages).toEqual([]);
  });

  it("401 expires the whole session, including the query cache", async () => {
    queryClient.setQueryData(["workflows", "list"], [{ id: 1 }]);
    useAuthStore.setState({ user: { id: 1, username: "a" } as never });
    fetchMock.mockResolvedValue(new Response(null, { status: 401 }));
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(queryClient.getQueryData(["workflows", "list"])).toBeUndefined();
    expect(useAuthStore.getState().user).toBeNull();
  });

  it("shows the server's message for a failed request", async () => {
    fetchMock.mockResolvedValue(
      jsonResponse(409, {
        detail: { code: "ai_assistant_not_configured", message: "No key" },
      }),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].error).toBe("No key");
    expect(result.current.isStreaming).toBe(false);
  });

  it("flags a forced password change from a 403", async () => {
    const markPasswordChangeRequired = vi.fn();
    const original = useAuthStore.getState().markPasswordChangeRequired;
    useAuthStore.setState({ markPasswordChangeRequired });
    fetchMock.mockResolvedValue(
      jsonResponse(403, {
        detail: { code: "password_change_required", message: "Change it" },
      }),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(markPasswordChangeRequired).toHaveBeenCalled();
    useAuthStore.setState({ markPasswordChangeRequired: original });
  });

  it("shows a generic error when the network fails", async () => {
    fetchMock.mockRejectedValue(new TypeError("network down"));
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    await send(result, "go");

    expect(result.current.messages[1].error).toBe(
      "The assistant request failed",
    );
  });

  it("ignores a send while a reply is streaming", async () => {
    fetchMock.mockImplementation((_url, init: RequestInit) =>
      Promise.resolve(hangingResponse(init.signal as AbortSignal)),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    let first: Promise<void> = Promise.resolve();
    await act(async () => {
      first = result.current.send("one");
      await Promise.resolve();
    });
    await send(result, "two");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(result.current.isStreaming).toBe(true);

    await act(async () => {
      result.current.stop();
      await first;
    });
  });

  it("stop aborts quietly and a send right after is accepted", async () => {
    fetchMock
      .mockImplementationOnce((_url, init: RequestInit) =>
        Promise.resolve(
          hangingResponse(
            init.signal as AbortSignal,
            frame("text", { text: "typing" }),
          ),
        ),
      )
      .mockResolvedValueOnce(
        sseResponse([frame("text", { text: "next" }), frame("done", {})]),
      );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));

    let first: Promise<void> = Promise.resolve();
    await act(async () => {
      first = result.current.send("one");
      await new Promise((resolve) => setTimeout(resolve, 10));
    });
    expect(result.current.messages[1].content).toBe("typing");

    await act(async () => {
      result.current.stop();
      // Not awaiting the aborted request: a new send must not be dropped meanwhile.
      await result.current.send("two");
      await first;
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.current.messages[1].error).toBeUndefined();
    expect(result.current.messages[3].content).toBe("next");
    expect(result.current.isStreaming).toBe(false);
  });

  it("setProposalState changes only the targeted proposal", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([
        frame("proposal", {
          kind: "template",
          content: "b",
          summary: "s",
        }),
        frame("done", {}),
      ]),
    );
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    await send(result, "go");
    const assistantId = result.current.messages[1].id;

    act(() => result.current.setProposalState(assistantId, "applied"));
    expect(result.current.messages[1].proposal?.state).toBe("applied");

    act(() => result.current.setProposalState("nope", "rejected"));
    expect(result.current.messages[1].proposal?.state).toBe("applied");
  });

  it("clear empties the conversation", async () => {
    fetchMock.mockResolvedValue(sseResponse([frame("done", {})]));
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    await send(result, "go");

    act(() => result.current.clear());

    expect(result.current.messages).toEqual([]);
    expect(result.current.isStreaming).toBe(false);
  });

  it("restores the conversation after a remount", async () => {
    fetchMock.mockResolvedValue(
      sseResponse([frame("text", { text: "Hello" }), frame("done", {})]),
    );
    const first = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    await send(first.result, "hi");
    first.unmount();

    const second = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    expect(second.result.current.messages.map((m) => m.content)).toEqual([
      "hi",
      "Hello",
    ]);
    // The restored history is part of the next request.
    fetchMock.mockResolvedValue(sseResponse([frame("done", {})]));
    await send(second.result, "again");
    expect((lastRequestBody().messages as unknown[]).length).toBe(3);
  });

  it("keeps conversations of different keys apart", async () => {
    fetchMock.mockResolvedValue(sseResponse([frame("done", {})]));
    const a = renderHook(() => useAssistantChat({ sessionKey: "a" }));
    const b = renderHook(() => useAssistantChat({ sessionKey: "b" }));
    await send(a.result, "only a");
    expect(a.result.current.messages).toHaveLength(2);
    expect(b.result.current.messages).toHaveLength(0);
  });

  it("cancels the running turn when the page unmounts and marks it cancelled", async () => {
    fetchMock.mockImplementation((_url: string, init: RequestInit) =>
      Promise.resolve(hangingResponse(init.signal as AbortSignal)),
    );
    const first = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    act(() => {
      void first.result.current.send("slow");
    });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled());

    first.unmount();
    await vi.waitFor(() => {
      const messages =
        useAssistantSessionStore.getState().sessions[KEY].messages;
      expect(messages[1].error).toBe("Cancelled");
    });

    // A restored, cancelled turn is not sent back to the model.
    const second = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    expect(second.result.current.isStreaming).toBe(false);
    fetchMock.mockResolvedValue(sseResponse([frame("done", {})]));
    await send(second.result, "next");
    expect(lastRequestBody().messages).toEqual([
      { role: "user", content: "slow" },
      { role: "user", content: "next" },
    ]);
  });

  it("keeps partial text of a cancelled turn", async () => {
    fetchMock.mockImplementation((_url: string, init: RequestInit) =>
      Promise.resolve(
        hangingResponse(
          init.signal as AbortSignal,
          frame("text", { text: "par" }),
        ),
      ),
    );
    const { result, unmount } = renderHook(() =>
      useAssistantChat({ sessionKey: KEY }),
    );
    act(() => {
      void result.current.send("go");
    });
    await vi.waitFor(() =>
      expect(result.current.messages[1]?.content).toBe("par"),
    );
    unmount();
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const message =
      useAssistantSessionStore.getState().sessions[KEY].messages[1];
    expect(message.content).toBe("par");
    expect(message.error).toBeUndefined();
  });

  it("drops every stored conversation on 401", async () => {
    useAssistantSessionStore.getState().setOpen("other", true);
    fetchMock.mockResolvedValue(jsonResponse(401, {}));
    const { result } = renderHook(() => useAssistantChat({ sessionKey: KEY }));
    await send(result, "hi");
    expect(useAssistantSessionStore.getState().sessions.other).toBeUndefined();
  });
});
