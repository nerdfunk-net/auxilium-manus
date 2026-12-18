"use client";

import { useCallback, useMemo, useState } from "react";

import { useCredentialsQuery } from "@/components/features/settings/credentials/hooks/use-credentials-query";
import type { Credential } from "@/components/features/settings/credentials/types";
import { useNautobotSources } from "@/components/features/templates/hooks/use-nautobot-sources";
import { useBatfishSourcesQuery } from "@/hooks/queries/use-batfish-sources-query";
import { useTemplatesQuery } from "@/components/features/templates/hooks/use-templates-query";
import { useGitRepositoriesQuery } from "@/hooks/queries/use-git-repositories-query";
import { useAciSourcesQuery } from "@/hooks/queries/use-aci-sources-query";
import { useAgentSourcesQuery } from "@/hooks/queries/use-agent-sources-query";
import { useCatalystCenterSourcesQuery } from "@/hooks/queries/use-catalyst-center-sources-query";
import { useISESourcesQuery } from "@/hooks/queries/use-ise-sources-query";
import { useSavedInventoriesQuery } from "@/hooks/queries/use-saved-inventories-query";
import { useSecretManagerConnectionsQuery } from "@/hooks/queries/use-secret-manager-connections-query";
import { useWorkflowsQuery } from "@/hooks/queries/use-workflows-query";
import { useMattermostSourcesQuery } from "@/hooks/queries/use-mattermost-sources-query";
import { usePyATSSourcesQuery } from "@/hooks/queries/use-pyats-sources-query";
import { useTtpSourcesQuery } from "@/hooks/queries/use-ttp-sources-query";
import { useAuthStore } from "@/lib/auth-store";

import type {
  WorkflowExportCredentialRef,
  WorkflowExportGitRepositoryRef,
} from "../types/workflow-export";
import {
  collectCredentialReferencesFromCanvas,
  collectSourceIdsFromCanvas,
} from "../utils/workflow-export";
import {
  buildCredentialRemapRequirements,
  buildDatabaseIdRemapRequirements,
  buildSourceRemapRequirements,
  SOURCE_CONFIG_KEY_BY_TYPE,
  SOURCE_REMAP_TYPES,
  type SourceRemapType,
  type CredentialRemapRequirement,
  type DatabaseIdRemapRequirement,
  type ReferenceTarget,
  type SourceRemapRequirement,
} from "../utils/workflow-import";
import { batchTargets } from "../utils/workflow-import-batch";
import {
  DATABASE_ID_REFERENCE_KINDS,
  type ReferenceKind,
} from "../utils/workflow-reference-kinds";
import type { WorkflowImportReferenceOption } from "../dialogs/workflow-import-reference-remap";

export interface SourceRemapSection {
  requirements: SourceRemapRequirement[];
  options: WorkflowImportReferenceOption[];
  value: Record<string, string>;
  onChange: (oldSourceId: string, newSourceId: string) => void;
  isLoading: boolean;
  /** The list of available sources could not be fetched (for example a 403). */
  loadFailed: boolean;
}

/** Select value meaning "set this reference to nothing; I will choose it later". */
export const LEAVE_EMPTY = "__leave_empty__"; // same value as LEAVE_EMPTY_VALUE in the dialog component

/** Database-id kinds the user confirms in the import dialogs. */
const DATABASE_ID_REMAP_KEYS = [
  "workflow_id",
  "deploy_workflow_id",
  "inventory_id",
  "connection_id",
  "git_repository_id",
  "template_id",
] as const;
export type DatabaseIdRemapKey = (typeof DATABASE_ID_REMAP_KEYS)[number];

export interface DatabaseIdRemapSection {
  kind: ReferenceKind;
  requirements: DatabaseIdRemapRequirement[];
  options: WorkflowImportReferenceOption[];
  /** Effective choice per old id: the user's pick, else the name-match suggestion. */
  value: Record<string, string>;
  onChange: (oldId: string, newValue: string) => void;
  isLoading: boolean;
  loadFailed: boolean;
}

