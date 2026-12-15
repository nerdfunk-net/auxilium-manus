"use client";

import { useMutation } from "@tanstack/react-query";

import { downloadFromProxy } from "@/lib/proxy-download";

/** What a snapshot can be downloaded as: the report text as PDF, the raw section data as CSV. */
export type SnapshotDownloadFormat = "pdf" | "csv";

/**
 * Downloads a snapshot through the proxy (the browser saves the file). The CSV is one file for a
 * report with one section and a zip with one file per section otherwise; the server names it.
 */
export function useReportSnapshotDownload(format: SnapshotDownloadFormat) {
  return useMutation<void, Error, number>({
    mutationFn: (snapshotId) =>
      downloadFromProxy(
        `/api/proxy/reports/snapshots/${snapshotId}/${format}`,
        `report-${snapshotId}.${format}`,
      ),
  });
}
