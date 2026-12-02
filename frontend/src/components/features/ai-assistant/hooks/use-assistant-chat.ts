"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { buildApiErrorMessage } from "@/hooks/use-api";
import { useAuthStore } from "@/lib/auth-store";

import type {
  AssistantContext,
  AssistantProposal,
  ChatMessage,
  DeviceCommandResult,
  ReportRunResult,
  WorkflowRunResult,
  DisplayMessage,
  ProposalResults,
  ProposalState,
  ToolActivity,
  ToolStatus,
} from "../types/ai-assistant";
import {
  EMPTY_SESSION,
  useAssistantSessionStore,
} from "../store/assistant-session-store";
import { buildChatHistory } from "../utils/chat-history";
import { nextMessageId } from "../utils/message-id";
import { parseProposal, type ProposalPayload } from "../utils/proposal-parsers";
import { readSseEvents } from "../utils/sse-parser";

const CHAT_ENDPOINT = "/api/proxy/ai/chat";
const GENERIC_ERROR = "The assistant request failed";
const INTERRUPTED_ERROR = "The response was interrupted";
const CANCELLED_ERROR = "Cancelled";

interface TextPayload {
  text?: string;
}
interface ErrorPayload {
  message?: string;
}
interface ToolPayload {
  id?: string;
  name?: string;
  label?: unknown;
  status?: ToolStatus;
  truncated?: boolean;
  withheld?: string[];
}
/** `automatic`: the app, not the user, wrote this message (it stays out of the input history). */
export interface SendOptions {
  automatic?: boolean;
}

export interface UseAssistantChatOptions {
  /** Which stored conversation this hook shows, for example `workflow_editor:12`. */
  sessionKey: string;
  /** Current surface state, read fresh on every send (a ref keeps this stable). */
  getContext?: () => AssistantContext | undefined;
}

function upsertTool(
  tools: ToolActivity[] | undefined,
  next: ToolActivity,
): ToolActivity[] {
  const current = tools ?? [];
  return current.some((tool) => tool.id === next.id)
    ? current.map((tool) => (tool.id === next.id ? next : tool))
    : [...current, next];
}

const nextId = nextMessageId;

/**
 * Client-held chat (the server is stateless): the history is re-sent each turn. Messages live
 * in `useAssistantSessionStore` under `sessionKey`, so they survive leaving and re-entering a
 * page (but not a reload). A running turn is cancelled when the page unmounts or the key
 * changes. Streams the reply over SSE through the Next.js proxy.
 */
