"use client";

import { useMemo } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { useAssistantSessionStore } from "@/components/features/ai-assistant/store/assistant-session-store";
import type {
  AiConnectionTestResult,
  AiSettings,
  AiSettingsUpdate,
} from "@/components/features/ai-assistant/types/ai-assistant";
import { useApi } from "@/hooks/use-api";
import { useToast } from "@/hooks/use-toast";
import { queryKeys } from "@/lib/query-keys";

const SHARE_SWITCHES = [
  "share_inventory_data",
  "share_device_addresses",
  "share_custom_fields",
  "share_config_context",
  "share_content_data",
  "share_report_data",
] as const satisfies readonly (keyof AiSettings)[];

/**
 * The browser re-sends the whole chat history each turn (AT3-02 / AT10-01). After a sharing switch
 * goes off, or the provider or its base URL changes, earlier answers may quote data the new
 * setting no longer allows, or would go to another provider. Unknown previous settings count as a
 * change (fail closed).
 */
export function historyMustBeCleared(previous: AiSettings | undefined, saved: AiSettings): boolean {
  if (!previous) return true;
  if (previous.provider !== saved.provider || previous.base_url !== saved.base_url) return true;
  return SHARE_SWITCHES.some((key) => previous[key] && !saved[key]);
}

export function useAiSettingsMutations() {
  const { apiCall } = useApi();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const saveSettings = useMutation({
    mutationFn: (data: AiSettingsUpdate) =>
      apiCall<AiSettings>("ai/settings", {
        method: "PATCH",
        body: JSON.stringify(data),
      }),
    onSuccess: (saved) => {
      const previous = queryClient.getQueryData<AiSettings>(queryKeys.ai.settings());
      queryClient.setQueryData(queryKeys.ai.settings(), saved);
      if (historyMustBeCleared(previous, saved)) {
        const store = useAssistantSessionStore.getState();
        const hadConversations = Object.values(store.sessions).some((s) => s.messages.length > 0);
        store.resetAll();
        if (hadConversations) {
          toast({
            title: "Open conversations cleared",
            description:
              "A data-sharing switch was turned off or the AI provider changed. Earlier " +
              "messages could hold data the new settings no longer allow, so they are not " +
              "sent again. Saved conversations are kept.",
          });
        }
      }
      // The status drives whether every assistant surface renders, so refresh it now.
      queryClient.invalidateQueries({ queryKey: queryKeys.ai.status() });
    },
    onError: (error: Error) => {
      toast({ title: "Error", description: error.message, variant: "destructive" });
    },
  });

  const testConnection = useMutation({
    mutationFn: () => apiCall<AiConnectionTestResult>("ai/settings/test", { method: "POST" }),
    onSuccess: (result) => {
      toast(
        result.ok
          ? { title: "Connection works", description: "The provider accepted the key and model." }
          : {
              title: "Connection failed",
              description: result.message ?? "The provider rejected the request.",
              variant: "destructive",
            },
      );
    },
    onError: (error: Error) => {
      toast({ title: "Error", description: error.message, variant: "destructive" });
    },
  });

  return useMemo(() => ({ saveSettings, testConnection }), [saveSettings, testConnection]);
}
