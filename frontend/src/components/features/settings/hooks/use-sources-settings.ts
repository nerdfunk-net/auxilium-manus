"use client";

import { useMemo, useState } from "react";

import { useAciSourcesQuery } from "@/hooks/queries/use-aci-sources-query";
import { useAgentSourcesQuery } from "@/hooks/queries/use-agent-sources-query";
import { useBatfishSourcesQuery } from "@/hooks/queries/use-batfish-sources-query";
import { useCatalystCenterSourcesQuery } from "@/hooks/queries/use-catalyst-center-sources-query";
import { useISESourcesQuery } from "@/hooks/queries/use-ise-sources-query";
import { useMattermostSourcesQuery } from "@/hooks/queries/use-mattermost-sources-query";
import { usePyATSSourcesQuery } from "@/hooks/queries/use-pyats-sources-query";
import { useTtpSourcesQuery } from "@/hooks/queries/use-ttp-sources-query";
import { useSettingsListQuery } from "@/hooks/queries/use-settings-query";

import { SOURCES_KEY_PREFIX } from "../constants/setting-keys";
import type { NautobotSourceConfig } from "../types/settings-api";
import {
  collectExistingSourceIds,
  groupSourceSettings,
} from "../utils/parse-source-settings";
import {
  useSourcesSettingsSave,
  type SourcesDialogState,
} from "./use-sources-settings-save";

export type { SourcesDialogState };