interface UseWorkflowImportRemapArgs {
  /** Name and category of the git repositories the export refers to (matched by name). */
  gitRepositoryRefs?: readonly WorkflowExportGitRepositoryRef[];
  /** Per file (same order as `canvasNodesList`): ids of the templates it carries. A file's own
   * embedded templates are created or matched by name; a template id it only references is asked. */
  exportedTemplateIdsList?: readonly (readonly number[])[];
  /** Names of the workflows imported together (gallery): offered as targets for workflow references. */
  batchWorkflowNames?: readonly string[];
  canvasNodesList: Record<string, unknown>[][];
  credentialReferencesList: WorkflowExportCredentialRef[][];
  enabled: boolean;
}

const EMPTY_ARRAY: never[] = [];

const SOURCE_TYPES = SOURCE_REMAP_TYPES;

const WORKFLOW_KEYS: ReadonlySet<string> = new Set(["workflow_id", "deploy_workflow_id"]);

function emptyDatabaseIdChoices(): Record<DatabaseIdRemapKey, Record<string, string>> {
  return Object.fromEntries(DATABASE_ID_REMAP_KEYS.map((key) => [key, {}])) as Record<
    DatabaseIdRemapKey,
    Record<string, string>
  >;
}

function emptySourceChoices(): Record<SourceRemapType, Record<string, string>> {
  return Object.fromEntries(SOURCE_TYPES.map((type) => [type, {}])) as Record<
    SourceRemapType,
    Record<string, string>
  >;
}

/**
 * Shared remap state (credentials, git repositories, and the four
 * nautobot/mattermost/batfish/pyats source types) for the manual
 * WorkflowImportDialog and the multi-file WorkflowGalleryDialog. Both render
 * the same WorkflowImportCredentialRemap / WorkflowImportReferenceRemap
 * components off this hook's output.
 */
