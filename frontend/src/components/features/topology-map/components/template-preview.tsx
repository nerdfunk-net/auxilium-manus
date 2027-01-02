import type { Diagram, DiagramLink } from "../types/topology-map";
import { NODE_HEIGHT, NODE_WIDTH } from "../utils/geometry";
import { nodeKeys } from "../utils/layout";
import { applyTemplate, type Template } from "../utils/templates";

/** A small example network of each template: device functions and links by index. */
const SAMPLES: Record<Template["id"], [string[], [number, number][]]> = {
  "three-tier": [
    [
      "Core",
      "Core",
      "Distribution",
      "Distribution",
      "Access",
      "Access",
      "Access",
    ],
    [
      [0, 2],
      [0, 3],
      [1, 2],
      [1, 3],
      [2, 3],
      [2, 4],
      [3, 4],
      [2, 5],
      [3, 5],
      [2, 6],
      [3, 6],
    ],
  ],
  "spine-leaf": [
    ["Spine", "Spine", "Leaf", "Leaf", "Leaf", "Server", "Firewall", "Server"],
    [
      [0, 2],
      [0, 3],
      [0, 4],
      [1, 2],
      [1, 3],
      [1, 4],
      [2, 5],
      [3, 6],
      [4, 7],
    ],
  ],
  "campus-edge": [
    [
      "WAN router",
      "WAN router",
      "Firewall",
      "Firewall",
      "Core",
      "Core",
      "Distribution",
      "Distribution",
      "Access",
      "Access",
      "Access",
      "Server",
    ],
    [
      [0, 1],
      [0, 2],
      [1, 3],
      [2, 3],
      [2, 4],
      [2, 5],
      [3, 4],
      [3, 5],
      [3, 11],
      [4, 5],
      [4, 6],
      [4, 7],
      [5, 6],
      [5, 7],
      [6, 7],
      [6, 8],
      [6, 9],
      [7, 9],
      [7, 10],
    ],
  ],
  "ha-campus": [
    [
      "Core",
      "Core",
      "Distribution",
      "Distribution",
      "Access",
      "Access",
      "Distribution",
      "Distribution",
      "Access",
      "Access",
      "Distribution",
      "WAN router",
      "Distribution",
      "Firewall",
    ],
    [
      [0, 1],
      [0, 2],
      [1, 3],
      [2, 3],
      [2, 4],
      [3, 5],
      [2, 5],
      [3, 4],
      [0, 6],
      [1, 7],
      [6, 7],
      [6, 8],
      [7, 9],
      [6, 9],
      [7, 8],
      [0, 10],
      [1, 10],
      [10, 11],
      [0, 12],
      [1, 12],
      [12, 13],
    ],
  ],
};

function sample(template: Template) {
  const [functions, links] = SAMPLES[template.id];
  const diagram: Diagram = {
    nodes: functions.map((_, i) => ({
      id: `n${i}`,
      name: `d${i}`,
      added: true,
      in_inventory: true,
    })),
    links: links.map(
      ([a, b]) => ({ a_id: `n${a}`, b_id: `n${b}` }) as DiagramLink,
    ),
    omitted_nodes: 0,
    omitted_links: 0,
  };
  const { positions } = applyTemplate(
    template,
    diagram,
    Object.fromEntries(functions.map((f, i) => [`d${i}`, f])),
  );
  const keys = nodeKeys(diagram);
  const places = diagram.nodes.map((node) => positions[keys.get(node.id)!]!);
  return { places, links };
}

/** The template arranging its example, so the picture cannot differ from what it does. */
export function TemplatePreview({ template }: { template: Template }) {
  const { places, links } = sample(template);
  const left = Math.min(...places.map((p) => p.x));
  const width = Math.max(...places.map((p) => p.x)) + NODE_WIDTH - left;
  const height = Math.max(...places.map((p) => p.y)) + NODE_HEIGHT;
  const middle = (i: number) => ({
    x: places[i]!.x + NODE_WIDTH / 2,
    y: places[i]!.y + NODE_HEIGHT / 2,
  });

  return (
    <svg
      aria-hidden
      className="h-28 w-full text-muted-foreground"
      viewBox={`${left} 0 ${width} ${height}`}
    >
      {links.map(([a, b]) => (
        <line
          key={`${a}-${b}`}
          x1={middle(a).x}
          y1={middle(a).y}
          x2={middle(b).x}
          y2={middle(b).y}
          stroke="currentColor"
          strokeWidth={4}
        />
      ))}
      {places.map((place, i) => (
        <rect
          key={i}
          x={place.x}
          y={place.y}
          width={NODE_WIDTH}
          height={NODE_HEIGHT}
          rx={10}
          className="fill-muted stroke-current"
          strokeWidth={4}
        />
      ))}
    </svg>
  );
}
