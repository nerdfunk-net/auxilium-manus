import { describe, expect, it } from "vitest";

import type { ConditionGroup, ConditionItem, ConditionTree } from "../types/device-selector";
import { generateConditionTreeAscii, showsGroupLogicBadge } from "./group-utils";

const cond = (field: string, operator: string, value: string): ConditionItem => ({
  id: `${field}-${operator}`,
  field,
  operator,
  value,
});

const group = (logic: ConditionGroup["logic"], ...items: ConditionItem[]): ConditionGroup => ({
  id: `g-${logic}`,
  type: "group",
  logic,
  internalLogic: "AND",
  items,
});

const tree = (...items: (ConditionItem | ConditionGroup)[]): ConditionTree => ({
  type: "root",
  internalLogic: "AND",
  items,
});

describe("showsGroupLogicBadge", () => {
  it("shows NOT everywhere, AND and OR only after a sibling", () => {
    expect(showsGroupLogicBadge("NOT", true)).toBe(true);
    expect(showsGroupLogicBadge("NOT", false)).toBe(true);
    expect(showsGroupLogicBadge("AND", true)).toBe(false);
    expect(showsGroupLogicBadge("AND", false)).toBe(true);
    expect(showsGroupLogicBadge("OR", true)).toBe(false);
    expect(showsGroupLogicBadge("OR", false)).toBe(true);
  });
});

describe("generateConditionTreeAscii", () => {
  it("marks a NOT group even when it is the first item", () => {
    const ascii = generateConditionTreeAscii(
      tree(
        group("NOT", cond("name", "contains", "switch")),
        cond("all_devices", "equals", "true"),
      ),
    );
    expect(ascii).toContain("├─ [NOT] GROUP (AND)");
  });

  it("leaves a first AND group unmarked and marks a later one", () => {
    const ascii = generateConditionTreeAscii(
      tree(group("AND", cond("name", "equals", "a")), group("AND", cond("name", "equals", "b"))),
    );
    expect(ascii).toContain("├─ GROUP (AND)");
    expect(ascii).toContain("└─ [AND] GROUP (AND)");
  });
});
