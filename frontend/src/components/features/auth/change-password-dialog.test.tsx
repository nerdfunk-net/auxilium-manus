import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ForcedChangePasswordDialog } from "./change-password-dialog";

vi.mock("@/hooks/queries/use-auth-mutations", () => ({
  useChangePasswordMutation: () => ({ mutate: vi.fn(), isPending: false }),
}));

describe("ForcedChangePasswordDialog", () => {
  it("cannot be dismissed", () => {
    render(<ForcedChangePasswordDialog />);

    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    fireEvent.pointerDown(document.body);

    expect(screen.getByRole("dialog")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /close|cancel/i })).toBeNull();
  });
});
