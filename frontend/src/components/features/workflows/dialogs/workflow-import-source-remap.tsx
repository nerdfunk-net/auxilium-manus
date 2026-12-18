"use client";

import type { useWorkflowImportRemap } from "../hooks/use-workflow-import-remap";
import {
  SOURCE_CONFIG_KEY_BY_TYPE,
  SOURCE_REMAP_TYPES,
} from "../utils/workflow-import";
import { SOURCE_REFERENCE_KINDS } from "../utils/workflow-reference-kinds";
import { WorkflowImportReferenceRemap } from "./workflow-import-reference-remap";

type Sources = ReturnType<typeof useWorkflowImportRemap>["sources"];

interface WorkflowImportSourceRemapProps {
  sources: Sources;
  /** "This workflow references" / "These workflows reference". */
  subject: string;
}

/** One section per source type the imported workflow(s) reference. A source that exists here is
 * preselected so the user sees it; a missing one must be replaced. */
export function WorkflowImportSourceRemap({ sources, subject }: WorkflowImportSourceRemapProps) {
  return (
    <>
      {SOURCE_REMAP_TYPES.map((type) => {
        const section = sources[type];
        if (section.requirements.length === 0) return null;
        const label =
          SOURCE_REFERENCE_KINDS.find((kind) => kind.configKey === SOURCE_CONFIG_KEY_BY_TYPE[type])
            ?.label ?? type;
        return (
          <WorkflowImportReferenceRemap
            key={type}
            title={`${label} mapping`}
            description={`${subject} a ${label}. One that exists here is preselected; choose a replacement for any that does not, or to point at a different one.`}
            requirements={section.requirements.map((r) => ({
              key: r.sourceId,
              label: r.sourceId,
              hint: r.exists ? undefined : "Not configured here.",
            }))}
            options={section.options}
            value={section.value}
            onChange={section.onChange}
            isLoading={section.isLoading}
            loadFailed={section.loadFailed}
            emptyMessage={`No ${label} configured. Add one in Settings → Sources first.`}
          />
        );
      })}
    </>
  );
}
