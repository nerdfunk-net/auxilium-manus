import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/lib/auth-store";

import { useWorkflowBuilderStore } from "../hooks/use-workflow-builder-store";
import type { PluginDefinition } from "../types/plugin-registry";
import { StepLibraryDialog } from "./step-library-dialog";

vi.mock("@/hooks/queries/use-pyats-sources-query", () => ({
  usePyATSSourcesQuery: () => ({ data: { sources: [] } }),
}));
vi.mock("@/hooks/queries/use-batfish-sources-query", () => ({
  useBatfishSourcesQuery: () => ({ data: { sources: [] } }),
}));
vi.mock("@/hooks/queries/use-secret-manager-connections-query", () => ({
  useSecretManagerConnectionsQuery: () => ({ data: { connections: [] } }),
}));

function plugin(id: string, name: string, required: string[]): PluginDefinition {
  return {
    id,
    name,
    overview: `${name} overview`,
    description: `${name} long description`,
    artifact_type: "command_execution",
    directory: id,
    enabled: true,
    requires: [],
    produces: [],
    consumes: [],
    requires_parsed: [],
    produces_parsed: [],
    outcomes: [{ name: "success" }],
    metadata: { configuration_input: [] },
    required_permissions: required,
  };
}

const PLUGINS = [
  plugin("run-command", "Run Command", ["netmiko:execute"]),
  plugin("log-message", "Log Message", []),
];

function signIn(permissions: string[]) {
  act(() =>
    useAuthStore.setState({
      user: {
        id: 1,
        username: "alice",
        is_active: true,
        must_change_password: false,
        roles: [],
        permissions,
      },
    }),
  );
}

function renderLibrary() {
  const onAddStep = vi.fn();
  render(
    <StepLibraryDialog
      isLoading={false}
      onAddStep={onAddStep}
      onAddStepAtPosition={vi.fn()}
      plugins={PLUGINS}
    />,
  );
  act(() => useWorkflowBuilderStore.getState().openStepLibrary(null));
  return { onAddStep };
}

beforeEach(() => {
  useWorkflowBuilderStore.getState().closeStepLibrary();
});
afterEach(() => {
  cleanup();
  act(() => useAuthStore.setState({ user: null }));
});

describe("Steps library and step permissions", () => {
  it("marks a step the user may not use and says which permission it needs", () => {
    signIn(["workflows:write"]);
    renderLibrary();

    const tile = screen.getByRole("button", { name: /Run Command/ });
    expect(tile.getAttribute("title")).toContain("netmiko:execute");
    fireEvent.click(tile);
    expect(screen.getByText(/needs the permission/i).textContent).toContain("netmiko:execute");
  });

  it("does not add such a step, by Add or by double-click", () => {
    signIn(["workflows:write"]);
    const { onAddStep } = renderLibrary();

    const tile = screen.getByRole("button", { name: /Run Command/ });
    fireEvent.click(tile);
    expect((screen.getByRole("button", { name: "Add" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.doubleClick(tile);
    expect(onAddStep).not.toHaveBeenCalled();
  });

  it("adds a step that needs nothing, whatever the user holds", () => {
    signIn([]);
    const { onAddStep } = renderLibrary();

    fireEvent.doubleClick(screen.getByRole("button", { name: "Log Message" }));
    expect(onAddStep).toHaveBeenCalledTimes(1);
  });

  it("adds the step for a user who holds the permission", () => {
    signIn(["netmiko:execute"]);
    const { onAddStep } = renderLibrary();

    const tile = screen.getByRole("button", { name: "Run Command" });
    expect(tile.getAttribute("title")).toBeNull();
    fireEvent.click(tile);
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(onAddStep).toHaveBeenCalledTimes(1);
    expect(onAddStep.mock.calls[0][0].kind).toBe("run-command");
  });

  it("still lets the user read about a step they cannot use", () => {
    signIn([]);
    renderLibrary();

    fireEvent.click(screen.getByRole("button", { name: /Run Command/ }));
    expect((screen.getByRole("button", { name: "Show step" }) as HTMLButtonElement).disabled).toBe(
      false,
    );
  });
});
