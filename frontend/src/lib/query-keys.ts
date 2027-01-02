import type { ReportQuerySpec } from "@/components/features/reports/types/report-query";

export const queryKeys = {
  dashboard: {
    all: ["dashboard"] as const,
    layout: () => [...queryKeys.dashboard.all, "layout"] as const,
    schedules: () => [...queryKeys.dashboard.all, "schedules"] as const,
    recentRuns: (limit?: number) =>
      limit
        ? ([...queryKeys.dashboard.all, "recent-runs", limit] as const)
        : ([...queryKeys.dashboard.all, "recent-runs"] as const),
    notifications: (limit?: number) =>
      limit
        ? ([...queryKeys.dashboard.all, "notifications", limit] as const)
        : ([...queryKeys.dashboard.all, "notifications"] as const),
    scheduleCalendar: (start?: string, end?: string) =>
      start && end
        ? ([
            ...queryKeys.dashboard.all,
            "schedule-calendar",
            start,
            end,
          ] as const)
        : ([...queryKeys.dashboard.all, "schedule-calendar"] as const),
    runsStatusTimeseries: (granularity?: string, range?: string) =>
      granularity && range
        ? ([
            ...queryKeys.dashboard.all,
            "runs-status-timeseries",
            granularity,
            range,
          ] as const)
        : ([...queryKeys.dashboard.all, "runs-status-timeseries"] as const),
    runKpis: (range?: string) =>
      range
        ? ([...queryKeys.dashboard.all, "run-kpis", range] as const)
        : ([...queryKeys.dashboard.all, "run-kpis"] as const),
    runsTimeseries: (granularity?: string, range?: string) =>
      granularity && range
        ? ([
            ...queryKeys.dashboard.all,
            "runs-timeseries",
            granularity,
            range,
          ] as const)
        : ([...queryKeys.dashboard.all, "runs-timeseries"] as const),
    reportData: (query?: ReportQuerySpec) =>
      query
        ? ([...queryKeys.dashboard.all, "report-data", query] as const)
        : ([...queryKeys.dashboard.all, "report-data"] as const),
    deviceDataKeys: () =>
      [...queryKeys.dashboard.all, "device-data-keys"] as const,
    deviceDataPaths: (storageKey?: string) =>
      storageKey
        ? ([
            ...queryKeys.dashboard.all,
            "device-data-paths",
            storageKey,
          ] as const)
        : ([...queryKeys.dashboard.all, "device-data-paths"] as const),
    deviceData: (params?: {
      storageKey: string;
      mode: string;
      attributePath: string;
      matchValue: string;
      deviceName: string;
    }) =>
      params
        ? ([...queryKeys.dashboard.all, "device-data", params] as const)
        : ([...queryKeys.dashboard.all, "device-data"] as const),
  },
  statistics: {
    all: ["statistics"] as const,
    jobs: () => [...queryKeys.statistics.all, "jobs"] as const,
    pie: (workflowId: number, statistic: string) =>
      [...queryKeys.statistics.all, "pie", workflowId, statistic] as const,
  },
  workflowSteps: {
    all: ["workflow-steps"] as const,
    list: () => [...queryKeys.workflowSteps.all, "list"] as const,
  },
  workflows: {
    all: ["workflows"] as const,
    list: () => [...queryKeys.workflows.all, "list"] as const,
    detail: (id: number) => [...queryKeys.workflows.all, "detail", id] as const,
    backgroundTier: (id: number) =>
      [...queryKeys.workflows.all, "background-tier", id] as const,
    // Deliberately distinct from `detail` — the canvas's one-shot rehydration
    // query shares that key at staleTime: Infinity, so any refetch under it
    // would flow straight into the open canvas and clobber in-progress edits.
    // This key is only ever polled, never used to hydrate canvas state.
    aiSession: (id: number) =>
      [...queryKeys.workflows.all, "ai-session", id] as const,
    // Release for Ask the Net; separate from `detail` for the same reason as `aiSession`.
    aiRelease: (id: number) =>
      [...queryKeys.workflows.all, "ai-release", id] as const,
    changes: (id: number) =>
      [...queryKeys.workflows.all, "changes", id] as const,
    gallery: () => [...queryKeys.workflows.all, "gallery"] as const,
  },
  schedules: {
    all: ["schedules"] as const,
    list: (workflowId?: number) =>
      workflowId
        ? ([...queryKeys.schedules.all, "list", workflowId] as const)
        : ([...queryKeys.schedules.all, "list"] as const),
    detail: (id: number) => [...queryKeys.schedules.all, "detail", id] as const,
  },
  reportSchedules: {
    all: ["report-schedules"] as const,
    list: () => [...queryKeys.reportSchedules.all, "list"] as const,
    runs: (id: number) => [...queryKeys.reportSchedules.all, "runs", id] as const,
  },
  pluginConfig: {
    all: ["plugin-config"] as const,
    detail: (pluginId: string) =>
      [...queryKeys.pluginConfig.all, pluginId] as const,
  },
  settings: {
    all: ["settings"] as const,
    list: (keyPrefix?: string) =>
      keyPrefix
        ? ([...queryKeys.settings.all, "list", keyPrefix] as const)
        : ([...queryKeys.settings.all, "list"] as const),
    detail: (key: string) =>
      [...queryKeys.settings.all, "detail", key] as const,
  },
  hatchet: {
    all: ["hatchet"] as const,
    settings: () => [...queryKeys.hatchet.all, "settings"] as const,
    status: () => [...queryKeys.hatchet.all, "status"] as const,
    workers: () => [...queryKeys.hatchet.all, "workers"] as const,
    runDiagnostics: (runId: number) =>
      [...queryKeys.hatchet.all, "run-diagnostics", runId] as const,
  },
  redis: {
    all: ["redis"] as const,
    settings: () => [...queryKeys.redis.all, "settings"] as const,
    stats: () => [...queryKeys.redis.all, "stats"] as const,
  },
  logging: {
    all: ["logging"] as const,
    settings: () => [...queryKeys.logging.all, "settings"] as const,
  },
  mail: {
    all: ["mail"] as const,
    settings: () => [...queryKeys.mail.all, "settings"] as const,
  },
  reports: {
    all: ["reports"] as const,
    sources: () => [...queryKeys.reports.all, "sources"] as const,
    catalog: (sourceId: string) =>
      [...queryKeys.reports.all, "catalog", sourceId] as const,
    definitions: () => [...queryKeys.reports.all, "definitions"] as const,
    definition: (id: number) =>
      [...queryKeys.reports.definitions(), "detail", id] as const,
    snapshots: () => [...queryKeys.reports.all, "snapshots"] as const,
    snapshotList: (definitionId?: number) =>
      definitionId === undefined
        ? ([...queryKeys.reports.snapshots(), "list"] as const)
        : ([...queryKeys.reports.snapshots(), "list", definitionId] as const),
    snapshot: (id: number) =>
      [...queryKeys.reports.snapshots(), "detail", id] as const,
  },
  ai: {
    all: ["ai"] as const,
    status: () => [...queryKeys.ai.all, "status"] as const,
    settings: () => [...queryKeys.ai.all, "settings"] as const,
    proxy: () => [...queryKeys.ai.all, "proxy"] as const,
    glossary: () => [...queryKeys.ai.all, "glossary"] as const,
    glossaryList: (
      kind: string,
      query: string,
      offset: number,
      limit: number,
    ) =>
      [...queryKeys.ai.glossary(), "list", kind, query, offset, limit] as const,
    conversations: () => [...queryKeys.ai.all, "conversations"] as const,
    conversationList: (surface: string, subjectKey: string) =>
      [...queryKeys.ai.conversations(), "list", surface, subjectKey] as const,
    portPanel: (handle: string) => [...queryKeys.ai.all, "port-panel", handle] as const,
    topology: (handle: string) => [...queryKeys.ai.all, "topology", handle] as const,
    diagram: (id: string, source: string, dark: boolean) =>
      [...queryKeys.ai.all, "diagram", id, source, dark] as const,
    compareResult: (handle: string) =>
      [...queryKeys.ai.all, "compare-result", handle] as const,
  },
  general: {
    all: ["general"] as const,
    settings: () => [...queryKeys.general.all, "settings"] as const,
    clientSettings: () =>
      [...queryKeys.general.all, "client-settings"] as const,
  },
  changeRequests: {
    all: ["change-requests"] as const,
    list: (statusKey?: string) =>
      statusKey
        ? ([...queryKeys.changeRequests.all, "list", statusKey] as const)
        : ([...queryKeys.changeRequests.all, "list"] as const),
    detail: (id: number) =>
      [...queryKeys.changeRequests.all, "detail", id] as const,
    diff: (id: number) =>
      [...queryKeys.changeRequests.all, "diff", id] as const,
  },
  workflowRuns: {
    all: ["workflow-runs"] as const,
    list: (workflowId: number, filtersKey?: string) =>
      filtersKey
        ? ([
            ...queryKeys.workflowRuns.all,
            "list",
            workflowId,
            filtersKey,
          ] as const)
        : ([...queryKeys.workflowRuns.all, "list", workflowId] as const),
    listPrefix: (workflowId: number) =>
      [...queryKeys.workflowRuns.all, "list", workflowId] as const,
    detail: (runId: number) =>
      [...queryKeys.workflowRuns.all, "detail", runId] as const,
    progress: (runId: number) =>
      [...queryKeys.workflowRuns.all, "progress", runId] as const,
    artifact: (runId: number, artifactId: string) =>
      [...queryKeys.workflowRuns.all, "artifact", runId, artifactId] as const,
    events: (runId: number) =>
      [...queryKeys.workflowRuns.all, "events", runId] as const,
  },
  configMap: {
    all: ["config-map"] as const,
    repositories: (sourceId: string) =>
      [...queryKeys.configMap.all, "repositories", sourceId] as const,
    map: (request: object | null) => [...queryKeys.configMap.all, "map", request] as const,
  },
  topologyMap: {
    all: ["topology-map"] as const,
    diagram: (request: object, generation: number) =>
      [...queryKeys.topologyMap.all, "diagram", request, generation] as const,
    maps: () => [...queryKeys.topologyMap.all, "maps"] as const,
    deviceFunctions: () => [...queryKeys.topologyMap.all, "device-functions"] as const,
    allResolvedFunctions: () =>
      [...queryKeys.topologyMap.all, "resolved-functions"] as const,
    resolvedFunctions: (sourceId: string, devices: object) =>
      [...queryKeys.topologyMap.allResolvedFunctions(), sourceId, devices] as const,
    layout: (input: object) => [...queryKeys.topologyMap.all, "layout", input] as const,
  },
  sourcesNautobot: {
    all: ["sources-nautobot"] as const,
    fieldOptions: () =>
      [...queryKeys.sourcesNautobot.all, "field-options"] as const,
    fieldValues: (sourceId: string, field: string) =>
      [
        ...queryKeys.sourcesNautobot.all,
        "field-values",
        sourceId,
        field,
      ] as const,
    preview: (sourceId: string, operationsKey: string) =>
      [
        ...queryKeys.sourcesNautobot.all,
        "preview",
        sourceId,
        operationsKey,
      ] as const,
    configuredSources: () =>
      [...queryKeys.sourcesNautobot.all, "configured-sources"] as const,
    inventories: () =>
      [...queryKeys.sourcesNautobot.all, "inventories"] as const,
    groups: () => [...queryKeys.sourcesNautobot.all, "groups"] as const,
    inventoryDetail: (id: number) =>
      [...queryKeys.sourcesNautobot.all, "inventory", id] as const,
    customFields: (sourceId: string) =>
      [...queryKeys.sourcesNautobot.all, "custom-fields", sourceId] as const,
    deviceSearch: (sourceId: string, term: string) =>
      [
        ...queryKeys.sourcesNautobot.all,
        "device-search",
        sourceId,
        term,
      ] as const,
    jobs: (sourceId: string, enabledOnly: boolean) =>
      [
        ...queryKeys.sourcesNautobot.all,
        "jobs",
        sourceId,
        enabledOnly,
      ] as const,
    locationTypes: (sourceId: string) =>
      [...queryKeys.sourcesNautobot.all, "location-types", sourceId] as const,
    statuses: (sourceId: string, contentType: string) =>
      [
        ...queryKeys.sourcesNautobot.all,
        "statuses",
        sourceId,
        contentType,
      ] as const,
    contacts: (sourceId: string) =>
      [...queryKeys.sourcesNautobot.all, "contacts", sourceId] as const,
    contactRoles: (sourceId: string) =>
      [...queryKeys.sourcesNautobot.all, "contact-roles", sourceId] as const,
    jobVariables: (sourceId: string, jobId: string) =>
      [
        ...queryKeys.sourcesNautobot.all,
        "job-variables",
        sourceId,
        jobId,
      ] as const,
  },
  sourcesIse: {
    all: ["sources-ise"] as const,
    list: () => [...queryKeys.sourcesIse.all, "list"] as const,
    networkDeviceGroups: (sourceId: string) =>
      [...queryKeys.sourcesIse.all, "network-device-groups", sourceId] as const,
  },
  sourcesCatalystCenter: {
    all: ["sources-catalyst-center"] as const,
    list: () => [...queryKeys.sourcesCatalystCenter.all, "list"] as const,
    sites: (sourceId: string) =>
      [...queryKeys.sourcesCatalystCenter.all, "sites", sourceId] as const,
  },
  sourcesAci: {
    all: ["sources-aci"] as const,
    list: () => [...queryKeys.sourcesAci.all, "list"] as const,
  },
  sourcesPyats: {
    all: ["sources-pyats"] as const,
    list: () => [...queryKeys.sourcesPyats.all, "list"] as const,
  },
  sourcesTtp: {
    all: ["sources-ttp"] as const,
    list: () => [...queryKeys.sourcesTtp.all, "list"] as const,
    templates: () => [...queryKeys.sourcesTtp.all, "templates"] as const,
  },
  sourcesMattermost: {
    all: ["sources-mattermost"] as const,
    list: () => [...queryKeys.sourcesMattermost.all, "list"] as const,
  },
  sourcesAgent: {
    all: ["sources-agent"] as const,
    list: () => [...queryKeys.sourcesAgent.all, "list"] as const,
    status: (sourceId: string) =>
      [...queryKeys.sourcesAgent.all, "status", sourceId] as const,
  },
  sourcesBatfish: {
    all: ["sources-batfish"] as const,
    list: () => [...queryKeys.sourcesBatfish.all, "list"] as const,
    networks: (sourceId: string) =>
      [...queryKeys.sourcesBatfish.all, "networks", sourceId] as const,
    snapshots: (sourceId: string, network: string) =>
      [
        ...queryKeys.sourcesBatfish.all,
        "snapshots",
        sourceId,
        network,
      ] as const,
    networkSummaries: (sourceId: string) =>
      [...queryKeys.sourcesBatfish.all, "network-summaries", sourceId] as const,
    devices: (sourceId: string, network: string, snapshot: string) =>
      [
        ...queryKeys.sourcesBatfish.all,
        "devices",
        sourceId,
        network,
        snapshot,
      ] as const,
  },
  credentials: {
    all: ["credentials"] as const,
    list: (includeExpired?: boolean) =>
      includeExpired
        ? ([...queryKeys.credentials.all, "list", "with-expired"] as const)
        : ([...queryKeys.credentials.all, "list"] as const),
    vaultStatus: () => [...queryKeys.credentials.all, "vault-status"] as const,
  },
  secretManagerConnections: {
    all: ["secret-manager-connections"] as const,
    list: (activeOnly?: boolean) =>
      [
        ...queryKeys.secretManagerConnections.all,
        "list",
        activeOnly ? "active" : "all",
      ] as const,
  },
  gitRepositories: {
    all: ["git-repositories"] as const,
    list: (activeOnly?: boolean, category?: string) =>
      [
        ...queryKeys.gitRepositories.all,
        "list",
        activeOnly ? "active" : "all",
        category ?? "any",
      ] as const,
    // Git Files page: every key starts with `files(repoId)`, so one invalidation refreshes them all.
    files: (repoId: number) =>
      [...queryKeys.gitRepositories.all, "files", repoId] as const,
    filesTree: (repoId: number) =>
      [...queryKeys.gitRepositories.files(repoId), "tree"] as const,
    filesDirectory: (repoId: number, dir: string) =>
      [...queryKeys.gitRepositories.files(repoId), "dir", dir] as const,
    filesSearch: (repoId: number, pattern: string, caseSensitive: boolean) =>
      [...queryKeys.gitRepositories.files(repoId), "search", pattern, caseSensitive] as const,
    filesContent: (repoId: number, path: string, ref: string | null) =>
      [...queryKeys.gitRepositories.files(repoId), "content", path, ref ?? ""] as const,
    filesHistory: (repoId: number, path: string) =>
      [...queryKeys.gitRepositories.files(repoId), "history", path] as const,
    fileContentParsed: (repoId: number | string, path: string) =>
      [
        ...queryKeys.gitRepositories.all,
        "file-content-parsed",
        String(repoId),
        path,
      ] as const,
  },
  workflowVersionControl: {
    all: ["workflow-version-control"] as const,
    history: (workflowId: number) =>
      [...queryKeys.workflowVersionControl.all, "history", workflowId] as const,
  },
  templates: {
    all: ["templates"] as const,
    list: (filtersKey?: string) =>
      filtersKey
        ? ([...queryKeys.templates.all, "list", filtersKey] as const)
        : ([...queryKeys.templates.all, "list"] as const),
    detail: (id: number) => [...queryKeys.templates.all, "detail", id] as const,
    categories: () => [...queryKeys.templates.all, "categories"] as const,
    deviceAttributes: (deviceId: string, attributesKey: string) =>
      [
        ...queryKeys.templates.all,
        "device-attributes",
        deviceId,
        attributesKey,
      ] as const,
  },
  rbac: {
    all: ["rbac"] as const,
    permissions: () => [...queryKeys.rbac.all, "permissions"] as const,
    roles: () => [...queryKeys.rbac.all, "roles"] as const,
    role: (id: number) => [...queryKeys.rbac.all, "role", id] as const,
    userRoles: (userId: number) =>
      [...queryKeys.rbac.all, "user-roles", userId] as const,
    userPermissions: (userId: number) =>
      [...queryKeys.rbac.all, "user-permissions", userId] as const,
    myPermissions: () => [...queryKeys.rbac.all, "my-permissions"] as const,
  },
  users: {
    all: ["users"] as const,
    list: () => [...queryKeys.users.all, "list"] as const,
    detail: (id: number) => [...queryKeys.users.all, "detail", id] as const,
  },
  system: {
    all: ["system"] as const,
    schemaStatus: () => [...queryKeys.system.all, "schema-status"] as const,
  },
  certificates: {
    all: ["certificates"] as const,
    scan: () => [...queryKeys.certificates.all, "scan"] as const,
  },
  oidc: {
    all: ["oidc"] as const,
    debug: () => [...queryKeys.oidc.all, "debug"] as const,
    providers: () => [...queryKeys.oidc.all, "providers"] as const,
  },
  attributePath: {
    all: ["attribute-path"] as const,
    tree: (runId: number, ancestorIdsKey: string) =>
      [...queryKeys.attributePath.all, "tree", runId, ancestorIdsKey] as const,
    resolve: (runId: number, ancestorIdsKey: string, path: string) =>
      [
        ...queryKeys.attributePath.all,
        "resolve",
        runId,
        ancestorIdsKey,
        path,
      ] as const,
  },
};
