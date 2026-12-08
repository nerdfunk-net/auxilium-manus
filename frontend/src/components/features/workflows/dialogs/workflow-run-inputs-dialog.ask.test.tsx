import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { computeAskAttributeConfigs } from "../utils/ask-attributes";
import { WorkflowRunInputsDialog } from "./workflow-run-inputs-dialog";

vi.mock("@/hooks/queries/use-get-nautobot-devices-field-values-query", () => ({
  useGetNautobotDevicesFieldValuesQuery: () => ({ isLoading: false, isError: false }),
}));
vi.mock("@/hooks/queries/use-inventory-custom-fields-query", () => ({
  useInventoryCustomFieldsQuery: () => ({ isLoading: false, isError: false }),
}));

afterEach(cleanup);

const CONFIGS = computeAskAttributeConfigs([
  {
    id: "n1",
    data: {
      kind: "set-default-attributes",
      title: "Defaults",
      pluginConfig: { attributes: { role: { enabled: true, value: "Core", ask: true } } },
    },
  },
]);

describe("WorkflowRunInputsDialog with asked attributes", () => {
  it("is labelled with the step and submits the shown answers", async () => {
    const onSubmit = vi.fn();
    render(
      <WorkflowRunInputsDialog
        open
        staticAttributes={[{ name: "n1", type: "attributes", required: false }]}
        askConfigs={CONFIGS}
        onOpenChange={() => undefined}
        onSubmit={onSubmit}
      />,
    );

    expect(screen.getByText("Defaults")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Run" }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledWith({ n1: { role: "Core" } }));
  });
});
