import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ProfilePage } from "./profile-page";

let username: string | undefined = "tester";
const mutate = vi.fn((_values: unknown, options?: { onSuccess?: () => void }) =>
  options?.onSuccess?.(),
);
vi.mock("@/hooks/queries/use-auth-mutations", () => ({
  useChangePasswordMutation: () => ({ mutate, isPending: false }),
}));
vi.mock("@/lib/auth-store", () => ({
  useAuthStore: (selector: (state: unknown) => unknown) =>
    selector({ user: username ? { username } : null }),
}));

const fill = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe("ProfilePage", () => {
  beforeEach(() => {
    username = "tester";
    mutate.mockClear();
  });

  it("says nothing about the user until it is loaded", () => {
    username = undefined;
    render(<ProfilePage />);
    expect(screen.queryByText(/Signed in as/)).toBeNull();
  });

  it.each([
    ["short", "short", "Must be at least 12 characters"],
    ["new-password-123", "new-password-124", "Passwords do not match"],
  ])("rejects %s / %s", async (next, confirm, message) => {
    render(<ProfilePage />);
    fill("Current password", "old-password-123");
    fill("New password", next);
    fill("Confirm new password", confirm);
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));

    expect(await screen.findByText(message)).toBeTruthy();
    expect(mutate).not.toHaveBeenCalled();
  });

  it("keeps the fields when the change fails", async () => {
    mutate.mockImplementationOnce(() => undefined);
    render(<ProfilePage />);
    fill("Current password", "wrong-password-1");
    fill("New password", "new-password-123");
    fill("Confirm new password", "new-password-123");
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));

    await waitFor(() => expect(mutate).toHaveBeenCalledOnce());
    expect((screen.getByLabelText("Current password") as HTMLInputElement).value).toBe(
      "wrong-password-1",
    );
  });

  it("changes the password and clears the fields", async () => {
    render(<ProfilePage />);
    expect(screen.getByText("tester")).toBeTruthy();
    fill("Current password", "old-password-123");
    fill("New password", "new-password-123");
    fill("Confirm new password", "new-password-123");

    fireEvent.click(screen.getByRole("button", { name: "Change password" }));

    await waitFor(() => expect(mutate).toHaveBeenCalledOnce());
    expect(mutate.mock.calls[0][0]).toEqual({
      current_password: "old-password-123",
      new_password: "new-password-123",
    });
    await waitFor(() =>
      expect((screen.getByLabelText("Current password") as HTMLInputElement).value).toBe(""),
    );
  });
});
