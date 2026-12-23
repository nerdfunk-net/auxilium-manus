import { describe, expect, it, vi } from "vitest";

import type { Credential } from "@/components/features/settings/credentials/types";
import type { Template } from "@/components/features/templates/types";

import { WORKFLOW_EXPORT_FORMAT } from "../types/workflow-export";
import {
  applyStringFieldRemap,
  buildCredentialRemapRequirements,
  buildSourceRemapRequirements,
  parseWorkflowExportFile,
  resolveWorkflowTemplatesOnImport,
  WorkflowImportParseError,
} from "./workflow-import";
import {
  buildCredentialExportReferences,
  buildGitRepositoryExportRefs,
  collectGitRepositoryIdsFromCanvas,
  buildWorkflowExportTemplates,
  collectCredentialReferencesFromCanvas,
  collectTemplateIdsFromCanvas,
} from "./workflow-export";

type Node = Record<string, unknown>;

function node(kind: string, pluginConfig: Record<string, unknown>): Node {
  return { id: `${kind}-${Math.random()}`, data: { kind, pluginConfig } };
}

function cred(name: string, visibility: "global" | "private", owner: string | null = null) {
  return { name, visibility, owner_username: owner } as unknown as Credential;
}

function validFile(overrides: Record<string, unknown> = {}) {
  return {
    export_format: WORKFLOW_EXPORT_FORMAT,
    name: "Backup",
    canvas_nodes: [],
    canvas_edges: [],
    canvas_groups: [],
    ...overrides,
  };
}

describe("parseWorkflowExportFile", () => {
  it.each([[null], ["text"], [42], [undefined]])("rejects the non-object %j", (raw) => {
    expect(() => parseWorkflowExportFile(raw)).toThrow(WorkflowImportParseError);
  });

  it("rejects a file with the wrong export_format", () => {
    expect(() => parseWorkflowExportFile(validFile({ export_format: "other" }))).toThrow(
      /Unrecognized workflow export file/,
    );
  });

  it.each([[undefined], [""], ["   "], [7]])("rejects the workflow name %j", (name) => {
    expect(() => parseWorkflowExportFile(validFile({ name }))).toThrow(/missing a workflow name/);
  });

  it.each(["canvas_nodes", "canvas_edges", "canvas_groups"])(
    "rejects a file where %s is not an array",
    (field) => {
      expect(() => parseWorkflowExportFile(validFile({ [field]: {} }))).toThrow(
        new RegExp(field),
      );
    },
  );

  it("strips fields React Flow would spread onto the DOM from imported nodes and edges", () => {
    const html = { dangerouslySetInnerHTML: { __html: "<img src=x onerror=alert(1)>" } };
    const parsed = parseWorkflowExportFile(
      validFile({
        canvas_nodes: [
          { id: "n1", type: "workflowNode", position: { x: 0, y: 0 }, data: { kind: "k" }, domAttributes: html, className: "x", dragging: false },
        ],
        canvas_edges: [{ id: "e1", source: "n1", target: "n2", type: "waypoint", domAttributes: html, zIndex: 3 }],
      }),
    );
    expect(parsed.canvas_nodes[0]).toEqual({ id: "n1", type: "workflowNode", position: { x: 0, y: 0 }, data: { kind: "k" } });
    expect(parsed.canvas_edges[0]).toEqual({ id: "e1", source: "n1", target: "n2", type: "waypoint" });
  });

  it("fills defaults for a minimal / legacy file", () => {
    const parsed = parseWorkflowExportFile(validFile());
    expect(parsed).toMatchObject({
      description: null,
      folder: null,
      visibility: "private",
      notes: null,
      static_attributes: [],
      credential_references: [],
      templates: [],
    });
    expect(Number.isNaN(Date.parse(parsed.exported_at))).toBe(false);
  });

  it("only accepts 'public' as an explicit non-default visibility", () => {
    expect(parseWorkflowExportFile(validFile({ visibility: "public" })).visibility).toBe("public");
    expect(parseWorkflowExportFile(validFile({ visibility: "shared" })).visibility).toBe("private");
  });

  it("sanitises credential references", () => {
    const parsed = parseWorkflowExportFile(
      validFile({
        credential_references: [
          { name: " g ", visibility: "global", owner_username: "ignored" },
          { name: "p", visibility: "anything", owner_username: "bob" },
          { name: "p2", owner_username: 5 },
          { name: "   " },
          { visibility: "global" },
          null,
          "text",
        ],
      }),
    );
    expect(parsed.credential_references).toEqual([
      { name: "g", visibility: "global", owner_username: null },
      { name: "p", visibility: "private", owner_username: "bob" },
      { name: "p2", visibility: "private", owner_username: null },
    ]);
  });

  it("skips malformed templates but keeps valid ones", () => {
    const parsed = parseWorkflowExportFile(
      validFile({
        templates: [
          { id: 1, name: "ok", content: "x" },
          { id: "2", name: "string id" },
          { id: 0, name: "zero id" },
          { id: -1, name: "negative id" },
          { id: 3 },
          { id: 4, name: "  " },
          null,
        ],
      }),
    );
    expect(parsed.templates.map((t) => [t.id, t.name])).toEqual([
      [1, "ok"],
      [2, "string id"],
    ]);
  });

  it("strips legacy send-mail settings from nodes while parsing", () => {
    const parsed = parseWorkflowExportFile(
      validFile({
        canvas_nodes: [node("send-mail", { to: "a@b.c", smtp_host: "h", credential_reference: "c" })],
      }),
    );
    expect(
      (parsed.canvas_nodes[0].data as { pluginConfig: unknown }).pluginConfig,
    ).toEqual({ to: "a@b.c" });
  });

  // A hand-edited or corrupted file must surface as a parse error the UI can
  // show, not as a raw TypeError.
  it.each([
    ["canvas_nodes", null],
    ["canvas_nodes", "text"],
    ["canvas_edges", 5],
    ["canvas_groups", [1]],
  ])("reports a bad %s entry (%j) as a WorkflowImportParseError", (field, entry) => {
    expect(() => parseWorkflowExportFile(validFile({ [field]: [entry] }))).toThrow(
      WorkflowImportParseError,
    );
  });
});

