import { beforeAll, describe, expect, it } from "vitest";

import { renderDiagram, sanitizeDiagramSvg } from "./render-diagram";

// jsdom has no layout: mermaid only needs some size for every label.
beforeAll(() => {
  const box = { x: 0, y: 0, width: 80, height: 20 };
  const prototype = window.SVGElement.prototype as unknown as Record<
    string,
    unknown
  >;
  prototype.getBBox = () => box;
  prototype.getComputedTextLength = () => 80;
});

function parse(svg: string): Element {
  const holder = document.createElement("div");
  holder.innerHTML = svg;
  return holder;
}

function expectHarmless(svg: string) {
  const root = parse(svg);
  expect(
    root.querySelectorAll("a, image, img, script, iframe, foreignObject"),
  ).toHaveLength(0);
  const attributes = [...root.querySelectorAll("*")].flatMap((node) => [
    ...node.attributes,
  ]);
  expect(attributes.filter((a) => /^on|href$/i.test(a.name))).toEqual([]);
  expect(
    attributes.filter((a) => /javascript:|evil\.example/i.test(a.value)),
  ).toEqual([]);
  const css = [...root.querySelectorAll("style")]
    .map((node) => node.textContent)
    .join("");
  expect(css).not.toContain("evil.example");
}

describe("sanitizeDiagramSvg", () => {
  it("removes links, images, scripts, handlers and outside addresses", () => {
    const svg = sanitizeDiagramSvg(
      '<svg xmlns="http://www.w3.org/2000/svg">' +
        "<style>.a{fill:url(https://evil.example/s)} @import 'https://evil.example/c';</style>" +
        '<a href="https://evil.example/leak"><text>label</text></a>' +
        '<image href="https://evil.example/i.png"/><script>alert(1)</script>' +
        '<foreignObject><img src="x" onerror="alert(1)"/></foreignObject>' +
        '<rect onclick="alert(1)" style="fill:url(https://evil.example/r)"/>' +
        '<path marker-end="url(#arrow)"/></svg>',
    );

    expectHarmless(svg);
    expect(svg).toContain("label");
    expect(svg).toContain("url(#arrow)");
  });
});

// The real library: an upgrade that lets one of these through fails here.
describe("renderDiagram with hostile charts", () => {
  it("draws an ordinary chart with its labels", async () => {
    const svg = await renderDiagram(
      "ok",
      'flowchart TD\n A["get_routes"] --> B["two<br/>lines"]',
      false,
    );

    expect(parse(svg).textContent).toContain("get_routes");
  });

  // The shape and the label characters of `topology/mermaid.py`.
  it("draws a topology the server builds", async () => {
    const svg = await renderDiagram(
      "topology",
      'flowchart LR\n  n1["core-sw1.example.com"]\n  n2["ap-1 (not infrastructure)"]:::unread\n' +
        '  n1 ---|"Gi1/0/1 - Gi0/1"| n2\n  classDef unread stroke-dasharray: 5 5',
      false,
    );

    // A long label is wrapped into several spans, which drops the space at the break.
    const text = parse(svg).textContent?.replace(/\s/g, "");
    expect(text).toContain("core-sw1.example.com");
    expect(text).toContain("ap-1(notinfrastructure)");
    expect(text).toContain("Gi1/0/1-Gi0/1");
  });

  it.each([
    'flowchart TD\n A["<img src=https://evil.example/x.png onerror=alert(1)>"]',
    'flowchart TD\n A["<script>alert(1)</script><iframe src=https://evil.example></iframe>"]',
    'flowchart TD\n A[x]\n click A href "javascript:alert(1)"',
    'flowchart TD\n A[x]\n click A href "https://evil.example/leak" "t"',
    '%%{init: {"securityLevel":"loose","htmlLabels":true}}%%\nflowchart TD\n A["<b onmouseover=alert(1)>x</b>"]',
    '%%{init: {"themeCSS":"* {background:url(https://evil.example/c)}"}}%%\nflowchart TD\n A[x]',
    'flowchart TD\n A@{ img: "https://evil.example/i.png", label: "x" }',
  ])("draws nothing active for %s", async (source) => {
    // A chart the library refuses to draw is as good as a harmless one.
    const svg = await renderDiagram("hostile", source, false).catch(
      () => "<svg></svg>",
    );

    expectHarmless(svg);
  });
});