export function useSourcesSettings() {
  const [dialog, setDialog] = useState<SourcesDialogState>({ type: "closed" });
  const { data, isLoading } = useSettingsListQuery({
    keyPrefix: SOURCES_KEY_PREFIX,
  });

  const { data: iseData, isLoading: isIseLoading } = useISESourcesQuery();
  const ise = useMemo(() => iseData?.sources ?? [], [iseData]);
  const iseById = useMemo(
    () => new Map(ise.map((item) => [item.source_id, item])),
    [ise],
  );
  const existingIseIds = useMemo(() => ise.map((item) => item.source_id), [ise]);

  const { data: catalystCenterData, isLoading: isCatalystCenterLoading } =
    useCatalystCenterSourcesQuery();
  const catalystCenter = useMemo(
    () => catalystCenterData?.sources ?? [],
    [catalystCenterData],
  );
  const catalystCenterById = useMemo(
    () => new Map(catalystCenter.map((item) => [item.source_id, item])),
    [catalystCenter],
  );
  const existingCatalystCenterIds = useMemo(
    () => catalystCenter.map((item) => item.source_id),
    [catalystCenter],
  );

  const { data: aciData, isLoading: isAciLoading } = useAciSourcesQuery();
  const aci = useMemo(() => aciData?.sources ?? [], [aciData]);
  const aciById = useMemo(
    () => new Map(aci.map((item) => [item.source_id, item])),
    [aci],
  );
  const existingAciIds = useMemo(() => aci.map((item) => item.source_id), [aci]);

  const { data: pyatsData, isLoading: isPyatsLoading } = usePyATSSourcesQuery();
  const pyats = useMemo(() => pyatsData?.sources ?? [], [pyatsData]);
  const pyatsById = useMemo(
    () => new Map(pyats.map((item) => [item.source_id, item])),
    [pyats],
  );
  const existingPyatsIds = useMemo(
    () => pyats.map((item) => item.source_id),
    [pyats],
  );

  const { data: ttpData, isLoading: isTtpLoading } = useTtpSourcesQuery();
  const ttp = useMemo(() => ttpData?.sources ?? [], [ttpData]);
  const ttpById = useMemo(
    () => new Map(ttp.map((item) => [item.source_id, item])),
    [ttp],
  );
  const existingTtpIds = useMemo(
    () => ttp.map((item) => item.source_id),
    [ttp],
  );

  const { data: mattermostData, isLoading: isMattermostLoading } =
    useMattermostSourcesQuery();
  const mattermost = useMemo(
    () => mattermostData?.sources ?? [],
    [mattermostData],
  );
  const mattermostById = useMemo(
    () => new Map(mattermost.map((item) => [item.source_id, item])),
    [mattermost],
  );
  const existingMattermostIds = useMemo(
    () => mattermost.map((item) => item.source_id),
    [mattermost],
  );

  const { data: batfishData, isLoading: isBatfishLoading } =
    useBatfishSourcesQuery();
  const batfish = useMemo(() => batfishData?.sources ?? [], [batfishData]);
  const batfishById = useMemo(
    () => new Map(batfish.map((item) => [item.source_id, item])),
    [batfish],
  );
  const existingBatfishIds = useMemo(
    () => batfish.map((item) => item.source_id),
    [batfish],
  );

  const { data: agentData, isLoading: isAgentLoading } = useAgentSourcesQuery();
  const agent = useMemo(() => agentData?.sources ?? [], [agentData]);
  const agentById = useMemo(
    () => new Map(agent.map((item) => [item.source_id, item])),
    [agent],
  );
  const existingAgentIds = useMemo(
    () => agent.map((item) => item.source_id),
    [agent],
  );

  const { nautobot } = useMemo(
    () => groupSourceSettings(data?.settings ?? []),
    [data?.settings],
  );

  const nautobotById = useMemo(
    () => new Map(nautobot.map((item) => [item.sourceId, item])),
    [nautobot],
  );

  const existingNautobotIds = useMemo(
    () => collectExistingSourceIds(data?.settings ?? [], "nautobot"),
    [data?.settings],
  );

  const saveHandlers = useSourcesSettingsSave({
    dialog,
    setDialog,
    nautobotById,
  });

  const nautobotDialogOpen = dialog.type === "nautobot" ? dialog : null;
  const iseDialogOpen = dialog.type === "ise" ? dialog : null;
  const catalystCenterDialogOpen =
    dialog.type === "catalyst_center" ? dialog : null;
  const aciDialogOpen = dialog.type === "aci" ? dialog : null;
  const pyatsDialogOpen = dialog.type === "pyats" ? dialog : null;
  const ttpDialogOpen = dialog.type === "ttp" ? dialog : null;
  const mattermostDialogOpen = dialog.type === "mattermost" ? dialog : null;
  const batfishDialogOpen = dialog.type === "batfish" ? dialog : null;
  const agentDialogOpen = dialog.type === "agent" ? dialog : null;
  const deleteDialogOpen = dialog.type === "delete" ? dialog : null;

  const editingNautobot: NautobotSourceConfig | null =
    nautobotDialogOpen?.mode === "edit" && nautobotDialogOpen.sourceId
      ? (nautobotById.get(nautobotDialogOpen.sourceId) ?? null)
      : null;
  const editingIseValue = useMemo(() => {
    if (iseDialogOpen?.mode !== "edit" || !iseDialogOpen.sourceId) {
      return null;
    }
    const editingIse = iseById.get(iseDialogOpen.sourceId) ?? null;
    if (!editingIse) {
      return null;
    }
    return {
      sourceId: editingIse.source_id,
      url: editingIse.url,
      verifySsl: editingIse.verify_ssl,
      timeout: editingIse.timeout,
      credentialId: editingIse.credential_id,
    };
  }, [iseDialogOpen, iseById]);
  const editingCatalystCenterValue = useMemo(() => {
    if (
      catalystCenterDialogOpen?.mode !== "edit" ||
      !catalystCenterDialogOpen.sourceId
    ) {
      return null;
    }
    const editing =
      catalystCenterById.get(catalystCenterDialogOpen.sourceId) ?? null;
    if (!editing) {
      return null;
    }
    return {
      sourceId: editing.source_id,
      url: editing.url,
      verifySsl: editing.verify_ssl,
      timeout: editing.timeout,
      credentialId: editing.credential_id,
    };
  }, [catalystCenterDialogOpen, catalystCenterById]);
  const editingAciValue = useMemo(() => {
    if (aciDialogOpen?.mode !== "edit" || !aciDialogOpen.sourceId) {
      return null;
    }
    const editing = aciById.get(aciDialogOpen.sourceId) ?? null;
    if (!editing) {
      return null;
    }
    return {
      sourceId: editing.source_id,
      url: editing.url,
      verifySsl: editing.verify_ssl,
      timeout: editing.timeout,
      credentialId: editing.credential_id,
    };
  }, [aciDialogOpen, aciById]);
  const editingPyatsValue = useMemo(() => {
    if (pyatsDialogOpen?.mode !== "edit" || !pyatsDialogOpen.sourceId) {
      return null;
    }
    const editingPyats = pyatsById.get(pyatsDialogOpen.sourceId) ?? null;
    if (!editingPyats) {
      return null;
    }
    return {
      sourceId: editingPyats.source_id,
      url: editingPyats.url,
      verifySsl: editingPyats.verify_ssl,
      timeout: editingPyats.timeout,
      credentialId: editingPyats.credential_id,
    };
  }, [pyatsDialogOpen, pyatsById]);

  const editingTtpValue = useMemo(() => {
    if (ttpDialogOpen?.mode !== "edit" || !ttpDialogOpen.sourceId) {
      return null;
    }
    const editingTtp = ttpById.get(ttpDialogOpen.sourceId) ?? null;
    if (!editingTtp) {
      return null;
    }
    return {
      sourceId: editingTtp.source_id,
      url: editingTtp.url,
      verifySsl: editingTtp.verify_ssl,
      timeout: editingTtp.timeout,
      credentialId: editingTtp.credential_id,
    };
  }, [ttpDialogOpen, ttpById]);
  const editingMattermostValue = useMemo(() => {
    if (mattermostDialogOpen?.mode !== "edit" || !mattermostDialogOpen.sourceId) {
      return null;
    }
    const editingMattermost = mattermostById.get(mattermostDialogOpen.sourceId) ?? null;
    if (!editingMattermost) {
      return null;
    }
    return {
      sourceId: editingMattermost.source_id,
      url: editingMattermost.url,
      verifySsl: editingMattermost.verify_ssl,
      timeout: editingMattermost.timeout,
      credentialId: editingMattermost.credential_id,
    };
  }, [mattermostDialogOpen, mattermostById]);
  const editingBatfishValue = useMemo(() => {
    if (batfishDialogOpen?.mode !== "edit" || !batfishDialogOpen.sourceId) {
      return null;
    }
    const editingBatfish = batfishById.get(batfishDialogOpen.sourceId) ?? null;
    if (!editingBatfish) {
      return null;
    }
    return {
      sourceId: editingBatfish.source_id,
      host: editingBatfish.host,
      port: editingBatfish.port,
    };
  }, [batfishDialogOpen, batfishById]);

  const editingAgentValue = useMemo(() => {
    if (agentDialogOpen?.mode !== "edit" || !agentDialogOpen.sourceId) {
      return null;
    }
    const editingAgent = agentById.get(agentDialogOpen.sourceId) ?? null;
    if (!editingAgent) {
      return null;
    }
    return {
      sourceId: editingAgent.source_id,
      transport: editingAgent.transport,
      agentId: editingAgent.agent_id,
      url: editingAgent.url,
      credentialId: editingAgent.credential_id,
      maxConcurrency: editingAgent.max_concurrency,
      maxRequestBytes: editingAgent.max_request_bytes,
      maxTimeoutSeconds: editingAgent.max_timeout_seconds,
    };
  }, [agentDialogOpen, agentById]);

  const isDeletePending =
    deleteDialogOpen?.sourceType === "ise"
      ? saveHandlers.deleteIseSourceIsPending
      : deleteDialogOpen?.sourceType === "catalyst_center"
        ? saveHandlers.deleteCatalystCenterSourceIsPending
        : deleteDialogOpen?.sourceType === "aci"
        ? saveHandlers.deleteAciSourceIsPending
        : deleteDialogOpen?.sourceType === "pyats"
        ? saveHandlers.deletePyatsSourceIsPending
        : deleteDialogOpen?.sourceType === "ttp"
        ? saveHandlers.deleteTtpSourceIsPending
        : deleteDialogOpen?.sourceType === "mattermost"
          ? saveHandlers.deleteMattermostSourceIsPending
          : deleteDialogOpen?.sourceType === "batfish"
            ? saveHandlers.deleteBatfishSourceIsPending
            : deleteDialogOpen?.sourceType === "agent"
              ? saveHandlers.deleteAgentSourceIsPending
              : saveHandlers.deleteSettingIsPending;

  return useMemo(
    () => ({
      dialog,
      setDialog,
      isLoading,
      nautobot,
      ise,
      catalystCenter,
      aci,
      pyats,
      ttp,
      mattermost,
      batfish,
      agent,
      isIseLoading,
      isCatalystCenterLoading,
      isAciLoading,
      isPyatsLoading,
      isTtpLoading,
      isMattermostLoading,
      isBatfishLoading,
      isAgentLoading,
      existingNautobotIds,
      existingIseIds,
      existingCatalystCenterIds,
      existingAciIds,
      existingPyatsIds,
      existingTtpIds,
      existingMattermostIds,
      existingBatfishIds,
      existingAgentIds,
      saveNautobot: saveHandlers.saveNautobot,
      saveIse: saveHandlers.saveIse,
      updateIse: saveHandlers.updateIse,
      saveCatalystCenter: saveHandlers.saveCatalystCenter,
      updateCatalystCenter: saveHandlers.updateCatalystCenter,
      saveAci: saveHandlers.saveAci,
      updateAci: saveHandlers.updateAci,
      savePyats: saveHandlers.savePyats,
      saveTtp: saveHandlers.saveTtp,
      updatePyats: saveHandlers.updatePyats,
      updateTtp: saveHandlers.updateTtp,
      saveMattermost: saveHandlers.saveMattermost,
      updateMattermost: saveHandlers.updateMattermost,
      saveBatfish: saveHandlers.saveBatfish,
      updateBatfish: saveHandlers.updateBatfish,
      saveAgent: saveHandlers.saveAgent,
      updateAgent: saveHandlers.updateAgent,
      confirmDelete: saveHandlers.confirmDelete,
      nautobotDialogOpen,
      iseDialogOpen,
      catalystCenterDialogOpen,
      aciDialogOpen,
      pyatsDialogOpen,
      ttpDialogOpen,
      mattermostDialogOpen,
      batfishDialogOpen,
      agentDialogOpen,
      deleteDialogOpen,
      editingNautobot,
      editingIseValue,
      editingCatalystCenterValue,
      editingAciValue,
      editingPyatsValue,
      editingTtpValue,
      editingMattermostValue,
      editingBatfishValue,
      editingAgentValue,
      isDeletePending,
      upsertSettingIsPending: saveHandlers.upsertSettingIsPending,
      createIseSourceIsPending: saveHandlers.createIseSourceIsPending,
      updateIseSourceIsPending: saveHandlers.updateIseSourceIsPending,
      createCatalystCenterSourceIsPending:
        saveHandlers.createCatalystCenterSourceIsPending,
      updateCatalystCenterSourceIsPending:
        saveHandlers.updateCatalystCenterSourceIsPending,
      createAciSourceIsPending: saveHandlers.createAciSourceIsPending,
      updateAciSourceIsPending: saveHandlers.updateAciSourceIsPending,
      createPyatsSourceIsPending: saveHandlers.createPyatsSourceIsPending,
      createTtpSourceIsPending: saveHandlers.createTtpSourceIsPending,
      updatePyatsSourceIsPending: saveHandlers.updatePyatsSourceIsPending,
      updateTtpSourceIsPending: saveHandlers.updateTtpSourceIsPending,
      createMattermostSourceIsPending: saveHandlers.createMattermostSourceIsPending,
      updateMattermostSourceIsPending: saveHandlers.updateMattermostSourceIsPending,
      createBatfishSourceIsPending: saveHandlers.createBatfishSourceIsPending,
      updateBatfishSourceIsPending: saveHandlers.updateBatfishSourceIsPending,
      createAgentSourceIsPending: saveHandlers.createAgentSourceIsPending,
      updateAgentSourceIsPending: saveHandlers.updateAgentSourceIsPending,
    }),
    [
      dialog,
      isLoading,
      nautobot,
      ise,
      catalystCenter,
      aci,
      pyats,
      ttp,
      mattermost,
      batfish,
      agent,
      isIseLoading,
      isCatalystCenterLoading,
      isAciLoading,
      isPyatsLoading,
      isTtpLoading,
      isMattermostLoading,
      isBatfishLoading,
      isAgentLoading,
      existingNautobotIds,
      existingIseIds,
      existingCatalystCenterIds,
      existingAciIds,
      existingPyatsIds,
      existingTtpIds,
      existingMattermostIds,
      existingBatfishIds,
      existingAgentIds,
      saveHandlers,
      nautobotDialogOpen,
      iseDialogOpen,
      catalystCenterDialogOpen,
      aciDialogOpen,
      pyatsDialogOpen,
      ttpDialogOpen,
      mattermostDialogOpen,
      batfishDialogOpen,
      agentDialogOpen,
      deleteDialogOpen,
      editingNautobot,
      editingIseValue,
      editingCatalystCenterValue,
      editingAciValue,
      editingPyatsValue,
      editingTtpValue,
      editingMattermostValue,
      editingBatfishValue,
      editingAgentValue,
      isDeletePending,
    ],
  );
}
