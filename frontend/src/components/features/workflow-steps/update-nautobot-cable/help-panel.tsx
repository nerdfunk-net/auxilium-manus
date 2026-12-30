"use client";

import { HelpCode, HelpExample, HelpSection, HelpWarning } from "../shared/step-help";

/** Built-in Help tab content for Update Cable. */
export function UpdateNautobotCableHelpPanel() {
  return (
    <div className="space-y-6">
      <HelpSection title="What this step does">
        <p>
          Creates the cables in Nautobot that the devices report through CDP. Run{" "}
          <HelpCode>show cdp neighbors detail</HelpCode> with TextFSM parsing first. Both devices
          and both interfaces must already exist in Nautobot; the step never creates them. A missing
          interface fails the device. Use the <HelpCode>detail</HelpCode> command: the short one
          can split the port name wrongly.
        </p>
      </HelpSection>

      <HelpSection title="How neighbors are matched">
        <p>
          By the full CDP name, or by the management address being a primary IP in Nautobot. A
          match of the short name alone needs that address to agree.
        </p>
      </HelpSection>

      <HelpSection title="neighbors_path">
        <p>Where the parsed neighbor list is on the device.</p>
        <HelpExample>{"parsed.<step>.<command>.parsed"}</HelpExample>
      </HelpSection>

      <HelpSection title="mode">
        <p>
          <HelpCode>add_only</HelpCode> creates missing cables. <HelpCode>replace</HelpCode> first
          removes the cable on a reported port. <HelpCode>sync</HelpCode> also removes cables that
          no device of the run reports. A cable that is already correct is never touched.{" "}
          <HelpCode>sync</HelpCode> cannot run in a fan-out branch; put a Fan In step before it.
        </p>
      </HelpSection>

      <HelpSection title="sync_scope">
        <p>
          <HelpCode>run_devices</HelpCode> deletes an unreported cable only when the devices at
          both ends are in this run. <HelpCode>all_cables</HelpCode> deletes every unreported cable
          of a device, also to servers or access points that do not speak CDP.
        </p>
      </HelpSection>

      <HelpSection title="dry_run">
        <p>
          On by default: nothing is written and each device gets a preview. Check it, then switch
          it off.
        </p>
      </HelpSection>

      <HelpWarning title="Sync removes what CDP does not see">
        <p>
          A link that is down is not reported, so its cable is deleted. A device whose neighbor
          list is missing, empty or names an interface Nautobot does not have loses nothing.
          Only plain cables between two interfaces are ever deleted, never a breakout cable. Deleting a cable also removes its
          label and color.
        </p>
      </HelpWarning>
    </div>
  );
}
