"use client";

import { Download, LayoutGrid } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { saveTextFile } from "@/lib/file-utils";

import { AutoLayoutDialog } from "../dialogs/auto-layout-dialog";
import { useMapLayout } from "../hooks/use-map-layout";
import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Diagram } from "../types/topology-map";
import { toSvg } from "../utils/export-svg";
import { resolveLinkStyles } from "../utils/link-style";

/** What can be done with the drawn map as a whole. */
export function MapActions({ diagram }: { diagram: Diagram }) {
  const [layoutOpen, setLayoutOpen] = useState(false);
  const positions = useMapLayout(diagram);
  const direction = useTopologyMapStore((state) => state.view.direction);
  const linkStyles = useTopologyMapStore((state) => state.linkStyles);
  const nodeStyles = useTopologyMapStore((state) => state.nodeStyles);
  const layout = useTopologyMapStore((state) => state.layout);
  const annotations = useTopologyMapStore((state) => state.annotations);

  const saveSvg = () => {
    if (!positions) return;
    const svg = toSvg(
      diagram,
      positions,
      { direction },
      {
        links: resolveLinkStyles(diagram.links, linkStyles, layout),
        nodes: nodeStyles,
        annotations,
      },
    );
    saveTextFile("topology.svg", svg, "image/svg+xml");
  };

  return (
    <>
      {diagram.nodes.length > 0 ? (
        <Button variant="ghost" size="sm" onClick={() => setLayoutOpen(true)}>
          <LayoutGrid className="h-4 w-4" />
          Auto layout
        </Button>
      ) : null}
      <Button variant="ghost" size="sm" disabled={!positions} onClick={saveSvg}>
        <Download className="h-4 w-4" />
        SVG
      </Button>
      {layoutOpen ? (
        <AutoLayoutDialog
          diagram={diagram}
          onClose={() => setLayoutOpen(false)}
        />
      ) : null}
    </>
  );
}
