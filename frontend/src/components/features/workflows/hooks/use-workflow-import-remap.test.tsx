import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAuthStore } from "@/lib/auth-store";

import { LEAVE_EMPTY, useWorkflowImportRemap } from "./use-workflow-import-remap";

type Loadable<T> = { data?: T; isLoading: boolean; isError?: boolean };

const queries = vi.hoisted(() => ({
  credentials: { data: undefined, isLoading: false } as Loadable<unknown>,
  git: { data: undefined, isLoading: false } as Loadable<unknown>,
  templates: { data: undefined, isLoading: false } as Loadable<unknown>,
  nautobot: { sources: [] as { sourceId: string }[], isLoading: false, isError: false },
  mattermost: { data: undefined, isLoading: false } as Loadable<unknown>,
  batfish: { data: undefined, isLoading: false } as Loadable<unknown>,
  pyats: { data: undefined, isLoading: false } as Loadable<unknown>,
  ttp: { data: undefined, isLoading: false } as Loadable<unknown>,
  aci: { data: undefined, isLoading: false } as Loadable<unknown>,
  ise: { data: undefined, isLoading: false } as Loadable<unknown>,
  agent: { data: undefined, isLoading: false } as Loadable<unknown>,
  catalyst: { data: undefined, isLoading: false } as Loadable<unknown>,
  workflows: { data: undefined, isLoading: false } as Loadable<unknown>,
  inventories: { data: undefined, isLoading: false } as Loadable<unknown>,
  connections: { data: undefined, isLoading: false } as Loadable<unknown>,
}));

// Each mocked query hook records the options it was called with.
const calls = vi.hoisted(() => ({
  credentials: vi.fn(),
  git: vi.fn(),
  templates: vi.fn(),
  nautobot: vi.fn(),
  mattermost: vi.fn(),
  batfish: vi.fn(),
  pyats: vi.fn(),
  ttp: vi.fn(),
  aci: vi.fn(),
  ise: vi.fn(),
  agent: vi.fn(),
  catalyst: vi.fn(),
  workflows: vi.fn(),
  inventories: vi.fn(),
  connections: vi.fn(),
}));

vi.mock(
  "@/components/features/settings/credentials/hooks/use-credentials-query",
  () => ({
    useCredentialsQuery: (options: unknown) => (calls.credentials(options), queries.credentials),
  }),
);
vi.mock("@/hooks/queries/use-git-repositories-query", () => ({
  useGitRepositoriesQuery: (options: unknown) => (calls.git(options), queries.git),
}));
vi.mock("@/components/features/templates/hooks/use-nautobot-sources", () => ({
  useNautobotSources: (options: unknown) => (calls.nautobot(options), queries.nautobot),
}));
vi.mock("@/hooks/queries/use-mattermost-sources-query", () => ({
  useMattermostSourcesQuery: (options: unknown) => (calls.mattermost(options), queries.mattermost),
}));
vi.mock("@/hooks/queries/use-batfish-sources-query", () => ({
  useBatfishSourcesQuery: (options: unknown) => (calls.batfish(options), queries.batfish),
}));
vi.mock("@/hooks/queries/use-pyats-sources-query", () => ({
  usePyATSSourcesQuery: (options: unknown) => (calls.pyats(options), queries.pyats),
}));
vi.mock("@/hooks/queries/use-ttp-sources-query", () => ({
  useTtpSourcesQuery: (options: unknown) => (calls.ttp(options), queries.ttp),
}));

vi.mock("@/hooks/queries/use-workflows-query", () => ({
  useWorkflowsQuery: (options: unknown) => (calls.workflows(options), queries.workflows),
}));
vi.mock("@/hooks/queries/use-saved-inventories-query", () => ({
  useSavedInventoriesQuery: (options: unknown) => (calls.inventories(options), queries.inventories),
}));
vi.mock("@/hooks/queries/use-secret-manager-connections-query", () => ({
  useSecretManagerConnectionsQuery: (options: unknown) =>
    (calls.connections(options), queries.connections),
}));

