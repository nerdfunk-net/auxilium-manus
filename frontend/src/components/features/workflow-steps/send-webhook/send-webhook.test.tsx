import { QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createTestQueryClient } from "@/test/query-wrapper";

import { HeadersEditor } from "./headers-editor";
import { SendWebhookPlugin } from "./index";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn() }),
  usePathname: () => "/",
  useSearchParams: () => new URLSearchParams(),
}));

vi.mock(
  "@/components/features/settings/credentials/hooks/use-credentials-query",
  () => ({
    useCredentialsQuery: () => ({
      isLoading: false,
      data: {
        credentials: [
          { name: "basic-cred", type: "generic", status: "active" },
          { name: "tok-cred", type: "token", status: "active" },
          { name: "old-tok", type: "token", status: "expired" },
          { name: "dev-ssh", type: "ssh", status: "active" },
        ],
      },
    }),
  }),
);

afterEach(cleanup);

const COMMON = { nodeId: "n1", workflowNodes: [], workflowEdges: [] };

async function openPanel(config: Record<string, unknown>, onChange = vi.fn()) {
  const { ConfigPanel } = SendWebhookPlugin;
  await act(async () => {
    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <ConfigPanel
          {...COMMON}
          config={config}
          onChange={onChange}
          onPreview={() => undefined}
        />
      </QueryClientProvider>,
    );
  });
  return onChange;
}

describe("HeadersEditor", () => {
  it("adds, edits and removes a header immutably", () => {
    const onChange = vi.fn();
    const headers = [{ name: "X-A", value: "1" }];
    render(
      <QueryClientProvider client={createTestQueryClient()}>
        <HeadersEditor {...COMMON} headers={headers} onChange={onChange} />
      </QueryClientProvider>,
    );

    fireEvent.click(screen.getByText("Add header"));
    expect(onChange).toHaveBeenLastCalledWith([
      ...headers,
      { name: "", value: "" },
    ]);

    fireEvent.change(screen.getByLabelText("Header 1 name"), {
      target: { value: "X-B" },
    });
    expect(onChange).toHaveBeenLastCalledWith([{ name: "X-B", value: "1" }]);
    expect(headers).toEqual([{ name: "X-A", value: "1" }]);

    fireEvent.click(screen.getByLabelText("Remove header 1"));
    expect(onChange).toHaveBeenLastCalledWith([]);
  });
});

describe("SendWebhook ConfigPanel", () => {
  it("writes nothing on open and shows the defaults", async () => {
    const onChange = await openPanel({});
    expect(onChange).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("credential_reference")).toBeNull();
  });

  it("offers only generic credentials for basic auth", async () => {
    await openPanel({ auth_type: "basic" });
    fireEvent.click(screen.getByLabelText("credential_reference"));
    expect(await screen.findByText("basic-cred")).toBeTruthy();
    expect(screen.queryByText("tok-cred")).toBeNull();
    expect(screen.queryByText("dev-ssh")).toBeNull();
  });

  it("offers only live token credentials for bearer auth", async () => {
    await openPanel({ auth_type: "bearer" });
    fireEvent.click(screen.getByLabelText("credential_reference"));
    expect(await screen.findByText("tok-cred")).toBeTruthy();
    expect(screen.queryByText("old-tok")).toBeNull();
    expect(screen.queryByText("basic-cred")).toBeNull();
  });

  it("shows the header name only for API-key auth and patches without losing keys", async () => {
    const onChange = await openPanel({ auth_type: "header", url: "https://x" });
    fireEvent.change(screen.getByLabelText("auth_header_name"), {
      target: { value: "X-Key" },
    });
    expect(onChange).toHaveBeenLastCalledWith({
      auth_type: "header",
      url: "https://x",
      auth_header_name: "X-Key",
    });
  });

  it("keeps the last valid timeout instead of writing NaN, 0 or out-of-range values", async () => {
    const onChange = await openPanel({ timeout_seconds: 15 });
    const field = screen.getByLabelText("timeout_seconds");
    for (const bad of ["", "0", "61", "abc"]) {
      fireEvent.change(field, { target: { value: bad } });
    }
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: "30" } });
    expect(onChange).toHaveBeenLastCalledWith({ timeout_seconds: 30 });
  });

  it("hides the body editor for body_type none", async () => {
    await openPanel({ body_type: "none" });
    expect(screen.queryByPlaceholderText(/"device"/)).toBeNull();
  });
});
