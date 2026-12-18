"use client";

import type { useWorkflowImportRemap } from "../hooks/use-workflow-import-remap";
import { WorkflowImportReferenceRemap } from "./workflow-import-reference-remap";

type DatabaseIds = ReturnType<typeof useWorkflowImportRemap>["databaseIds"];

const DESCRIPTION: Record<keyof DatabaseIds, string> = {
  workflow_id:
    "Workflows are identified by a number that differs between systems. Confirm which workflow here each reference should start.",
  deploy_workflow_id:
    "The deploy workflow of a change request is chosen when the change is staged, so it must be set before the first run. Leave it empty only if you will pick it in the step afterwards.",
  git_repository_id:
    "Git repositories are identified by a number that differs between systems. Confirm which repository here each step should use; one with the same name is preselected.",
  template_id:
    "These templates are not part of the file and are identified by a number that differs between systems. Choose the template here each step should render.",
  inventory_id:
    "Saved inventories are identified by a number that differs between systems. Confirm which inventory here each step should use.",
  connection_id:
    "Secret Manager connections are identified by a number that differs between systems. Confirm which connection here each step should use.",
};

const EMPTY_MESSAGE: Record<keyof DatabaseIds, string> = {
  workflow_id: "No workflows exist here yet.",
  deploy_workflow_id: "No workflows exist here yet.",
  git_repository_id: "No git repositories configured. Add one in Settings → Git Repositories first.",
  template_id: "No templates exist here yet. Create one on the Templates page first.",
  inventory_id: "No saved inventories exist here yet. Create one on the Inventory page first.",
  connection_id: "No Secret Manager connections configured. Add one in Settings → Secret Manager first.",
};

/** The name alone when it is unique in the section: the id in the file belongs to another system and
 * says nothing to the user (a gallery file carries a placeholder). With no name, or when two
 * references share one, the id is what tells them apart. */
function requirementLabel(
  requirement: { id: number; name: string | null },
  all: readonly { id: number; name: string | null }[],
): string {
  if (!requirement.name) return `#${requirement.id} in the file`;
  const shared = all.filter((other) => other.name === requirement.name).length > 1;
  return shared ? `${requirement.name} (#${requirement.id} in the file)` : requirement.name;
}

interface WorkflowImportDatabaseIdRemapProps {
  databaseIds: DatabaseIds;
}

/** One confirmation section per kind of database id the imported workflow(s) use. */
export function WorkflowImportDatabaseIdRemap({ databaseIds }: WorkflowImportDatabaseIdRemapProps) {
  return (
    <>
      {(Object.keys(databaseIds) as (keyof DatabaseIds)[]).map((key) => {
        const section = databaseIds[key];
        if (section.requirements.length === 0) return null;
        return (
          <WorkflowImportReferenceRemap
            key={key}
            title={`${section.kind.label} mapping`}
            description={DESCRIPTION[key]}
            requirements={section.requirements.map((r) => ({
              key: String(r.id),
              label: requirementLabel(r, section.requirements),
              hint: r.suggestedId !== null ? "Matched by name; change it if that is wrong." : undefined,
            }))}
            options={section.options}
            value={section.value}
            onChange={section.onChange}
            isLoading={section.isLoading}
            loadFailed={section.loadFailed}
            emptyMessage={EMPTY_MESSAGE[key]}
            allowEmpty
          />
        );
      })}
    </>
  );
}
