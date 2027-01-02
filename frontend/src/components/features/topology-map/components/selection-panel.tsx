"use client";

import { X } from "lucide-react";

import { Button } from "@/components/ui/button";

import { useTopologyMapStore } from "../stores/topology-map-store";
import type { Annotation } from "../types/annotations";
import {
  type Diagram,
  type DiagramLink,
  sameDevice,
} from "../types/topology-map";
import { selectedLinkIndexes } from "../utils/link-identity";
import { AnnotationControls } from "./annotation-controls";
import { DeviceFunctionControl } from "./device-function";
import { DeviceList } from "./device-list";
import { DeviceView, type DeviceViewProps, ORIGIN_LABELS } from "./device-view";
import { MapAlign } from "./map-align";
import {
  LinkStyleControls,
  NodeStyleControls,
  SharedColor,
} from "./style-controls";
import { ViewOptions } from "./view-options";

const counted = (count: number, word: string) =>
  count === 0 ? "" : `${count} ${word}${count === 1 ? "" : "s"}`;

const NO_ANNOTATIONS: Annotation[] = [];
const KIND_NAMES = { label: "Label", line: "Line", box: "Frame" } as const;

const ends = (link: DiagramLink) =>
  `${`${link.a} ${link.a_port}`.trim()} - ${`${link.b} ${link.b_port}`.trim()}`;

function heading(names: string[], links: DiagramLink[]): string {
  if (links.length === 0 && names.length === 1) return names[0]!;
  if (names.length === 0 && links.length === 1) return "Link";
  return [counted(names.length, "device"), counted(links.length, "link")]
    .filter(Boolean)
    .join(", ");
}

function SelectedItems({
  names,
  links,
}: {
  names: string[];
  links: DiagramLink[];
}) {
  return (
    <ul className="space-y-1">
      {names.map((name) => (
        <li key={name} className="text-sm">
          {name}
        </li>
      ))}
      {links.map((link, index) => (
        <li key={`${index}-${ends(link)}`} className="text-sm">
          {ends(link)}{" "}
          <span className="text-xs text-muted-foreground">
            ({link.via.map((origin) => ORIGIN_LABELS[origin]).join(", ")})
          </span>
        </li>
      ))}
    </ul>
  );
}

type SelectionPanelProps = Omit<DeviceViewProps, "name" | "diagram"> & {
  diagram?: Diagram;
};

/** What the right panel shows: the map's settings, or those of what is selected. */
export function SelectionPanel({ diagram, ...actions }: SelectionPanelProps) {
  const selection = useTopologyMapStore((state) => state.selection);
  const devices = useTopologyMapStore((state) => state.devices);
  const clearSelection = useTopologyMapStore((state) => state.clearSelection);
  const selectAllLinks = useTopologyMapStore((state) => state.selectAllLinks);
  const annotations = useTopologyMapStore((state) => state.annotations);
  const marked = annotations.filter((a) =>
    selection.annotations?.includes(a.id),
  );
  // What is selected and can still be shown.
  const names = selection.nodes.filter((name) =>
    [...devices, ...(diagram?.nodes ?? [])].some((d) =>
      sameDevice(d.name, name),
    ),
  );
  const indexes = diagram
    ? selectedLinkIndexes(diagram.links, selection.links)
    : [];
  const links = diagram ? indexes.map((index) => diagram.links[index]!) : [];

  const clear = (
    <Button
      aria-label="Clear selection"
      onClick={clearSelection}
      size="icon"
      variant="ghost"
    >
      <X className="size-4" />
    </Button>
  );

  if (marked.length > 0 && names.length === 0 && links.length === 0) {
    return (
      <>
        <div className="flex items-center gap-2">
          <h2 className="min-w-0 flex-1 truncate text-sm font-semibold">
            {marked.length === 1
              ? KIND_NAMES[marked[0]!.kind]
              : `${marked.length} annotations`}
          </h2>
          {clear}
        </div>
        <AnnotationControls chosen={marked} />
      </>
    );
  }

  if (!diagram || (names.length === 0 && links.length === 0)) {
    return (
      <>
        <DeviceList canReadLive={actions.canReadLive} onRead={actions.onRead} />
        {diagram && diagram.links.length > 0 ? (
          <Button
            size="sm"
            variant="secondary"
            onClick={() => selectAllLinks(diagram.links)}
          >
            Select all links
          </Button>
        ) : null}
        <ViewOptions />
      </>
    );
  }

  // With annotations among them, only aligning fits; links go where their devices go.
  if (marked.length > 0) {
    return (
      <>
        <div className="flex items-center gap-2">
          <h2 className="min-w-0 flex-1 truncate text-sm font-semibold">
            {[
              counted(names.length, "device"),
              counted(links.length, "link"),
              counted(marked.length, "annotation"),
            ]
              .filter(Boolean)
              .join(", ")}
          </h2>
          {clear}
        </div>
        <SelectedItems names={names} links={links} />
        {names.length + marked.length > 1 ? (
          <MapAlign diagram={diagram} names={names} annotations={marked} />
        ) : null}
      </>
    );
  }

  return (
    <>
      <div className="flex items-center gap-2">
        <h2 className="min-w-0 flex-1 truncate text-sm font-semibold">
          {heading(names, links)}
        </h2>
        {clear}
      </div>
      {names.length === 1 && links.length === 0 ? (
        <DeviceView name={names[0]!} diagram={diagram} {...actions} />
      ) : (
        <SelectedItems names={names} links={links} />
      )}
      {names.length > 1 && links.length === 0 ? (
        <>
          <MapAlign
            diagram={diagram}
            names={names}
            annotations={NO_ANNOTATIONS}
          />
          <DeviceFunctionControl diagram={diagram} names={names} />
        </>
      ) : null}
      {links.length === 0 ? <NodeStyleControls names={names} /> : null}
      {names.length === 0 ? (
        <LinkStyleControls links={diagram.links} indexes={indexes} />
      ) : null}
      {names.length > 0 && links.length > 0 ? (
        <SharedColor names={names} links={diagram.links} indexes={indexes} />
      ) : null}
    </>
  );
}
