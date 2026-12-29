import { describe, expect, it } from "vitest";

import { countEnabledOptionalFields, parseDeviceFieldsConfig } from "./add-to-nautobot-config";

describe("tenant field", () => {
  it("is kept and counted as an optional field", () => {
    const fields = parseDeviceFieldsConfig({ tenant: { enabled: true, value: "Acme" } });
    expect(fields.tenant).toEqual({ enabled: true, value: "Acme" });
    expect(countEnabledOptionalFields(fields)).toBe(1);
  });
});