vi.mock("@/components/features/templates/hooks/use-templates-query", () => ({
  useTemplatesQuery: (options: unknown) => (calls.templates(options), queries.templates),
}));
vi.mock("@/hooks/queries/use-aci-sources-query", () => ({
  useAciSourcesQuery: (options: unknown) => (calls.aci(options), queries.aci),
}));
vi.mock("@/hooks/queries/use-ise-sources-query", () => ({
  useISESourcesQuery: (options: unknown) => (calls.ise(options), queries.ise),
}));
vi.mock("@/hooks/queries/use-agent-sources-query", () => ({
  useAgentSourcesQuery: (options: unknown) => (calls.agent(options), queries.agent),
}));
vi.mock("@/hooks/queries/use-catalyst-center-sources-query", () => ({
  useCatalystCenterSourcesQuery: (options: unknown) => (calls.catalyst(options), queries.catalyst),
}));

const idle = { data: undefined, isLoading: false, isError: false };

beforeEach(() => {
  Object.values(calls).forEach((spy) => spy.mockClear());
  queries.credentials = { ...idle };
  queries.git = { ...idle };
  queries.templates = { ...idle };
  queries.nautobot = { sources: [], isLoading: false, isError: false };
  queries.mattermost = { ...idle };
  queries.batfish = { ...idle };
  queries.pyats = { ...idle };
  queries.ttp = { ...idle };
  queries.aci = { ...idle };
  queries.ise = { ...idle };
  queries.agent = { ...idle };
  queries.catalyst = { ...idle };
  queries.workflows = { ...idle };
  queries.inventories = { ...idle };
  queries.connections = { ...idle };
  useAuthStore.setState({ user: { username: "me" } as never });
});

type Node = Record<string, unknown>;
const node = (kind: string, pluginConfig: Record<string, unknown>): Node => ({
  id: kind,
  data: { kind, pluginConfig },
});

function setup(
  canvasNodes: Node[][],
  options: {
    enabled?: boolean;
    refs?: never[][];
    batchWorkflowNames?: string[];
    gitRepositoryRefs?: { id: number; name: string; category: string }[];
    exportedTemplateIds?: number[];
    exportedTemplateIdsList?: number[][];
  } = {},
) {
  const props = {
    canvasNodesList: canvasNodes,
    credentialReferencesList: options.refs ?? canvasNodes.map(() => []),
    enabled: options.enabled ?? true,
    batchWorkflowNames: options.batchWorkflowNames,
    gitRepositoryRefs: options.gitRepositoryRefs,
    exportedTemplateIdsList:
      options.exportedTemplateIdsList ??
      (options.exportedTemplateIds ? [options.exportedTemplateIds] : undefined),
  };
  return renderHook(() => useWorkflowImportRemap(props));
}

describe("with nothing to remap", () => {
  it("reports no requirements and is trivially complete", () => {
    const { result } = setup([[node("run-command", {})]]);
    expect(result.current.hasAnyRequirements).toBe(false);
    expect(result.current.allSelected).toBe(true);
    expect(result.current.isLoading).toBe(false);
  });
});

