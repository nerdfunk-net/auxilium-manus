// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ItemLibraryDialog } from "./item-library-dialog";

function open(full = false) {
  const onAdd = vi.fn();
  render(<ItemLibraryDialog full={full} onAdd={onAdd} onClose={vi.fn()} />);
  return onAdd;
}
const button = (name: string | RegExp) => screen.getByRole("button", { name });

describe("ItemLibraryDialog", () => {
  it("adds the selected item", () => {
    const onAdd = open();
    expect(button("Add")).toHaveProperty("disabled", true);

    fireEvent.click(button("Frame"));
    fireEvent.click(button("Add"));

    expect(onAdd).toHaveBeenCalledWith("box");
  });

  it("adds by a double click", () => {
    const onAdd = open();

    fireEvent.doubleClick(button("Line"));

    expect(onAdd).toHaveBeenCalledWith("line");
  });

  it("has nothing under Device yet", () => {
    open();

    fireEvent.click(button(/^Device/));

    expect(screen.getByText("Nothing here yet.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Label" })).toBeNull();
  });

  it("searches, and drops a selection the search hides", () => {
    open();
    fireEvent.click(button("Label"));

    fireEvent.change(screen.getByRole("textbox", { name: "Search items" }), {
      target: { value: "fra" },
    });

    expect(screen.queryByRole("button", { name: "Label" })).toBeNull();
    expect(button("Frame")).toBeTruthy();
    expect(button("Add")).toHaveProperty("disabled", true);
  });

  it("refuses when the map holds no more of them", () => {
    const onAdd = open(true);

    fireEvent.doubleClick(button("Label"));

    expect(onAdd).not.toHaveBeenCalled();
    expect(button("Add")).toHaveProperty("disabled", true);
    expect(screen.getByText(/at most 200/)).toBeTruthy();
  });
});
