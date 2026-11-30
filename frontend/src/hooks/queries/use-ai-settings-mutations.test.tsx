import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAssistantSessionStore } from "@/components/features/ai-assistant/store/assistant-session-store";
import type { AiSettings } from "@/components/features/ai-assistant/types/ai-assistant";
import { queryKeys } from "@/lib/query-keys";
import { createQueryWrapper } from "@/test/query-wrapper";

import { useAiSettingsMutations } from "./use-ai-settings-mutations";

const apiCall = vi.fn();
const toast = vi.fn();
vi.mock("@/hooks/use-api", () => ({ useApi: () => ({ apiCall }) }));
vi.mock("@/hooks/use-toast", () => ({ useToast: () => ({ toast }) }));

const BEFORE: AiSettings = {
  enabled: true,
  provider: "anthropic",
  model: "claude-sonnet-5-5",
  base_url: null,
  api_key_set: true,
  configured: true,
  share_inventory_data: true,
  share_device_addresses: true,
  share_custom_fields: false,
  share_config_context: false,
  share_content_data: true,
  share_report_data: false,
  max_turn_tokens: null,
  default_turn_tokens: 400000,
  available_providers: ["anthropic", "openai_compat"],
  available_models: {},
};

function openConversation() {
  useAssistantSessionStore.getState().updateMessages("general", () => [
    { id: "1", role: "user", content: "show the config of sw-1" },
    {
      id: "2",
      role: "assistant",
      content: "interface Gi1 description uplink to core",
    },
  ]);
}

function setup(previous: AiSettings | null = BEFORE) {
  const { client, wrapper } = createQueryWrapper();
  if (previous) client.setQueryData(queryKeys.ai.settings(), previous);
  const { result } = renderHook(() => useAiSettingsMutations(), { wrapper });
  return { result, client };
}

async function save(
  result: ReturnType<typeof setup>["result"],
  saved: AiSettings,
) {
  apiCall.mockResolvedValue(saved);
  await act(async () => {
    await result.current.saveSettings.mutateAsync({});
  });
}

function sessionCount() {
  return Object.keys(useAssistantSessionStore.getState().sessions).length;
}

beforeEach(() => {
  apiCall.mockReset();
  toast.mockReset();
  useAssistantSessionStore.getState().resetAll();
  openConversation();
});

// AT3-02 / AT10-01 (decision D3, variant a): the browser re-sends the whole history each turn, so
// earlier answers that quoted shared data would go again after a switch is turned off, or to
// another provider. Such a save clears the open conversations and says why.
describe("useAiSettingsMutations: open conversations after a settings change", () => {
  it.each([
    ["share_content_data"],
    ["share_inventory_data"],
    ["share_device_addresses"],
  ] as const)("clears them when %s goes from on to off", async (key) => {
    const { result } = setup();

    await save(result, { ...BEFORE, [key]: false });

    expect(sessionCount()).toBe(0);
    expect(toast).toHaveBeenCalledWith(
      expect.objectContaining({ title: "Open conversations cleared" }),
    );
  });

  it("clears them when the provider changes", async () => {
    const { result } = setup();

    await save(result, {
      ...BEFORE,
      provider: "openai_compat",
      base_url: "http://10.0.0.5/v1",
    });

    expect(sessionCount()).toBe(0);
    expect(toast).toHaveBeenCalledTimes(1);
  });

  it("clears them when only the base URL changes", async () => {
    const before = {
      ...BEFORE,
      provider: "openai_compat" as const,
      base_url: "http://a/v1",
    };
    const { result } = setup(before);

    await save(result, { ...before, base_url: "http://b/v1" });

    expect(sessionCount()).toBe(0);
  });

  it("keeps them when a switch is turned on or the model changes", async () => {
    const { result } = setup();

    await save(result, {
      ...BEFORE,
      share_custom_fields: true,
      model: "claude-opus-5-5",
    });

    expect(sessionCount()).toBe(1);
    expect(toast).not.toHaveBeenCalled();
  });

  it("clears them when the previous settings are not known (fail closed)", async () => {
    const { result } = setup(null);

    await save(result, BEFORE);

    expect(sessionCount()).toBe(0);
  });

  it("shows no toast when there was no conversation to clear", async () => {
    useAssistantSessionStore.getState().resetAll();
    const { result } = setup();

    await save(result, { ...BEFORE, share_content_data: false });

    expect(toast).not.toHaveBeenCalled();
  });

  it("stores the saved settings in the cache", async () => {
    const { result, client } = setup();
    const saved = { ...BEFORE, share_content_data: false };

    await save(result, saved);

    expect(client.getQueryData(queryKeys.ai.settings())).toEqual(saved);
  });
});