describe("credentials", () => {
  const nodes = [[node("run-command", { credential_reference: "lab" })]];

  it("requires a remap for a credential that is not visible and starts incomplete", () => {
    const { result } = setup(nodes);
    expect(result.current.credential.requirements).toMatchObject([
      { name: "lab", credentialType: "ssh" },
    ]);
    expect(result.current.hasAnyRequirements).toBe(true);
    expect(result.current.allSelected).toBe(false);
  });

  it("shows a visible global credential preselected, and that counts as answered", () => {
    queries.credentials = {
      data: { credentials: [{ name: "lab", visibility: "global" }] },
      isLoading: false,
    };
    const { result } = setup(nodes);
    expect(result.current.credential.requirements).toMatchObject([{ name: "lab", exists: true }]);
    expect(result.current.credential.value).toEqual({ lab: "lab" });
    expect(result.current.credential.credentials).toHaveLength(1);
    expect(result.current.allSelected).toBe(true);
  });

  it("is complete once a replacement is chosen, and passes it on in buildRemapArgs", () => {
    const { result } = setup(nodes);
    act(() => result.current.credential.onChange("lab", " other "));
    expect(result.current.allSelected).toBe(true);
    expect(result.current.buildRemapArgs().credentialRemap).toEqual(new Map([["lab", "other"]]));
  });

  it("does not count a blank choice as selected", () => {
    const { result } = setup(nodes);
    act(() => result.current.credential.onChange("lab", "   "));
    expect(result.current.allSelected).toBe(false);
    expect(result.current.buildRemapArgs().credentialRemap.size).toBe(0);
  });

  it("uses the signed-in username to decide about private credentials", () => {
    const refs = [[{ name: "lab", visibility: "private", owner_username: "me" }]] as never[][];
    queries.credentials = {
      data: { credentials: [{ name: "lab", visibility: "private" }] },
      isLoading: false,
    };
    expect(setup(nodes, { refs }).result.current.credential.requirements[0].exists).toBe(true);

    useAuthStore.setState({ user: { username: "someone-else" } as never });
    expect(setup(nodes, { refs }).result.current.credential.requirements[0].exists).toBe(false);
  });

  it("shows no requirements while credentials load, and is loading", () => {
    queries.credentials = { data: undefined, isLoading: true };
    const { result } = setup(nodes);
    expect(result.current.credential.requirements).toEqual([]);
    expect(result.current.credential.isLoading).toBe(true);
    expect(result.current.isLoading).toBe(true);
  });
});

describe("git repositories", () => {
  const nodes = [[node("git-step", { git_repository_id: 7 })]];
  const repos = {
    data: { repositories: [{ id: 7, name: "other", category: "c" }, { id: 1, name: "configs", category: "device_configs" }] },
    isLoading: false,
  };

  it("asks even when the id exists here under another name, and offers the available repos", () => {
    queries.git = repos;
    const { result } = setup(nodes);
    const section = result.current.databaseIds.git_repository_id;
    expect(section.requirements).toEqual([{ id: 7, name: null, suggestedId: null }]);
    expect(section.options).toEqual([
      { value: "7", label: "other (#7)" },
      { value: "1", label: "configs (#1)" },
    ]);
    expect(result.current.canProceed).toBe(false);
  });

  it("preselects the repository named in the export", () => {
    queries.git = repos;
    const { result } = setup(nodes, {
      gitRepositoryRefs: [{ id: 7, name: "configs", category: "device_configs" }],
    });
    expect(result.current.databaseIds.git_repository_id.value).toEqual({ "7": "1" });
    expect(result.current.buildRemapArgs().databaseIdRemaps.git_repository_id.get(7)).toEqual({
      id: 1,
      name: "configs",
    });
    expect(result.current.allSelected).toBe(true);
  });

  it("converts the chosen repository id to a number", () => {
    queries.git = repos;
    const { result } = setup(nodes);
    act(() => result.current.databaseIds.git_repository_id.onChange("7", "1"));
    expect(result.current.allSelected).toBe(true);
    expect(result.current.buildRemapArgs().databaseIdRemaps.git_repository_id.get(7)?.id).toBe(1);
  });
});

describe("templates not embedded in the file", () => {
  const nodes = [[node("render", { template_id: 5 }), node("render", { template_id: 6 })]];

  it("asks only for template ids the export did not carry", () => {
    queries.templates = { data: { templates: [{ id: 2, name: "t2" }] }, isLoading: false };
    const { result } = setup(nodes, { exportedTemplateIds: [5] });
    const section = result.current.databaseIds.template_id;
    expect(section.requirements.map((r) => r.id)).toEqual([6]);
    expect(section.options).toEqual([{ value: "2", label: "t2 (#2)" }]);
    expect(result.current.canProceed).toBe(false);
  });

  it("needs nothing when every template is embedded", () => {
    const { result } = setup(nodes, { exportedTemplateIds: [5, 6] });
    expect(result.current.databaseIds.template_id.requirements).toEqual([]);
    expect(calls.templates).toHaveBeenLastCalledWith(expect.objectContaining({ enabled: false }));
  });
});

