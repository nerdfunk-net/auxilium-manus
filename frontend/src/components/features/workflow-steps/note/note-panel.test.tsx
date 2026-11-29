import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NotePlugin } from "./index";

afterEach(cleanup);

const ConfigPanel = NotePlugin.ConfigPanel;

function renderPanel(config: Record<string, unknown>) {
  const onChange = vi.fn();
  const props = { config, onChange, nodeId: "n1" } as unknown as Parameters<
    typeof ConfigPanel
  >[0];
  render(<ConfigPanel {...props} />);
  return onChange;
}

describe("Note ConfigPanel", () => {
  it("writes nothing when opened", () => {
    expect(renderPanel({})).not.toHaveBeenCalled();
  });

  it("applies a toolbar format to the selected text, keeping every other key", () => {
    const onChange = renderPanel({ text: "hello world", font_size: 20 });
    const textarea = screen.getByLabelText("Note text") as HTMLTextAreaElement;
    textarea.setSelectionRange(0, 5);
    fireEvent.click(screen.getByRole("button", { name: "Bold" }));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        text: "**hello** world",
        font_size: 20,
        font_family: "sans",
        background_color: "#fef9c3",
        width: 280,
        height: 180,
      }),
    );
  });

  it("clamps the font size", () => {
    const onChange = renderPanel({ text: "x" });
    const [fontSize] = screen.getAllByRole("spinbutton");
    fireEvent.change(fontSize, { target: { value: "500" } });
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ font_size: 48 }));
  });

  it("writes a clamped saved size back when another field is edited", () => {
    const onChange = renderPanel({ text: "x", width: 1e21, font_size: 1e7 });
    fireEvent.change(screen.getByLabelText("Note text"), { target: { value: "y" } });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ text: "y", width: 2000, font_size: 48 }),
    );
  });

  it("keeps the color picker on a real color while the hex text is not one", () => {
    renderPanel({ text: "x", color: "red", background_color: "#FA0" });
    expect((screen.getByLabelText("Text color") as HTMLInputElement).value).toBe("#0f172a");
    expect((screen.getByLabelText("Note color") as HTMLInputElement).value).toBe("#ffaa00");
  });

  it("changes the note color", () => {
    const onChange = renderPanel({ text: "x" });
    fireEvent.change(screen.getByLabelText("Note color"), { target: { value: "#bae6fd" } });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ background_color: "#bae6fd" }),
    );
  });
});
