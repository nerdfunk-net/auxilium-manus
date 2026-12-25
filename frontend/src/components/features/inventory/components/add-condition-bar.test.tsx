import { render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";
import { describe, expect, it, vi } from "vitest";

import { AddConditionBar } from "./add-condition-bar";

function renderBar(currentField: string) {
  const props = {
    conditionTree: { type: "root", internalLogic: "AND", items: [] },
    currentField,
    currentOperator: "equals",
    currentValue: "",
    currentLogic: "AND",
    currentNegate: false,
    selectedCustomField: "",
    fieldOptions: [],
    operatorOptions: [],
    fieldValues: [],
    customFields: [],
    isLoadingFieldValues: false,
    isLoadingCustomFields: false,
    sourceReady: true,
    getCurrentTargetName: () => "Root",
    setCurrentValue: vi.fn(),
  };
  return render(
    <AddConditionBar {...(props as unknown as ComponentProps<typeof AddConditionBar>)} />,
  );
}

describe("AddConditionBar value control", () => {
  it("offers no free text for contact / team, even with an empty list", () => {
    renderBar("contact_team");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.getByText("Choose contact or team...")).toBeTruthy();
  });

  it("offers no free text for tenant, even with an empty list", () => {
    renderBar("tenant");
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("keeps the text box for other fields without a value list", () => {
    renderBar("name");
    expect(screen.getByRole("textbox")).toBeTruthy();
  });
});