describe("sources", () => {
  const nodes = [
    [
      node("a", { nautobot_source_id: "nb-old" }),
      node("b", { mattermost_source_id: "mm-old" }),
      node("c", { batfish_source_id: "bf-old" }),
      node("d", { pyats_source_id: "py-old" }),
    ],
  ];

  it("requires a remap per source type for ids missing in this environment", () => {
    queries.nautobot = { sources: [{ sourceId: "nb-new" }], isLoading: false, isError: false };
    queries.mattermost = { data: { sources: [{ source_id: "mm-new" }] }, isLoading: false };
    const { result } = setup(nodes);
    const { sources } = result.current;

    expect(sources.nautobot.requirements).toEqual([{ sourceId: "nb-old", exists: false }]);
    expect(sources.nautobot.options).toEqual([{ value: "nb-new", label: "nb-new" }]);
    expect(sources.mattermost.requirements).toEqual([{ sourceId: "mm-old", exists: false }]);
    expect(sources.batfish.requirements).toEqual([{ sourceId: "bf-old", exists: false }]);
    expect(sources.pyats.requirements).toEqual([{ sourceId: "py-old", exists: false }]);
    expect(sources.batfish.options).toEqual([]);
  });

  it("shows an id that exists preselected, and that counts as answered", () => {
    queries.nautobot = { sources: [{ sourceId: "nb-old" }], isLoading: false, isError: false };
    const { result } = setup([[node("a", { nautobot_source_id: "nb-old" })]]);
    const section = result.current.sources.nautobot;
    expect(section.requirements).toEqual([{ sourceId: "nb-old", exists: true }]);
    expect(section.value).toEqual({ "nb-old": "nb-old" });
    expect(result.current.allSelected).toBe(true);
  });

  it("lets the user replace a preselected source", () => {
    queries.nautobot = {
      sources: [{ sourceId: "nb-old" }, { sourceId: "nb-2" }],
      isLoading: false,
      isError: false,
    };
    const { result } = setup([[node("a", { nautobot_source_id: "nb-old" })]]);
    act(() => result.current.sources.nautobot.onChange("nb-old", "nb-2"));
    expect(result.current.buildRemapArgs().sourceRemaps.nautobot).toEqual(
      new Map([["nb-old", "nb-2"]]),
    );
  });

  it.each([
    ["aci", "aci_source_id", "aci"],
    ["ise", "ise_source_id", "ise"],
    ["agent", "agent_source_id", "agent"],
    ["catalyst_center", "catalyst_center_source_id", "catalyst"],
  ] as const)("asks for the %s source too", (type, key, queryName) => {
    (queries as Record<string, Loadable<unknown>>)[queryName] = {
      data: { sources: [{ source_id: "new" }] },
      isLoading: false,
    };
    const { result } = setup([[node("a", { [key]: "old" })]]);
    expect(result.current.sources[type].requirements).toEqual([{ sourceId: "old", exists: false }]);
    expect(result.current.sources[type].options).toEqual([{ value: "new", label: "new" }]);
    expect(result.current.allSelected).toBe(false);
  });

  it("keeps each type's selection separate", () => {
    const { result } = setup(nodes);
    act(() => result.current.sources.nautobot.onChange("nb-old", "nb-new"));
    expect(result.current.sources.nautobot.value).toEqual({ "nb-old": "nb-new" });
    expect(result.current.sources.mattermost.value).toEqual({ "mm-old": "" });
    expect(result.current.allSelected).toBe(false);
  });

  it("is complete only when every type with a requirement has a choice", () => {
    const { result } = setup(nodes);
    act(() => {
      result.current.sources.nautobot.onChange("nb-old", "n");
      result.current.sources.mattermost.onChange("mm-old", "m");
      result.current.sources.batfish.onChange("bf-old", "b");
    });
    expect(result.current.allSelected).toBe(false);
    act(() => result.current.sources.pyats.onChange("py-old", "p"));
    expect(result.current.allSelected).toBe(true);

    const { sourceRemaps } = result.current.buildRemapArgs();
    expect(sourceRemaps.nautobot).toEqual(new Map([["nb-old", "n"]]));
    expect(sourceRemaps.pyats).toEqual(new Map([["py-old", "p"]]));
  });

  it("suppresses the requirements of a type that is still loading", () => {
    queries.batfish = { data: undefined, isLoading: true };
    const { result } = setup(nodes);
    expect(result.current.sources.batfish.requirements).toEqual([]);
    expect(result.current.sources.batfish.isLoading).toBe(true);
    expect(result.current.sources.pyats.requirements).toHaveLength(1);
  });
});

