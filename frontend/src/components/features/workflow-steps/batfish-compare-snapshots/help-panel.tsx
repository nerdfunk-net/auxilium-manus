"use client";

import { HelpCode, HelpSection, HelpWarning } from "../shared/step-help";

/** Built-in Help tab content for Compare Batfish Snapshots. */
export function BatfishCompareSnapshotsHelpPanel() {
  return (
    <div className="space-y-6">
      <HelpSection title="What this step does">
        <p>
          Compares the snapshot of an upstream Init Batfish Snapshot step with the previous
          snapshot of the same network, or with its baseline. To check both, use two of these
          steps.
        </p>
        <p>
          It takes <HelpCode>diff</HelpCode> or <HelpCode>no_diff</HelpCode> for the whole run.
          Every device gets an attribute bag named by <HelpCode>output_key</HelpCode> with{" "}
          <HelpCode>changed</HelpCode>, <HelpCode>summary</HelpCode>,{" "}
          <HelpCode>snapshot</HelpCode> and <HelpCode>reference</HelpCode>. A changed node the run
          has no device for is added.
        </p>
      </HelpSection>
      <HelpSection title="Reference">
        <HelpWarning title="The step fails without a reference">
          <p>
            The first run of a network has no previous snapshot. A{" "}
            <HelpCode>baseline</HelpCode> must be set under Settings, Sources, Batfish, Manage.
          </p>
        </HelpWarning>
      </HelpSection>
      <HelpSection title="Network from a run parameter">
        <p>
          Without an Init step, set a source and a network under &quot;Query a network
          directly&quot;. Choose <HelpCode>Run parameter</HelpCode> for the network to enter its
          name per run or per schedule. With an Init step, set the run parameter there: this step
          compares the network that step used.
        </p>
      </HelpSection>
      <HelpSection title="What is not compared">
        <p>
          Batfish compares its model of the network, not the configuration text. A change to a
          line Batfish does not model, for example an SNMP community, is not reported.
        </p>
      </HelpSection>
    </div>
  );
}
