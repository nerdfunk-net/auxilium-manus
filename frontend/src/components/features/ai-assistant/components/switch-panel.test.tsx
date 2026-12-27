import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SwitchPanel } from "./switch-panel";

const LAYOUT = {
  padding: 16,
  blocks: [{ prefix: "Gi1/0/", first: 1, count: 3, rows: 1, size: 22, gap: 6, x: 16, y: 16, names: null }],
};

afterEach(cleanup);

describe("SwitchPanel", () => {
  it("names every port with its state and marks more than colour", () => {
    const { container } = render(
      <SwitchPanel layout={LAYOUT} status={{ "Gi1/0/1": "up", "Gi1/0/2": "down" }} />,
    );

    expect(screen.getByRole("button", { name: "Gi1/0/1: up" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Gi1/0/3: unknown" })).toBeTruthy();
    expect(container.querySelectorAll('[data-mark="down"]')).toHaveLength(1);
  });

  it("selects a port by click and by keyboard", () => {
    const onPortClick = vi.fn();
    render(<SwitchPanel layout={LAYOUT} status={{}} onPortClick={onPortClick} />);

    fireEvent.click(screen.getByRole("button", { name: "Gi1/0/1: unknown" }));
    fireEvent.keyDown(screen.getByRole("button", { name: "Gi1/0/2: unknown" }), { key: "Enter" });

    expect(onPortClick.mock.calls).toEqual([["Gi1/0/1"], ["Gi1/0/2"]]);
  });
});