describe("enabled", () => {
  it.each([true, false])("is passed to every query hook (%s)", (enabled) => {
    setup([[node("run-command", {})]], { enabled });
    const { workflows, inventories, connections, aci, ise, agent, catalyst, templates, git, ...always } =
      calls;
    void [workflows, inventories, connections, aci, ise, agent, catalyst, templates, git];
    for (const spy of Object.values(always)) {
      expect(spy).toHaveBeenCalledWith(expect.objectContaining({ enabled }));
    }
  });

  it.each([true, false])(
    "fetches workflow / inventory / connection lists only for ids the workflow uses (enabled %s)",
    (enabled) => {
      setup(
        [[node("start-workflow", { workflow_id: 4 }), node("get-nautobot-devices", { inventory_id: 2 })]],
        { enabled },
      );
      expect(calls.workflows).toHaveBeenCalledWith(expect.objectContaining({ enabled }));
      expect(calls.inventories).toHaveBeenCalledWith(expect.objectContaining({ enabled }));
      expect(calls.connections).toHaveBeenCalledWith(expect.objectContaining({ enabled: false }));
      expect(calls.git).toHaveBeenCalledWith(expect.objectContaining({ enabled: false }));
    },
  );
});

describe("enabled=false", () => {
  it("reports no requirements even when references are missing", () => {
    const nodes = [
      [
        node("a", { credential_reference: "lab", git_repository_id: 7, nautobot_source_id: "x" }),
      ],
    ];
    const { result } = setup(nodes, { enabled: false });
    expect(result.current.hasAnyRequirements).toBe(false);
    expect(result.current.allSelected).toBe(true);
  });
});

describe("several files at once (gallery)", () => {
  it("combines the references of all files and de-duplicates them", () => {
    const { result } = setup([
      [node("a", { credential_reference: "lab", git_repository_id: 7 })],
      [node("b", { credential_reference: "lab", git_repository_id: 8 })],
    ]);
    expect(result.current.credential.requirements.map((r) => r.name)).toEqual(["lab"]);
    expect(result.current.databaseIds.git_repository_id.requirements.map((r) => r.id)).toEqual([7, 8]);
  });
});

describe("resetRemapState", () => {
  it("clears every selection", () => {
    queries.git = { data: { repositories: [{ id: 1, name: "configs", category: "c" }] }, isLoading: false };
    const { result } = setup([
      [
        node("a", {
          credential_reference: "lab",
          git_repository_id: 7,
          nautobot_source_id: "nb-old",
        }),
      ],
    ]);
    act(() => {
      result.current.credential.onChange("lab", "x");
      result.current.databaseIds.git_repository_id.onChange("7", "1");
      result.current.sources.nautobot.onChange("nb-old", "y");
    });
    expect(result.current.allSelected).toBe(true);

    act(() => result.current.resetRemapState());

    expect(result.current.credential.value).toEqual({ lab: "" });
    expect(result.current.databaseIds.git_repository_id.value).toEqual({ "7": "" });
    expect(result.current.sources.nautobot.value).toEqual({ "nb-old": "" });
    expect(result.current.allSelected).toBe(false);
  });
});

