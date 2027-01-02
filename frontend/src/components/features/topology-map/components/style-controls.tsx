"use client";

import {
  type EdgeStyle,
  edgeStyleOptions,
} from "@/components/shared/flow-edges/edge-style";
import { Button } from "@/components/ui/button";

import { useTopologyMapStore } from "../stores/topology-map-store";
import {
  type LabelDirection,
  type LineStyle,
  MAP_COLORS,
  type MapColor,
} from "../types/styles";
import type { DiagramLink } from "../types/topology-map";
import {
  LABEL_COUNTS,
  LABEL_DIRECTIONS,
  LINES,
  PALETTE,
} from "../utils/colors";
import { endName, linkRefs } from "../utils/link-identity";
import { resolveLinkStyles } from "../utils/link-style";
import { OptionSelect } from "./option-select";

const LINE_SHAPES = edgeStyleOptions("devices");

/** The value all share; `null` when they differ. */
const shared = <T,>(values: T[]): T | null =>
  values.every((value) => value === values[0]) ? (values[0] ?? null) : null;

function Caption({ label, mixed }: { label: string; mixed: boolean }) {
  return (
    <p className="text-xs text-muted-foreground">
      {label}
      {mixed ? " (mixed)" : ""}
    </p>
  );
}

interface ColorSwatchesProps {
  label: string;
  value: MapColor | null;
  onChange: (color: MapColor) => void;
}

export function ColorSwatches({ label, value, onChange }: ColorSwatchesProps) {
  return (
    <div className="space-y-1">
      <Caption label={label} mixed={value === null} />
      <div role="group" aria-label={label} className="flex flex-wrap gap-1">
        {MAP_COLORS.map((color) => (
          <button
            key={color}
            type="button"
            aria-label={PALETTE[color].label}
            aria-pressed={value === color}
            title={PALETTE[color].label}
            className={`size-6 rounded-full border-2 ${value === color ? "ring-2 ring-primary ring-offset-1" : ""}`}
            style={{ backgroundColor: PALETTE[color].ink }}
            onClick={() => onChange(color)}
          />
        ))}
      </div>
    </div>
  );
}

interface ChoicesProps<T extends string> {
  label: string;
  /** `null` when the selected links differ. */
  value: T | null;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
  /** No value need not mean that several differ. */
  mixed?: boolean;
}

export function Choices<T extends string>({
  label,
  value,
  options,
  onChange,
  mixed = value === null,
}: ChoicesProps<T>) {
  return (
    <div className="space-y-1">
      <Caption label={label} mixed={mixed} />
      <div role="group" aria-label={label} className="flex gap-1">
        {options.map((option) => (
          <Button
            key={option.value}
            size="sm"
            variant={value === option.value ? "default" : "outline"}
            aria-pressed={value === option.value}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </Button>
        ))}
      </div>
    </div>
  );
}

/** Labels of the selected links: how many, and how each is written. */
function LabelControls({
  links,
  indexes,
}: {
  links: DiagramLink[];
  indexes: number[];
}) {
  const saved = useTopologyMapStore((state) => state.linkStyles);
  const layout = useTopologyMapStore((state) => state.layout);
  const set = useTopologyMapStore((state) => state.setLinkStyle);
  const looks = resolveLinkStyles(links, saved, layout);
  const chosen = indexes.map((index) => looks[index]!);
  const count = shared(chosen.map((look) => look.labels));
  const ends = linkRefs(links)[indexes[0]!]!.ends;
  const names = [ends[0], ends[1]].map((end, i) => endName(end, ends[1 - i]!));
  const link = links[indexes[0]!]!;

  // One setting for all labels of every selected link.
  const setAll = (direction: LabelDirection) => {
    const refs = linkRefs(links);
    indexes.forEach((index) => {
      const [a, b] = refs[index]!.ends;
      const endDirections = {
        [endName(a, b)]: direction,
        [endName(b, a)]: direction,
      };
      set(links, [index], { direction, endDirections });
    });
  };

  return (
    <>
      <Choices
        label="Labels"
        value={count}
        options={LABEL_COUNTS}
        onChange={(labels) => set(links, indexes, { labels })}
      />
      {indexes.length === 1 && count === "one" ? (
        <Choices
          label="Label direction"
          value={chosen[0]!.direction}
          options={LABEL_DIRECTIONS}
          onChange={(direction) => set(links, indexes, { direction })}
        />
      ) : null}
      {indexes.length === 1 && count === "two"
        ? [
            { device: link.a, key: names[0]!, value: chosen[0]!.aDirection },
            { device: link.b, key: names[1]!, value: chosen[0]!.bDirection },
          ].map((end) => (
            <Choices
              key={end.key}
              label={`Label at ${end.device}`}
              value={end.value}
              options={LABEL_DIRECTIONS}
              onChange={(direction) =>
                set(links, indexes, { endDirections: { [end.key]: direction } })
              }
            />
          ))
        : null}
      {indexes.length > 1 && count !== "none" ? (
        <Choices
          label="Label direction"
          value={shared(
            chosen.flatMap((look) =>
              look.labels === "two"
                ? [look.aDirection, look.bDirection]
                : look.labels === "one"
                  ? [look.direction]
                  : [],
            ),
          )}
          options={LABEL_DIRECTIONS}
          onChange={setAll}
        />
      ) : null}
    </>
  );
}

