import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ConfirmFooter,
  ExpiredAlert,
  ProposalDecision,
} from "./proposal-card-parts";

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

type FooterProps = Partial<Parameters<typeof ConfirmFooter>[0]>;

function footer(props: FooterProps = {}) {
  const onRun = vi.fn();
  const onReject = vi.fn();
  const { container } = render(
    <ConfirmFooter
      runLabel="Run"
      pendingLabel="Running…"
      busyAction="run it"
      expired={false}
      busy={false}
      isPending={false}
      error={null}
      onRun={onRun}
      onReject={onReject}
      {...props}
    />,
  );
  return { onRun, onReject, container };
}

const run = () => screen.getByRole("button", { name: /^(Run|Generate)/ });
const reject = () => screen.getByRole("button", { name: "Reject" });
const WAIT = "Wait until the assistant has finished answering, then run it.";

describe("ConfirmFooter", () => {
  it("runs and rejects through the two buttons", () => {
    const { onRun, onReject } = footer();
    fireEvent.click(run());
    fireEvent.click(reject());
    expect(onRun).toHaveBeenCalledTimes(1);
    expect(onReject).toHaveBeenCalledTimes(1);
    expect(screen.queryByText(WAIT)).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("uses the run label it is given", () => {
    footer({ runLabel: "Generate" });
    expect(screen.getByRole("button", { name: "Generate" })).toBeTruthy();
  });

  it("says what to wait for while the assistant answers, and keeps Run off", () => {
    footer({ busy: true, busyAction: "generate it" });
    expect(
      screen.getByText(
        "Wait until the assistant has finished answering, then generate it.",
      ),
    ).toBeTruthy();
    expect((run() as HTMLButtonElement).disabled).toBe(true);
    expect((reject() as HTMLButtonElement).disabled).toBe(false);
  });

  it("shows the pending label, no wait note, and locks both buttons while the request is out", () => {
    footer({ busy: true, isPending: true });
    expect(screen.getByRole("button", { name: "Running…" })).toBeTruthy();
    expect(screen.queryByText(WAIT)).toBeNull();
    expect((run() as HTMLButtonElement).disabled).toBe(true);
    expect((reject() as HTMLButtonElement).disabled).toBe(true);
  });

  it("keeps Run off when the card says it is blocked or expired", () => {
    footer({ blocked: true });
    expect((run() as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    footer({ expired: true });
    expect((run() as HTMLButtonElement).disabled).toBe(true);
    cleanup();
    footer({ blocked: false });
    expect((run() as HTMLButtonElement).disabled).toBe(false);
  });

  it("shows an error, except next to the expired notice", () => {
    footer({ error: "The command could not be run" });
    expect(screen.getByText("The command could not be run")).toBeTruthy();
    cleanup();
    footer({ error: "The command could not be run", expired: true });
    expect(screen.queryByText("The command could not be run")).toBeNull();
  });
});

describe("ExpiredAlert", () => {
  it("says the proposal expired", () => {
    render(<ExpiredAlert />);
    expect(
      screen.getByText("This proposal expired. Ask the assistant again."),
    ).toBeTruthy();
  });
});
