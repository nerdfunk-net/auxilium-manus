import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { PluginDefinition } from "../types/plugin-registry";
import { PluginDetails } from "./node-config-description-tab";

afterEach(cleanup);

function plugin(extra: Partial<PluginDefinition>): PluginDefinition {
  return {
    id: "read-from-file",
    name: "Read from File",
    overview: "",
    description: "",
    artifact_type: "x",
    directory: "read_from_file",
    enabled: true,
    requires: [],
    produces: [],
    consumes: [],
    requires_parsed: [],
    produces_parsed: [],
    outcomes: [],
    metadata: { configuration_input: [] },
    ...extra,
  };
}

describe("PluginDetails permissions", () => {
  it("lists the permissions a step always needs and those that depend on its configuration", () => {
    render(
      <PluginDetails
        plugin={plugin({
          required_permissions: ["netmiko:execute"],
          conditional_permissions: [
            { config_key: "source", equals: "git", require: ["git.files:read"] },
          ],
        })}
      />,
    );

    expect(screen.getByText("Permissions")).toBeTruthy();
    expect(screen.getByText("netmiko:execute")).toBeTruthy();
    expect(screen.getByText("git.files:read when source is git")).toBeTruthy();
  });

  it("shows no permissions section for a step that needs none", () => {
    render(<PluginDetails plugin={plugin({ required_permissions: [] })} />);
    expect(screen.queryByText("Permissions")).toBeNull();
  });

  it("shows no permissions section when the registry does not say", () => {
    render(<PluginDetails plugin={plugin({})} />);
    expect(screen.queryByText("Permissions")).toBeNull();
  });

  it("says that a step pushing to a repository's branch is admin only for sensitive ones", () => {
    render(
      <PluginDetails
        plugin={plugin({ writes_git_repository: { repository_key: "git_repository_id" } })}
      />,
    );

    expect(screen.getByText("Permissions")).toBeTruthy();
    const note = screen.getByText(/configured branch/);
    expect(note.textContent).toContain("templates");
    expect(note.textContent).toContain("administrator");
  });

  it("does not say it for a step that writes no repository", () => {
    render(<PluginDetails plugin={plugin({ required_permissions: ["netmiko:execute"] })} />);
    expect(screen.queryByText(/configured branch/)).toBeNull();
  });
});
