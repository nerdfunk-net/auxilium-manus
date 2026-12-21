import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TimestampFields } from "./timestamp-fields";
import {
  createAttributeUpdate,
  type AttributeUpdate,
} from "./update-attribute-config";

const probe = vi.fn();

vi.mock("@/hooks/queries/use-update-attribute-mutations", () => ({
  useUpdateAttributeTimestampProbeMutation: () => ({
    mutateAsync: probe,
    isPending: false,
  }),
}));

function renderFields(initial: Partial<AttributeUpdate> = {}) {
  const value = createAttributeUpdate({ mode: "timestamp", ...initial });
  const onChange = vi.fn();
  const view = render(
    <TimestampFields value={value} onChange={onChange} fieldId="t" />,
  );
  return { value, onChange, view };
}

describe("TimestampFields preview", () => {
  beforeEach(() => {
    probe.mockReset();
  });

  it("shows the converted sample", async () => {
    probe.mockResolvedValue({
      parsed: true,
      source_text: "21-Dec-2026",
      destination_value: "2026-12-21",
    });
    renderFields();

    fireEvent.click(screen.getByRole("button", { name: "Preview" }));

    await waitFor(() =>
      expect(screen.getByText("21-Dec-2026 → 2026-12-21")).toBeTruthy(),
    );
    expect(probe).toHaveBeenCalledWith(
      expect.objectContaining({ output_format: "%Y-%m-%d", dayfirst: true }),
    );
  });

  it("drops the shown result when the sample changes", async () => {
    probe.mockResolvedValue({
      parsed: true,
      source_text: "21-Dec-2026",
      destination_value: "2026-12-21",
    });
    renderFields();
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    await waitFor(() => screen.getByText("21-Dec-2026 → 2026-12-21"));

    fireEvent.change(screen.getByLabelText("Sample timestamp"), {
      target: { value: "22-Dec-2026" },
    });

    expect(screen.queryByText("21-Dec-2026 → 2026-12-21")).toBeNull();
  });

  it("drops the shown result when an option changes", async () => {
    probe.mockResolvedValue({
      parsed: true,
      source_text: "21-Dec-2026",
      destination_value: "2026-12-21",
    });
    const { value, view } = renderFields();
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    await waitFor(() => screen.getByText("21-Dec-2026 → 2026-12-21"));

    view.rerender(
      <TimestampFields
        value={{ ...value, output_format: "%d.%m.%Y" }}
        onChange={vi.fn()}
        fieldId="t"
      />,
    );

    expect(screen.queryByText("21-Dec-2026 → 2026-12-21")).toBeNull();
  });

  it("shows the message of a rejected sample", async () => {
    probe.mockRejectedValue(
      new Error("source 'now() + 5x' is not a valid now() expression"),
    );
    renderFields();
    fireEvent.change(screen.getByLabelText("Sample timestamp"), {
      target: { value: "now() + 5x" },
    });

    fireEvent.click(screen.getByRole("button", { name: "Preview" }));

    await waitFor(() =>
      expect(screen.getByText(/not a valid now\(\) expression/)).toBeTruthy(),
    );
  });

  it("says so when the sample is not a timestamp", async () => {
    probe.mockResolvedValue({
      parsed: false,
      source_text: "2026",
      destination_value: null,
    });
    renderFields();

    fireEvent.click(screen.getByRole("button", { name: "Preview" }));

    await waitFor(() =>
      expect(screen.getByText(/Not a timestamp/)).toBeTruthy(),
    );
  });
});