describe("buildCredentialRemapRequirements", () => {
  const nodes = [node("run-command", { credential_reference: "lab" })];

  it("lists a visible global credential as existing (preselected, still shown)", () => {
    const reqs = buildCredentialRemapRequirements(
      [{ name: "lab", visibility: "global", owner_username: null }],
      nodes,
      [cred("lab", "global")],
      "me",
    );
    expect(reqs).toMatchObject([{ name: "lab", exists: true }]);
  });

  it("requires a remap for a global credential that is not visible here", () => {
    const [req] = buildCredentialRemapRequirements(
      [{ name: "lab", visibility: "global", owner_username: null }],
      nodes,
      [],
      "me",
    );
    expect(req).toMatchObject({
      name: "lab",
      visibility: "global",
      credentialType: "ssh",
      exists: false,
    });
  });

  it("preselects my own private credential only while it still exists", () => {
    const meta = [{ name: "lab", visibility: "private" as const, owner_username: "me" }];
    expect(
      buildCredentialRemapRequirements(meta, nodes, [cred("lab", "private", "me")], "me")[0].exists,
    ).toBe(true);
    expect(buildCredentialRemapRequirements(meta, nodes, [], "me")[0].exists).toBe(false);
  });

  it("does not preselect a global credential of the same name for my private one", () => {
    const meta = [{ name: "lab", visibility: "private" as const, owner_username: "me" }];
    expect(buildCredentialRemapRequirements(meta, nodes, [cred("lab", "global")], "me")[0].exists).toBe(
      false,
    );
  });

  it.each([["alice"], [null]])(
    "never preselects a private credential owned by %j",
    (owner) => {
      const meta = [{ name: "lab", visibility: "private" as const, owner_username: owner }];
      expect(
        buildCredentialRemapRequirements(meta, nodes, [cred("lab", "private", "me")], "me")[0].exists,
      ).toBe(false);
    },
  );

  it("treats a legacy file (no sidecar) as preselect-when-visible", () => {
    expect(buildCredentialRemapRequirements([], nodes, [cred("lab", "global")], "me")[0].exists).toBe(true);
    const [req] = buildCredentialRemapRequirements([], nodes, [], "me");
    expect(req).toMatchObject({ visibility: "unknown", owner_username: null });
  });

  it("does not preselect a private credential for a global one of the file", () => {
    const meta = [{ name: "lab", visibility: "global" as const, owner_username: null }];
    expect(buildCredentialRemapRequirements(meta, nodes, [cred("lab", "private", "me")], "me")[0].exists).toBe(
      false,
    );
  });

  it("does not preselect my private credential for a file that names no owner", () => {
    expect(
      buildCredentialRemapRequirements([], nodes, [cred("lab", "private", "me")], "me")[0].exists,
    ).toBe(false);
  });

  it("infers the required credential type from the step kind", () => {
    const reqs = buildCredentialRemapRequirements(
      [],
      [
        node("encrypt-attribute", { credential_reference: "secret" }),
        node("add-pyats-testbed", { credential_reference: "generic" }),
        node("run-command", { credential_reference: "ssh-cred" }),
      ],
      [],
      "me",
    );
    expect(Object.fromEntries(reqs.map((r) => [r.name, r.credentialType]))).toEqual({
      secret: "shared_secret",
      generic: "generic",
      "ssh-cred": "ssh",
    });
  });
});