describe("canProceed", () => {
  const credentialNodes = [[node("run-command", { credential_reference: "lab" })]];

  it("is true when nothing needs a replacement", () => {
    const { result } = setup([[node("run-command", {})]]);
    expect(result.current.canProceed).toBe(true);
    expect(result.current.isCheckingReferences).toBe(false);
  });

  // `hasAnyRequirements` stays false while a list loads; Import must not be allowed meanwhile.
  it("is false while a list the workflow depends on is still loading", () => {
    queries.credentials = { data: undefined, isLoading: true };
    const { result } = setup(credentialNodes);
    expect(result.current.hasAnyRequirements).toBe(false);
    expect(result.current.isCheckingReferences).toBe(true);
    expect(result.current.canProceed).toBe(false);
  });

  it("does not wait for lists the workflow has no references to", () => {
    queries.credentials = { data: undefined, isLoading: true };
    queries.pyats = { data: undefined, isLoading: true };
    const { result } = setup([[node("a", { git_repository_id: 7 })]]);
    queries.git = { data: { repositories: [{ id: 7, name: "x", category: "c" }] }, isLoading: false };
    expect(result.current.isCheckingReferences).toBe(false);
  });

  it.each([
    ["git", { git_repository_id: 7 }, "git"],
    ["nautobot", { nautobot_source_id: "nb" }, "nautobot"],
    ["mattermost", { mattermost_source_id: "mm" }, "mattermost"],
    ["batfish", { batfish_source_id: "bf" }, "batfish"],
    ["pyats", { pyats_source_id: "py" }, "pyats"],
    ["ttp", { ttp_source_id: "tt" }, "ttp"],
  ] as const)("waits for the %s list when the workflow references it", (_name, config, query) => {
    if (query === "nautobot") {
      queries.nautobot = { sources: [], isLoading: true, isError: false };
    } else {
      queries[query] = { data: undefined, isLoading: true };
    }
    const { result } = setup([[node("a", config)]]);
    expect(result.current.canProceed).toBe(false);
  });

  it("becomes true once the lists settled and every requirement has a replacement", () => {
    const { result } = setup(credentialNodes);
    expect(result.current.canProceed).toBe(false);
    act(() => result.current.credential.onChange("lab", "other"));
    expect(result.current.canProceed).toBe(true);
  });

  it("is true while the dialog is closed", () => {
    queries.credentials = { data: undefined, isLoading: true };
    const { result } = setup(credentialNodes, { enabled: false });
    expect(result.current.canProceed).toBe(true);
  });
});

describe("loadFailed", () => {
  it("is false when the lists loaded", () => {
    const { result } = setup([[node("a", { credential_reference: "lab", git_repository_id: 7 })]]);
    expect(result.current.credential.loadFailed).toBe(false);
    expect(result.current.databaseIds.git_repository_id.loadFailed).toBe(false);
    expect(result.current.sources.nautobot.loadFailed).toBe(false);
  });

  it("reports which list could not be fetched", () => {
    queries.credentials = { data: undefined, isLoading: false, isError: true };
    queries.git = { data: undefined, isLoading: false, isError: true };
    queries.nautobot = { sources: [], isLoading: false, isError: true };
    queries.batfish = { data: undefined, isLoading: false, isError: true };
    const { result } = setup([[node("a", { credential_reference: "lab" })]]);
    expect(result.current.credential.loadFailed).toBe(true);
    expect(result.current.databaseIds.git_repository_id.loadFailed).toBe(true);
    expect(result.current.sources.nautobot.loadFailed).toBe(true);
    expect(result.current.sources.batfish.loadFailed).toBe(true);
    expect(result.current.sources.mattermost.loadFailed).toBe(false);
    expect(result.current.sources.pyats.loadFailed).toBe(false);
  });

  // Policy (decided 2026-10-19, doc/OPEN_TODOS.md): a user who cannot list credentials, repositories or
  // sources may not import a workflow that references them. Do not relax this without a new decision.
  it("still requires a replacement when the credential list could not be loaded", () => {
    queries.credentials = { data: undefined, isLoading: false, isError: true };
    const { result } = setup([[node("a", { credential_reference: "lab" })]]);
    expect(result.current.credential.requirements).toHaveLength(1);
    expect(result.current.canProceed).toBe(false);
  });
});

