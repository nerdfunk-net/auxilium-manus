import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AssignNautobotContactPlugin } from "./index";

vi.mock("@/hooks/queries/use-nautobot-source-credentials", () => ({
  useNautobotSourceCredentials: () => ({
    isReady: true,
    isLoading: false,
    url: "http://nb",
  }),
}));
vi.mock("@/hooks/queries/use-nautobot-statuses-query", () => ({
  useNautobotStatusesQuery: () => ({ data: [], isError: false }),
}));
vi.mock("@/hooks/queries/use-nautobot-contacts-query", () => ({
  useNautobotContactsQuery: () => ({
    data: { contacts: [], teams: [] },
    isError: false,
  }),
  useNautobotContactRolesQuery: () => ({ data: [], isError: false }),
}));
vi.mock("../shared/nautobot-source-select-dialog", () => ({
  NautobotSourceSelectDialog: () => null,
}));

afterEach(cleanup);

function renderPanel(config: Record<string, unknown>) {
  const onChange = vi.fn();
  const { ConfigPanel } = AssignNautobotContactPlugin;
  render(
    <ConfigPanel
      nodeId="n1"
      config={config}
      onChange={onChange}
      onPreview={() => undefined}
    />,
  );
  return onChange;
}

const ENTRY = {
  kind: "team",
  id: "t1",
  name: "Ops",
  role_id: "r1",
  role_name: "Admin",
  status_id: "s1",
  status_name: "Active",
};

describe("AssignNautobotContact ConfigPanel", () => {
  it("adds an empty entry", () => {
    const onChange = renderPanel({ nautobot_source_id: "nb" });
    fireEvent.click(
      screen.getByRole("button", { name: /add contact or team/i }),
    );
    expect(onChange.mock.calls[0]?.[0].assignments).toHaveLength(1);
  });

  it("removes an entry", () => {
    const onChange = renderPanel({
      nautobot_source_id: "nb",
      assignments: [ENTRY],
    });
    fireEvent.click(screen.getByRole("button", { name: "Remove entry 1" }));
    expect(onChange.mock.calls[0]?.[0].assignments).toEqual([]);
  });

  it("warns that replace removes the others", () => {
    renderPanel({ mode: "replace", assignments: [ENTRY] });
    expect(
      screen.getByText(/removes every other contact and team/i),
    ).toBeTruthy();
    expect(screen.queryByText(/each entry needs/i)).toBeNull();
  });
});
