import { describe, expect, it } from "vitest";

import { normalizeGenerateReportConfig } from "./config";

describe("normalizeGenerateReportConfig", () => {
  it("fills the backend's defaults", () => {
    expect(normalizeGenerateReportConfig({})).toEqual({
      linked_reports: [],
      create_pdf: true,
      create_csv: false,
    });
  });

  it("keeps one report only", () => {
    const linked_reports = [
      { report_id: 1, report_name: "a" },
      { report_id: 2, report_name: "b" },
    ];

    expect(
      normalizeGenerateReportConfig({ linked_reports }).linked_reports,
    ).toEqual([linked_reports[0]]);
  });
});
