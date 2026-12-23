import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { GlossaryFilter } from "@/components/features/ai-assistant/types/ai-assistant";

import { GlossaryFilterEditor } from "./glossary-filter-editor";

vi.mock("@/components/ui/select", () => import("@/test/native-select-mock"));
vi.mock("@/hooks/queries/use-get-nautobot-devices-field-values-query", () => ({
  useGetNautobotDevicesFieldValuesQuery: ({ field }: { field: string }) => ({
    data:
      field === "contact_team"
        ? { values: [{ value: "team:noc", label: "noc (Team)" }] }
        : undefined,
  }),
}));

const ALL_DEVICES = { field: "all_devices", operator: "equals", value: "true" };

const filter = (
  conditions: GlossaryFilter["conditions"],
  groups: GlossaryFilter["groups"] = [],
): GlossaryFilter => ({ logic: "AND", conditions, groups });

function renderEditor(value: GlossaryFilter) {
  const onChange = vi.fn();
  render(<GlossaryFilterEditor value={value} sourceId="src" onChange={onChange} />);
  return onChange;
}

/** The field select is the second <select> (the first is the "Match" logic). */
const fieldSelect = () => document.querySelectorAll("select")[1] as HTMLSelectElement;

describe("GlossaryFilterEditor: All Devices", () => {
  it("offers All Devices as a field", () => {
    renderEditor(filter([{ field: "role", operator: "equals", value: "" }]));
    expect(Array.from(fieldSelect().options).map((o) => o.value)).toContain("all_devices");
  });

  it("shows an existing All Devices condition as All Devices, not as another field", () => {
    renderEditor(filter([ALL_DEVICES]));
    expect(fieldSelect().value).toBe("all_devices");
  });

  it("has no editable value box for All Devices", () => {
    renderEditor(filter([ALL_DEVICES]));
    expect(screen.queryByLabelText("Condition 1 value")).toBeNull();
    expect(screen.getByText("Selects every device")).toBeTruthy();
  });

  it("sets the fixed value and the equals operator when All Devices is picked", () => {
    const onChange = renderEditor(filter([{ field: "role", operator: "equals", value: "x" }]));
    fireEvent.change(fieldSelect(), { target: { value: "all_devices" } });
    expect(onChange).toHaveBeenCalledWith(filter([ALL_DEVICES]));
  });

  it("still shows the value box for an ordinary field", () => {
    renderEditor(filter([{ field: "role", operator: "equals", value: "core" }]));
    expect((screen.getByLabelText("Condition 1 value") as HTMLInputElement).value).toBe("core");
  });

  it("leaves a negated group next to All Devices alone", () => {
    const value = filter(
      [ALL_DEVICES],
      [
        {
          logic: "AND",
          negate: true,
          conditions: [{ field: "location", operator: "equals", value: "lab" }],
        },
      ],
    );
    renderEditor(value);
    const exclude = screen.getByLabelText("Exclude group 1") as HTMLInputElement;
    expect(exclude.getAttribute("aria-checked") ?? String(exclude.checked)).toBe("true");
  });
});

describe("GlossaryFilterEditor: Contact / Team", () => {
  it("offers the field and only the equals operator", () => {
    renderEditor(filter([{ field: "contact_team", operator: "equals", value: "team:noc" }]));
    expect(fieldSelect().value).toBe("contact_team");
    const operator = document.querySelectorAll("select")[2] as HTMLSelectElement;
    expect(Array.from(operator.options).map((o) => o.value)).toEqual(["equals"]);
  });
});

describe("GlossaryFilterEditor: Contact / Team value", () => {
  const condition = (value: string) => ({ field: "contact_team", operator: "equals", value });

  it("picks from labelled names and stores the token", () => {
    const onChange = renderEditor(filter([condition("")]));
    expect(screen.queryByRole("textbox", { name: "Condition 1 value" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Condition 1 value" }));
    fireEvent.click(screen.getByRole("button", { name: "noc (Team)" }));
    expect(onChange).toHaveBeenCalledWith(filter([condition("team:noc")]));
  });

  it("still shows a stored name that Nautobot no longer lists", () => {
    renderEditor(filter([condition("contact:Gone")]));
    expect(screen.getByRole("button", { name: "Condition 1 value" }).textContent).toContain(
      "Gone (Contact)",
    );
  });
});
