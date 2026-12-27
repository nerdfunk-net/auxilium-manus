"use client";

import {
  HelpCode,
  HelpExample,
  HelpSection,
  HelpWarning,
} from "../shared/step-help";

/**
 * Built-in Help tab content for Store in DB.
 * Covers every Configuration control with practical examples.
 */
export function StoreInDbHelpPanel() {
  return (
    <div className="space-y-6">
      <HelpSection title="What this step does">
        <p>
          Persists device data to the application database, keyed by device name and
          a storage key you choose (table <HelpCode>device_data_records</HelpCode>). Read
          it back into a device attribute with the Get from DB step.
        </p>
      </HelpSection>

      <HelpSection title="storage_key">
        <p>
          Name for this stored item, unique per device. Storing again under the same{" "}
          <HelpCode>storage_key</HelpCode> for the same device overwrites it; a
          different key leaves earlier stored data for that device untouched, so one
          device can hold several independent items (e.g. a backup and a site id).
        </p>
        <p>
          Every store moves the item&apos;s &quot;last stored&quot; time, even when the
          value is identical to the one already there. A step that reads the age of an
          item (Get Age of Backup with a marker) therefore sees when it was last stored,
          not when its value last changed.
        </p>
        <HelpExample>
          storage_key: site_backup
          <br />
          content_source: device_data
        </HelpExample>
      </HelpSection>

      <HelpSection title="description">
        <p>
          Optional, at most 500 characters. Say what the value means and which values
          occur. Ask the Net uses it to pick the storage key for a question. It is saved
          with each record, so records written before show it after the next run.
        </p>
        <p>
          Ask the Net shows only short single values: use{" "}
          <HelpCode>single_attribute</HelpCode> for data you want to ask about. Documents,
          lists, long or multi-line text and anything that looks like a secret (or an
          address, unless you share addresses) are not shown; the same check applies to
          the description. Storage keys named like a secret (for example{" "}
          <HelpCode>password</HelpCode> or <HelpCode>tacacs_key</HelpCode>) are never
          listed. Records stored before this check existed are shown after the next run.
        </p>
        <HelpExample>
          storage_key: checkmk
          <br />
          description: CheckMK sync state of the device: in_sync or different
        </HelpExample>
      </HelpSection>

      <HelpSection title="content_source">
        <p>
          What to store for each device. Stored as <HelpCode>content_source</HelpCode>.
        </p>
        <ul className="list-disc space-y-1.5 pl-4">
          <li>
            <HelpCode>device_data</HelpCode> — all attribute bags plus parsed output
            (everything the device has accumulated so far).
          </li>
          <li>
            <HelpCode>attribute_bags</HelpCode> — all namespaced attribute bags only
            (e.g. <HelpCode>nautobot</HelpCode>, <HelpCode>git</HelpCode>), not parsed
            command/template output.
          </li>
          <li>
            <HelpCode>single_attribute</HelpCode> — one resolved attribute path (pick{" "}
            <HelpCode>attribute_path</HelpCode>).
          </li>
          <li>
            <HelpCode>rendered_template</HelpCode> — output from an upstream Render
            Jinja Template step (pick <HelpCode>source_step</HelpCode> and optional{" "}
            <HelpCode>parsed_output_key</HelpCode>).
          </li>
        </ul>
      </HelpSection>

      <HelpSection title="attribute_path">
        <p>
          Shown when <HelpCode>content_source</HelpCode> is{" "}
          <HelpCode>single_attribute</HelpCode>. Dot path to the value to store — use{" "}
          <span className="font-medium text-foreground">Browse attributes</span> to
          pick a real path discovered from the workflow&apos;s most recent run.
        </p>
        <HelpExample>
          content_source: single_attribute
          <br />
          attribute_path: nautobot.role.name
        </HelpExample>
      </HelpSection>

      <HelpSection title="allow_secret_storage">
        <p>
          Off by default. Sealed secrets in the stored data
          (<HelpCode>device_data</HelpCode>, <HelpCode>attribute_bags</HelpCode>) are
          saved as <HelpCode>***REDACTED***</HelpCode>. With{" "}
          <HelpCode>single_attribute</HelpCode>, a path resolving to a secret-valued
          attribute (e.g. a device password or a TACACS+ key) fails that device, and a{" "}
          <HelpCode>rendered_template</HelpCode> is refused for a device that holds
          sealed secrets (the rendered text may embed them). Enabling this checkbox
          decrypts secrets and stores them as plain data.
        </p>
        <HelpExample>
          content_source: single_attribute
          <br />
          attribute_path: nautobot.config_context.credentials[level=15].password
          <br />
          allow_secret_storage: true
        </HelpExample>
      </HelpSection>

      <HelpSection title="source_step / parsed_output_key">
        <p>
          Shown when <HelpCode>content_source</HelpCode> is{" "}
          <HelpCode>rendered_template</HelpCode>. Select the upstream Render Jinja
          Template step that produced the content — stored as{" "}
          <HelpCode>source_step_node_id</HelpCode> (shown as{" "}
          <HelpCode>source_step</HelpCode>). If only one matching step exists it is
          selected automatically; use Advanced → enter node id manually when reusing
          an id from an older workflow.
        </p>
        <p>
          <HelpCode>parsed_output_key</HelpCode> is the render step&apos;s optional
          output key. Leave it empty to store every template the selected step
          produced, keyed by output key.
        </p>
        <HelpExample>
          content_source: rendered_template
          <br />
          source_step_node_id: render-jinja-template-1
          <br />
          parsed_output_key: device_config
        </HelpExample>
      </HelpSection>

      <HelpWarning title="Secret-valued attributes are refused by default">
        <p>
          If <HelpCode>attribute_path</HelpCode> resolves to a secret-valued attribute
          (e.g. <HelpCode>tacacs.shared_secret</HelpCode>), the step refuses to write
          it and fails that device — the database is not a protected secret store the
          way sealed in-run attribute bags are. Other content sources store sealed
          secrets as <HelpCode>***REDACTED***</HelpCode>. Enable{" "}
          <HelpCode>allow_secret_storage</HelpCode> only when you specifically intend
          to persist that secret in plain, queryable form for a later step to reuse.
        </p>
      </HelpWarning>

      <HelpSection title="Typical setup">
        <ol className="list-decimal space-y-1.5 pl-4">
          <li>Run an inventory step, and Get Nautobot Attributes if needed.</li>
          <li>
            Choose <HelpCode>content_source</HelpCode> and set{" "}
            <HelpCode>storage_key</HelpCode> to something you&apos;ll recognize when you
            query the database.
          </li>
          <li>
            Run the workflow once per device you want stored — rows are keyed by
            device name, so any device can be re-stored later without affecting
            others.
          </li>
        </ol>
      </HelpSection>
    </div>
  );
}
