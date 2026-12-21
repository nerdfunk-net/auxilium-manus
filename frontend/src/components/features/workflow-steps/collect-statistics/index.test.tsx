import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CollectStatisticsPlugin } from "@/components/features/workflow-steps/collect-statistics";

afterEach(cleanup);

describe("Collect Statistics statistic field", () => {
  it("saves the name trimmed when the field loses focus", () => {
    const onChange = vi.fn();
    const Panel = CollectStatisticsPlugin.ConfigPanel;
    render(
      <Panel
        config={{ result: "success", statistic: "Backup " }}
        nodeId="n1"
        onChange={onChange}
        onPreview={vi.fn()}
      />,
    );
    fireEvent.blur(screen.getByPlaceholderText("e.g. Config backup"));
    expect(onChange).toHaveBeenCalledWith({ result: "success", statistic: "Backup" });
  });

  it("does not rewrite a name that is already trimmed", () => {
    const onChange = vi.fn();
    const Panel = CollectStatisticsPlugin.ConfigPanel;
    render(
      <Panel
        config={{ result: "success", statistic: "Backup" }}
        nodeId="n1"
        onChange={onChange}
        onPreview={vi.fn()}
      />,
    );
    fireEvent.blur(screen.getByPlaceholderText("e.g. Config backup"));
    expect(onChange).not.toHaveBeenCalled();
  });
});