describe("database ids (workflow, inventory, connection)", () => {
  const nodes = [
    [
      node("start-workflow", { workflow_id: 84, workflow_name: "Backup" }),
      node("get-nautobot-devices", { inventory_id: 1, inventory_name: "Core" }),
    ],
  ];

  it("asks for an id that exists on the target under another name", () => {
    queries.workflows = { data: { workflows: [{ id: 84, name: "Other" }] }, isLoading: false };
    queries.inventories = { data: [{ id: 1, name: "Edge" }], isLoading: false };
    const { result } = setup(nodes);
    expect(result.current.databaseIds.workflow_id.requirements).toMatchObject([
      { id: 84, suggestedId: null },
    ]);
    expect(result.current.databaseIds.inventory_id.requirements).toMatchObject([
      { id: 1, suggestedId: null },
    ]);
    expect(result.current.allSelected).toBe(false);
    expect(result.current.canProceed).toBe(false);
  });

  it("preselects a unique name match, which counts as answered", () => {
    queries.workflows = { data: { workflows: [{ id: 3, name: "Backup" }] }, isLoading: false };
    queries.inventories = { data: [{ id: 9, name: "Core" }], isLoading: false };
    const { result } = setup(nodes);
    expect(result.current.databaseIds.workflow_id.value).toEqual({ "84": "3" });
    expect(result.current.allSelected).toBe(true);
    const args = result.current.buildRemapArgs().databaseIdRemaps;
    expect(args.workflow_id.get(84)).toEqual({ id: 3, name: "Backup" });
    expect(args.inventory_id.get(1)).toEqual({ id: 9, name: "Core" });
  });

  it("a user choice beats the suggestion; 'leave empty' maps to null", () => {
    queries.workflows = { data: { workflows: [{ id: 3, name: "Backup" }, { id: 4, name: "X" }] }, isLoading: false };
    queries.inventories = { data: [{ id: 9, name: "Core" }], isLoading: false };
    const { result } = setup(nodes);
    act(() => result.current.databaseIds.workflow_id.onChange("84", "4"));
    act(() => result.current.databaseIds.inventory_id.onChange("1", LEAVE_EMPTY));
    const args = result.current.buildRemapArgs().databaseIdRemaps;
    expect(args.workflow_id.get(84)).toEqual({ id: 4, name: "X" });
    expect(args.inventory_id.get(1)).toBeNull();
    expect(result.current.allSelected).toBe(true);
  });

  it("waits for the lists before the import may proceed, only for kinds the workflow uses", () => {
    queries.workflows = { data: undefined, isLoading: true };
    const { result } = setup(nodes);
    expect(result.current.canProceed).toBe(false);
    expect(result.current.isCheckingReferences).toBe(true);
  });

  it("needs nothing for a workflow without such ids", () => {
    queries.workflows = { data: undefined, isLoading: true };
    const { result } = setup([[node("run-command", {})]]);
    expect(result.current.isCheckingReferences).toBe(false);
    expect(result.current.databaseIds.workflow_id.requirements).toEqual([]);
  });
});

describe("deploy workflow", () => {
  const nodes = [
    [node("open-change-request", { deploy_workflow_id: 7, deploy_workflow_name: "From Change Request" })],
  ];

  it("preselects the workflow of the same name and asks otherwise", () => {
    queries.workflows = {
      data: { workflows: [{ id: 3, name: "From Change Request" }] },
      isLoading: false,
    };
    const matched = setup(nodes).result.current;
    expect(matched.databaseIds.deploy_workflow_id.value).toEqual({ "7": "3" });
    expect(matched.buildRemapArgs().databaseIdRemaps.deploy_workflow_id.get(7)).toEqual({
      id: 3,
      name: "From Change Request",
    });

    queries.workflows = { data: { workflows: [{ id: 7, name: "Something else" }] }, isLoading: false };
    const asked = setup(nodes).result.current;
    expect(asked.databaseIds.deploy_workflow_id.value).toEqual({ "7": "" });
    expect(asked.canProceed).toBe(false);
  });

  it("offers a workflow imported in the same batch and suggests it by name", () => {
    queries.workflows = { data: { workflows: [] }, isLoading: false };
    const { result } = setup(nodes, { batchWorkflowNames: ["Open Change Request", "From Change Request"] });
    const section = result.current.databaseIds.deploy_workflow_id;
    expect(section.value).toEqual({ "7": "-2" });
    expect(section.options).toContainEqual({
      value: "-2",
      label: "From Change Request (imported together)",
    });
    expect(result.current.buildRemapArgs().databaseIdRemaps.deploy_workflow_id.get(7)).toEqual({
      id: -2,
      name: "From Change Request",
    });
  });

  it("prefers an existing workflow over one of the batch", () => {
    queries.workflows = {
      data: { workflows: [{ id: 3, name: "From Change Request" }] },
      isLoading: false,
    };
    const { result } = setup(nodes, { batchWorkflowNames: ["From Change Request"] });
    expect(result.current.databaseIds.deploy_workflow_id.value).toEqual({ "7": "3" });
  });

  it("can be left empty", () => {
    queries.workflows = { data: { workflows: [] }, isLoading: false };
    const { result } = setup(nodes);
    act(() => result.current.databaseIds.deploy_workflow_id.onChange("7", LEAVE_EMPTY));
    expect(result.current.buildRemapArgs().databaseIdRemaps.deploy_workflow_id.get(7)).toBeNull();
    expect(result.current.canProceed).toBe(true);
  });
});