export function useWorkflowImportRemap({
  canvasNodesList,
  credentialReferencesList,
  enabled,
  batchWorkflowNames = EMPTY_ARRAY,
  gitRepositoryRefs = EMPTY_ARRAY,
  exportedTemplateIdsList = EMPTY_ARRAY,
}: UseWorkflowImportRemapArgs) {
  const currentUsername = useAuthStore((state) => state.user?.username ?? "");

  const {
    data: credentialsData,
    isLoading: credentialsLoading,
    isError: credentialsFailed,
  } = useCredentialsQuery({ enabled });
  const {
    sources: nautobotSources,
    isLoading: nautobotLoading,
    isError: nautobotFailed,
  } = useNautobotSources({ enabled });
  const {
    data: mattermostData,
    isLoading: mattermostLoading,
    isError: mattermostFailed,
  } = useMattermostSourcesQuery({ enabled });
  const {
    data: batfishData,
    isLoading: batfishLoading,
    isError: batfishFailed,
  } = useBatfishSourcesQuery({ enabled });
  const {
    data: pyatsData,
    isLoading: pyatsLoading,
    isError: pyatsFailed,
  } = usePyATSSourcesQuery({ enabled });
  const {
    data: ttpData,
    isLoading: ttpLoading,
    isError: ttpFailed,
  } = useTtpSourcesQuery({ enabled });

  const visibleCredentials = useMemo(
    () => credentialsData?.credentials ?? EMPTY_ARRAY,
    [credentialsData?.credentials],
  );
  const combinedCanvasNodes = useMemo(
    () => canvasNodesList.flat(),
    [canvasNodesList],
  );
  const combinedCredentialRefs = useMemo(
    () => credentialReferencesList.flat(),
    [credentialReferencesList],
  );

  // Database ids (workflow, saved inventory, Secret Manager connection) are asked for every time:
  // the same number can be another object on this system. Lists are fetched only for kinds the
  // imported workflows actually use.
  const databaseIdKinds: Record<DatabaseIdRemapKey, ReferenceKind> = useMemo(
    () =>
      Object.fromEntries(
        DATABASE_ID_REMAP_KEYS.map((key) => [
          key,
          DATABASE_ID_REFERENCE_KINDS.find((kind) => kind.configKey === key) as ReferenceKind,
        ]),
      ) as Record<DatabaseIdRemapKey, ReferenceKind>,
    [],
  );
  // The git repositories the export carries: name (matched against ours) and category.
  const gitRefsById = useMemo(
    () => new Map(gitRepositoryRefs.map((ref) => [ref.id, ref] as const)),
    [gitRepositoryRefs],
  );
  const gitNamesById = useMemo(
    () => new Map(gitRepositoryRefs.map((ref) => [ref.id, ref.name] as const)),
    [gitRepositoryRefs],
  );
  // The requirements of one kind. A template a file embeds is created or matched by name when that
  // file is saved, so a template id is asked only where a file references it without embedding it.
  const requirementsOf = useCallback(
    (kind: ReferenceKind, targets: ReferenceTarget[]) => {
      if (kind.configKey === "template_id") {
        const byId = new Map<number, DatabaseIdRemapRequirement>();
        canvasNodesList.forEach((nodes, index) => {
          const embedded = new Set(exportedTemplateIdsList[index] ?? []);
          for (const requirement of buildDatabaseIdRemapRequirements(nodes, kind, targets)) {
            if (!embedded.has(requirement.id) && !byId.has(requirement.id)) {
              byId.set(requirement.id, requirement);
            }
          }
        });
        return [...byId.values()].sort((a, b) => a.id - b.id);
      }
      const found = buildDatabaseIdRemapRequirements(
        combinedCanvasNodes,
        kind,
        targets,
        kind.configKey === "git_repository_id" ? gitNamesById : undefined,
      );
      if (kind.configKey !== "git_repository_id") return found;
      // A repository of the same name in another category is a different repository.
      return found.map((requirement) => {
        const category = gitRefsById.get(requirement.id)?.category;
        const suggested = targets.find((target) => target.id === requirement.suggestedId);
        return category && suggested?.category && suggested.category !== category
          ? { ...requirement, suggestedId: null }
          : requirement;
      });
    },
    [canvasNodesList, exportedTemplateIdsList, combinedCanvasNodes, gitNamesById, gitRefsById],
  );
  const referencedDatabaseKeys = useMemo(
    () =>
      new Set<DatabaseIdRemapKey>(
        Object.values(databaseIdKinds)
          .filter((kind) => requirementsOf(kind, []).length > 0)
          .map((kind) => kind.configKey as DatabaseIdRemapKey),
      ),
    [databaseIdKinds, requirementsOf],
  );
  const {
    data: gitReposData,
    isLoading: gitReposLoading,
    isError: gitReposFailed,
  } = useGitRepositoriesQuery({
    activeOnly: true,
    enabled: enabled && referencedDatabaseKeys.has("git_repository_id"),
  });
  const {
    data: templatesData,
    isLoading: templatesLoading,
    isError: templatesFailed,
  } = useTemplatesQuery({ enabled: enabled && referencedDatabaseKeys.has("template_id") });
  const {
    data: workflowsData,
    isLoading: workflowsLoading,
    isError: workflowsFailed,
  } = useWorkflowsQuery({
    enabled:
      enabled &&
      (referencedDatabaseKeys.has("workflow_id") || referencedDatabaseKeys.has("deploy_workflow_id")),
  });
  const {
    data: inventoriesData,
    isLoading: inventoriesLoading,
    isError: inventoriesFailed,
  } = useSavedInventoriesQuery({ enabled: enabled && referencedDatabaseKeys.has("inventory_id") });
  const {
    data: connectionsData,
    isLoading: connectionsLoading,
    isError: connectionsFailed,
  } = useSecretManagerConnectionsQuery({
    activeOnly: true,
    enabled: enabled && referencedDatabaseKeys.has("connection_id"),
  });

  // The four newer source types are fetched only when a workflow references them.
  const referencesSourceType = (type: SourceRemapType) =>
    collectSourceIdsFromCanvas(combinedCanvasNodes, SOURCE_CONFIG_KEY_BY_TYPE[type]).length > 0;
  const {
    data: aciData,
    isLoading: aciLoading,
    isError: aciFailed,
  } = useAciSourcesQuery({ enabled: enabled && referencesSourceType("aci") });
  const {
    data: iseData,
    isLoading: iseLoading,
    isError: iseFailed,
  } = useISESourcesQuery({ enabled: enabled && referencesSourceType("ise") });
  const {
    data: agentData,
    isLoading: agentLoading,
    isError: agentFailed,
  } = useAgentSourcesQuery({ enabled: enabled && referencesSourceType("agent") });
  const {
    data: catalystData,
    isLoading: catalystLoading,
    isError: catalystFailed,
  } = useCatalystCenterSourcesQuery({
    enabled: enabled && referencesSourceType("catalyst_center"),
  });

  const databaseIdTargets: Record<DatabaseIdRemapKey, ReferenceTarget[]> = useMemo(
    () => {
      const workflows = (workflowsData?.workflows ?? EMPTY_ARRAY).map((w) => ({
        id: w.id,
        name: w.name,
      }));
      return {
        workflow_id: workflows,
        deploy_workflow_id: workflows,
        inventory_id: (inventoriesData ?? EMPTY_ARRAY).map((i) => ({ id: i.id, name: i.name })),
        connection_id: (connectionsData?.connections ?? EMPTY_ARRAY).map((c) => ({
          id: c.id,
          name: c.name,
        })),
        git_repository_id: (gitReposData?.repositories ?? EMPTY_ARRAY).map((r) => ({
          id: r.id,
          name: r.name,
          category: r.category,
        })),
        template_id: (templatesData?.templates ?? EMPTY_ARRAY).map((t) => ({
          id: t.id,
          name: t.name,
        })),
      };
    },
    [workflowsData, inventoriesData, connectionsData, gitReposData, templatesData],
  );
  // The files of a gallery batch, as virtual targets of workflow references (see workflow-import-batch.ts).
  const batchTargetList = useMemo(() => batchTargets(batchWorkflowNames), [batchWorkflowNames]);
  const databaseIdLoading: Record<DatabaseIdRemapKey, boolean> = useMemo(
    () => ({
      workflow_id: workflowsLoading,
      deploy_workflow_id: workflowsLoading,
      inventory_id: inventoriesLoading,
      connection_id: connectionsLoading,
      git_repository_id: gitReposLoading,
      template_id: templatesLoading,
    }),
    [workflowsLoading, inventoriesLoading, connectionsLoading, gitReposLoading, templatesLoading],
  );
  const databaseIdFailed: Record<DatabaseIdRemapKey, boolean> = useMemo(
    () => ({
      workflow_id: workflowsFailed,
      deploy_workflow_id: workflowsFailed,
      inventory_id: inventoriesFailed,
      connection_id: connectionsFailed,
      git_repository_id: gitReposFailed,
      template_id: templatesFailed,
    }),
    [workflowsFailed, inventoriesFailed, connectionsFailed, gitReposFailed, templatesFailed],
  );
  const [databaseIdChoices, setDatabaseIdChoices] = useState<
    Record<DatabaseIdRemapKey, Record<string, string>>
  >(emptyDatabaseIdChoices);

  const onDatabaseIdChange = useCallback(
    (key: DatabaseIdRemapKey) => (oldId: string, newValue: string) => {
      setDatabaseIdChoices((previous) => ({
        ...previous,
        [key]: { ...previous[key], [oldId]: newValue },
      }));
    },
    [],
  );

  const databaseIds: Record<DatabaseIdRemapKey, DatabaseIdRemapSection> = useMemo(() => {
    const build = (kind: ReferenceKind): DatabaseIdRemapSection => {
      const key = kind.configKey as DatabaseIdRemapKey;
      const real = databaseIdTargets[key];
      const batch = WORKFLOW_KEYS.has(key) ? batchTargetList : EMPTY_ARRAY;
      const requirements =
        !enabled || databaseIdLoading[key]
          ? EMPTY_ARRAY
          : requirementsOf(kind, real).map((requirement) => {
              // A workflow of the same name that already exists wins over one imported together.
              if (requirement.suggestedId !== null || batch.length === 0) return requirement;
              const [fromBatch] = buildDatabaseIdRemapRequirements(
                [{ data: { pluginConfig: { [kind.configKey]: requirement.id, [kind.nameKey as string]: requirement.name } } }],
                kind,
                batch,
              );
              return { ...requirement, suggestedId: fromBatch.suggestedId };
            });
      // A stored choice counts only while it is still offered (a gallery batch can change under it);
      // anything else falls back to the suggestion, so a stale id never passes as an answer.
      const offered = new Set([LEAVE_EMPTY, ...real.map((t) => String(t.id)), ...batch.map((t) => String(t.id))]);
      const value: Record<string, string> = {};
      for (const requirement of requirements) {
        const stored = databaseIdChoices[key][String(requirement.id)]?.trim();
        const chosen = stored && offered.has(stored) ? stored : "";
        value[String(requirement.id)] =
          chosen || (requirement.suggestedId === null ? "" : String(requirement.suggestedId));
      }
      return {
        kind,
        requirements,
        options: [
          ...real.map((t) => ({ value: String(t.id), label: `${t.name} (#${t.id})` })),
          ...batch.map((t) => ({ value: String(t.id), label: `${t.name} (imported together)` })),
        ],
        value,
        onChange: onDatabaseIdChange(key),
        isLoading: databaseIdLoading[key],
        loadFailed: databaseIdFailed[key],
      };
    };
    return Object.fromEntries(
      DATABASE_ID_REMAP_KEYS.map((key) => [key, build(databaseIdKinds[key])]),
    ) as Record<DatabaseIdRemapKey, DatabaseIdRemapSection>;
  }, [
    enabled,
    databaseIdKinds,
    requirementsOf,
    databaseIdTargets,
    batchTargetList,
    databaseIdChoices,
    databaseIdLoading,
    databaseIdFailed,
    onDatabaseIdChange,
  ]);

  const [credentialRemap, setCredentialRemap] = useState<Record<string, string>>({});
  const [sourceRemapValues, setSourceRemapValues] = useState<
    Record<SourceRemapType, Record<string, string>>
  >(emptySourceChoices);

  const resetRemapState = useCallback(() => {
    setCredentialRemap({});
    setSourceRemapValues(emptySourceChoices());
    setDatabaseIdChoices(emptyDatabaseIdChoices());
  }, []);

  const onCredentialRemapChange = useCallback((oldName: string, newName: string) => {
    setCredentialRemap((previous) => ({ ...previous, [oldName]: newName }));
  }, []);

  const makeSourceRemapChangeHandler = useCallback(
    (sourceType: SourceRemapType) => (oldSourceId: string, newSourceId: string) => {
      setSourceRemapValues((previous) => ({
        ...previous,
        [sourceType]: { ...previous[sourceType], [oldSourceId]: newSourceId },
      }));
    },
    [],
  );

  const credentialRequirements: CredentialRemapRequirement[] = useMemo(() => {
    if (!enabled || credentialsLoading) return EMPTY_ARRAY;
    return buildCredentialRemapRequirements(
      combinedCredentialRefs,
      combinedCanvasNodes,
      visibleCredentials,
      currentUsername,
    );
  }, [
    enabled,
    credentialsLoading,
    combinedCredentialRefs,
    combinedCanvasNodes,
    visibleCredentials,
    currentUsername,
  ]);

  // A credential that exists here is preselected; a user choice replaces it.
  const credentialValue: Record<string, string> = useMemo(() => {
    const value: Record<string, string> = {};
    for (const requirement of credentialRequirements) {
      const chosen = credentialRemap[requirement.name]?.trim();
      value[requirement.name] = chosen || (requirement.exists ? requirement.name : "");
    }
    return value;
  }, [credentialRequirements, credentialRemap]);

  const sourceAvailableIds: Record<SourceRemapType, string[]> = useMemo(
    () => ({
      nautobot: nautobotSources.map((source) => source.sourceId),
      mattermost: (mattermostData?.sources ?? EMPTY_ARRAY).map((s) => s.source_id),
      batfish: (batfishData?.sources ?? EMPTY_ARRAY).map((s) => s.source_id),
      pyats: (pyatsData?.sources ?? EMPTY_ARRAY).map((s) => s.source_id),
      ttp: (ttpData?.sources ?? EMPTY_ARRAY).map((s) => s.source_id),
      aci: (aciData?.sources ?? EMPTY_ARRAY).map((s) => s.source_id),
      ise: (iseData?.sources ?? EMPTY_ARRAY).map((s) => s.source_id),
      agent: (agentData?.sources ?? EMPTY_ARRAY).map((s) => s.source_id),
      catalyst_center: (catalystData?.sources ?? EMPTY_ARRAY).map((s) => s.source_id),
    }),
    [nautobotSources, mattermostData, batfishData, pyatsData, ttpData, aciData, iseData, agentData, catalystData],
  );

  const sourceLoading: Record<SourceRemapType, boolean> = useMemo(
    () => ({
      nautobot: nautobotLoading,
      mattermost: mattermostLoading,
      batfish: batfishLoading,
      pyats: pyatsLoading,
      ttp: ttpLoading,
      aci: aciLoading,
      ise: iseLoading,
      agent: agentLoading,
      catalyst_center: catalystLoading,
    }),
    [
      nautobotLoading,
      mattermostLoading,
      batfishLoading,
      pyatsLoading,
      ttpLoading,
      aciLoading,
      iseLoading,
      agentLoading,
      catalystLoading,
    ],
  );

  const sourceFailed: Record<SourceRemapType, boolean> = useMemo(
    () => ({
      nautobot: nautobotFailed === true,
      mattermost: mattermostFailed,
      batfish: batfishFailed,
      pyats: pyatsFailed,
      ttp: ttpFailed,
      aci: aciFailed,
      ise: iseFailed,
      agent: agentFailed,
      catalyst_center: catalystFailed,
    }),
    [
      nautobotFailed,
      mattermostFailed,
      batfishFailed,
      pyatsFailed,
      ttpFailed,
      aciFailed,
      iseFailed,
      agentFailed,
      catalystFailed,
    ],
  );

  const sourceSections: Record<SourceRemapType, SourceRemapSection> = useMemo(() => {
    const build = (sourceType: SourceRemapType): SourceRemapSection => {
      const configKey = SOURCE_CONFIG_KEY_BY_TYPE[sourceType];
      const requirements =
        !enabled || sourceLoading[sourceType]
          ? EMPTY_ARRAY
          : buildSourceRemapRequirements(
              combinedCanvasNodes,
              configKey,
              sourceAvailableIds[sourceType],
            );
      // A source that exists on the target is preselected; a user choice replaces it.
      const value: Record<string, string> = {};
      for (const requirement of requirements) {
        const chosen = sourceRemapValues[sourceType][requirement.sourceId]?.trim();
        value[requirement.sourceId] = chosen || (requirement.exists ? requirement.sourceId : "");
      }
      return {
        requirements,
        options: sourceAvailableIds[sourceType].map((id) => ({ value: id, label: id })),
        value,
        onChange: makeSourceRemapChangeHandler(sourceType),
        isLoading: sourceLoading[sourceType],
        loadFailed: sourceFailed[sourceType],
      };
    };
    return Object.fromEntries(SOURCE_TYPES.map((type) => [type, build(type)])) as Record<
      SourceRemapType,
      SourceRemapSection
    >;
  }, [
    enabled,
    sourceLoading,
    sourceFailed,
    combinedCanvasNodes,
    sourceAvailableIds,
    sourceRemapValues,
    makeSourceRemapChangeHandler,
  ]);

  const isLoading =
    credentialsLoading ||
    nautobotLoading ||
    mattermostLoading ||
    batfishLoading ||
    pyatsLoading ||
    ttpLoading ||
    aciLoading ||
    iseLoading ||
    agentLoading ||
    catalystLoading ||
    workflowsLoading ||
    inventoriesLoading ||
    connectionsLoading ||
    gitReposLoading ||
    templatesLoading;

  const hasAnyRequirements =
    credentialRequirements.length > 0 ||
    DATABASE_ID_REMAP_KEYS.some((key) => databaseIds[key].requirements.length > 0) ||
    SOURCE_TYPES.some((type) => sourceSections[type].requirements.length > 0);

  const allSelected = useMemo(() => {
    const credentialsOk = credentialRequirements.every((requirement) =>
      Boolean(credentialValue[requirement.name]),
    );
    const sourcesOk = SOURCE_TYPES.every((type) =>
      sourceSections[type].requirements.every((requirement) =>
        Boolean(sourceSections[type].value[requirement.sourceId]?.trim()),
      ),
    );
    const databaseIdsOk = DATABASE_ID_REMAP_KEYS.every((key) =>
      databaseIds[key].requirements.every((requirement) =>
        Boolean(databaseIds[key].value[String(requirement.id)]),
      ),
    );
    return credentialsOk && sourcesOk && databaseIdsOk;
  }, [
    databaseIds,
    credentialRequirements,
    credentialValue,
    sourceSections,
  ]);

  // The requirements of a lookup are unknown until its list has loaded, and `hasAnyRequirements`
  // stays false meanwhile. Import must wait for every lookup this workflow actually needs, or a
  // click during loading would skip the mapping. Lookups for references the workflow does not
  // contain are not waited for.
  const isCheckingReferences = useMemo(() => {
    if (!enabled) return false;
    const referencesCredentials =
      collectCredentialReferencesFromCanvas(combinedCanvasNodes).length > 0;
    const referencesSource = (type: SourceRemapType) =>
      collectSourceIdsFromCanvas(combinedCanvasNodes, SOURCE_CONFIG_KEY_BY_TYPE[type]).length > 0;
    return (
      (referencesCredentials && credentialsLoading) ||
      DATABASE_ID_REMAP_KEYS.some(
        (key) => referencedDatabaseKeys.has(key) && databaseIdLoading[key],
      ) ||
      SOURCE_TYPES.some((type) => referencesSource(type) && sourceLoading[type])
    );
  }, [
    enabled,
    combinedCanvasNodes,
    credentialsLoading,
    sourceLoading,
    referencedDatabaseKeys,
    databaseIdLoading,
  ]);

  /** True when the import may go ahead: nothing is still being checked and every reference that
   * needs a replacement has one. Use this, not `hasAnyRequirements`, to enable the Import button. */
  const canProceed = !isCheckingReferences && (!hasAnyRequirements || allSelected);

  const buildRemapArgs = useCallback(() => {
    const credentialMap = new Map<string, string>();
    for (const requirement of credentialRequirements) {
      const selected = credentialValue[requirement.name];
      if (selected) credentialMap.set(requirement.name, selected);
    }

    const sourceMaps = {} as Record<SourceRemapType, Map<string, string>>;
    for (const type of SOURCE_TYPES) {
      const map = new Map<string, string>();
      for (const requirement of sourceSections[type].requirements) {
        const selected = sourceSections[type].value[requirement.sourceId]?.trim();
        if (selected) map.set(requirement.sourceId, selected);
      }
      sourceMaps[type] = map;
    }

    const databaseIdRemaps = {} as Record<DatabaseIdRemapKey, Map<number, ReferenceTarget | null>>;
    for (const key of DATABASE_ID_REMAP_KEYS) {
      const map = new Map<number, ReferenceTarget | null>();
      for (const requirement of databaseIds[key].requirements) {
        const selected = databaseIds[key].value[String(requirement.id)];
        const target =
          !selected || selected === LEAVE_EMPTY
            ? undefined
            : [...databaseIdTargets[key], ...(WORKFLOW_KEYS.has(key) ? batchTargetList : [])].find(
                (t) => String(t.id) === selected,
              );
        // Unanswered or unresolvable: never keep the id of the file, which is a counter of another system.
        map.set(requirement.id, target ? { id: target.id, name: target.name } : null);
      }
      databaseIdRemaps[key] = map;
    }

    return {
      credentialRemap: credentialMap,
      sourceRemaps: sourceMaps,
      databaseIdRemaps,
    };
  }, [
    databaseIds,
    databaseIdTargets,
    batchTargetList,
    credentialRequirements,
    credentialValue,
    sourceSections,
  ]);

  return {
    isLoading,
    hasAnyRequirements,
    allSelected,
    isCheckingReferences,
    canProceed,
    resetRemapState,
    buildRemapArgs,
    credential: {
      requirements: credentialRequirements,
      credentials: visibleCredentials,
      value: credentialValue,
      onChange: onCredentialRemapChange,
      isLoading: credentialsLoading,
      loadFailed: credentialsFailed,
    },
    sources: sourceSections,
    databaseIds,
  } as const;
}

export type { Credential };
