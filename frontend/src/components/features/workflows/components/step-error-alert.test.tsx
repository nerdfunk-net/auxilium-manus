import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { ErrorCategoryIcon, StepErrorAlert } from "./step-error-alert";

afterEach(cleanup);

describe("StepErrorAlert", () => {
  it("shows a permission failure as such, with the message as written", () => {
    render(
      <StepErrorAlert
        message="Step 'Run Command' needs the permission 'netmiko:execute', which the user this run acts for does not hold."
        category="permission"
        errorId="e-1"
      />,
    );
    expect(screen.getByText("Permission denied")).toBeTruthy();
    expect(screen.getByText(/needs the permission 'netmiko:execute'/)).toBeTruthy();
    expect(screen.getByText(/ask an administrator/i)).toBeTruthy();
    expect(screen.queryByText("Unexpected error")).toBeNull();
  });

  it("still labels the other categories", () => {
    const { rerender } = render(
      <StepErrorAlert message="bad input" category="configuration" errorId={null} />,
    );
    expect(screen.getByText("Configuration error")).toBeTruthy();
    rerender(<StepErrorAlert message="boom" category="execution" errorId={null} />);
    expect(screen.getByText("Step failed")).toBeTruthy();
  });

  it("falls back to the unexpected-error look for a run without a category", () => {
    render(<StepErrorAlert message="old run" category={null} errorId={null} />);
    expect(screen.getByText("Unexpected error")).toBeTruthy();
  });

  it("has a compact icon for a permission failure", () => {
    const { container } = render(<ErrorCategoryIcon category="permission" className="size-3" />);
    expect(container.querySelector("svg")).not.toBeNull();
  });
});
