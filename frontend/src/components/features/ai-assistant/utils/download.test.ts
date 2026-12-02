// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest";

import { saveTextFile, slugify } from "./download";

describe("slugify", () => {
  it("keeps lower-case letters and digits joined by single dashes", () => {
    expect(slugify("  LAB Core_01 / Berlin ", "device")).toBe(
      "lab-core-01-berlin",
    );
  });

  it("drops leading and trailing separators", () => {
    expect(slugify("--sw1--", "device")).toBe("sw1");
  });

  it("falls back when nothing safe is left", () => {
    expect(slugify(" ../ ", "device")).toBe("device");
    expect(slugify("", "file")).toBe("file");
  });
});

describe("saveTextFile", () => {
  it("offers the text as a named download and cleans up", () => {
    const created: Blob[] = [];
    const createObjectURL = vi.fn((blob: Blob) => {
      created.push(blob);
      return "blob:x";
    });
    const revokeObjectURL = vi.fn();
    vi.stubGlobal("URL", { createObjectURL, revokeObjectURL });
    const names: string[] = [];
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        names.push(this.download);
      });

    saveTextFile("a.csv", "x,y", "text/csv");

    expect(created[0].type).toBe("text/csv");
    expect(click).toHaveBeenCalledTimes(1);
    expect(names).toEqual(["a.csv"]);
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:x");
    expect(document.querySelector("a[download]")).toBeNull();
    click.mockRestore();
    vi.unstubAllGlobals();
  });
});
