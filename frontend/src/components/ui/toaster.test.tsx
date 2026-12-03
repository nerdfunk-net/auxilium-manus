import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useToastStore } from "@/hooks/use-toast";

import { Toaster } from "./toaster";

beforeEach(() => {
  useToastStore.setState({ toasts: [] });
});

describe("Toaster", () => {
  it("shows the button of a toast; a click runs it and dismisses the toast", () => {
    const onClick = vi.fn();
    render(<Toaster />);
    act(() => {
      useToastStore.getState().addToast({
        id: "a",
        description: "saved elsewhere",
        action: { label: "Reload the newer version", onClick },
      });
    });

    fireEvent.click(
      screen.getByRole("button", { name: "Reload the newer version" }),
    );

    expect(onClick).toHaveBeenCalledTimes(1);
    expect(useToastStore.getState().toasts).toHaveLength(0);
  });

  it("shows no button for a plain toast", () => {
    render(<Toaster />);
    act(() => {
      useToastStore.getState().addToast({ id: "b", description: "done" });
    });

    expect(screen.getByText("done")).toBeTruthy();
    expect(screen.getAllByRole("button")).toHaveLength(1); // the dismiss cross only
  });
});
