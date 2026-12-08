import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  computeAskAttributeConfigs,
  invalidAnswersMessage,
} from "@/components/features/workflows/utils/ask-attributes";

import { AttributeAnswersField } from "./attribute-answers-field";

vi.mock("@/hooks/queries/use-get-nautobot-devices-field-values-query", () => ({
  useGetNautobotDevicesFieldValuesQuery: () => ({
    data: { values: [{ value: "lab" }, { value: "prod" }] },
    isLoading: false,
    isError: false,
  }),
}));
vi.mock("@/hooks/queries/use-inventory-custom-fields-query", () => ({
  useInventoryCustomFieldsQuery: () => ({
    data: { custom_fields: [{ name: "count", label: "Count", type: "integer" }] },
    isLoading: false,
    isError: false,
  }),
}));

afterEach(cleanup);

const CONFIG = computeAskAttributeConfigs([
  {
    id: "n1",
    data: {
      kind: "set-default-attributes",
      pluginConfig: {
        nautobot_source_id: "nb",
        attributes: {
          role: { enabled: true, value: "Core", ask: true },
          tags: { enabled: true, value: ["lab"], ask: true },
          custom_fields: { count: { enabled: true, value: 3, ask: true } },
        },
      },
    },
  },
]).n1;

function renderField() {
  const onChange = vi.fn();
  render(<AttributeAnswersField config={CONFIG} value={undefined} onChange={onChange} />);
  return onChange;
}

const last = (mock: ReturnType<typeof vi.fn>) => mock.mock.calls.at(-1)?.[0];

describe("AttributeAnswersField", () => {
  it("shows the saved values and reports every shown field", () => {
    const onChange = renderField();
    expect((screen.getByLabelText("Answer for Role") as HTMLInputElement).value).toBe("Core");

    fireEvent.click(screen.getByRole("checkbox", { name: "Tag: prod" }));

    expect(last(onChange)).toEqual({
      role: "Core",
      tags: ["lab", "prod"],
      custom_fields: { count: 3 },
    });
  });

  it("sends a cleared field as blank", () => {
    const onChange = renderField();
    fireEvent.change(screen.getByLabelText("Answer for Role"), { target: { value: "" } });
    expect(last(onChange).role).toBe("");
  });

  it("reports a value that does not fit its field as invalid", () => {
    const onChange = renderField();
    const input = screen.getByRole("textbox", { name: "Value of count" });

    fireEvent.change(input, { target: { value: "many" } });
    expect(invalidAnswersMessage(last(onChange))).toBe("Count must be a whole number.");
    expect(screen.getByRole("alert").textContent).toContain("whole number");

    fireEvent.change(input, { target: { value: "7" } });
    expect(last(onChange).custom_fields).toEqual({ count: 7 });
  });
});
