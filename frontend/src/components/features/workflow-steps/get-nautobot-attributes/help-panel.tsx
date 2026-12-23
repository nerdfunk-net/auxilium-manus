"use client";

import {
  HelpCode,
  HelpExample,
  HelpSection,
  HelpWarning,
} from "../shared/step-help";

/**
 * Built-in Help tab content for Get Nautobot Attributes.
 * Covers every Configuration control with practical examples.
 */
export function GetNautobotAttributesHelpPanel() {
  return (
    <div className="space-y-6">
      <HelpSection title="What this step does">
        <p>
          Enriches each workflow device with data from Nautobot — interfaces,
          custom fields, tags, config context, secret groups, hardware ports, and
          cables.
          Use after an inventory step so devices already have a Nautobot identity
          (name or ID) to query against.
        </p>
        <p>
          Selected attribute groups are fetched per device and merged into the
          device context for downstream steps (Route on Attribute, Update
          Attribute, Render Jinja Template, etc.).
        </p>
      </HelpSection>

      <HelpSection title="Nautobot source">
        <p>
          Click{" "}
          <span className="font-medium text-foreground">Configure Source</span>{" "}
          (or Edit Source) and choose a source created under Settings → Sources
          → Nautobot. The step stores that source&apos;s ID as{" "}
          <HelpCode>nautobot_source_id</HelpCode>.
        </p>
        <p>
          Credentials (URL + token) are resolved from settings at run time — they
          are not pasted into the step config.
        </p>
        <HelpExample>
          nautobot_source_id: prod-lab
          <br />
          <span className="text-muted-foreground">
            → resolves to https://nautobot.example.com with the stored token
          </span>
        </HelpExample>
        <HelpWarning title="Source required">
          <p>
            Without a valid source the step cannot query Nautobot. If the ID is
            missing from Settings, the Configuration panel shows &quot;Source not
            found in settings&quot;.
          </p>
        </HelpWarning>
      </HelpSection>

      <HelpSection title="Core fields (always fetched)">
        <p>
          Regardless of <HelpCode>list_of_attributes</HelpCode>, every device gets
          these Nautobot fields for free: ID, name, hostname, asset tag, serial,
          position, role, device type, platform, location, and status. There is
          no way to opt out of these, and leaving{" "}
          <HelpCode>list_of_attributes</HelpCode> empty is a completely valid
          configuration if that&apos;s all you need.
        </p>
        <p>
          The device&apos;s <HelpCode>platform</HelpCode> and{" "}
          <HelpCode>network_driver</HelpCode> are also taken from Nautobot,
          replacing any driver set by an earlier Get from List or Get from User
          step. If the Nautobot platform has no network driver, the existing
          one is kept.
        </p>
      </HelpSection>

      <HelpSection title="Optional attribute groups">
        <p>
          <HelpCode>list_of_attributes</HelpCode> selects which <em>additional</em>{" "}
          Nautobot data to pull for each device, on top of the core fields above.
          Click{" "}
          <span className="font-medium text-foreground">Edit Attributes</span>{" "}
          to open the picker and toggle groups on or off — none are required.
        </p>

        <p className="font-medium text-foreground">Available groups:</p>
        <ul className="list-disc space-y-1.5 pl-4">
          <li>
            <HelpCode>interfaces</HelpCode> — all interfaces on the device:
            name, type, enabled, <HelpCode>mac_address</HelpCode>, mtu,
            description, status, IP assignments, VLANs and redundancy groups
            (HSRP/VRRP: name, description, protocol, group id, virtual IP and the interface&apos;s
            priority, in{" "}
            <HelpCode>interface_redundancy_groups</HelpCode>). They land in{" "}
            <HelpCode>nautobot.interfaces</HelpCode> as a list; read one
            interface&apos;s MAC with{" "}
            <HelpCode>nautobot.interfaces[name=Ethernet0/0].mac_address</HelpCode>{" "}
            (the value is empty when Nautobot has no MAC for it). To change a
            MAC, write it back with Update Attribute and apply it with Update
            Device (<HelpCode>interfaces_source: nautobot_origin</HelpCode>), or
            map it from a parsed list in Update Device.
          </li>
          <li>
            <HelpCode>custom_fields</HelpCode> — Nautobot custom field values
            defined on the device model.
          </li>
          <li>
            <HelpCode>tags</HelpCode> — tags assigned to the device.
          </li>
          <li>
            <HelpCode>config_context</HelpCode> — merged config context data
            (structured JSON from Nautobot context sources).
          </li>
          <li>
            <HelpCode>secret_groups</HelpCode> — secret group associations and
            resolved secret metadata (not plaintext secrets unless your Nautobot
            setup exposes them).
          </li>
          <li>
            <HelpCode>console_ports</HelpCode> — console ports and console server
            ports.
          </li>
          <li>
            <HelpCode>power_ports</HelpCode> — power ports and power outlets.
          </li>
          <li>
            <HelpCode>contacts</HelpCode> — the contacts and teams assigned to
            the device, as <HelpCode>nautobot.contacts</HelpCode>. Each entry
            has kind (contact or team), name, email, phone, role and status.
          </li>
          <li>
            <HelpCode>cables</HelpCode> — the cable on each interface. The
            shape depends on the Nautobot version (detected automatically):
            before 3.2 each interface carries <HelpCode>cable</HelpCode> (ID,
            type, label, status, tags) and <HelpCode>connected_endpoint</HelpCode> (the far
            interface and its device); from 3.2 <HelpCode>cable</HelpCode> has
            ID, type, label, status, tags and the interfaces at both ends. Not part of{" "}
            <HelpCode>interfaces</HelpCode>: select it separately; both land
            under <HelpCode>nautobot.interfaces</HelpCode>. Tick{" "}
            <HelpCode>Normalize cables</HelpCode> to get the same shape on every
            version: <HelpCode>cable.interfaces</HelpCode> (both ends) and{" "}
            <HelpCode>cable.far_end</HelpCode> (the interface at the other end,
            empty if there is none or several) are added; existing fields stay. For
            a cable that goes through a patch panel or circuit, before 3.2 the
            far end is where the path ends, from 3.2 only what the cable touches
            (so it can be empty).
          </li>
        </ul>

        <HelpExample>
          list_of_attributes:
          <br />
          {"  "}- interfaces
          <br />
          {"  "}- custom_fields
          <br />
          {"  "}- tags
        </HelpExample>

        <HelpWarning title="Select only what you need">
          <p>
            Each group adds API calls per device. For large inventories, limit
            groups to those downstream steps actually consume — e.g. skip{" "}
            <HelpCode>power_ports</HelpCode> if you only need custom fields for
            routing.
          </p>
        </HelpWarning>
      </HelpSection>

      <HelpSection title="Case-insensitive lookup">
        <p>
          When a device has no Nautobot ID yet, this step resolves one by
          name using an exact, case-sensitive match. Enable{" "}
          <span className="font-medium text-foreground">
            Use case-insensitive lookup
          </span>{" "}
          (<HelpCode>case_insensitive_lookup</HelpCode>) to match regardless of
          case instead.
        </p>
        <HelpExample>
          Nautobot device name: LAB
          <br />
          Workflow device name: lab
          <br />
          <span className="text-muted-foreground">
            → resolves only with case-insensitive lookup enabled
          </span>
        </HelpExample>
        <HelpWarning title="When to use this">
          <p>
            Some sources normalize device names — for example Batfish reports
            device names in lowercase. Enable this option when devices come
            from such a source and Nautobot holds a differently-cased name.
          </p>
        </HelpWarning>
      </HelpSection>

      <HelpSection title="Outcomes">
        <ul className="list-disc space-y-1 pl-4">
          <li>
            <span className="font-medium text-foreground">success</span> — Nautobot
            queries completed. Fetched attributes are on each device context.
            Devices not found in Nautobot may be marked failed per device.
          </li>
          <li>
            <span className="font-medium text-foreground">failure</span> — a
            device could not be enriched (not found in Nautobot, bad
            credentials, or an unexpected error). An empty{" "}
            <HelpCode>list_of_attributes</HelpCode> never causes a failure by
            itself.
          </li>
        </ul>
      </HelpSection>

      <HelpSection title="Typical setup">
        <ol className="list-decimal space-y-1.5 pl-4">
          <li>Configure a Nautobot source.</li>
          <li>
            Place after Get from Nautobot or another step that sets device
            identity from Nautobot.
          </li>
          <li>
            Edit Attributes and enable the groups your workflow needs (often{" "}
            <HelpCode>custom_fields</HelpCode> and{" "}
            <HelpCode>interfaces</HelpCode>).
          </li>
          <li>
            Chain Route on Attribute or Update Attribute to branch or write
            based on the enriched data.
          </li>
        </ol>
      </HelpSection>
    </div>
  );
}
