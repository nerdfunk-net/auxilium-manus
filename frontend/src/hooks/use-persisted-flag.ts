"use client";

import { useCallback, useMemo, useState } from "react";

import { writeUiCookie } from "@/lib/ui-cookie";

/**
 * A boolean remembered per browser in a cookie. The server reads the cookie and passes it back as
 * `saved`, so the first paint already shows the remembered state.
 */
export function usePersistedFlag(cookieName: string, fallback: boolean, saved?: string) {
  const [value, setValue] = useState(saved === undefined ? fallback : saved === "true");

  const toggle = useCallback(() => {
    const next = !value;
    setValue(next);
    writeUiCookie(cookieName, String(next));
  }, [cookieName, value]);

  return useMemo(() => [value, toggle] as const, [value, toggle]);
}
