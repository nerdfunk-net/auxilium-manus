import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryWrapper } from "@/test/query-wrapper";

import { emptyTree } from "./condition-builder/types";
import { DeviceSelectionPreviewDialog } from "./preview-dialog";
import { parseDeviceWindow } from "./utils/device-window";
import type { PreviewSelection } from "./utils/inventory-link";

const h = vi.hoisted(() => ({ apiCall: vi.fn() }));
vi.mock("@/hooks/use-api", () => ({ useApi: () => ({ apiCall: h.apiCall }) }));

const SELECTION: PreviewSelection = {
  source_id: "src-1",
  inventory_id: 42,
  inventory_type: "filter",
  device_filter: emptyTree(),
  device_ids: [],
};

const device = (name: string) => ({
  id: `id-${name}`,
  name,
  serial: null,
  location: null,
  role: null,
  tags: [],
  device_type: null,
  manufacturer: null,
  status: null,
  primary_ip4: null,
});

function renderPreview(config: Record<string, unknown>) {
  const { wrapper: Wrapper } = createQueryWrapper();
  render(
    <Wrapper>
      <DeviceSelectionPreviewDialog
        open
        config={SELECTION}
        deviceWindow={parseDeviceWindow(config)}
        onClose={() => undefined}
      />
    </Wrapper>,
  );
}

beforeEach(() => {
  h.apiCall.mockReset().mockResolvedValue({
    devices: ["d", "a", "c", "b"].map(device),
    total_count: 4,
  });
});

describe("DeviceSelectionPreviewDialog with a limit / offset", () => {
  it("lists the same name-sorted slice a run keeps", async () => {
    renderPreview({ limit: 2, offset: 1 });

    expect(await screen.findByText(/Showing 2 of 4 devices/)).toBeTruthy();
    expect(screen.getByText("b")).toBeTruthy();
    expect(screen.getByText("c")).toBeTruthy();
    expect(screen.queryByText("a")).toBeNull();
    expect(screen.queryByText("d")).toBeNull();
  });

  it("shows an error and fetches nothing for a value the run rejects (R-02)", async () => {
    renderPreview({ limit: 0 });

    expect(screen.getByText("Invalid limit or offset")).toBeTruthy();
    await waitFor(() => expect(h.apiCall).not.toHaveBeenCalled());
    expect(screen.queryByText(/devices found/)).toBeNull();
  });
});
