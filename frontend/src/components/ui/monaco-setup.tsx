import { loader } from "@monaco-editor/react";

import { cn } from "@/lib/utils";

// @monaco-editor/react defaults to fetching Monaco from the jsdelivr CDN at runtime. That fails
// silently in air-gapped environments, leaving the editor stuck on the loading placeholder
// forever. Point it at the self-hosted copy in public/vs (populated by
// scripts/copy-monaco-editor.mjs). The config is global, so every Monaco wrapper imports this
// module (for the side effect, or for the placeholder) instead of calling `loader.config` itself.
loader.config({ paths: { vs: "/vs" } });

interface MonacoLoadingProps {
  label?: string;
  /** A literal Tailwind `min-h-[...]` class (Tailwind cannot build a class from a number). */
  className?: string;
}

/** The placeholder every dynamically imported Monaco editor shows while it loads. */
export function MonacoLoading({
  label = "Loading editor…",
  className = "min-h-[300px]",
}: MonacoLoadingProps) {
  return (
    <div
      className={cn(
        "flex h-full items-center justify-center bg-muted/30 text-sm text-muted-foreground",
        className,
      )}
    >
      {label}
    </div>
  );
}
