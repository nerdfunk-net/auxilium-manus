import { describe, expect, it } from "vitest";

import { applyMarkdownFormat } from "./markdown-format";

function selected(text: string, start: number, end: number) {
  return text.slice(start, end);
}

describe("applyMarkdownFormat — inline wraps", () => {
  it("wraps the selection in bold and keeps it selected", () => {
    const r = applyMarkdownFormat("say hello now", 4, 9, "bold");
    expect(r.text).toBe("say **hello** now");
    expect(selected(r.text, r.selectionStart, r.selectionEnd)).toBe("hello");
  });

  it("inserts a selected placeholder when nothing is selected", () => {
    const r = applyMarkdownFormat("ab", 1, 1, "italic");
    expect(r.text).toBe("a*italic text*b");
    expect(selected(r.text, r.selectionStart, r.selectionEnd)).toBe("italic text");
  });

  it("toggles bold off when the selection is already bold", () => {
    const r = applyMarkdownFormat("say **hello** now", 6, 11, "bold");
    expect(r.text).toBe("say hello now");
    expect(selected(r.text, r.selectionStart, r.selectionEnd)).toBe("hello");
  });

  it("does not mistake bold for italic: italic inside bold adds a marker", () => {
    const r = applyMarkdownFormat("**hello**", 2, 7, "italic");
    expect(r.text).toBe("***hello***");
  });

  it("removes italic from bold-italic text, leaving bold", () => {
    const r = applyMarkdownFormat("***hello***", 3, 8, "italic");
    expect(r.text).toBe("**hello**");
  });

  it("wraps strikethrough and inline code", () => {
    expect(applyMarkdownFormat("x", 0, 1, "strikethrough").text).toBe("~~x~~");
    expect(applyMarkdownFormat("x", 0, 1, "code").text).toBe("`x`");
  });
});

describe("applyMarkdownFormat — links", () => {
  it("uses the selection as link text and selects the URL placeholder", () => {
    const r = applyMarkdownFormat("see docs", 4, 8, "link");
    expect(r.text).toBe("see [docs](https://)");
    expect(selected(r.text, r.selectionStart, r.selectionEnd)).toBe("https://");
  });

  it("inserts a placeholder link text when nothing is selected", () => {
    const r = applyMarkdownFormat("", 0, 0, "link");
    expect(r.text).toBe("[link text](https://)");
    expect(selected(r.text, r.selectionStart, r.selectionEnd)).toBe("link text");
  });
});

describe("applyMarkdownFormat — line prefixes", () => {
  it("prefixes the current line with a heading from a caret", () => {
    const r = applyMarkdownFormat("one\ntwo\nthree", 5, 5, "h2");
    expect(r.text).toBe("one\n## two\nthree");
  });

  it("replaces another heading level instead of stacking it", () => {
    expect(applyMarkdownFormat("# title", 3, 3, "h3").text).toBe("### title");
  });

  it("toggles the same heading level off", () => {
    expect(applyMarkdownFormat("## title", 4, 4, "h2").text).toBe("title");
  });

  it("bullets every selected line and removes them again", () => {
    const text = "a\nb\nc";
    const on = applyMarkdownFormat(text, 0, text.length, "bullet");
    expect(on.text).toBe("- a\n- b\n- c");
    const off = applyMarkdownFormat(on.text, on.selectionStart, on.selectionEnd, "bullet");
    expect(off.text).toBe(text);
  });

  it("numbers selected lines in order", () => {
    expect(applyMarkdownFormat("a\nb", 0, 3, "numbered").text).toBe("1. a\n2. b");
    expect(applyMarkdownFormat("1. a\n2. b", 0, 9, "numbered").text).toBe("a\nb");
  });

  it("quotes only the lines the selection touches", () => {
    expect(applyMarkdownFormat("a\nb\nc", 2, 3, "quote").text).toBe("a\n> b\nc");
  });

  it("does not pull in the next line when the selection ends on a newline", () => {
    expect(applyMarkdownFormat("a\nb", 0, 2, "bullet").text).toBe("- a\nb");
  });
});

describe("applyMarkdownFormat — bounds", () => {
  it("clamps an out-of-range selection", () => {
    expect(applyMarkdownFormat("ab", 5, 9, "bold").text).toBe("ab**bold text**");
  });
});
