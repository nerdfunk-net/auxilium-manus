import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DeviceWindowFields, storedWindowValue } from "./device-window-fields";

function renderFields(config: Record<string, unknown>) {
  const onChange = vi.fn();
  render(<DeviceWindowFields config={config} onChange={onChange} />);
  return onChange;
}

describe("storedWindowValue", () => {
  it("removes the key only for an empty field", () => {
    expect(storedWindowValue("")).toBeUndefined();
    expect(storedWindowValue("  ")).toBeUndefined();
  });

  it("stores plain whole numbers as numbers", () => {
    expect(storedWindowValue("50")).toBe(50);
    expect(storedWindowValue("-1")).toBe(-1);
  });

  it("keeps unfinished text as typed, never NaN (R-01)", () => {
    for (const text of ["50e", "-", "1.", "abc"]) {
      expect(storedWindowValue(text)).toBe(text);
    }
  });
});

describe("DeviceWindowFields", () => {
  it("is a text input, so unfinished numbers reach onChange (R-01)", () => {
    renderFields({ limit: 50 });
    expect(screen.getByLabelText("limit").getAttribute("type")).toBe("text");
  });

  it("keeps an unfinished limit instead of deleting it (R-01)", () => {
    const onChange = renderFields({ limit: 50, offset: 0 });

    fireEvent.change(screen.getByLabelText("limit"), { target: { value: "50e" } });

    expect(onChange).toHaveBeenCalledWith({ limit: "50e", offset: 0 });
  });

  it("removes the key when the field is cleared", () => {
    const onChange = renderFields({ limit: 50, offset: 3 });

    fireEvent.change(screen.getByLabelText("limit"), { target: { value: "" } });

    expect(onChange).toHaveBeenCalledWith({ offset: 3 });
  });

  it("shows an error for a value the run rejects", () => {
    renderFields({ limit: "50e" });
    expect(screen.getByRole("alert").textContent).toContain("Limit must be a whole number");
    expect(screen.getByLabelText("limit").getAttribute("aria-invalid")).toBe("true");
  });

  it("shows no error for empty fields", () => {
    renderFields({});
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
