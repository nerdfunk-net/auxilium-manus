import { describe, expect, it } from "vitest";

import { emailForm, emailPayload, mattermostForm, mattermostPayload } from "./report-delivery";

const enabledEmail = { ...emailForm(null), enabled: true };

describe("emailPayload", () => {
  it("is null when email is switched off, so a stored one is removed", () => {
    expect(emailPayload(emailForm(null), "a@example.org")).toBeNull();
  });

  it("parses recipients and drops blank subject and note", () => {
    expect(emailPayload(enabledEmail, "a@example.org, b@example.org")).toEqual({
      to: ["a@example.org", "b@example.org"],
      subject: null,
      message: null,
      attach_pdf: true,
      attach_csv: false,
    });
  });

  it.each(["", "not-an-address"])("reports a problem for %j", (text) => {
    expect(emailPayload(enabledEmail, text)).toHaveProperty("problem");
  });
});

describe("mattermostPayload", () => {
  it("needs a source, team and channel", () => {
    expect(mattermostPayload({ ...mattermostForm(null), enabled: true })).toHaveProperty("problem");
  });

  it("keeps a complete target", () => {
    const stored = {
      mattermost_source_id: "mm",
      team_name: "net",
      channel_name: "reports",
      message: "ready",
    };
    expect(mattermostPayload(mattermostForm(stored))).toEqual(stored);
  });
});
