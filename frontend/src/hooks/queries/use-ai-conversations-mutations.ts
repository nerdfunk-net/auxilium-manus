"use client";

import { useMemo } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import type {
  ConversationScope,
  SavedConversation,
  SavedMessage,
} from "@/components/features/ai-assistant/types/ai-assistant";
import { isConflictError, useApi } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { queryKeys } from "@/lib/query-keys";

export interface SaveConversationInput {
  scope: ConversationScope;
  messages: SavedMessage[];
  /** Set when the chat was saved or resumed before: the save then updates that row. */
  savedId: number | null;
  /** `updated_at` the server returned for `savedId`; sent back so a stale save is refused (409). */
  savedUpdatedAt: string | null;
}

/**
 * `onReload` receives the stored version of a chat when the user picks "Reload the newer version"
 * on the conflict toast of a refused save; it must be stable (a `useCallback`).
 */
export function useAiConversationsMutations(
  onReload?: (conversation: SavedConversation) => void,
) {
  const { apiCall } = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.ai.conversations() });
  const onError = (error: Error) =>
    toast({
      title: "Error",
      description: error.message,
      variant: "destructive",
    });

  const load = useMutation({
    mutationFn: (id: number) =>
      apiCall<SavedConversation>(`ai/conversations/${id}`, { method: "GET" }),
    onError,
  });

  const save = useMutation({
    mutationFn: ({
      scope,
      messages,
      savedId,
      savedUpdatedAt,
    }: SaveConversationInput) =>
      savedId === null
        ? apiCall<SavedConversation>("ai/conversations", {
            method: "POST",
            body: JSON.stringify({
              surface: scope.surface,
              subject_key: scope.subjectKey,
              messages,
            }),
          })
        : apiCall<SavedConversation>(`ai/conversations/${savedId}`, {
            method: "PUT",
            body: JSON.stringify({
              messages,
              expected_updated_at: savedUpdatedAt,
            }),
          }),
    onSuccess: (saved) => {
      invalidate();
      toast({
        title: "Conversation saved",
        description: saved.title,
      });
    },
    // Another tab saved this chat first (409): offer to take that version, never overwrite it.
    onError: (error: Error, { savedId }: SaveConversationInput) => {
      if (!isConflictError(error) || savedId === null || !onReload) {
        onError(error);
        return;
      }
      toast({
        title: "Error",
        description: error.message,
        variant: "destructive",
        action: {
          label: "Reload the newer version",
          onClick: () => load.mutate(savedId, { onSuccess: onReload }),
        },
      });
    },
  });

  const remove = useMutation({
    mutationFn: (id: number) =>
      apiCall<void>(`ai/conversations/${id}`, { method: "DELETE" }),
    onSuccess: invalidate,
    onError,
  });

  return useMemo(() => ({ save, load, remove }), [save, load, remove]);
}