export function useAssistantChat({
  sessionKey,
  getContext,
}: UseAssistantChatOptions) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const messages = useAssistantSessionStore(
    (state) => (state.sessions[sessionKey] ?? EMPTY_SESSION).messages,
  );
  const [isStreaming, setIsStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const getContextRef = useRef(getContext);

  useEffect(() => {
    getContextRef.current = getContext;
  }, [getContext]);

  // Leaving the page (or switching to another conversation) cancels the running turn.
  useEffect(
    () => () => {
      abortRef.current?.abort();
      abortRef.current = null;
    },
    [sessionKey],
  );

  const patchAssistant = useCallback(
    (id: string, update: (current: DisplayMessage) => DisplayMessage) => {
      useAssistantSessionStore
        .getState()
        .updateMessages(sessionKey, (prev) =>
          prev.map((m) => (m.id === id ? update(m) : m)),
        );
    },
    [sessionKey],
  );

  const send = useCallback(
    async (text: string, options?: SendOptions) => {
      const trimmed = text.trim();
      if (!trimmed || abortRef.current) {
        return;
      }

      const history: ChatMessage[] = buildChatHistory(
        (
          useAssistantSessionStore.getState().sessions[sessionKey] ??
          EMPTY_SESSION
        ).messages
          .filter((m) => !m.error && m.content)
          .map(({ role, content }) => ({ role, content })),
        { role: "user", content: trimmed },
      );
      const assistantId = nextId();
      useAssistantSessionStore.getState().updateMessages(sessionKey, (prev) => [
        ...prev,
        {
          id: nextId(),
          role: "user",
          content: trimmed,
          ...(options?.automatic ? { automatic: true } : {}),
        },
        { id: assistantId, role: "assistant", content: "" },
      ]);

      const context = getContextRef.current?.();
      const controller = new AbortController();
      abortRef.current = controller;
      setIsStreaming(true);

      const fail = (message: string) =>
        patchAssistant(assistantId, (m) => ({ ...m, error: message }));

      try {
        const response = await fetch(CHAT_ENDPOINT, {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(
            context ? { messages: history, context } : { messages: history },
          ),
          signal: controller.signal,
        });

        if (response.status === 401) {
          // The whole session is gone: clear the query cache and every assistant chat too.
          useAuthStore.getState().expireSession(queryClient);
          router.replace("/login");
          return;
        }
        if (!response.ok || !response.body) {
          fail(
            await buildApiErrorMessage(response, () =>
              useAuthStore.getState().markPasswordChangeRequired(),
            ),
          );
          return;
        }

        let sawDone = false;
        for await (const { event, data } of readSseEvents(response.body)) {
          if (event === "text") {
            const delta = (data as TextPayload).text ?? "";
            patchAssistant(assistantId, (m) => ({
              ...m,
              content: m.content + delta,
            }));
          } else if (event === "tool") {
            const tool = data as ToolPayload;
            if (tool.id && tool.name && tool.status) {
              const activity: ToolActivity = {
                id: tool.id,
                name: tool.name,
                ...(typeof tool.label === "string" && tool.label
                  ? { label: tool.label }
                  : {}),
                status: tool.status,
                truncated: tool.truncated === true,
                withheld: Array.isArray(tool.withheld) ? tool.withheld : [],
              };
              patchAssistant(assistantId, (m) => ({
                ...m,
                tools: upsertTool(m.tools, activity),
              }));
            }
          } else if (event === "proposal") {
            const read = parseProposal(data as ProposalPayload, context);
            if (read.ok) {
              const { proposal } = read;
              patchAssistant(assistantId, (m) => ({ ...m, proposal }));
            } else {
              fail(read.error);
            }
          } else if (event === "error") {
            fail((data as ErrorPayload).message ?? GENERIC_ERROR);
          } else if (event === "done") {
            sawDone = true;
          }
        }
        // A proxy or network cut can end the body without `done`; don't leave a silent,
        // half-finished reply.
        if (!sawDone) {
          fail(INTERRUPTED_ERROR);
        }
      } catch (error) {
        if ((error as Error).name !== "AbortError") {
          fail(GENERIC_ERROR);
        } else {
          // Stop, leaving the page or switching conversation. An empty reply would show a
          // spinner forever once the conversation is restored.
          patchAssistant(assistantId, (m) =>
            m.content || m.proposal ? m : { ...m, error: CANCELLED_ERROR },
          );
        }
      } finally {
        if (abortRef.current === controller || abortRef.current === null) {
          abortRef.current = null;
          setIsStreaming(false);
        }
      }
    },
    [patchAssistant, queryClient, router, sessionKey],
  );

  const setProposalState = useCallback(
    (messageId: string, state: ProposalState) => {
      useAssistantSessionStore
        .getState()
        .updateMessages(sessionKey, (prev) =>
          prev.map((m) =>
            m.id === messageId && m.proposal
              ? { ...m, proposal: { ...m.proposal, state } }
              : m,
          ),
        );
    },
    [sessionKey],
  );

  const completeProposal = useCallback(
    <K extends keyof ProposalResults>(
      kind: K,
      messageId: string,
      result: ProposalResults[K],
    ) => {
      useAssistantSessionStore.getState().updateMessages(sessionKey, (prev) =>
        prev.map((m) =>
          m.id === messageId && m.proposal?.kind === kind
            ? {
                ...m,
                // `kind` ties `result` to the proposal's own result type; TypeScript cannot
                // follow that through the generic, so the pairing is asserted here.
                proposal: {
                  ...m.proposal,
                  state: "applied",
                  result,
                } as AssistantProposal,
              }
            : m,
        ),
      );
    },
    [sessionKey],
  );

  const completeDeviceCommand = useCallback(
    (messageId: string, result: DeviceCommandResult) =>
      completeProposal("device_command", messageId, result),
    [completeProposal],
  );
  const completeWorkflowRun = useCallback(
    (messageId: string, result: WorkflowRunResult) =>
      completeProposal("workflow_run", messageId, result),
    [completeProposal],
  );
  const completeReportRun = useCallback(
    (messageId: string, result: ReportRunResult) =>
      completeProposal("report_run", messageId, result),
    [completeProposal],
  );

  // Null the ref synchronously so a send right after stop/clear is not dropped while the
  // aborted request's `finally` has not run yet.
  const stop = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
  }, []);
  const clear = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
    useAssistantSessionStore.getState().clearSession(sessionKey);
  }, [sessionKey]);

  return useMemo(
    () => ({
      messages,
      isStreaming,
      send,
      stop,
      clear,
      setProposalState,
      completeDeviceCommand,
      completeWorkflowRun,
      completeReportRun,
    }),
    [
      messages,
      isStreaming,
      send,
      stop,
      clear,
      setProposalState,
      completeDeviceCommand,
      completeWorkflowRun,
      completeReportRun,
    ],
  );
}