describe("stale choices", () => {
  const nodes = [
    [node("open-change-request", { deploy_workflow_id: 7, deploy_workflow_name: "From Change Request" })],
  ];

  it("ignores a chosen id that is no longer offered and falls back to the suggestion", () => {
    queries.workflows = { data: { workflows: [] }, isLoading: false };
    const props = {
      canvasNodesList: nodes,
      credentialReferencesList: [[]] as never[][],
      enabled: true,
      batchWorkflowNames: ["Open Change Request", "From Change Request"],
    };
    const { result, rerender } = renderHook((p) => useWorkflowImportRemap(p), { initialProps: props });
    act(() => result.current.databaseIds.deploy_workflow_id.onChange("7", "-2"));
    expect(result.current.databaseIds.deploy_workflow_id.value).toEqual({ "7": "-2" });

    // Back in the gallery: the batch is now only the first file, so -2 is gone.
    rerender({ ...props, batchWorkflowNames: ["Open Change Request"] });
    expect(result.current.databaseIds.deploy_workflow_id.value).toEqual({ "7": "" });
    expect(result.current.allSelected).toBe(false);
    expect(result.current.canProceed).toBe(false);
  });

  it("never leaves the id of the file in place: an unresolved requirement maps to null", () => {
    queries.workflows = { data: { workflows: [] }, isLoading: false };
    const { result } = setup(nodes);
    expect(result.current.buildRemapArgs().databaseIdRemaps.deploy_workflow_id.get(7)).toBeNull();
  });
});

describe("templates in a batch", () => {
  it("asks for a template one file embeds and another only references", () => {
    queries.templates = { data: { templates: [{ id: 2, name: "t2" }] }, isLoading: false };
    const { result } = setup(
      [[node("render", { template_id: 9 })], [node("render", { template_id: 9 })]],
      { exportedTemplateIdsList: [[9], []] },
    );
    expect(result.current.databaseIds.template_id.requirements.map((r) => r.id)).toEqual([9]);
  });

  it("asks for nothing when every file embeds what it references", () => {
    const { result } = setup(
      [[node("render", { template_id: 9 })], [node("render", { template_id: 9 })]],
      { exportedTemplateIdsList: [[9], [9]] },
    );
    expect(result.current.databaseIds.template_id.requirements).toEqual([]);
  });
});

describe("git repository category", () => {
  const nodes = [[node("git-step", { git_repository_id: 4 })]];
  const refs = [{ id: 4, name: "configs", category: "device_configs" }];

  it("does not suggest a repository of the same name in another category", () => {
    queries.git = {
      data: { repositories: [{ id: 11, name: "configs", category: "templates" }] },
      isLoading: false,
    };
    const { result } = setup(nodes, { gitRepositoryRefs: refs });
    expect(result.current.databaseIds.git_repository_id.value).toEqual({ "4": "" });
  });

  it("suggests it when the category matches", () => {
    queries.git = {
      data: { repositories: [{ id: 11, name: "configs", category: "device_configs" }] },
      isLoading: false,
    };
    const { result } = setup(nodes, { gitRepositoryRefs: refs });
    expect(result.current.databaseIds.git_repository_id.value).toEqual({ "4": "11" });
  });
});
