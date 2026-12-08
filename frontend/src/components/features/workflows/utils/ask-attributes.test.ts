import { describe, expect, it } from "vitest";

import { analyseTarget } from "@/components/features/workflow-steps/start-workflow/start-workflow-config";

import {
  answersFor,
  computeAskAttributeConfigs,
  invalidAnswers,
  scheduleAnswers,
} from "./ask-attributes";
import { mergeRunInputAttributes } from "./run-input-attributes";
import { validateCanvasWorkflow } from "./workflow-validation";

function node(attributes: Record<string, unknown>, extra: Record<string, unknown> = {}) {
  return {
    id: "set-default-attributes-1",
    data: {
      kind: "set-default-attributes",
      title: "Defaults",
      pluginConfig: { nautobot_source_id: "nb", attributes, ...extra },
    },
  };
}

const ASKING = {
  role: { enabled: true, value: "Core", ask: true },
  status: { enabled: true, value: "Active" },
  serial: { enabled: false, value: "", ask: true },
  tags: { enabled: true, value: ["a"], ask: true },
  device_type: { enabled: true, model: "C9300", manufacturer: "Cisco", ask: true },
  custom_fields: {
    net: { enabled: true, value: "", ask: true },
    other: { enabled: true, value: "x" },
  },
};

describe("ask at run", () => {
  it("collects what a manual-mode step asks, pre-filled with its saved values", () => {
    const config = computeAskAttributeConfigs([node(ASKING)])["set-default-attributes-1"];
    expect(config.title).toBe("Defaults");
    expect(config.sourceId).toBe("nb");
    expect(answersFor(config, undefined)).toEqual({
      role: "Core",
      tags: ["a"],
      device_type: { model: "C9300", manufacturer: { name: "Cisco" } },
      custom_fields: { net: "" },
    });
  });

  it("keeps stored answers and drops what is no longer asked", () => {
    const config = computeAskAttributeConfigs([node(ASKING)])["set-default-attributes-1"];
    const answers = answersFor(config, {
      role: "Edge",
      status: "gone",
      custom_fields: { net: "lab", other: "gone" },
    });
    expect(answers.role).toBe("Edge");
    expect(answers).not.toHaveProperty("status");
    expect(answers.custom_fields).toEqual({ net: "lab" });
  });

  it("asks nothing in git mode or without an Ask toggle", () => {
    expect(computeAskAttributeConfigs([node(ASKING, { mode: "git" })])).toEqual({});
    expect(
      computeAskAttributeConfigs([node({ role: { enabled: true, value: "x" } })]),
    ).toEqual({});
  });

  it("declares one run input per asking step and removes it with the last toggle", () => {
    const declared = mergeRunInputAttributes([node(ASKING)], []);
    expect(declared).toEqual([
      { name: "set-default-attributes-1", type: "attributes", required: false },
    ]);
    expect(mergeRunInputAttributes([node({})], declared)).toEqual([]);
  });
});

describe("ask at run and other callers", () => {
  it("is not offered by the Run Workflow step", () => {
    const analysis = analyseTarget(
      [],
      [{ name: "n1", type: "attributes", required: false }],
    );
    expect(analysis.otherAttributes).toEqual([]);
  });
});

describe("ask at run: stored blanks and name clashes", () => {
  it("keeps a stored blank instead of putting the saved value back", () => {
    const config = computeAskAttributeConfigs([node(ASKING)])["set-default-attributes-1"];
    const answers = answersFor(config, {
      role: null,
      tags: null,
      device_type: null,
      custom_fields: { net: null },
    });
    expect(answers.role).toBeNull();
    expect(answers.tags).toEqual([]);
    expect(answers.device_type).toEqual({ model: "", manufacturer: {} });
    expect(answers.custom_fields).toEqual({ net: null });
  });

  it("gives a partial stored device type the shape the form needs", () => {
    const config = computeAskAttributeConfigs([node(ASKING)])["set-default-attributes-1"];
    expect(answersFor(config, { device_type: { model: "M" } }).device_type).toEqual({
      model: "M",
      manufacturer: {},
    });
  });

  it("does not take over another input with the step's name, and refuses the save", () => {
    const own = { name: "set-default-attributes-1", type: "secret" as const, required: true };
    expect(mergeRunInputAttributes([node(ASKING)], [own])).toEqual([own]);

    const issues = validateCanvasWorkflow(
      [node(ASKING)] as unknown as Parameters<typeof validateCanvasWorkflow>[0],
      [],
      [],
      [own],
    ).issues;
    expect(issues.join(" ")).toContain('"set-default-attributes-1"');
  });
});

describe("ask at run: what a schedule stores", () => {
  const configs = computeAskAttributeConfigs([node(ASKING)]);

  it("stores every question of a new schedule", () => {
    const { inputs } = scheduleAnswers({}, configs, { isNew: true });
    expect(inputs["set-default-attributes-1"]).toMatchObject({ role: "Core" });
  });

  it("adds nothing to an existing schedule that was not touched", () => {
    expect(scheduleAnswers({}, configs, { isNew: false }).inputs).toEqual({});
    const stored = { "set-default-attributes-1": { role: null } };
    expect(scheduleAnswers(stored, configs, { isNew: false }).inputs).toEqual(stored);
  });

  it("reports an invalid value", () => {
    const values = { "set-default-attributes-1": invalidAnswers("Count is wrong.", {}) };
    expect(scheduleAnswers(values, configs, { isNew: false }).problem).toBe("Count is wrong.");
  });
});
