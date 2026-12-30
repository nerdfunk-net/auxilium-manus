"use client";

import { useQuery } from "@tanstack/react-query";
import { Maximize2 } from "lucide-react";
import { useId, useState, useSyncExternalStore } from "react";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { queryKeys } from "@/lib/query-keys";

import type { DiagramProposal } from "../types/ai-assistant";
import { renderDiagram } from "../utils/render-diagram";

const DARK_QUERY = "(prefers-color-scheme: dark)";

function subscribeToColorScheme(onChange: () => void) {
  const media = window.matchMedia?.(DARK_QUERY);
  media?.addEventListener("change", onChange);
  return () => media?.removeEventListener("change", onChange);
}

const prefersDark = () => window.matchMedia?.(DARK_QUERY).matches ?? false;

function Drawing({ source, className }: { source: string; className: string }) {
  // Mermaid scopes its styles and arrow heads by this id, so every copy needs its own.
  const id = `diagram-${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const dark = useSyncExternalStore(
    subscribeToColorScheme,
    prefersDark,
    () => false,
  );
  const query = useQuery({
    queryKey: queryKeys.ai.diagram(id, source, dark),
    queryFn: () => renderDiagram(id, source, dark),
    staleTime: Infinity,
    retry: false,
  });

  if (query.error) {
    return (
      <div className="space-y-2">
        <Alert variant="destructive">
          <AlertDescription>
            The diagram could not be drawn. This is its source.
          </AlertDescription>
        </Alert>
        <pre className="max-h-64 overflow-auto rounded-md bg-muted p-2 text-xs">
          {source}
        </pre>
      </div>
    );
  }
  if (!query.data) {
    return (
      <p className="text-xs text-muted-foreground">Drawing the diagram…</p>
    );
  }
  // The markup is sanitized by `renderDiagram`.
  return (
    <div
      className={className}
      dangerouslySetInnerHTML={{ __html: query.data }}
    />
  );
}

/** A title, its drawing and the enlarged view. The source must come from the server. */
export function DiagramView({
  title,
  source,
}: {
  title: string;
  source: string;
}) {
  const [enlarged, setEnlarged] = useState(false);

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-sm font-medium">{title}</p>
        <Button variant="ghost" size="sm" onClick={() => setEnlarged(true)}>
          <Maximize2 className="h-4 w-4" />
          Enlarge
        </Button>
      </div>
      <Drawing source={source} className="[&_svg]:h-auto [&_svg]:max-w-full" />
      <Dialog open={enlarged} onOpenChange={setEnlarged}>
        <DialogContent className="max-h-[90vh] max-w-[90vw] sm:max-w-[90vw]">
          <DialogHeader>
            <DialogTitle>{title}</DialogTitle>
            <DialogDescription>Enlarged diagram: {title}</DialogDescription>
          </DialogHeader>
          <div className="max-h-[75vh] overflow-auto">
            <Drawing
              source={source}
              className="w-max min-w-full [&_svg]:mx-auto"
            />
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

/** The reviewed flowchart of a playbook. */
export function DiagramCard({ proposal }: { proposal: DiagramProposal }) {
  return (
    <div className="rounded-md border bg-card p-3" data-testid="diagram-card">
      <DiagramView title={proposal.title} source={proposal.source} />
    </div>
  );
}
