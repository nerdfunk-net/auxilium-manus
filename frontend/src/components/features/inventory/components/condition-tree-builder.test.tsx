import { fireEvent, render, screen, within } from "@testing-library/react";
import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";

import type { ConditionGroup, ConditionItem, ConditionTree } from "../types/device-selector";
import { ALL_DEVICES_OR_MESSAGE } from "../utils/all-devices-conflicts";
import { ConditionTreeBuilder } from "./condition-tree-builder";

const item = (field: string, operator = "equals", value = "true"): ConditionItem => ({
  id: `${field}-${operator}`,
  field,
  operator,
  value,
});

const tree = (
  internalLogic: "AND" | "OR",
  ...items: (ConditionItem | ConditionGroup)[]
): ConditionTree => ({
  type: "root",
  internalLogic,
  items,
});

function renderBuilder(
  conditionTree: ConditionTree,
  currentField = "",
  overrides: Record<string, unknown> = {},
) {
  const noop = vi.fn();
  const props = {
    conditionTree,
    setConditionTree: noop,
    currentGroupPath: [],
    setCurrentGroupPath: noop,
    addConditionToTree: noop,
    addGroup: noop,
    removeItemFromTree: noop,
    updateGroupLogic: noop,
    findGroupPath: () => null,
    currentField,
    setCurrentField: noop,
    currentOperator: "equals",
    setCurrentOperator: noop,
    currentValue: currentField === "all_devices" ? "true" : "",
    setCurrentValue: noop,
    currentLogic: "AND",
    setCurrentLogic: noop,
    currentNegate: false,
    setCurrentNegate: noop,
    fieldOptions: [
      { value: "all_devices", label: "All Devices" },
      { value: "location", label: "Location" },
    ],
    operatorOptions: [{ value: "equals", label: "Equals" }],
    fieldValues: [],
    customFields: [],
    handleFieldChange: noop,
    handleOperatorChange: noop,
    handleCustomFieldSelect: noop,
    selectedCustomField: "",
    isLoadingFieldValues: false,
    isLoadingCustomFields: false,
    sourceReady: true,
    onPreview: noop,
    isLoadingPreview: false,
    showActions: true,
    showSaveLoad: true,
    loadedInventoryName: "inv",
    onSaveCurrent: noop,
    isSavingCurrent: false,
    onOpenSaveAsModal: noop,
    onOpenLoadModal: noop,
    onOpenManageModal: noop,
    onShowHelp: noop,
    onShowLogicalTree: noop,
    selectionMode: false,
    onToggleSelectionMode: noop,
  };
  return render(<ConditionTreeBuilder {...({ ...props, ...overrides } as unknown as ComponentProps<typeof ConditionTreeBuilder>)} />);
}

const button = (name: RegExp) => screen.getByRole("button", { name }) as HTMLButtonElement;

describe("ConditionTreeBuilder with All Devices", () => {
  it("lets All Devices AND an exclusion be previewed and saved", () => {
    renderBuilder(tree("AND", item("all_devices"), item("location", "not_equals", "City A")));
    expect(screen.queryByText(ALL_DEVICES_OR_MESSAGE)).toBeNull();
    expect(button(/preview results/i).disabled).toBe(false);
    expect(button(/^save$/i).disabled).toBe(false);
    expect(button(/save as/i).disabled).toBe(false);
  });

  it("warns and blocks preview and save when the connector is OR", () => {
    renderBuilder(tree("OR", item("all_devices"), item("location", "not_equals", "City A")));
    expect(screen.getByText(ALL_DEVICES_OR_MESSAGE)).toBeTruthy();
    expect(button(/preview results/i).disabled).toBe(true);
    expect(button(/^save$/i).disabled).toBe(true);
    expect(button(/save as/i).disabled).toBe(true);
  });

  it("shows no editable value box once All Devices is the field", () => {
    renderBuilder(tree("AND"), "all_devices");
    expect(screen.getByText("Selects every device")).toBeTruthy();
    expect(screen.queryByPlaceholderText(/enter all_devices/i)).toBeNull();
    expect(screen.queryByDisplayValue("Every device")).toBeNull();
  });
});

describe("ConditionTreeBuilder group badges", () => {
  const group = (logic: ConditionGroup["logic"]): ConditionGroup => ({
    id: `g-${logic}`,
    type: "group",
    logic,
    internalLogic: "AND",
    items: [item("name", "contains", "switch")],
  });

  const groupElement = () => screen.getByRole("group", { name: /condition group/i });

  it("shows NOT on a negated group that is the first item at the root", () => {
    renderBuilder(tree("AND", group("NOT"), item("all_devices")));
    expect(within(groupElement()).getByText("NOT")).toBeTruthy();
  });

  it("shows no connector badge on a first root group that is not negated", () => {
    renderBuilder(tree("AND", group("AND"), item("all_devices")));
    const badges = within(groupElement());
    expect(badges.queryByText("AND")).toBeNull();
    expect(badges.queryByText("NOT")).toBeNull();
  });
});

describe("ConditionTreeBuilder Add Condition with Negate", () => {
  const add = (currentNegate: boolean) => {
    const addConditionToTree = vi.fn();
    renderBuilder(tree("AND"), "name", {
      addConditionToTree,
      currentNegate,
      currentValue: "switch",
      currentOperator: "contains",
    });
    fireEvent.click(screen.getByTitle("Add Condition"));
    return addConditionToTree;
  };

  it("passes Negate on when it is ticked", () => {
    expect(add(true)).toHaveBeenCalledWith("name", "contains", "switch", true);
  });

  it("clears the Negate box after adding a condition", () => {
    const setCurrentNegate = vi.fn();
    renderBuilder(tree("AND"), "name", {
      currentNegate: true,
      setCurrentNegate,
      currentValue: "switch",
      currentOperator: "contains",
    });
    fireEvent.click(screen.getByTitle("Add Condition"));
    expect(setCurrentNegate).toHaveBeenCalledWith(false);
  });

  it("clears the Negate box after adding a group", () => {
    const setCurrentNegate = vi.fn();
    const addGroup = vi.fn();
    renderBuilder(tree("AND"), "", { currentNegate: true, setCurrentNegate, addGroup });
    fireEvent.click(screen.getByTitle("Add Group"));
    expect(addGroup).toHaveBeenCalledWith("AND", true);
    expect(setCurrentNegate).toHaveBeenCalledWith(false);
  });

  it("passes no negation when it is not ticked", () => {
    expect(add(false)).toHaveBeenCalledWith("name", "contains", "switch", false);
  });
});
