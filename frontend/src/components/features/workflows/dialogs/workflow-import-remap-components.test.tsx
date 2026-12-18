import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Credential } from "@/components/features/settings/credentials/types";

import { WorkflowImportCredentialRemap } from "./workflow-import-credential-remap";
import { WorkflowImportDatabaseIdRemap } from "./workflow-import-database-id-remap";
import { WorkflowImportNautobotIdWarning } from "./workflow-import-nautobot-id-warning";
import { WorkflowImportReferenceRemap } from "./workflow-import-reference-remap";

const noop = () => undefined;

describe("WorkflowImportReferenceRemap", () => {
  const base = {
    title: "Git repository mapping",
    description: "d",
    requirements: [{ key: "7", label: "Repository #7" }],
    options: [],
    value: {},
    onChange: noop,
    emptyMessage: "No git repositories configured. Add one in Settings → Git Repositories first.",
  };

  // "Leave empty" must not turn a failed list into an answer: the user is told, and nothing is offered.
  it("offers no choice, not even leave-empty, when the list could not be loaded", () => {
    render(<WorkflowImportReferenceRemap {...base} allowEmpty loadFailed />);
    expect(screen.getByText(/could not be loaded/)).toBeTruthy();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("still offers leave-empty when the list loaded and is empty", () => {
    render(<WorkflowImportReferenceRemap {...base} allowEmpty />);
    expect(screen.getByRole("combobox")).toBeTruthy();
  });

  it("tells the user to add one when the list loaded and is empty", () => {
    render(<WorkflowImportReferenceRemap {...base} />);
    expect(screen.getByText(/Add one in Settings → Git Repositories/)).toBeTruthy();
  });

  // The advice to "add one in Settings" is wrong for someone who cannot even view the list.
  it("explains a permission problem instead when the list could not be loaded", () => {
    render(<WorkflowImportReferenceRemap {...base} loadFailed />);
    expect(screen.queryByText(/Add one in Settings/)).toBeNull();
    expect(screen.getByText(/could not be loaded, probably because you don't have permission/)).toBeTruthy();
  });

  it("shows the selector when options exist, even if loadFailed was set before", () => {
    render(
      <WorkflowImportReferenceRemap
        {...base}
        options={[{ value: "1", label: "configs (device_configs)" }]}
      />,
    );
    expect(screen.getByText("Repository #7")).toBeTruthy();
    expect(screen.queryByText(/Add one in Settings/)).toBeNull();
  });

  it("shows a loading hint while loading", () => {
    render(<WorkflowImportReferenceRemap {...base} isLoading />);
    expect(screen.getByText("Loading…")).toBeTruthy();
  });
});

describe("WorkflowImportCredentialRemap", () => {
  const requirements = [
    { name: "lab-ssh", visibility: "unknown", owner_username: null, credentialType: "ssh", exists: false },
  ] as never;

  it("tells the user to add a credential when the list loaded and has none of that type", () => {
    render(
      <WorkflowImportCredentialRemap requirements={requirements} credentials={[]} value={{}} onChange={noop} />,
    );
    expect(screen.getByText(/No ssh credentials available/)).toBeTruthy();
  });

  it("explains a permission problem when the credential list could not be loaded", () => {
    render(
      <WorkflowImportCredentialRemap
        requirements={requirements}
        credentials={[]}
        value={{}}
        onChange={noop}
        loadFailed
      />,
    );
    expect(screen.queryByText(/No ssh credentials available/)).toBeNull();
    expect(screen.getByText(/could not be loaded, probably because you don't have permission/)).toBeTruthy();
  });

  it("lists matching credentials when there are some", () => {
    const credentials = [
      { id: 1, name: "mine", username: "u", type: "ssh", visibility: "global" },
    ] as unknown as Credential[];
    render(
      <WorkflowImportCredentialRemap requirements={requirements} credentials={credentials} value={{}} onChange={noop} />,
    );
    expect(screen.getByText("lab-ssh")).toBeTruthy();
    expect(screen.queryByText(/No ssh credentials available/)).toBeNull();
  });
});

describe("WorkflowImportNautobotIdWarning", () => {
  it("renders nothing without references", () => {
    const { container } = render(<WorkflowImportNautobotIdWarning references={[]} />);
    expect(container.textContent).toBe("");
  });

  it("lists each step and field, with a count above one", () => {
    render(
      <WorkflowImportNautobotIdWarning
        references={[
          { stepTitle: "Run job", kind: "start-nautobot-job", field: "job_id", count: 1 },
          { stepTitle: "Get devices", kind: "get-nautobot-devices", field: "device_ids", count: 3 },
        ]}
      />,
    );
    expect(screen.getByText("Check these Nautobot ids")).toBeTruthy();
    expect(screen.getByText("Run job: job_id")).toBeTruthy();
    expect(screen.getByText("Get devices: device ids (3)")).toBeTruthy();
  });

  it("lists the inputs passed to started workflows", () => {
    render(
      <WorkflowImportNautobotIdWarning
        references={[]}
        childRunInputs={[{ stepTitle: "Run backup", inputNames: ["inventory", "cred"] }]}
      />,
    );
    expect(screen.getByText("Check the inputs passed to started workflows")).toBeTruthy();
    expect(screen.getByText("Run backup: inventory, cred")).toBeTruthy();
  });
});

describe("failed list shows which references are affected", () => {
  it("names each reference under the permission message, without a select", () => {
    render(
      <WorkflowImportReferenceRemap
        title="Git repository mapping"
        description="d"
        requirements={[
          { key: "7", label: "configs (#7 in the file)" },
          { key: "8", label: "#8 in the file" },
        ]}
        options={[]}
        value={{}}
        onChange={noop}
        emptyMessage="none"
        allowEmpty
        loadFailed
      />,
    );
    expect(screen.getByText(/could not be loaded/)).toBeTruthy();
    expect(screen.getByText("configs (#7 in the file)")).toBeTruthy();
    expect(screen.getByText("#8 in the file")).toBeTruthy();
    expect(screen.queryByRole("combobox")).toBeNull();
  });
});

describe("WorkflowImportDatabaseIdRemap labels", () => {
  const kind = { configKey: "deploy_workflow_id", valueType: "number", group: "database-id", label: "Deploy workflow" };
  const section = (requirements: { id: number; name: string | null; suggestedId: number | null }[]) =>
    ({
      deploy_workflow_id: {
        kind,
        requirements,
        options: [],
        value: {},
        onChange: noop,
        isLoading: false,
        loadFailed: false,
      },
    }) as never;

  it("shows just the name when it is unique, so a placeholder id is not displayed", () => {
    render(<WorkflowImportDatabaseIdRemap databaseIds={section([{ id: 999999, name: "From Change Request", suggestedId: null }])} />);
    expect(screen.getByText("From Change Request")).toBeTruthy();
    expect(screen.queryByText(/999999/)).toBeNull();
  });

  it("keeps the id when two references share a name", () => {
    render(
      <WorkflowImportDatabaseIdRemap
        databaseIds={section([
          { id: 3, name: "Deploy", suggestedId: null },
          { id: 4, name: "Deploy", suggestedId: null },
        ])}
      />,
    );
    expect(screen.getByText("Deploy (#3 in the file)")).toBeTruthy();
    expect(screen.getByText("Deploy (#4 in the file)")).toBeTruthy();
  });

  it("falls back to the id when the file carries no name", () => {
    render(<WorkflowImportDatabaseIdRemap databaseIds={section([{ id: 7, name: null, suggestedId: null }])} />);
    expect(screen.getByText("#7 in the file")).toBeTruthy();
  });
});
