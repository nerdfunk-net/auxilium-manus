"use client";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";

import type {
  ChildRunInputReference,
  NautobotIdReference,
} from "../utils/workflow-import-nautobot-ids";

interface WorkflowImportNautobotIdWarningProps {
  references: NautobotIdReference[];
  childRunInputs?: ChildRunInputReference[];
}

const NO_CHILD_INPUTS: ChildRunInputReference[] = [];

const FIELD_LABEL: Record<string, string> = {
  device_ids: "device ids",
  device_filter: "ids in the device filter",
};

/** Information only: these ids name objects of the Nautobot the workflow was written against. */
export function WorkflowImportNautobotIdWarning({
  references,
  childRunInputs = NO_CHILD_INPUTS,
}: WorkflowImportNautobotIdWarningProps) {
  if (references.length === 0 && childRunInputs.length === 0) return null;
  return (
    <>
      {references.length > 0 ? <NautobotIdAlert references={references} /> : null}
      {childRunInputs.length > 0 ? <ChildRunInputAlert references={childRunInputs} /> : null}
    </>
  );
}

function ChildRunInputAlert({ references }: { references: ChildRunInputReference[] }) {
  return (
    <Alert>
      <AlertTitle>Check the inputs passed to started workflows</AlertTitle>
      <AlertDescription>
        <p>
          These steps start another workflow with fixed inputs. An input that holds an inventory id or a
          credential name comes from the system the file was exported from, and the import cannot tell
          which inputs those are. Check each value after the import.
        </p>
        <ul className="mt-1 list-disc pl-5">
          {references.map((reference, index) => (
            <li key={`${reference.stepTitle}-${index}`}>
              {reference.stepTitle}: {reference.inputNames.join(", ")}
            </li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}

function NautobotIdAlert({ references }: { references: NautobotIdReference[] }) {
  return (
    <Alert>
      <AlertTitle>Check these Nautobot ids</AlertTitle>
      <AlertDescription>
        <p>
          These steps name Nautobot objects by id. The import cannot translate them: they must exist in
          the Nautobot of this system, or the step fails or targets something else.
        </p>
        <ul className="mt-1 list-disc pl-5">
          {references.map((reference, index) => (
            <li key={`${reference.stepTitle}-${reference.field}-${index}`}>
              {reference.stepTitle}: {FIELD_LABEL[reference.field] ?? reference.field}
              {reference.count > 1 ? ` (${reference.count})` : ""}
            </li>
          ))}
        </ul>
      </AlertDescription>
    </Alert>
  );
}
