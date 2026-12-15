import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ReportDataWidget } from "@/components/features/dashboard/widgets/report-data-widget";
import type { ReportQuerySpec } from "@/components/features/reports/types/report-query";

const QUERY: ReportQuerySpec = {
  source: "report_data",
  dataset: "checkmk_sync",
  scope: { kind: "latest" },
  filters: [],
  group_by: ["status"],
  metrics: [{ op: "count", alias: "devices" }],
  select: [],
  order_by: [],
  limit: 500,
};

const reportQuery = vi.fn();

vi.mock("@/hooks/queries/use-dashboard-report-data-query", () => ({
  useDashboardReportDataQuery: (query: unknown) => reportQuery(query),
}));
// The builder and the charts are covered by the Reports tests; here only the wiring matters.
vi.mock(
  "@/components/features/reports/components/section-query-dialog",
  () => ({
    SectionQueryDialog: ({
      open,
      onSave,
    }: {
      open: boolean;
      onSave: (query: ReportQuerySpec) => void;
    }) =>
      open ? (
        <button onClick={() => onSave(QUERY)} type="button">
          save-query
        </button>
      ) : null,
  }),
);
vi.mock("@/components/features/reports/components/section-result", () => ({
  SectionResult: ({ presentation }: { presentation: string }) => (
    <div data-testid="result">{presentation}</div>
  ),
}));

const RESULT = {
  columns: [
    { key: "status", label: "status", type: "string" },
    { key: "devices", label: "devices", type: "number" },
  ],
  rows: [["ok", 3]],
  truncated: false,
};

beforeEach(() => {
  reportQuery.mockReturnValue({
    data: undefined,
    isLoading: false,
    error: null,
  });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("ReportDataWidget", () => {
  it("asks for a query first and saves the one the dialog returns", () => {
    const onSettingsChange = vi.fn();
    render(<ReportDataWidget onSettingsChange={onSettingsChange} />);
    expect(reportQuery).toHaveBeenLastCalledWith(null);

    fireEvent.click(
      screen.getByRole("button", { name: "Set up query", hidden: false }),
    );
    fireEvent.click(screen.getByText("save-query"));
    expect(onSettingsChange).toHaveBeenCalledWith({ query: QUERY });
  });

  it("draws the result with a presentation that fits the query", () => {
    reportQuery.mockReturnValue({
      data: RESULT,
      isLoading: false,
      error: null,
    });
    render(<ReportDataWidget settings={{ query: QUERY }} />);
    expect(reportQuery).toHaveBeenLastCalledWith(QUERY);
    expect(screen.getByTestId("result").textContent).toBe("bar");
  });

  it("uses the saved presentation over the derived one", () => {
    reportQuery.mockReturnValue({
      data: RESULT,
      isLoading: false,
      error: null,
    });
    render(
      <ReportDataWidget settings={{ query: QUERY, presentation: "table" }} />,
    );
    expect(screen.getByTestId("result").textContent).toBe("table");
  });

  it("says so when the query matched nothing, and shows the error text", () => {
    reportQuery.mockReturnValue({
      data: { ...RESULT, rows: [] },
      isLoading: false,
      error: null,
    });
    render(<ReportDataWidget settings={{ query: QUERY }} />);
    expect(screen.getByText("The query matched no data.")).toBeTruthy();
    cleanup();

    reportQuery.mockReturnValue({
      data: undefined,
      isLoading: false,
      error: new Error("403"),
    });
    render(<ReportDataWidget settings={{ query: QUERY }} />);
    expect(screen.getByText(/Failed to load report data: 403/)).toBeTruthy();
  });

  it("flags a truncated result", () => {
    reportQuery.mockReturnValue({
      data: { ...RESULT, truncated: true },
      isLoading: false,
      error: null,
    });
    render(<ReportDataWidget settings={{ query: QUERY }} />);
    expect(
      screen.getByText(/more rows matched than the query limit/),
    ).toBeTruthy();
  });

  it("ignores an unusable saved query instead of crashing", () => {
    render(<ReportDataWidget settings={{ query: { dataset: 5 } }} />);
    expect(reportQuery).toHaveBeenLastCalledWith(null);
    expect(screen.getByText("Not configured")).toBeTruthy();
  });
});
