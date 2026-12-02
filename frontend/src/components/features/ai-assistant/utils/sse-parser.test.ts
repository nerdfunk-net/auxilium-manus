import { describe, expect, it } from "vitest";

import { parseSseBuffer, readSseEvents, type SseEvent } from "./sse-parser";

describe("parseSseBuffer", () => {
  it("parses complete frames and keeps the incomplete tail", () => {
    const result = parseSseBuffer(
      'event: text\ndata: {"text": "Hel"}\n\nevent: text\ndata: {"te',
    );

    expect(result.events).toEqual([{ event: "text", data: { text: "Hel" } }]);
    expect(result.rest).toBe('event: text\ndata: {"te');
  });

  it("completes a frame split across chunks", () => {
    const first = parseSseBuffer('event: text\ndata: {"text": "a');
    const second = parseSseBuffer(
      `${first.rest}b"}\n\nevent: done\ndata: {}\n\n`,
    );

    expect(second.events.map((e) => e.event)).toEqual(["text", "done"]);
    expect(second.events[0].data).toEqual({ text: "ab" });
    expect(second.rest).toBe("");
  });

  it("accepts CRLF line endings", () => {
    const result = parseSseBuffer("event: done\r\ndata: {}\r\n\r\n");

    expect(result.events).toEqual([{ event: "done", data: {} }]);
  });

  it("skips malformed JSON and data-less frames without throwing", () => {
    const result = parseSseBuffer(
      "event: text\ndata: {not json}\n\n: comment\n\nevent: done\ndata: {}\n\n",
    );

    expect(result.events).toEqual([{ event: "done", data: {} }]);
  });
});

describe("readSseEvents", () => {
  const encoder = new TextEncoder();
  const bytes = (text: string) =>
    encoder.encode(text) as Uint8Array<ArrayBuffer>;
  const bodyOf = (chunks: Uint8Array<ArrayBuffer>[]) =>
    new ReadableStream<Uint8Array<ArrayBuffer>>({
      start(controller) {
        for (const chunk of chunks) {
          controller.enqueue(chunk);
        }
        controller.close();
      },
    });
  const collect = async (chunks: Uint8Array<ArrayBuffer>[]) => {
    const events: SseEvent[] = [];
    for await (const event of readSseEvents(bodyOf(chunks))) {
      events.push(event);
    }
    return events;
  };

  it("yields every event in order across chunks", async () => {
    expect(
      await collect([
        bytes('event: text\ndata: {"text": "a"}\n\nevent: te'),
        bytes('xt\ndata: {"text": "b"}\n\n'),
        bytes("event: done\ndata: {}\n\n"),
      ]),
    ).toEqual([
      { event: "text", data: { text: "a" } },
      { event: "text", data: { text: "b" } },
      { event: "done", data: {} },
    ]);
  });

  it("drops an incomplete frame left when the body ends", async () => {
    expect(
      await collect([
        bytes('event: text\ndata: {"text": "a"}\n\nevent: text\ndata: {"te'),
      ]),
    ).toEqual([{ event: "text", data: { text: "a" } }]);
  });

  it("reassembles a multi-byte character split between chunks", async () => {
    const frame = bytes('event: text\ndata: {"text": "ü"}\n\n');
    const cut = frame.indexOf(0xc3) + 1;
    expect(
      await collect([
        frame.slice(0, cut) as Uint8Array<ArrayBuffer>,
        frame.slice(cut) as Uint8Array<ArrayBuffer>,
      ]),
    ).toEqual([{ event: "text", data: { text: "ü" } }]);
  });
});
