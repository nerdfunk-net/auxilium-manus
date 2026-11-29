import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { LabelPlugin } from "./index";

afterEach(cleanup);

const ConfigPanel = LabelPlugin.ConfigPanel;

function renderPanel(config: Record<string, unknown>) {
  const onChange = vi.fn();
  const props = { config, onChange, nodeId: "l1" } as unknown as Parameters<
    typeof ConfigPanel
  >[0];
  render(<ConfigPanel {...props} />);
  return onChange;
}

describe("Label ConfigPanel", () => {
  it("writes nothing when opened", () => {
    expect(renderPanel({})).not.toHaveBeenCalled();
  });

  it("writes a clamped saved size back when another field is edited", () => {
    const onChange = renderPanel({ text: "x", width: 1e21, font_size: 1e7 });
    fireEvent.change(screen.getByPlaceholderText("Label"), { target: { value: "y" } });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ text: "y", width: 2000, font_size: 96 }),
    );
  });

  it("clamps a typed width", () => {
    const onChange = renderPanel({ text: "x" });
    const width = screen.getAllByRole("spinbutton")[1];
    fireEvent.change(width, { target: { value: "99999" } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ width: 2000 }));
  });

  it("keeps the color picker on a real color while the hex text is not one", () => {
    renderPanel({ text: "x", color: "red" });
    expect((screen.getByLabelText("Text color") as HTMLInputElement).value).toBe("#0f172a");
  });

  it("writes a picked color", () => {
    const onChange = renderPanel({ text: "x" });
    fireEvent.change(screen.getByLabelText("Text color"), { target: { value: "#bae6fd" } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ color: "#bae6fd" }));
  });
});
