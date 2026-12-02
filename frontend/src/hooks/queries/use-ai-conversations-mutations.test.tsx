import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ConversationScope } from "@/components/features/ai-assistant/types/ai-assistant";
import { createQueryWrapper } from "@/test/query-wrapper";

import { useAiConversationsMutations } from "./use-ai-conversations-mutations";

const apiCall = vi.fn();
const toast = vi.fn();
vi.mock("@/hooks/use-api", () => ({ useApi: () => ({ apiCall }) }));
vi.mock("@/hooks/use-toast", () => ({ useToast: () => ({ toast }) }));

const SCOPE: ConversationScope = {
  surface: "workflow_editor",
  subjectKey: "12",
};
const MESSAGES = [{ role: "user" as const, content: "hi", tools: [] }];
const VERSION = "2026-12-02T10:00:00.123456Z";

beforeEach(() => {
  apiCall.mockReset();
  toast.mockReset();
  apiCall.mockResolvedValue({ id: 3, title: "t", updated_at: VERSION });
});

function setup() {
  const { wrapper } = createQueryWrapper();
  return renderHook(() => useAiConversationsMutations(), { wrapper }).result;
}

describe("useAiConversationsMutations save", () => {
  it("creates a conversation when none was saved before", async () => {
    const result = setup();
    await act(() =>
      result.current.save.mutateAsync({
        scope: SCOPE,
        messages: MESSAGES,
        savedId: null,
        savedUpdatedAt: null,
      }),
    );
    expect(apiCall).toHaveBeenCalledWith("ai/conversations", {
      method: "POST",
      body: JSON.stringify({
        surface: "workflow_editor",
        subject_key: "12",
        messages: MESSAGES,
      }),
    });
  });

  it("updates with the version the client holds, so a stale save is refused", async () => {
    const result = setup();
    await act(() =>
      result.current.save.mutateAsync({
        scope: SCOPE,
        messages: MESSAGES,
        savedId: 3,
        savedUpdatedAt: VERSION,
      }),
    );
    expect(apiCall).toHaveBeenCalledWith("ai/conversations/3", {
      method: "PUT",
      body: JSON.stringify({
        messages: MESSAGES,
        expected_updated_at: VERSION,
      }),
    });
  });

  it("shows the server's conflict message instead of overwriting", async () => {
    apiCall.mockRejectedValue(new Error("saved elsewhere"));
    const result = setup();
    await act(async () => {
      await result.current.save
        .mutateAsync({
          scope: SCOPE,
          messages: MESSAGES,
          savedId: 3,
          savedUpdatedAt: VERSION,
        })
        .catch(() => undefined);
    });
    expect(toast).toHaveBeenCalledWith({
      title: "Error",
      description: "saved elsewhere",
      variant: "destructive",
    });
  });
});
