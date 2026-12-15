"use client";

import { useMutation } from "@tanstack/react-query";

import { downloadFromProxy } from "@/lib/proxy-download";

interface DownloadInput {
  repoId: number;
  path: string;
  ref: string | null;
}

/** Downloads a file (working tree or one commit) through the proxy; the browser saves it. */
export function useGitFileDownload() {
  return useMutation<void, Error, DownloadInput>({
    mutationFn: ({ repoId, path, ref }) => {
      const query = new URLSearchParams({ path });
      if (ref) query.set("ref", ref);
      return downloadFromProxy(
        `/api/proxy/git/${repoId}/file/download?${query}`,
        path.split("/").pop() ?? "download",
      );
    },
  });
}
