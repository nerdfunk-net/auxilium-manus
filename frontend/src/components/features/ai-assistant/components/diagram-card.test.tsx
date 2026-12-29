import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { DiagramProposal } from "../types/ai-assistant";
import { renderDiagram } from "../utils/render-diagram";
import { DiagramCard } from "./diagram-card";

vi.mock("../utils/render-diagram", () => ({ renderDiagram: vi.fn() }));

const PROPOSAL: DiagramProposal = {
  kind: "diagram",
  summary: "Flowchart: Demo",
  format: "mermaid",
  title: "Demo",
  source: "flowchart TD\n  A-->B",
  state: "pending",
};

function setup() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <DiagramCard proposal={PROPOSAL} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("DiagramCard", () => {
  it("shows the title and the drawing", async () => {
    vi.mocked(renderDiagram).mockResolvedValue(
      '<svg data-testid="drawing"></svg>',
    );
    setup();

    expect(screen.getByText("Demo")).toBeTruthy();
    expect(await screen.findByTestId("drawing")).toBeTruthy();
  });

  it("enlarges the drawing in a dialog", async () => {
    vi.mocked(renderDiagram).mockResolvedValue(
      '<svg data-testid="drawing"></svg>',
    );
    setup();
    await screen.findByTestId("drawing");

    fireEvent.click(screen.getByRole("button", { name: "Enlarge" }));

    const dialog = await screen.findByRole("dialog");
    const description = document.getElementById(
      dialog.getAttribute("aria-describedby") ?? "",
    );
    expect(description?.textContent).toContain("Demo");
    // Each copy is drawn with its own id, so the two never share marker or style ids.
    const ids = vi.mocked(renderDiagram).mock.calls.map((call) => call[0]);
    expect(new Set(ids).size).toBe(2);
  });

  it("shows the source when it cannot be drawn", async () => {
    vi.mocked(renderDiagram).mockRejectedValue(new Error("boom"));
    setup();

    expect(await screen.findByText(/could not be drawn/)).toBeTruthy();
    expect(screen.getByText(/A-->B/)).toBeTruthy();
  });
});
