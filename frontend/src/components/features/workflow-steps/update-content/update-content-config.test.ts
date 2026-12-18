import { describe, expect, it } from "vitest";

import {
  buildUpdateContentConfig,
  createReplaceRule,
  isKnownReplacementMode,
  parseUpdateContentConfig,
  selectSourceStep,
  summarizeReplaceRule,
} from "./update-content-config";

describe("update-content rendered template rules", () => {
  it("defaults an old rule without the new keys to text mode", () => {
    const parsed = parseUpdateContentConfig({
      replace_rules: [{ id: "a", pattern: "x", replacement: "y" }],
    });
    expect(parsed.replace_rules[0]).toMatchObject({
      replacement_mode: "text",
      source_step_node_id: "",
      parsed_output_key: "",
    });
  });

  it("keeps the rendered template fields through build and parse", () => {
    const rule = createReplaceRule({
      replacement_mode: "rendered_template",
      source_step_node_id: "render-1",
      parsed_output_key: "loop",
    });
    const built = buildUpdateContentConfig({}, { replace_rules: [rule] });
    expect(parseUpdateContentConfig(built).replace_rules[0]).toMatchObject({
      replacement_mode: "rendered_template",
      source_step_node_id: "render-1",
      parsed_output_key: "loop",
    });
  });

  it("keeps an unknown mode so the editor can flag it", () => {
    const parsed = parseUpdateContentConfig({
      replace_rules: [{ pattern: "x", replacement: "y", replacement_mode: "jinja" }],
    });
    const rule = parsed.replace_rules[0];
    expect(rule.replacement_mode).toBe("jinja");
    expect(isKnownReplacementMode(rule.replacement_mode)).toBe(false);
    // Saving the step from the UI must not turn it into a text rule.
    const built = buildUpdateContentConfig({}, { replace_rules: parsed.replace_rules });
    expect(parseUpdateContentConfig(built).replace_rules[0].replacement_mode).toBe("jinja");
  });

  it("normalizes the case and spaces of a known mode like the backend", () => {
    const parsed = parseUpdateContentConfig({
      replace_rules: [{ pattern: "x", replacement_mode: " Rendered_Template " }],
    });
    expect(parsed.replace_rules[0].replacement_mode).toBe("rendered_template");
  });

  it("summarizes a rendered template rule with its source", () => {
    const rule = createReplaceRule({
      pattern: "interface Loopback0",
      replacement_mode: "rendered_template",
      source_step_node_id: "render-1",
      parsed_output_key: "loop",
    });
    expect(summarizeReplaceRule(rule)).toBe(
      "interface Loopback0 → rendered template render-1 / loop",
    );
    expect(summarizeReplaceRule({ ...rule, source_step_node_id: "" })).toContain(
      "(no render step)",
    );
  });

  it("takes the output key of a newly chosen render step", () => {
    const steps = [
      { nodeId: "render-a", outputKey: "interface_config" },
      { nodeId: "render-b", outputKey: "device_config" },
    ];
    const rule = createReplaceRule({ replacement_mode: "rendered_template" });
    const first = selectSourceStep(rule, "render-a", steps);
    expect(first).toMatchObject({
      source_step_node_id: "render-a",
      parsed_output_key: "interface_config",
    });
    const second = selectSourceStep(first, "render-b", steps);
    expect(second.parsed_output_key).toBe("device_config");
    // Picking the same step again keeps a key the author edited.
    const edited = { ...second, parsed_output_key: "custom" };
    expect(selectSourceStep(edited, "render-b", steps).parsed_output_key).toBe("custom");
  });
});