describe("send-webhook credential remap", () => {
  it("follows auth_type: basic -> generic_only, bearer/header -> token, none -> not collected", () => {
    const nodes = [
      node("send-webhook", { auth_type: "basic", credential_reference: "b" }),
      node("send-webhook", { auth_type: "bearer", credential_reference: "t" }),
      node("send-webhook", { auth_type: "header", credential_reference: "k" }),
      node("send-webhook", { auth_type: "none", credential_reference: "left-over" }),
    ];
    const reqs = buildCredentialRemapRequirements([], nodes, [], "me");
    expect(Object.fromEntries(reqs.map((r) => [r.name, r.credentialType]))).toEqual({
      b: "generic_only",
      t: "token",
      k: "token",
    });
  });
});

describe("source remap requirements", () => {
  it("lists every referenced source id and flags the ones that exist on the target", () => {
    const nodes = [
      node("a", { nautobot_source_id: "nb-1" }),
      node("b", { nautobot_source_id: "nb-2" }),
    ];
    expect(buildSourceRemapRequirements(nodes, "nautobot_source_id", ["nb-1"])).toEqual([
      { sourceId: "nb-1", exists: true },
      { sourceId: "nb-2", exists: false },
    ]);
  });
});

describe("applyStringFieldRemap", () => {
  it("rewrites matching values (trimmed) and leaves others", () => {
    const nodes = [
      node("a", { credential_reference: " old " }),
      node("b", { credential_reference: "keep" }),
    ];
    const result = applyStringFieldRemap(nodes, "credential_reference", new Map([["old", "new"]]));
    const refs = result.map(
      (n) => ((n.data as Node).pluginConfig as Node).credential_reference,
    );
    expect(refs).toEqual(["new", "keep"]);
  });

  it("clears the field when the target is an empty string", () => {
    const result = applyStringFieldRemap(
      [node("a", { credential_reference: "old" })],
      "credential_reference",
      new Map([["old", ""]]),
    );
    expect(((result[0].data as Node).pluginConfig as Node).credential_reference).toBe("");
  });

  it("does not mutate the input, with or without a remap", () => {
    const original = [node("a", { credential_reference: "old" })];
    const snapshot = structuredClone(original);
    const withRemap = applyStringFieldRemap(original, "credential_reference", new Map([["old", "new"]]));
    const withoutRemap = applyStringFieldRemap(original, "credential_reference", new Map());
    expect(original).toEqual(snapshot);
    expect(withRemap[0]).not.toBe(original[0]);
    expect(withoutRemap[0]).not.toBe(original[0]);
  });

  it("tolerates nodes without data or pluginConfig", () => {
    const nodes: Node[] = [{}, { data: null }, { data: {} }, { data: { pluginConfig: 3 } }];
    expect(() =>
      applyStringFieldRemap(nodes, "credential_reference", new Map([["a", "b"]])),
    ).not.toThrow();
  });
});

