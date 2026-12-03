import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  ConversationScope,
  SavedConversation,
} from "@/components/features/ai-assistant/types/ai-assistant";
import { ApiError } from "@/hooks/use-api";
import { createQueryWrapper } from "@/test/query-wrapper";

import {
  type SaveConversationInput,
  useAiConversationsMutations,
} from "./use-ai-conversations-mutations";

const apiCall = vi.fn();
const toast = vi.fn();
vi.mock("@/hooks/use-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/hooks/use-api")>()),
  useApi: () => ({ apiCall }),
}));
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

function setup(onReload?: (conversation: SavedConversation) => void) {
  const { wrapper } = createQueryWrapper();
  return renderHook(() => useAiConversationsMutations(onReload), { wrapper })
    .result;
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

describe("useAiConversationsMutations conflict", () => {
  const STALE: SaveConversationInput = {
    scope: SCOPE,
    messages: MESSAGES,
    savedId: 3,
    savedUpdatedAt: VERSION,
  };
  const conflict = () => new ApiError("saved elsewhere", 409);

  async function failSave(
    result: ReturnType<typeof setup>,
    input = STALE,
  ): Promise<void> {
    await act(async () => {
      await result.current.save.mutateAsync(input).catch(() => undefined);
    });
  }

  it("offers to reload the newer version on a 409 and loads it on click", async () => {
    const newer = { id: 3, title: "t", updated_at: "newer", messages: [] };
    const onReload = vi.fn();
    apiCall.mockRejectedValueOnce(conflict()).mockResolvedValue(newer);
    const result = setup(onReload);

    await failSave(result);

    expect(toast).toHaveBeenCalledWith({
      title: "Error",
      description: "saved elsewhere",
      variant: "destructive",
      action: {
        label: "Reload the newer version",
        onClick: expect.any(Function),
      },
    });
    expect(onReload).not.toHaveBeenCalled(); // nothing is replaced until the click
    const { action } = toast.mock.calls[0][0];
    await act(async () => {
      action.onClick();
    });
    await vi.waitFor(() => expect(onReload).toHaveBeenCalled());
    expect(apiCall).toHaveBeenLastCalledWith("ai/conversations/3", {
      method: "GET",
    });
    expect(onReload.mock.calls[0][0]).toEqual(newer);
  });

  it("offers nothing for a conflict that has no row to reload or no receiver", async () => {
    const withoutReceiver = setup();
    apiCall.mockRejectedValue(conflict());
    await failSave(withoutReceiver);
    expect(toast.mock.calls[0][0]).not.toHaveProperty("action");

    toast.mockReset();
    const withoutRow = setup(vi.fn());
    await failSave(withoutRow, {
      ...STALE,
      savedId: null,
      savedUpdatedAt: null,
    });
    expect(toast.mock.calls[0][0]).not.toHaveProperty("action");
  });

  it("offers nothing for another failure", async () => {
    apiCall.mockRejectedValue(new ApiError("boom", 500));
    const result = setup(vi.fn());

    await failSave(result);

    expect(toast.mock.calls[0][0]).not.toHaveProperty("action");
  });
});
