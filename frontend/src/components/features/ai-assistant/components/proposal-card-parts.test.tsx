import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ProposalDecision } from "./proposal-card-parts";

afterEach(cleanup);

function setup(state: "pending" | "applied" | "rejected", wrap = false) {
  const onApply = vi.fn();
  const onReject = vi.fn();
  const { container } = render(
    <ProposalDecision
      state={state}
      applyLabel="Apply to editor"
      appliedText="Applied to the editor."
      hint="Not saved until you save."
      onApply={onApply}
      onReject={onReject}
      wrap={wrap}
    />,
  );
  return { onApply, onReject, container };
}

describe("ProposalDecision", () => {
  it("offers Apply and Reject with the hint while the card is pending", () => {
    const { onApply, onReject } = setup("pending");

    expect(screen.getByText("Not saved until you save.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Apply to editor" }));
    fireEvent.click(screen.getByRole("button", { name: "Reject" }));

    expect(onApply).toHaveBeenCalledTimes(1);
    expect(onReject).toHaveBeenCalledTimes(1);
  });

  it("says what happened once it was applied, with no buttons", () => {
    setup("applied");

    expect(screen.getByText("Applied to the editor.")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText("Not saved until you save.")).toBeNull();
  });

  it("says Rejected once it was rejected, with no buttons", () => {
    setup("rejected");

    expect(screen.getByText("Rejected.")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("lets the row wrap only when asked to", () => {
    expect(
      setup("pending", true).container.firstElementChild?.className,
    ).toContain("flex-wrap");
    cleanup();
    expect(
      setup("pending").container.firstElementChild?.className,
    ).not.toContain("flex-wrap");
  });
});
