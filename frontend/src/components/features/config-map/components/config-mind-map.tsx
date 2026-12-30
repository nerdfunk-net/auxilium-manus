"use client";

import { Download, Maximize, Minus, Plus } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/hooks/use-toast";
import { saveTextFile } from "@/lib/file-utils";

import { useConfigMapStore } from "../stores/config-map-store";
import type { ConfigMapData } from "../types/config-map";
import { STATUS_COLORS } from "../utils/status-colors";
import { buildMapTree } from "../utils/config-tree";
import { svgFileName } from "../utils/export-svg";
import type { MapController } from "../utils/markmap-engine";

interface ConfigMindMapProps {
  data: ConfigMapData;
  /** Names the file on show, to restore how the user left it. */
  viewKey: string;
}

export function ConfigMindMap({ data, viewKey }: ConfigMindMapProps) {
  const svgRef = useRef<SVGSVGElement>(null);
  const mapRef = useRef<MapController | null>(null);
  const [ready, setReady] = useState(false);
  // Read once: the view this component was left in, if it showed the same file.
  const [left] = useState(() => {
    const view = useConfigMapStore.getState().view;
    return view?.key === viewKey ? view : null;
  });
  const [query, setQuery] = useState(left?.query ?? "");
  const queryRef = useRef(query);
  const restoreRef = useRef(left?.folded ?? null);
  const tree = useMemo(() => buildMapTree(data, query), [data, query]);
  const { toast } = useToast();

  useEffect(() => {
    let cancelled = false;
    void import("../utils/markmap-engine")
      .then(({ createMap }) => {
        if (cancelled || !svgRef.current) return;
        mapRef.current = createMap(svgRef.current);
        setReady(true);
      })
      .catch(() =>
        toast({
          title: "Error",
          description: "The map could not be loaded",
          variant: "destructive",
        }),
      );
    return () => {
      cancelled = true;
      if (mapRef.current) {
        useConfigMapStore.getState().setView({
          key: viewKey,
          query: queryRef.current,
          folded: mapRef.current.folded(),
        });
      }
      mapRef.current?.destroy();
      mapRef.current = null;
      setReady(false);
    };
  }, [toast, viewKey]);

  useEffect(() => {
    queryRef.current = query;
  }, [query]);

  useEffect(() => {
    if (!ready) return;
    mapRef.current?.update(tree.root, restoreRef.current ?? tree.folded);
    restoreRef.current = null;
  }, [ready, tree]);

  const exportSvg = () => {
    const svg = mapRef.current?.toSvg();
    if (svg) saveTextFile(svgFileName(data.title), svg, "image/svg+xml");
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Input
          aria-label="Search the config"
          placeholder="Search the config"
          className="w-64"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <span className="text-sm text-muted-foreground" role="status">
          {query.trim() ? `${tree.matches.length} matching lines` : ""}
        </span>
        {/* Fixed colors: they match the lines of the map, which is always light. */}
        <span className="flex items-center gap-3 text-sm text-muted-foreground">
          <span className="flex items-center gap-1">
            <span className="h-0.5 w-4" style={{ backgroundColor: STATUS_COLORS.up }} />
            Interface up
          </span>
          <span className="flex items-center gap-1">
            <span className="h-0.5 w-4" style={{ backgroundColor: STATUS_COLORS.down }} />
            Shutdown
          </span>
          from config
        </span>
        <div className="ml-auto flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => mapRef.current?.expandAll()}>
            Expand all
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => mapRef.current?.collapseAll(tree.defaultFolded)}
          >
            Collapse all
          </Button>
          <Button variant="outline" size="sm" aria-label="Zoom out" onClick={() => mapRef.current?.zoomOut()}>
            <Minus className="h-4 w-4" />
          </Button>
          <Button variant="outline" size="sm" aria-label="Zoom in" onClick={() => mapRef.current?.zoomIn()}>
            <Plus className="h-4 w-4" />
          </Button>
          <Button variant="outline" size="sm" aria-label="Fit map" onClick={() => mapRef.current?.fit()}>
            <Maximize className="h-4 w-4" />
          </Button>
          <Button size="sm" onClick={exportSvg} disabled={!ready}>
            <Download className="mr-2 h-4 w-4" />
            Export SVG
          </Button>
        </div>
      </div>
      <div className="min-h-0 flex-1 rounded-md border bg-white">
        <svg ref={svgRef} className="h-full w-full" role="img" aria-label="Configuration map" />
      </div>
    </div>
  );
}
