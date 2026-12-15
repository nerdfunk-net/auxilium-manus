"use client";

import { useMutation } from "@tanstack/react-query";

import { buildApiErrorMessage } from "@/hooks/use-api";
import { useAuthStore } from "@/lib/auth-store";
import { fileNameFromDisposition } from "@/lib/file-utils";

interface DownloadInput {
  repoId: number;
  path: string;
  ref: string | null;
}

/** Downloads a file (working tree or one commit) through the proxy; the browser saves it. */
export function useGitFileDownload() {
  return useMutation<void, Error, DownloadInput>({
    mutationFn: async ({ repoId, path, ref }) => {
      const query = new URLSearchParams({ path });
      if (ref) query.set("ref", ref);
      const response = await fetch(`/api/proxy/git/${repoId}/file/download?${query}`, {
        credentials: "include",
      });
      if (!response.ok) {
        throw new Error(
          await buildApiErrorMessage(response, () =>
            useAuthStore.getState().markPasswordChangeRequired(),
          ),
        );
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = fileNameFromDisposition(
        response.headers.get("Content-Disposition"),
        path.split("/").pop() ?? "download",
      );
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    },
  });
}
