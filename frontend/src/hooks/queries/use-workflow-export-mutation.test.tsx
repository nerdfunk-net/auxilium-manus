import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryWrapper } from "@/test/query-wrapper";

import { useWorkflowExportMutation } from "./use-workflow-export-mutation";

const h = vi.hoisted(() => ({ apiCall: vi.fn(), save: vi.fn(), toast: vi.fn() }));

vi.mock("@/hooks/use-api", () => ({ useApi: () => ({ apiCall: h.apiCall }) }));
vi.mock("@/hooks/use-toast", () => ({ useToast: () => ({ toast: h.toast }) }));
vi.mock("@/lib/file-utils", () => ({ saveTextFile: h.save }));

const workflow = {
  name: "W",
  canvas_nodes: [
    {
      id: "s",
      data: {
        kind: "store-for-report",
        pluginConfig: { linked_reports: [{ report_id: 7, report_name: "Inventory" }] },
      },
    },
  ],
};
const report = { id: 7, name: "Inventory", description: null, sections: [], template_id: 2 };

function respond(failing: string[]) {
  h.apiCall.mockImplementation(async (path: string) => {
    if (failing.includes(path)) throw new Error("Forbidden");
    if (path === "workflows/1") return workflow;
    if (path.startsWith("credentials")) return { credentials: [] };
    if (path === "reports/definitions/7") return report;
    return { id: 2, name: "layout", category: "report" };
  });
}

async function exportWorkflow() {
  const { wrapper } = createQueryWrapper();
  const hook = renderHook(() => useWorkflowExportMutation(), { wrapper });
  await act(() => hook.result.current.mutateAsync(1));
  return hook;
}

const saved = () => JSON.parse(h.save.mock.calls[0][1] as string);

describe("useWorkflowExportMutation linked reports", () => {
  beforeEach(() => vi.clearAllMocks());

  it("downloads at once with the report and its template", async () => {
    respond([]);
    const hook = await exportWorkflow();
    expect(hook.result.current.pending).toBeNull();
    expect(saved().reports).toEqual([report]);
    expect(saved().templates.map((t: { id: number }) => t.id)).toEqual([2]);
  });

  it("waits for confirmation when a report cannot be read", async () => {
    respond(["reports/definitions/7"]);
    const hook = await exportWorkflow();
    await waitFor(() => expect(hook.result.current.pending).not.toBeNull());
    expect(h.save).not.toHaveBeenCalled();
    expect(hook.result.current.pending?.problems).toEqual([
      'Report "Inventory" will be left out: Forbidden',
    ]);
    act(() => hook.result.current.confirm());
    expect(saved().reports).toEqual([]);
    expect(hook.result.current.pending).toBeNull();
  });

  it("offers the default template when a report's template cannot be read", async () => {
    respond(["templates/2"]);
    const hook = await exportWorkflow();
    await waitFor(() => expect(hook.result.current.pending).not.toBeNull());
    act(() => hook.result.current.confirm());
    expect(saved().reports[0].template_id).toBeNull();
  });

  it("downloads nothing after cancel", async () => {
    respond(["reports/definitions/7"]);
    const hook = await exportWorkflow();
    await waitFor(() => expect(hook.result.current.pending).not.toBeNull());
    act(() => hook.result.current.cancel());
    expect(h.save).not.toHaveBeenCalled();
  });
});
