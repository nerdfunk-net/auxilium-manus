"use client";

import { HelpCode, HelpSection, HelpWarning } from "../shared/step-help";

export function AssignNautobotContactHelpPanel() {
  return (
    <div className="space-y-4">
      <HelpSection title="What it does">
        <p>
          Assigns contacts or teams that already exist in Nautobot to each
          device. It never creates or deletes a contact or a team. Pick the
          source with <HelpCode>nautobot_source_id</HelpCode>.
        </p>
      </HelpSection>
      <HelpSection title="assignments">
        <p>
          Each entry is one contact or team with a role and a status, for
          example contact <HelpCode>Jane Doe</HelpCode>, role{" "}
          <HelpCode>Billing</HelpCode>, status <HelpCode>Active</HelpCode>.
        </p>
      </HelpSection>
      <HelpSection title="mode">
        <p>
          <HelpCode>add</HelpCode> keeps what the device has and adds the
          missing entries. An entry already assigned with the same role is left
          as it is.
        </p>
        <p>
          <HelpCode>replace</HelpCode> leaves the device with exactly the
          configured entries. New ones are created before old ones are removed.
        </p>
        <HelpWarning title="Replace removes every other contact and team">
          <p>
            Setting only an administration contact also removes the billing one.
          </p>
        </HelpWarning>
      </HelpSection>
      <HelpSection title="dry_run">
        <p>
          Writes nothing and lists per device what would be added, removed or
          change status.
        </p>
      </HelpSection>
      <HelpSection title="After Add to Nautobot">
        <p>
          Connect this step to the <HelpCode>success</HelpCode> output. A dry
          run of Add to Nautobot creates no device, so this step would not find
          it.
        </p>
      </HelpSection>
    </div>
  );
}