/** Labels, line and color of the links at `indexes`, among all `links` of the map. */
export function LinkStyleControls({
  links,
  indexes,
}: {
  links: DiagramLink[];
  indexes: number[];
}) {
  const saved = useTopologyMapStore((state) => state.linkStyles);
  const layout = useTopologyMapStore((state) => state.layout);
  const set = useTopologyMapStore((state) => state.setLinkStyle);
  const reset = useTopologyMapStore((state) => state.resetLinkStyle);
  const looks = resolveLinkStyles(links, saved, layout);
  const chosen = indexes.map((index) => looks[index]!);
  const line = shared(chosen.map((look) => look.line));
  const shape = shared(chosen.map((look) => look.shape));

  return (
    <div className="space-y-2">
      <div className="space-y-1">
        <Caption label="Line shape" mixed={shape === null} />
        <OptionSelect
          label="Line shape"
          className="w-52"
          value={shape ?? ""}
          options={LINE_SHAPES}
          onChange={(value) =>
            set(links, indexes, { shape: value as EdgeStyle })
          }
        />
      </div>
      <LabelControls links={links} indexes={indexes} />
      <Choices
        label="Line"
        // A link added by hand is dotted, which is neither choice.
        value={line as LineStyle | null}
        options={LINES}
        onChange={(value) => set(links, indexes, { line: value })}
      />
      <ColorSwatches
        label="Color"
        value={shared(chosen.map((look) => look.color))}
        onChange={(color) => set(links, indexes, { color })}
      />
      <Button
        size="sm"
        variant="secondary"
        onClick={() => reset(links, indexes)}
      >
        Reset to default
      </Button>
    </div>
  );
}

export function NodeStyleControls({ names }: { names: string[] }) {
  const styles = useTopologyMapStore((state) => state.nodeStyles);
  const set = useTopologyMapStore((state) => state.setNodeStyle);
  const reset = useTopologyMapStore((state) => state.resetNodeStyle);

  return (
    <div className="space-y-2">
      <ColorSwatches
        label="Device color"
        value={shared(
          names.map((name) => styles[name.toLowerCase()]?.color ?? "default"),
        )}
        onChange={(color) => set(names, { color })}
      />
      <Button size="sm" variant="secondary" onClick={() => reset(names)}>
        Reset color
      </Button>
    </div>
  );
}

/** Devices and links selected together share only their color. */
export function SharedColor({
  names,
  links,
  indexes,
}: {
  names: string[];
  links: DiagramLink[];
  indexes: number[];
}) {
  const saved = useTopologyMapStore((state) => state.linkStyles);
  const layout = useTopologyMapStore((state) => state.layout);
  const nodeStyles = useTopologyMapStore((state) => state.nodeStyles);
  const setLinks = useTopologyMapStore((state) => state.setLinkStyle);
  const setNodes = useTopologyMapStore((state) => state.setNodeStyle);
  const looks = resolveLinkStyles(links, saved, layout);

  return (
    <ColorSwatches
      label="Color"
      value={shared([
        ...names.map(
          (name) => nodeStyles[name.toLowerCase()]?.color ?? "default",
        ),
        ...indexes.map((index) => looks[index]!.color),
      ])}
      onChange={(color) => {
        setNodes(names, { color });
        setLinks(links, indexes, { color });
      }}
    />
  );
}
