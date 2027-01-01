"use client";

import {
  Controls,
  ReactFlow,
  ReactFlowProvider,
  useNodesInitialized,
  useNodesState,
  useReactFlow,
} from "@xyflow/react";
import "@xyflow/react/style.css";
import { Download, LayoutGrid } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef } from "react";

import { AlignmentGrid, SNAP_GRID } from "@/components/shared/canvas-grid";
import { CollapsibleMiniMap } from "@/components/shared/collapsible-minimap";
import { Button } from "@/components/ui/button";
import { saveTextFile } from "@/lib/file-utils";

import { useMapLayout } from "../hooks/use-map-layout";
import { useTopologyMapStore } from "../stores/topology-map-store";
import {
  type Diagram,
  type Positions,
  sameDevice,
} from "../types/topology-map";
import { toSvg } from "../utils/export-svg";
import { linkShapes } from "../utils/geometry";
import { nodeKeys } from "../utils/layout";
import { selectedLinkIndexes } from "../utils/link-identity";
import { resolveLinkStyles } from "../utils/link-style";
import { DeviceNode, type DeviceNodeType } from "./device-node";
import { LinkEdge, type LinkEdgeType } from "./link-edge";

const NODE_TYPES = { device: DeviceNode };
const EDGE_TYPES = { link: LinkEdge };
const FIT = { padding: "8%", maxZoom: 1.25 } as const;
const MIN_ZOOM = 0.1;
const FIT_DELAY_MS = 80;

interface MapCanvasProps {
  diagram: Diagram;
  /** Adds a neighbour, as picking it in the device search does. */
  onAdd: (name: string) => void;
  /** Why no device can be added right now, or `null`. */
  blocked: string | null;
}

/** Fits the view again whenever the map arranges itself anew. */
function useAutoFit(
  positions: Positions | null,
  shown: number,
  automatic: boolean,
) {
  const { fitView } = useReactFlow();
  const measured = useNodesInitialized();
  // A saved map comes with the user's places; it is brought into view once.
  const fitted = useRef(false);
  useEffect(() => {
    if (!measured || !positions || (!automatic && fitted.current)) return;
    // After React Flow has taken over the new nodes: it measures them in the next frames.
    const timer = setTimeout(() => {
      fitted.current = true;
      void fitView(FIT);
    }, FIT_DELAY_MS);
    return () => clearTimeout(timer);
  }, [measured, automatic, positions, shown, fitView]);
}

/** Shift belongs to React Flow's selection box, so a device or link is added with Cmd or Ctrl. */
const adds = (event: {
  metaKey: boolean;
  ctrlKey: boolean;
  shiftKey: boolean;
}) => event.metaKey || event.ctrlKey || event.shiftKey;

