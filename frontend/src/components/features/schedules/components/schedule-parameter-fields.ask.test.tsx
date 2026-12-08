import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { computeAskAttributeConfigs } from "@/components/features/workflows/utils/ask-attributes";

import { ScheduleParameterFields } from "./schedule-parameter-fields";

vi.mock("@/hooks/queries/use-saved-inventories-query", () => ({
  useSavedInventoriesQuery: () => ({ data: [], isLoading: false }),
}));
vi.mock("@/hooks/use-has-permission", () => ({ useHasPermission: () => false }));
vi.mock("@/components/features/settings/credentials/hooks/use-credentials-query", () => ({
  useCredentialsQuery: () => ({ data: undefined }),
}));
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

describe("ScheduleParameterFields with asked attributes", () => {
  it("shows the answer stored on the schedule and reports a change", () => {
    const onChange = vi.fn();
    render(
      <ScheduleParameterFields
        attributes={[{ name: "n1", type: "attributes", required: false }]}
        values={{ n1: { role: "Edge" } }}
        askConfigs={CONFIGS}
        onChange={onChange}
      />,
    );

    expect(screen.getByText("Defaults")).toBeTruthy();
    const input = screen.getByLabelText("Answer for Role") as HTMLInputElement;
    expect(input.value).toBe("Edge");
    fireEvent.change(input, { target: { value: "Access" } });

    expect(onChange).toHaveBeenCalledWith({ n1: { role: "Access" } });
  });

  it("says that an input the schedule does not store is not an answer", () => {
    render(
      <ScheduleParameterFields
        attributes={[{ name: "n1", type: "attributes", required: false }]}
        values={{}}
        askConfigs={CONFIGS}
        keepsUnstored
        onChange={() => undefined}
      />,
    );
    expect(screen.getByText(/Not set on this schedule/)).toBeTruthy();
  });
});
