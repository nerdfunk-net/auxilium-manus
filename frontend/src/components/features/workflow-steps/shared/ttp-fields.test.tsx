import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { buildRunCommandConfig } from "../run-command/config";
import { TtpFields } from "./ttp-fields";

const query = vi.hoisted(() => ({
  result: { data: undefined, isLoading: false, isError: false } as {
    data?: { templates: string[]; problem: string | null };
    isLoading: boolean;
    isError: boolean;
  },
}));
vi.mock("@/hooks/queries/use-ttp-templates-query", () => ({
  useTtpTemplatesQuery: () => query.result,
}));
vi.mock("./ttp-source-select-dialog", () => ({ TtpSourceSelectDialog: () => null }));

afterEach(cleanup);

function show(template: string, templates: string[], problem: string | null = null) {
  query.result = { data: { templates, problem }, isLoading: false, isError: false };
  render(<TtpFields sourceId="lab" template={template} onPatch={() => {}} />);
}

describe("TtpFields", () => {
  it("says so when the saved template is no longer in the repository", () => {
    show("gone.ttp", ["a.ttp"]);
    expect(screen.getByText(/not in the repository/)).toBeTruthy();
    expect(screen.getByText("gone.ttp")).toBeTruthy();
  });

  it("shows why there are no templates", () => {
    show("", [], "The templates repository has no 'ttp/' folder");
    expect(screen.getByText(/no 'ttp\/' folder/)).toBeTruthy();
  });

  it("is quiet for a template that exists", () => {
    show("a.ttp", ["a.ttp"]);
    expect(screen.queryByText(/not in the repository/)).toBeNull();
  });
});

describe("run-command config", () => {
  it("keeps the TTP keys through later edits", () => {
    const first = buildRunCommandConfig(
      {},
      { parser: "ttp", ttp_source_id: "lab", ttp_template: "a.ttp" },
    );
    const next = buildRunCommandConfig(first, { dry_run: true });

    expect(next.parser).toBe("ttp");
    expect(next.ttp_source_id).toBe("lab");
    expect(next.ttp_template).toBe("a.ttp");
  });

  it("drops the parser in config mode", () => {
    const config = buildRunCommandConfig({ parser: "ttp" }, { execution_mode: "config_mode" });
    expect(config.parser).toBe("none");
  });
});
