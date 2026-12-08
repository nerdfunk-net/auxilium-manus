import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SetDefaultAttributesDialog } from "./set-default-attributes-dialog";

const CHOICES: Record<string, string[]> = {
  tag: ["lab", "prod"],
  cf_zones: ["dmz", "lan"],
  cf_site: ["berlin"],
};

vi.mock("@/hooks/queries/use-get-nautobot-devices-field-values-query", () => ({
  useGetNautobotDevicesFieldValuesQuery: ({
    sourceId,
    field,
  }: {
    sourceId: string;
    field: string;
  }) => ({
    data: sourceId
      ? { values: (CHOICES[field] ?? []).map((value) => ({ value, label: value })) }
      : undefined,
    isLoading: false,
    isError: false,
  }),
}));
let customFieldsFail = false;

vi.mock("@/hooks/queries/use-inventory-custom-fields-query", () => ({
  useInventoryCustomFieldsQuery: ({ sourceId }: { sourceId: string }) => ({
    data: sourceId && !customFieldsFail
      ? {
          custom_fields: [
            { name: "zones", label: "Zones", type: "multi-select" },
            { name: "site", label: "Site", type: "select" },
            { name: "note", label: "Note", type: "text" },
            { name: "count", label: "Count", type: "integer" },
          ],
        }
      : undefined,
    isLoading: false,
    isError: customFieldsFail,
  }),
}));

afterEach(() => {
  customFieldsFail = false;
  cleanup();
});

function renderDialog(config: Record<string, unknown>) {
  const onChange = vi.fn();
  render(
    <SetDefaultAttributesDialog open value={config} onClose={() => undefined} onChange={onChange} />,
  );
  return onChange;
}

function save() {
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
}

describe("SetDefaultAttributesDialog", () => {
  it("saves the picked tags and multi-select values", () => {
    const onChange = renderDialog({ nautobot_source_id: "nb" });

    fireEvent.click(screen.getByRole("checkbox", { name: "Enable tags" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Tag: prod" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Enable custom field zones" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "zones: dmz" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "zones: lan" }));
    save();

    const saved = onChange.mock.calls[0][0];
    expect(saved.tags).toEqual({ enabled: true, value: ["prod"] });
    expect(saved.custom_fields).toEqual({
      zones: { enabled: true, value: ["dmz", "lan"] },
    });
  });

  it("marks saved values Nautobot does not return and lets them be removed", () => {
    const onChange = renderDialog({
      nautobot_source_id: "nb",
      attributes: {
        tags: { enabled: true, value: ["gone"] },
        custom_fields: { old_field: { enabled: true, value: "x" } },
      },
    });

    expect(screen.getAllByText("not in Nautobot")).toHaveLength(2);
    fireEvent.click(screen.getByRole("checkbox", { name: "Tag: gone" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove custom field old_field" }));
    save();

    const saved = onChange.mock.calls[0][0];
    expect(saved.tags.value).toEqual([]);
    expect(saved.custom_fields).toEqual({});
  });

  it("keeps saved values and says why nothing is listed without a source", () => {
    const onChange = renderDialog({
      attributes: {
        tags: { enabled: true, value: ["prod"] },
        custom_fields: { zones: { enabled: true, value: ["dmz"] } },
      },
    });

    expect(
      screen.getByText("Choose a Nautobot source in the step panel to list the tags."),
    ).toBeTruthy();
    expect(screen.queryByText("not in Nautobot")).toBeNull();
    save();

    const saved = onChange.mock.calls[0][0];
    expect(saved.tags.value).toEqual(["prod"]);
    expect(saved.custom_fields.zones.value).toEqual(["dmz"]);
  });

  it("changes nothing about saved custom fields when they cannot be loaded", () => {
    customFieldsFail = true;
    renderDialog({
      nautobot_source_id: "nb",
      attributes: { custom_fields: { site: { enabled: true, value: "berlin" } } },
    });

    expect(screen.getByText("Could not load the custom fields.")).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: "Remove custom field site" }),
    ).toBeNull();
    expect(screen.queryByText("not in Nautobot")).toBeNull();
    const toggle = screen.getByRole("checkbox", { name: "Enable custom field site" });
    expect(toggle.hasAttribute("disabled")).toBe(true);
    expect(
      screen.getByRole("textbox", { name: "Value of site" }).hasAttribute("disabled"),
    ).toBe(true);
  });

  it("splits an older multi-select string when saving", () => {
    const onChange = renderDialog({
      nautobot_source_id: "nb",
      attributes: { custom_fields: { zones: { enabled: true, value: "dmz, lan" } } },
    });

    expect(screen.queryByText("not in Nautobot")).toBeNull();
    save();

    expect(onChange.mock.calls[0][0].custom_fields.zones.value).toEqual(["dmz", "lan"]);
  });

  it("does not save a value that does not fit its field", () => {
    const onChange = renderDialog({ nautobot_source_id: "nb" });

    fireEvent.click(screen.getByRole("checkbox", { name: "Enable custom field count" }));
    const input = screen.getByRole("textbox", { name: "Value of count" });
    fireEvent.change(input, { target: { value: "many" } });
    save();

    expect(onChange).not.toHaveBeenCalled();
    expect(screen.getByRole("alert").textContent).toContain("Count must be a whole number.");

    fireEvent.change(input, { target: { value: "7" } });
    save();
    expect(onChange.mock.calls[0][0].custom_fields.count.value).toBe(7);
  });
});

describe("SetDefaultAttributesDialog Ask at run", () => {
  it("ticks the field it asks for and drops the question when the field is unticked", () => {
    const onChange = renderDialog({ nautobot_source_id: "nb" });

    fireEvent.click(screen.getByRole("checkbox", { name: "Ask at run: Role" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Ask at run: tags" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Ask at run: zones" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Ask at run: device_type" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Enable tags" }));
    save();

    const saved = onChange.mock.calls[0][0];
    expect(saved.role).toMatchObject({ enabled: true, ask: true });
    expect(saved.device_type).toMatchObject({ enabled: true, ask: true });
    expect(saved.custom_fields.zones).toMatchObject({ enabled: true, ask: true });
    expect(saved.tags.enabled).toBe(false);
    expect(saved.tags.ask).toBeUndefined();
  });
});
