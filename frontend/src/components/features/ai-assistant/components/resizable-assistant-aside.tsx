"use client";

import { useResizableWidth } from "@/hooks/use-resizable-width";
import { cn } from "@/lib/utils";

const RESIZE = {
  storageKey: "manus.ai-assistant.width",
  defaultWidth: 420,
  minWidth: 320,
  maxWidth: 900,
  handleEdge: "left",
} as const;

interface ResizableAssistantAsideProps {
  children: React.ReactNode;
  className?: string;
}

/**
 * Right-hand AI assistant column with a drag handle on its left edge. The width is shared by every
 * page that hosts the assistant and remembered in this browser.
 */
export function ResizableAssistantAside({
  children,
  className,
}: ResizableAssistantAsideProps) {
  const { width, separatorProps } = useResizableWidth(RESIZE);

  return (
    <aside
      style={{ width }}
      className={cn(
        "relative flex shrink-0 flex-col gap-3 border-l bg-card p-4",
        className,
      )}
      aria-label="AI Assistant"
    >
      <div
        {...separatorProps}
        aria-label="Resize AI Assistant"
        className="absolute inset-y-0 -left-1 z-10 w-2 cursor-col-resize touch-none select-none transition-colors hover:bg-primary/30 focus-visible:bg-primary/40 focus-visible:outline-none active:bg-primary/40"
      />
      {children}
    </aside>
  );
}
