"use client";

import { HelpCode, HelpExample, HelpSection, HelpWarning } from "../shared/step-help";

/**
 * Built-in Help tab content for Set Default Attributes.
 * Covers every Configuration control with practical examples.
 */
export function SetDefaultAttributesHelpPanel() {
  return (
    <div className="space-y-6">
      <HelpSection title="What this step does">
        <p>
          Seeds default values directly into each device&apos;s{" "}
          <HelpCode>attribute_bags.nautobot</HelpCode> — the same bag{" "}
          <HelpCode>{"{nautobot.origin}"}</HelpCode> reads in Add to Nautobot / Update
          Device. Unlike those steps, this one never calls the Nautobot API — it only
          writes into the in-memory workflow context, so it works even for a device
          discovered only by IP (no DNS, no existing Nautobot record).
        </p>
        <p>
          Place it early — right after an inventory step (Get from List, Get from
          Nautobot, Get from Git) — so downstream{" "}
          <HelpCode>{"{nautobot.origin}"}</HelpCode> expressions resolve without typing
          a literal fallback into every workflow.
        </p>
      </HelpSection>

      <HelpSection title="Mode">
        <p>
          Where the default values come from:
        </p>
        <ul className="list-disc space-y-1 pl-4">
          <li>
            <span className="font-medium text-foreground">Manual panel</span> — set
            values directly in the Edit Defaults dialog (role, status, location,
            platform, secrets group, device type, tags, custom fields, interfaces).
          </li>
          <li>
            <span className="font-medium text-foreground">Git repo (YAML)</span> —
            read a YAML file from a configured Git source. Exactly one file must match{" "}
            <HelpCode>filename_pattern</HelpCode> (several matches fail the step and are
            named); it must contain a top-level <HelpCode>devices</HelpCode> mapping, e.g.:
          </li>
        </ul>
        <HelpExample>
          devices:
          <br />
          {"  "}role: Network
          <br />
          {"  "}status: Active
          <br />
          {"  "}location: City A
          <br />
          {"  "}secrets_group: Network Devices SSH
          <br />
          {"  "}tenant: Acme
          <br />
          {"  "}tags: production
          <br />
          {"  "}device_type:
          <br />
          {"    "}manufacturer:
          <br />
          {"      "}name: Cisco
          <br />
          {"  "}custom_fields:
          <br />
          {"    "}net: lab
          <br />
          {"  "}interfaces:
          <br />
          {"    "}- name: Ethernet0/0
          <br />
          {"      "}status: {"{"}name: Active{"}"}
          <br />
          {"      "}type: VIRTUAL
          <br />
          {"      "}ip_addresses: [192.168.178.240/24]
        </HelpExample>
        <HelpWarning title="No file, or invalid YAML, fails the whole step">
          <p>
            Unlike Get from Git (which silently treats a missing/bad file as &quot;0
            devices&quot;), a missing <HelpCode>devices</HelpCode> mapping or unparsable
            YAML raises an error — seeding no defaults silently is a worse failure
            mode than stopping the run.
          </p>
        </HelpWarning>
      </HelpSection>

      <HelpSection title="Overwrite">
        <p>
          <span className="font-medium text-foreground">Off</span> (default) — a
          default only fills in a field the device&apos;s nautobot bag doesn&apos;t
          already have (missing, empty, or <HelpCode>null</HelpCode>). Existing values
          are left untouched.
        </p>
        <p>
          <span className="font-medium text-foreground">On</span> — a default always
          replaces whatever the device&apos;s nautobot bag already has for that field.
        </p>
        <p>
          This applies uniformly to every scalar field, to each{" "}
          <HelpCode>custom_fields</HelpCode> entry individually, and to interfaces
          (matched by <HelpCode>name</HelpCode> — off skips a name match entirely, on
          replaces the whole matched interface).
        </p>
      </HelpSection>

      <HelpSection title="Attributes (manual mode)">
        <p>
          Role, Status, Location, Platform, Software version, Serial, and Asset tag are
          simple checkbox + value rows — only checked rows with a value are
          applied. Device Type sets model and manufacturer name together. Rack, Face,
          and Position default a rack placement. Interfaces work the same way as Add to
          Nautobot&apos;s equivalent, except that they take a comma-separated list of{" "}
          <span className="font-medium text-foreground">IP addresses</span> per
          interface (a real device interface can have more than one).
        </p>
        <p>
          <span className="font-medium text-foreground">Tags</span> and{" "}
          <span className="font-medium text-foreground">Custom Fields</span> are read from
          the <HelpCode>nautobot_source_id</HelpCode> chosen in the step panel. Tick one or
          more device tags. Every device custom field is listed; tick the ones to set.
          Selection fields offer their choices (multi-select fields several of them),
          boolean fields true or false. Integer and JSON fields are checked on Save and
          written as a number or as JSON; other types take text. While the fields cannot
          be loaded, saved values are read-only. A saved value that Nautobot no longer returns is kept and
          marked &quot;not in Nautobot&quot; until you remove it. The source is not used
          when the workflow runs.
        </p>
        <p>
          <span className="font-medium text-foreground">Type for interfaces without one</span>{" "}
          (<HelpCode>interface_type</HelpCode>, a Nautobot type such as{" "}
          <HelpCode>1000base-t</HelpCode>, <HelpCode>virtual</HelpCode> or{" "}
          <HelpCode>other</HelpCode>) sets the type of every interface already in the
          bag that has none — for example interfaces read from a CSV file — and changes
          nothing else on them. It creates no interfaces. With Overwrite on it also
          replaces an existing type. In a Git YAML file use the key{" "}
          <HelpCode>interface_type</HelpCode> under <HelpCode>devices</HelpCode>.
        </p>
      </HelpSection>

      <HelpWarning title="Interfaces aren't picked up by Add to Nautobot yet">
        <p>
          Add to Nautobot / Update Device resolve{" "}
          <HelpCode>{"{nautobot.origin}"}</HelpCode> only for scalar device fields
          (name, role, status, location, device_type, platform, secrets_group, tenant, tags, custom_fields,
          etc.) — <span className="font-medium text-foreground">not</span> for
          interfaces, which are a hand-typed list with no expression support. This
          step still writes interface defaults into the bag (inspectable via Log
          Attributes, and ready for a future enhancement), but nothing downstream
          consumes them automatically today.
        </p>
      </HelpWarning>

      <HelpSection title="Ask at run">
        <p>
          In manual mode any field except the interfaces list can be set to{" "}
          <span className="font-medium text-foreground">Ask at run</span>. The Run dialog
          and the schedule editor then ask for it, pre-filled with the saved value. An
          answer replaces the device&apos;s value even with Overwrite off; a blank answer
          leaves the device as it is. Answers apply to all devices of the run. A run that
          brings no answers (Run Workflow step, Ask the Net) uses the saved values, following
          Overwrite. So does an existing schedule until you change one of these fields on it.
          Roles, locations, tags and the like are answered by name, not by id.
        </p>
      </HelpSection>

      <HelpSection title="Outcomes">
        <ul className="list-disc space-y-1 pl-4">
          <li>
            <span className="font-medium text-foreground">success</span> — defaults
            were merged into every device in context (or the step was a no-op: no
            devices, or nothing configured).
          </li>
        </ul>
        <p>
          There is no failure outcome — a bad configuration (missing git source, no
          or several matching files, invalid YAML) fails the whole step rather than routing specific
          devices.
        </p>
      </HelpSection>

      <HelpSection title="Typical setup">
        <ol className="list-decimal space-y-1.5 pl-4">
          <li>Add this step right after an inventory step (e.g. Get from List).</li>
          <li>
            Choose Manual or Git mode and set your organization&apos;s standard
            defaults (role, status, location, device type, ...).
          </li>
          <li>
            Leave Overwrite off to only fill gaps, or turn it on to enforce these
            values everywhere.
          </li>
          <li>
            Add Add to Nautobot / Update Device downstream — their{" "}
            <HelpCode>{"{nautobot.origin}"}</HelpCode> fields now resolve to these
            defaults for any device that doesn&apos;t already have its own value.
          </li>
        </ol>
      </HelpSection>
    </div>
  );
}