function Flow({ diagram, onAdd, blocked }: MapCanvasProps) {
  const devices = useTopologyMapStore((state) => state.devices);
  const selection = useTopologyMapStore((state) => state.selection);
  const linkStyles = useTopologyMapStore((state) => state.linkStyles);
  const nodeStyles = useTopologyMapStore((state) => state.nodeStyles);
  const selectNode = useTopologyMapStore((state) => state.selectNode);
  const selectNodes = useTopologyMapStore((state) => state.selectNodes);
  const selectLink = useTopologyMapStore((state) => state.selectLink);
  const clearSelection = useTopologyMapStore((state) => state.clearSelection);
  const { getNodes } = useReactFlow<DeviceNodeType>();
  const positions = useMapLayout(diagram);
  const automatic = useTopologyMapStore((state) => state.positions === null);
  const showGrid = useTopologyMapStore((state) => state.showGrid);
  const snapToGrid = useTopologyMapStore((state) => state.snapToGrid);
  const overviewOpen = useTopologyMapStore((state) => state.overviewOpen);
  const setOverviewOpen = useTopologyMapStore((state) => state.setOverviewOpen);
  const setPositions = useTopologyMapStore((state) => state.setPositions);
  const direction = useTopologyMapStore((state) => state.view.direction);
  const keys = useMemo(() => nodeKeys(diagram), [diagram]);
  const looks = useMemo(
    () => resolveLinkStyles(diagram.links, linkStyles),
    [diagram, linkStyles],
  );
  const options = useMemo(() => ({ direction }), [direction]);
  const [nodes, setNodes, onNodesChange] = useNodesState<DeviceNodeType>([]);

  useEffect(() => {
    if (!positions) return;
    setNodes((previous) => {
      const known = new Map(previous.map((node) => [node.id, node]));
      return diagram.nodes.map((node) => {
        const key = keys.get(node.id)!;
        const chosen = selection.nodes.some((name) =>
          sameDevice(name, node.name),
        );
        const name = node.inventory_name ?? node.name;
        // The store knows of an added device before the next drawing does.
        const addable =
          node.in_inventory &&
          !node.added &&
          !devices.some((d) => sameDevice(d.name, name));
        return {
          // What React Flow measured stays; everything else follows the map.
          ...known.get(key),
          id: key,
          type: "device" as const,
          position: positions[key] ?? { x: 0, y: 0 },
          // React Flow drags the devices it holds as selected together.
          selected: chosen,
          data: {
            name: node.name,
            added: node.added,
            marked: chosen,
            color: nodeStyles[node.name.toLowerCase()]?.color ?? "default",
            add: addable ? { run: () => onAdd(name), blocked } : null,
          },
        };
      });
    });
  }, [
    blocked,
    devices,
    diagram,
    keys,
    nodeStyles,
    onAdd,
    positions,
    selection,
    setNodes,
  ]);

  // From the nodes as they are on screen, so a link follows its device while it is dragged.
  const edges = useMemo<LinkEdgeType[]>(() => {
    const onScreen = new Map(nodes.map((node) => [node.id, node.position]));
    const corners = new Map(
      diagram.nodes.flatMap((node) => {
        const at = onScreen.get(keys.get(node.id)!);
        return at ? [[node.id, at] as const] : [];
      }),
    );
    // Until the nodes of a new answer are on screen.
    if (corners.size < diagram.nodes.length) return [];
    const shapes = linkShapes(diagram.links, corners, { ...options, looks });
    const chosen = new Set(selectedLinkIndexes(diagram.links, selection.links));
    return diagram.links.map((link, index) => ({
      id: `${keys.get(link.a_id)}|${keys.get(link.b_id)}|${index}`,
      type: "link",
      source: keys.get(link.a_id)!,
      target: keys.get(link.b_id)!,
      data: {
        ...shapes[index]!,
        look: looks[index]!,
        selected: chosen.has(index),
        onSelect: (event) => selectLink(diagram.links, index, adds(event)),
      },
    }));
  }, [diagram, keys, looks, nodes, options, selection, selectLink]);

  useAutoFit(positions, nodes.length, automatic);

  // The first move takes the whole map out of the automatic arrangement.
  const handleDragStop = useCallback(
    (_event: unknown, _node: DeviceNodeType, moved: DeviceNodeType[]) => {
      setPositions({
        ...positions,
        ...Object.fromEntries(moved.map((node) => [node.id, node.position])),
      });
    },
    [positions, setPositions],
  );

  const handleBoxEnd = useCallback(() => {
    const boxed = getNodes().filter((node) => node.selected);
    if (boxed.length > 0) selectNodes(boxed.map((node) => node.data.name));
  }, [getNodes, selectNodes]);

  return (
    <div className="flex min-h-0 flex-1 flex-col rounded-md border bg-card">
      <div className="flex justify-end gap-1 border-b p-1">
        <Button
          variant="ghost"
          size="sm"
          disabled={automatic}
          onClick={() => setPositions(null)}
        >
          <LayoutGrid className="h-4 w-4" />
          Arrange again
        </Button>
        <Button
          variant="ghost"
          size="sm"
          disabled={!positions}
          onClick={() =>
            saveTextFile(
              "topology.svg",
              toSvg(diagram, positions ?? {}, options, {
                links: looks,
                nodes: nodeStyles,
              }),
              "image/svg+xml",
            )
          }
        >
          <Download className="h-4 w-4" />
          SVG
        </Button>
      </div>
      <div className="min-h-0 flex-1" data-testid="topology-drawing">
        <ReactFlow<DeviceNodeType, LinkEdgeType>
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          onNodesChange={onNodesChange}
          onNodeDragStop={handleDragStop}
          onSelectionDragStop={(event, moved) =>
            handleDragStop(event, moved[0]!, moved)
          }
          onNodeClick={(event, node) => selectNode(node.data.name, adds(event))}
          onEdgeClick={(event, edge) => edge.data?.onSelect(event)}
          onSelectionEnd={handleBoxEnd}
          onPaneClick={clearSelection}
          nodesConnectable={false}
          snapToGrid={snapToGrid}
          snapGrid={SNAP_GRID}
          // A raised device would raise its lines too, over the labels of other links.
          elevateNodesOnSelect={false}
          // The box React Flow leaves around boxed devices would cover their links.
          className="[&_[class*=nodesselection]]:hidden"
          deleteKeyCode={null}
          minZoom={MIN_ZOOM}
          forceColorMode="light"
        >
          {showGrid ? <AlignmentGrid /> : null}
          <Controls showInteractive={false} />
          <CollapsibleMiniMap
            open={overviewOpen}
            onOpenChange={setOverviewOpen}
          />
        </ReactFlow>
      </div>
    </div>
  );
}

/** The map: pan, zoom and drag devices; a click on a device or link selects it. */
export function MapCanvas(props: MapCanvasProps) {
  return (
    <ReactFlowProvider>
      <Flow {...props} />
    </ReactFlowProvider>
  );
}
