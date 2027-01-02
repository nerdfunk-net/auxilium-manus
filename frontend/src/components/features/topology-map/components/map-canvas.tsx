"use client";

import {
  Controls,
  type NodeChange,
  NodeChangeset,
  ReactFlow,
  ReactFlowProvider,
  useNodesInitialized,
  useNodesState,
  useReactFlow,
} from "@xyflow/react";
import "@xyflow/react/style.css";
import {
  type DragEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { AlignmentGrid, SNAP_GRID } from "@/components/shared/canvas-grid";
import { CollapsibleMiniMap } from "@/components/shared/collapsible-minimap";

import { NOTE_PREFIX, useAnnotationNodes } from "../hooks/use-annotation-nodes";
import { useMapLayout } from "../hooks/use-map-layout";
import { useTopologyMapStore } from "../stores/topology-map-store";
import type { AppliedLayout } from "../types/layout";
import {
  type Diagram,
  type Point,
  type Positions,
  sameDevice,
} from "../types/topology-map";
import { linkShapes } from "../utils/geometry";
import { ADD_ITEM_DRAG_MIME_TYPE } from "../utils/item-library";
import { nodeKeys } from "../utils/layout";
import { selectedLinkIndexes } from "../utils/link-identity";
import { resolveLinkStyles } from "../utils/link-style";
import { AnnotationNode, type AnnotationNodeType } from "./annotation-node";
import { DeviceNode, type DeviceNodeType } from "./device-node";
import { LinkEdge, type LinkEdgeType } from "./link-edge";

const NODE_TYPES = { device: DeviceNode, annotation: AnnotationNode };
const EDGE_TYPES = { link: LinkEdge };
const FIT = { padding: "8%", maxZoom: 1.25 } as const;
const MIN_ZOOM = 0.1;
const FIT_DELAY_MS = 80;
// As on the workflow canvas.
const DELETE_KEY_CODES = ["Backspace", "Delete"];

type MapNode = DeviceNodeType | AnnotationNodeType;

interface MapCanvasProps {
  diagram: Diagram;
  /** Adds a neighbour, as picking it in the device search does. */
  onAdd: (name: string) => void;
  /** Why no device can be added right now, or `null`. */
  blocked: string | null;
  /** The "Add new Item" button was dropped here, in the coordinates of the map. */
  onDropItem: (position: Point) => void;
}

/** Fits the view again whenever the map arranges itself anew. */
function useAutoFit(
  positions: Positions | null,
  shown: number,
  automatic: boolean,
  layout: AppliedLayout | null,
) {
  const { fitView } = useReactFlow();
  const measured = useNodesInitialized();
  // Once per arrangement: a new label or frame must not move the view.
  const arranged = useRef<Positions | null>(null);
  // A saved map comes with the user's places; it is brought into view once, and again when
  // a template is applied.
  const fitted = useRef<AppliedLayout | null | undefined>(undefined);
  useEffect(() => {
    if (!measured || !positions || shown === 0) return;
    if (automatic ? arranged.current === positions : fitted.current === layout)
      return;
    // After React Flow has taken over the new nodes: it measures them in the next frames.
    const timer = setTimeout(() => {
      arranged.current = positions;
      fitted.current = layout;
      void fitView(FIT);
    }, FIT_DELAY_MS);
    return () => clearTimeout(timer);
  }, [measured, automatic, positions, shown, layout, fitView]);
}

/** Shift belongs to React Flow's selection box, so a device or link is added with Cmd or Ctrl. */
const adds = (event: {
  metaKey: boolean;
  ctrlKey: boolean;
  shiftKey: boolean;
}) => event.metaKey || event.ctrlKey || event.shiftKey;

function Flow({ diagram, onAdd, blocked, onDropItem }: MapCanvasProps) {
  const devices = useTopologyMapStore((state) => state.devices);
  const selection = useTopologyMapStore((state) => state.selection);
  const linkStyles = useTopologyMapStore((state) => state.linkStyles);
  const nodeStyles = useTopologyMapStore((state) => state.nodeStyles);
  const selectNode = useTopologyMapStore((state) => state.selectNode);
  const selectNodes = useTopologyMapStore((state) => state.selectNodes);
  const selectLink = useTopologyMapStore((state) => state.selectLink);
  const clearSelection = useTopologyMapStore((state) => state.clearSelection);
  const { getNodes } = useReactFlow<MapNode>();
  const selectAnnotation = useTopologyMapStore(
    (state) => state.selectAnnotation,
  );
  const selectAnnotations = useTopologyMapStore(
    (state) => state.selectAnnotations,
  );
  const moveAnnotations = useTopologyMapStore((state) => state.moveAnnotations);
  const removeAnnotations = useTopologyMapStore(
    (state) => state.removeAnnotations,
  );
  const setViewCenter = useTopologyMapStore((state) => state.setViewCenter);
  const positions = useMapLayout(diagram);
  const automatic = useTopologyMapStore((state) => state.positions === null);
  const showGrid = useTopologyMapStore((state) => state.showGrid);
  const snapToGrid = useTopologyMapStore((state) => state.snapToGrid);
  const overviewOpen = useTopologyMapStore((state) => state.overviewOpen);
  const setOverviewOpen = useTopologyMapStore((state) => state.setOverviewOpen);
  const setPositions = useTopologyMapStore((state) => state.setPositions);
  const direction = useTopologyMapStore((state) => state.view.direction);
  const layout = useTopologyMapStore((state) => state.layout);
  const keys = useMemo(() => nodeKeys(diagram), [diagram]);
  const looks = useMemo(
    () => resolveLinkStyles(diagram.links, linkStyles, layout),
    [diagram, linkStyles, layout],
  );
  const options = useMemo(() => ({ direction }), [direction]);
  const [nodes, setNodes, onNodesChange] = useNodesState<DeviceNodeType>([]);
  const notes = useAnnotationNodes();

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

  useAutoFit(positions, nodes.length, automatic, layout);

  const allNodes = useMemo<MapNode[]>(
    () => [...notes.nodes, ...nodes],
    [notes.nodes, nodes],
  );
  const noteChanges = notes.onNodesChange;
  // Each list of nodes takes the changes of its own.
  const handleNodesChange = useCallback(
    (changes: NodeChangeset<MapNode>) => {
      const noted: NodeChange<AnnotationNodeType>[] = [];
      const devices: NodeChange<DeviceNodeType>[] = [];
      for (const change of changes) {
        if ("id" in change && change.id.startsWith(NOTE_PREFIX)) {
          noted.push(change as NodeChange<AnnotationNodeType>);
        } else {
          devices.push(change as NodeChange<DeviceNodeType>);
        }
      }
      noteChanges(new NodeChangeset(noted));
      onNodesChange(new NodeChangeset(devices));
    },
    [noteChanges, onNodesChange],
  );

  const handleDragStop = useCallback(
    (_event: unknown, _node: MapNode, moved: MapNode[]) => {
      const devicesMoved = moved.filter((node) => node.type === "device");
      // The first move of a device takes the whole map out of the automatic arrangement.
      if (devicesMoved.length > 0) {
        setPositions({
          ...positions,
          ...Object.fromEntries(
            devicesMoved.map((node) => [node.id, node.position]),
          ),
        });
      }
      moveAnnotations(
        Object.fromEntries(
          moved
            .filter((node) => node.type === "annotation")
            .map((node) => [node.data.annotation.id, node.position]),
        ),
      );
    },
    [positions, setPositions, moveAnnotations],
  );

  // The keys remove labels, lines and frames only; devices are removed in the panel.
  // The store does it, so React Flow is told to remove nothing.
  const handleBeforeDelete = useCallback(
    ({ nodes: doomed }: { nodes: MapNode[] }) => {
      const ids = doomed.flatMap((node) =>
        node.type === "annotation" ? [node.data.annotation.id] : [],
      );
      if (ids.length > 0) removeAnnotations(ids);
      return Promise.resolve(false);
    },
    [removeAnnotations],
  );

  const handleBoxEnd = useCallback(() => {
    const boxed = getNodes().filter((node) => node.selected);
    const names = boxed.flatMap((node) =>
      node.type === "device" ? [node.data.name] : [],
    );
    if (names.length > 0) selectNodes(names);
    else if (boxed.length > 0) {
      selectAnnotations(
        boxed.flatMap((node) =>
          node.type === "annotation" ? [node.data.annotation.id] : [],
        ),
      );
    }
  }, [getNodes, selectNodes, selectAnnotations]);

  const { screenToFlowPosition } = useReactFlow();
  // A map of annotations only has no arrangement to fit; it is brought into view as it opens.
  const [fitOnOpen] = useState(() => {
    const state = useTopologyMapStore.getState();
    return state.devices.length === 0 && state.annotations.length > 0;
  });

  const handleDragOver = useCallback((event: DragEvent) => {
    if (!event.dataTransfer.types.includes(ADD_ITEM_DRAG_MIME_TYPE)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  }, []);
  const handleDrop = useCallback(
    (event: DragEvent) => {
      if (!event.dataTransfer.types.includes(ADD_ITEM_DRAG_MIME_TYPE)) return;
      event.preventDefault();
      onDropItem(screenToFlowPosition({ x: event.clientX, y: event.clientY }));
    },
    [onDropItem, screenToFlowPosition],
  );
  const frame = useRef<HTMLDivElement>(null);
  // Also after fitting the view, so that a new annotation appears where the user looks.
  const handleViewChange = useCallback(() => {
    const box = frame.current?.getBoundingClientRect();
    if (box) {
      setViewCenter(
        screenToFlowPosition({
          x: box.x + box.width / 2,
          y: box.y + box.height / 2,
        }),
      );
    }
  }, [screenToFlowPosition, setViewCenter]);

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-card">
      <div
        ref={frame}
        className="min-h-0 flex-1"
        data-testid="topology-drawing"
        role="region"
        aria-label="Map"
        onDragOver={handleDragOver}
        onDrop={handleDrop}
      >
        <ReactFlow<MapNode, LinkEdgeType>
          nodes={allNodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          edgeTypes={EDGE_TYPES}
          onNodesChange={handleNodesChange}
          onNodeDragStop={handleDragStop}
          onSelectionDragStop={(event, moved) =>
            handleDragStop(event, moved[0]!, moved)
          }
          onNodeClick={(event, node) => {
            if (node.type === "annotation") {
              selectAnnotation(node.data.annotation.id, adds(event));
            } else {
              selectNode(node.data.name, adds(event));
            }
          }}
          onEdgeClick={(event, edge) => edge.data?.onSelect(event)}
          onSelectionEnd={handleBoxEnd}
          onPaneClick={clearSelection}
          onViewportChange={handleViewChange}
          nodesConnectable={false}
          fitView={fitOnOpen}
          fitViewOptions={FIT}
          snapToGrid={snapToGrid}
          snapGrid={SNAP_GRID}
          // A raised device would raise its lines too, over the labels of other links.
          elevateNodesOnSelect={false}
          // The box React Flow leaves around boxed devices would cover their links.
          className="[&_[class*=nodesselection]]:hidden"
          deleteKeyCode={DELETE_KEY_CODES}
          onBeforeDelete={handleBeforeDelete}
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
