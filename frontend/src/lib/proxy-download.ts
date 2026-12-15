import { buildApiErrorMessage } from "@/hooks/use-api";
import { useAuthStore } from "@/lib/auth-store";
import { fileNameFromDisposition, saveBlob } from "@/lib/file-utils";

/**
 * Fetches `url` (an `/api/proxy/...` path) and offers the response to the browser as a file. The
 * server's `Content-Disposition` names it, `fallbackName` is used when it names none. Throws an
 * `Error` carrying the API error message when the request fails.
 */
export async function downloadFromProxy(url: string, fallbackName: string): Promise<void> {
  const response = await fetch(url, { credentials: "include" });
  if (!response.ok) {
    throw new Error(
      await buildApiErrorMessage(response, () =>
        useAuthStore.getState().markPasswordChangeRequired(),
      ),
    );
  }
  const blob = await response.blob();
  saveBlob(
    blob,
    fileNameFromDisposition(response.headers.get("Content-Disposition"), fallbackName),
  );
}
