import { describe, expect, it } from "vitest";

import { LABEL_LIMITS, normalizeLabelConfig } from "./label-config";

describe("normalizeLabelConfig", () => {
  it("returns the defaults for a missing config", () => {
    expect(normalizeLabelConfig(undefined)).toEqual({
      text: "Label",
      font_size: 16,
      font_family: "sans",
      bold: false,
      color: "#0f172a",
      width: 200,
      height: 40,
    });
  });

  it("clamps huge and tiny saved sizes", () => {
    const label = normalizeLabelConfig({ font_size: 1e7, width: 1e21, height: 1 });
    expect(label.font_size).toBe(LABEL_LIMITS.fontSize.max);
    expect(label.width).toBe(LABEL_LIMITS.width.max);
    expect(label.height).toBe(LABEL_LIMITS.height.min);
  });

  it("keeps valid values and only known font families", () => {
    const label = normalizeLabelConfig({ font_size: 24, bold: true, font_family: "serif" });
    expect(label).toMatchObject({ font_size: 24, bold: true, font_family: "serif" });
    expect(normalizeLabelConfig({ font_family: "constructor" }).font_family).toBe("sans");
  });
});
