import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryWrapper } from "@/test/query-wrapper";

import { WORKFLOW_EXPORT_FORMAT } from "../types/workflow-export";
import { parseWorkflowExportFile } from "../utils/workflow-import";
import { WorkflowGalleryDialog } from "./workflow-gallery-dialog";
import { WorkflowImportDialog } from "./workflow-import-dialog";

const h = vi.hoisted(() => ({
  definitions: { data: [] as unknown[], isLoading: false, isError: false },
}));

const raw = {
  export_format: WORKFLOW_EXPORT_FORMAT,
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
  canvas_edges: [],
  canvas_groups: [],
  reports: [
    { id: 7, name: "Inventory", sections: [] },
    { id: 8, name: "Unlinked", sections: [] },
  ],
};

vi.mock("@/hooks/queries/use-report-definitions-query", () => ({
  useReportDefinitionsQuery: () => h.definitions,
}));
vi.mock("@/lib/auth-store", () => ({
  useAuthStore: (select: (s: unknown) => unknown) =>
    select({ user: { permissions: ["reports:read", "reports:write"], roles: [] } }),
}));
vi.mock("@/hooks/use-api", () => ({ useApi: () => ({ apiCall: vi.fn(async () => raw) }) }));
vi.mock("@/hooks/use-toast", () => ({ useToast: () => ({ toast: vi.fn() }) }));
vi.mock("@/hooks/queries/use-workflow-mutations", () => ({
  useWorkflowMutations: () => ({
    createWorkflow: { isPending: false },
    updateWorkflow: { isPending: false },
  }),
}));
vi.mock("@/hooks/queries/use-workflow-check-name", () => ({
  useWorkflowCheckNameMutation: () => ({}),
}));
vi.mock("@/hooks/queries/use-workflow-gallery-query", () => ({
  useWorkflowGalleryListQuery: () => ({
    data: { items: [{ id: "w", name: "Example" }] },
    isLoading: false,
  }),
}));
vi.mock("@/components/features/templates/hooks/use-templates-query", () => ({
  useTemplatesQuery: () => ({ data: { templates: [] }, isLoading: false }),
}));
vi.mock("../hooks/use-workflow-import-remap", () => {
  const remap = {
    canProceed: true,
    credential: { requirements: [] },
    databaseIds: [],
    sources: [],
    resetRemapState: () => {},
  };
  return { useWorkflowImportRemap: () => remap };
});
vi.mock("./workflow-import-database-id-remap", () => ({
  WorkflowImportDatabaseIdRemap: () => null,
}));
vi.mock("./workflow-import-source-remap", () => ({ WorkflowImportSourceRemap: () => null }));
vi.mock("./workflow-import-file-field", () => ({
  WorkflowImportFileField: ({ onParsed }: { onParsed: (file: unknown) => void }) => (
    <button type="button" onClick={() => onParsed(parseWorkflowExportFile(raw))}>
      choose file
    </button>
  ),
}));

async function openImport() {
  const { wrapper } = createQueryWrapper();
  render(<WorkflowImportDialog open onClose={vi.fn()} />, { wrapper });
  fireEvent.click(screen.getByText("choose file"));
}

async function openGallery() {
  const { wrapper } = createQueryWrapper();
  render(<WorkflowGalleryDialog open onClose={vi.fn()} />, { wrapper });
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "Import Selected (1)" }));
}

describe.each([
  ["import dialog", openImport],
  ["gallery dialog", openGallery],
])("%s linked reports", (_label, open) => {
  beforeEach(() => {
    h.definitions = { data: [], isLoading: false, isError: false };
  });

  it("announces only the reports a step links", async () => {
    await open();
    expect(await screen.findByText("Will be created: Inventory")).toBeTruthy();
    expect(screen.queryByText(/Unlinked/)).toBeNull();
  });

  it("says so and blocks the import when the reports cannot be loaded", async () => {
    h.definitions = { data: [], isLoading: false, isError: true };
    await open();
    expect(await screen.findByText(/could not be loaded/)).toBeTruthy();
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Import" })).toHaveProperty("disabled", true),
    );
  });
});
