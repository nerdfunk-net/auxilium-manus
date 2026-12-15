"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";

import { useApi } from "@/hooks/use-api";
import { queryKeys } from "@/lib/query-keys";
import type {
  GitDirectoryResponse,
  GitFileContent,
  GitHistoryResponse,
  GitRegexSearchRequest,
  GitRegexSearchResponse,
  GitSaveResult,
  GitSearchResponse,
  GitTreeResponse,
} from "@/components/features/git-files/types/git-files";

const STALE_MS = 30 * 1000;

function withParams(base: string, params: Record<string, string | null | undefined>): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) query.set(key, value);
  }
  const text = query.toString();
  return text ? `${base}?${text}` : base;
}

export function useGitTreeQuery(repoId: number | null) {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.gitRepositories.filesTree(repoId ?? 0),
    queryFn: () => apiCall<GitTreeResponse>(`git/${repoId}/tree`),
    enabled: repoId !== null,
    staleTime: STALE_MS,
  });
}

export function useGitDirectoryQuery(repoId: number | null, dir: string, enabled: boolean) {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.gitRepositories.filesDirectory(repoId ?? 0, dir),
    queryFn: () =>
      apiCall<GitDirectoryResponse>(withParams(`git/${repoId}/files`, { dir })),
    enabled: repoId !== null && enabled,
    staleTime: STALE_MS,
  });
}

export function useGitSearchQuery(
  repoId: number | null,
  pattern: string,
  caseSensitive: boolean,
) {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.gitRepositories.filesSearch(repoId ?? 0, pattern, caseSensitive),
    queryFn: () =>
      apiCall<GitSearchResponse>(withParams(`git/${repoId}/search`, {
          pattern,
          case_sensitive: caseSensitive ? "true" : null,
        })),
    enabled: repoId !== null && pattern.length > 0,
    staleTime: STALE_MS,
  });
}

export function useGitFileContentQuery(
  repoId: number | null,
  path: string | null,
  ref: string | null,
) {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.gitRepositories.filesContent(repoId ?? 0, path ?? "", ref),
    queryFn: () =>
      apiCall<GitFileContent>(withParams(`git/${repoId}/file`, { path, ref })),
    enabled: repoId !== null && path !== null,
    staleTime: 0,
  });
}

export function useGitFileHistoryQuery(repoId: number | null, path: string | null) {
  const { apiCall } = useApi();
  return useQuery({
    queryKey: queryKeys.gitRepositories.filesHistory(repoId ?? 0, path ?? ""),
    queryFn: () =>
      apiCall<GitHistoryResponse>(withParams(`git/${repoId}/file/history`, { path })),
    enabled: repoId !== null && path !== null,
    staleTime: 0,
  });
}

interface SaveInput {
  path: string;
  content: string;
  message: string;
  baseCommit: string | null;
}

/** Commits and pushes one edited file; refreshes everything the page shows for the repository. */
export function useGitFileSaveMutation(repoId: number | null) {
  const { apiCall } = useApi();
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (input: SaveInput) =>
      apiCall<GitSaveResult>(`git/${repoId}/file`, {
        method: "PUT",
        body: JSON.stringify({
          path: input.path,
          content: input.content,
          message: input.message,
          base_commit: input.baseCommit,
        }),
      }),
    onSuccess: () => {
      if (repoId === null) return;
      queryClient.invalidateQueries({ queryKey: queryKeys.gitRepositories.files(repoId) });
    },
  });
  return useMemo(() => mutation, [mutation]);
}

/** Regex search over file contents (current tree or history); user-triggered, so a mutation. */
export function useGitRegexSearchMutation(repoId: number | null) {
  const { apiCall } = useApi();
  const mutation = useMutation({
    mutationFn: (input: GitRegexSearchRequest) =>
      apiCall<GitRegexSearchResponse>(`git/${repoId}/regex-search`, {
        method: "POST",
        body: JSON.stringify(input),
      }),
  });
  return useMemo(() => mutation, [mutation]);
}
