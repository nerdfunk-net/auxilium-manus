import { describe, expect, it } from "vitest";

import { parsePrimaryIpv4Priority } from "./primary-ipv4-priority";
import { DEFAULT_PRIMARY_IPV4_PRIORITY } from "./types";

const FIVE_LOGIN_FIRST = [
  "login_ip_interface",
  "management_interface",
  "loopback_highest",
  "loopback_lowest",
  "custom_interface",
];

describe("parsePrimaryIpv4Priority", () => {
  it("defaults to the login IP fourth and the custom pattern last", () => {
    expect(parsePrimaryIpv4Priority({})).toEqual({
      priority: [
        "management_interface",
        "loopback_highest",
        "loopback_lowest",
        "login_ip_interface",
        "custom_interface",
      ],
      invalid: false,
    });
  });

  it("keeps a saved order of all five strategies", () => {
    expect(
      parsePrimaryIpv4Priority({ primary_ipv4_priority: FIVE_LOGIN_FIRST }),
    ).toEqual({
      priority: FIVE_LOGIN_FIRST,
      invalid: false,
    });
  });

  it("appends the login IP to an order saved with the four older strategies", () => {
    const saved = [
      "custom_interface",
      "management_interface",
      "loopback_highest",
      "loopback_lowest",
    ];
    expect(parsePrimaryIpv4Priority({ primary_ipv4_priority: saved })).toEqual({
      priority: [...saved, "login_ip_interface"],
      invalid: false,
    });
  });

  it("trims entries like the backend does", () => {
    const padded = FIVE_LOGIN_FIRST.map((key) => ` ${key} `);
    expect(parsePrimaryIpv4Priority({ primary_ipv4_priority: padded })).toEqual(
      {
        priority: FIVE_LOGIN_FIRST,
        invalid: false,
      },
    );
  });

  it.each([
    [
      "a repeated strategy",
      [...FIVE_LOGIN_FIRST.slice(0, 4), "login_ip_interface"],
    ],
    ["an extra unknown strategy", [...FIVE_LOGIN_FIRST, "bogus"]],
    ["a missing strategy", FIVE_LOGIN_FIRST.slice(0, 3)],
    ["not a list", "management_interface"],
  ])("flags %s as invalid and shows the default", (_label, value) => {
    expect(parsePrimaryIpv4Priority({ primary_ipv4_priority: value })).toEqual({
      priority: DEFAULT_PRIMARY_IPV4_PRIORITY,
      invalid: true,
    });
  });
});