describe("resolveWorkflowTemplatesOnImport", () => {
  const exported = (id: number, name: string) =>
    ({ id, name, template_type: "jinja2", category: "netmiko", content: "", variables: {},
      pre_run_commands: [], pre_run_use_textfsm: false, nautobot_attributes: [],
      description: null, notes: null }) as never;

  it("reuses an existing template with the same name and creates the rest", async () => {
    const createTemplate = vi.fn(async (payload: { name: string }) =>
      ({ id: 500, name: payload.name }) as unknown as Template,
    );
    const remap = await resolveWorkflowTemplatesOnImport({
      exportedTemplates: [exported(1, "existing"), exported(2, "fresh")],
      existingTemplates: [{ id: 77, name: "existing" } as never],
      createTemplate,
    });
    expect(remap).toEqual(new Map([[1, 77], [2, 500]]));
    expect(createTemplate).toHaveBeenCalledTimes(1);
  });

  it("creates a same-named template only once", async () => {
    const createTemplate = vi.fn(async (payload: { name: string }) =>
      ({ id: 500, name: payload.name }) as unknown as Template,
    );
    const remap = await resolveWorkflowTemplatesOnImport({
      exportedTemplates: [exported(1, "dup"), exported(2, "dup")],
      existingTemplates: [],
      createTemplate,
    });
    expect(createTemplate).toHaveBeenCalledTimes(1);
    expect(remap).toEqual(new Map([[1, 500], [2, 500]]));
  });

  it("propagates a creation failure", async () => {
    await expect(
      resolveWorkflowTemplatesOnImport({
        exportedTemplates: [exported(1, "x")],
        existingTemplates: [],
        createTemplate: async () => {
          throw new Error("boom");
        },
      }),
    ).rejects.toThrow("boom");
  });
});

describe("export -> import round trip", () => {
  it("preserves the canvas, references and templates through JSON", () => {
    const canvasNodes = [
      node("run-command", { credential_reference: "lab", template_id: 5, git_repository_id: 3 }),
      node("send-mail", { to: "ops@example.com" }),
    ];
    const template = {
      id: 5, name: "t", description: "d", notes: "n", template_type: "jinja2",
      category: "netmiko", content: "show ver", variables: { a: { value: "1", type: "custom" } },
      pre_run_commands: ["terminal length 0"], pre_run_use_textfsm: true,
      nautobot_attributes: ["name"],
    } as unknown as Template;

    const file = {
      export_format: WORKFLOW_EXPORT_FORMAT,
      exported_at: "2026-01-01T00:00:00.000Z",
      name: "Backup",
      description: "desc",
      folder: "ops",
      visibility: "public",
      notes: "wiki",
      canvas_nodes: canvasNodes,
      canvas_edges: [{ id: "e", source: "a", target: "b" }],
      canvas_groups: [{ id: "g" }],
      static_attributes: [],
      credential_references: buildCredentialExportReferences(
        collectCredentialReferencesFromCanvas(canvasNodes),
        [cred("lab", "global")],
      ),
      templates: buildWorkflowExportTemplates(collectTemplateIdsFromCanvas(canvasNodes), [template]),
      git_repositories: buildGitRepositoryExportRefs(
        collectGitRepositoryIdsFromCanvas(canvasNodes),
        [{ id: 3, name: "configs", category: "device_configs" }],
      ),
      reports: [],
    };

    const parsed = parseWorkflowExportFile(JSON.parse(JSON.stringify(file)));
    expect(parsed).toEqual(file);
  });
});
