"use client";

import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  applyDeviceWindow,
  hasWindow,
  NO_WINDOW,
  type DeviceWindowParse,
} from "./utils/device-window";
import { previewRequestFor, type PreviewSelection } from "./utils/inventory-link";
import { useApi } from "@/hooks/use-api";
import type { DevicePreview } from "@/hooks/queries/use-get-nautobot-devices-preview-mutation";
import { queryKeys } from "@/lib/query-keys";

interface PreviewDialogProps {
  open: boolean;
  config: PreviewSelection;
  inventoryName?: string | null;
  /** Optional limit / offset, parsed with the run's rules; invalid values show an error. */
  deviceWindow?: DeviceWindowParse;
  onClose: () => void;
}

interface PreviewApiResponse {
  devices: DevicePreview[];
  total_count: number;
}

async function fetchDevicePreview(
  apiCall: ReturnType<typeof useApi>["apiCall"],
  config: PreviewSelection,
): Promise<{ devices: DevicePreview[]; total: number }> {
  const request = previewRequestFor(config);
  const response =
    request.method === "GET"
      ? await apiCall<PreviewApiResponse>(request.path, { method: "GET" })
      : await apiCall<PreviewApiResponse>(request.path, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(request.body),
        });
  return { devices: response.devices, total: response.total_count };
}

const VALID_NO_WINDOW: DeviceWindowParse = { ok: true, window: NO_WINDOW };

export function DeviceSelectionPreviewDialog({
  open,
  config,
  inventoryName,
  deviceWindow = VALID_NO_WINDOW,
  onClose,
}: PreviewDialogProps) {
  const { apiCall } = useApi();
  // Cache key: what is being previewed (a linked inventory, or the ad-hoc selection).
  const selectionKey = useMemo(() => {
    const request = previewRequestFor(config);
    return JSON.stringify(request.method === "GET" ? request.path : request.body);
  }, [config]);

  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: queryKeys.sourcesNautobot.preview(config.source_id, selectionKey),
    queryFn: () => fetchDevicePreview(apiCall, config),
    // An invalid limit / offset fails the run before Nautobot is called: no fetch either.
    enabled: open && Boolean(config.source_id) && deviceWindow.ok,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });

  // The window is applied to the fetched list only; the shared endpoint and cache stay as-is.
  const activeWindow = deviceWindow.ok ? deviceWindow.window : NO_WINDOW;
  const windowError = deviceWindow.ok ? null : deviceWindow.errors.join(" ");
  const shown = windowError ? undefined : data;
  const windowed = useMemo(
    () => (shown ? applyDeviceWindow(shown.devices, activeWindow) : []),
    [shown, activeWindow],
  );
  const windowActive = hasWindow(activeWindow);
  const limitText = activeWindow.limit === null ? "none" : String(activeWindow.limit);

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Device Preview</DialogTitle>
          <DialogDescription>
            {inventoryName ? (
              <>
                Devices from{" "}
                <span className="font-medium">&ldquo;{inventoryName}&rdquo;</span> via{" "}
                <span className="font-medium">{config.source_id || "—"}</span>
              </>
            ) : (
              <>
                Devices from{" "}
                <span className="font-medium">{config.source_id || "—"}</span> matching
                selected inventory
              </>
            )}
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-[160px]">
          {windowError && (
            <div className="flex flex-col items-center gap-2 py-4 text-center">
              <p className="text-sm font-medium text-destructive">Invalid limit or offset</p>
              <p className="max-w-xs text-xs text-muted-foreground">
                {windowError} A run with these values fails before any device is selected.
              </p>
            </div>
          )}

          {!windowError && isLoading && (
            <div className="space-y-2">
              {[...Array(4)].map((_, index) => (
                <div className="h-8 animate-pulse rounded bg-muted" key={index} />
              ))}
            </div>
          )}

          {!windowError && isError && (
            <div className="flex flex-col items-center gap-2 py-4 text-center">
              <p className="text-sm font-medium text-destructive">Preview unavailable</p>
              <p className="max-w-xs text-xs text-muted-foreground">
                {error instanceof Error
                  ? error.message
                  : "Could not reach the backend. Make sure the server is running."}
              </p>
              <Button className="mt-2" onClick={() => void refetch()} size="sm" variant="outline">
                Retry
              </Button>
            </div>
          )}

          {shown && shown.total === 0 && (
            <p className="py-4 text-center text-xs text-muted-foreground">
              No devices matched the selected inventory.
            </p>
          )}

          {shown && shown.total > 0 && windowed.length === 0 && (
            <p className="py-4 text-center text-xs text-muted-foreground">
              Offset {activeWindow.offset} is past the end of the {shown.total} device
              {shown.total !== 1 ? "s" : ""}.
            </p>
          )}

          {shown && windowed.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs text-muted-foreground">
                {windowActive
                  ? `Showing ${windowed.length} of ${shown.total} devices (offset ${activeWindow.offset}, limit ${limitText})`
                  : `${shown.total} device${shown.total !== 1 ? "s" : ""} found`}
              </p>
              <div className="max-h-64 overflow-y-auto rounded border">
                <table className="w-full text-xs">
                  <thead className="sticky top-0 bg-muted/80">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">Name</th>
                      <th className="px-3 py-2 text-left font-medium">Location</th>
                      <th className="px-3 py-2 text-left font-medium">Role</th>
                      <th className="px-3 py-2 text-left font-medium">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {windowed.map((device) => (
                      <tr className="border-t" key={device.id}>
                        <td className="px-3 py-2 font-mono">{device.name ?? "—"}</td>
                        <td className="px-3 py-2 text-muted-foreground">
                          {device.location ?? "—"}
                        </td>
                        <td className="px-3 py-2 text-muted-foreground">
                          {device.role ?? "—"}
                        </td>
                        <td className="px-3 py-2 text-muted-foreground">
                          {device.status ?? "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <DialogFooter>
          <Button onClick={onClose} size="sm" variant="outline">
            Close
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
