import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DirectoryTree } from "./directory-tree";

const root = {
  name: "",
  path: "",
  children: [
    {
      name: "config",
      path: "config",
      children: [{ name: "sub", path: "config/sub", children: [] }],
    },
  ],
};

describe("DirectoryTree", () => {
  it("selects a directory on click and expands nested ones", () => {
    const onSelect = vi.fn();
    render(<DirectoryTree root={root} selectedPath="" onSelect={onSelect} />);

    expect(screen.queryByText("sub")).toBeNull();
    fireEvent.click(screen.getByLabelText("Expand config"));
    fireEvent.click(screen.getByText("sub"));
    expect(onSelect).toHaveBeenCalledWith("config/sub");

    fireEvent.click(screen.getByText("config"));
    expect(onSelect).toHaveBeenCalledWith("config");
  });
});
