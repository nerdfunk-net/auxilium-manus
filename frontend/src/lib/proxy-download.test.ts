// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";

import { saveBlob } from "@/lib/file-utils";
import { downloadFromProxy } from "@/lib/proxy-download";

describe("saveBlob", () => {
  afterEach(() => vi.restoreAllMocks());

  it("clicks a temporary link named after the file and revokes the object URL", () => {
    URL.createObjectURL = vi.fn(() => "blob:x");
    URL.revokeObjectURL = vi.fn();
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    saveBlob(new Blob(["a"]), "a.txt");

    expect(click).toHaveBeenCalledTimes(1);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:x");
    expect(document.querySelector("a[download]")).toBeNull();
  });
});

describe("downloadFromProxy", () => {
  afterEach(() => vi.restoreAllMocks());

  it("saves the response under the Content-Disposition name, else the fallback", async () => {
    URL.createObjectURL = vi.fn(() => "blob:y");
    URL.revokeObjectURL = vi.fn();
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      names.push(this.download);
    });
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(
          new Response("x", { headers: { "Content-Disposition": 'attachment; filename="r.csv"' } }),
        )
        .mockResolvedValueOnce(new Response("x")),
    );

    await downloadFromProxy("/api/proxy/a", "fallback.bin");
    await downloadFromProxy("/api/proxy/b", "fallback.bin");

    expect(names).toEqual(["r.csv", "fallback.bin"]);
  });

  it("throws the API error message on a failed request", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "nope" }), {
          status: 404,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    await expect(downloadFromProxy("/api/proxy/c", "f")).rejects.toThrow();
  });
});
