"use client";

import { useState } from "react";
import {
  Bot,
  FlaskConical,
  MessageSquare,
  Network,
  Radar,
  Server,
  ShieldCheck,
  Waypoints,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import { buildSourceSettingKey } from "../constants/setting-keys";
import { AciSourceDialog } from "../dialogs/aci-source-dialog";
import { AgentSourceDialog } from "../dialogs/agent-source-dialog";
import { BatfishManageDialog } from "../dialogs/batfish-manage-dialog";
import { BatfishSourceDialog } from "../dialogs/batfish-source-dialog";
import { CatalystCenterSourceDialog } from "../dialogs/catalyst-center-source-dialog";
import { ISESourceDialog } from "../dialogs/ise-source-dialog";
import { MattermostSourceDialog } from "../dialogs/mattermost-source-dialog";
import { NautobotSourceDialog } from "../dialogs/nautobot-source-dialog";
import { PyATSSourceDialog } from "../dialogs/pyats-source-dialog";
import { TtpSourceDialog } from "../dialogs/ttp-source-dialog";
import { useSourcesSettings } from "../hooks/use-sources-settings";
import { SourceListSection } from "./source-list-section";

export function SourcesSettingsCanvas() {
  const sources = useSourcesSettings();
  const [manageBatfishId, setManageBatfishId] = useState<string | null>(null);
  const user = useAuthStore((state) => state.user);
  // The dialog lists networks (read or query); a write-only role could not load it.
  const canManageBatfish =
    hasPermission(user, "sources.batfish", "read") ||
    hasPermission(user, "sources.batfish", "query");

  return (
    <>
      <div className="flex h-full flex-col overflow-y-auto bg-muted p-10">
        <div className="mx-auto w-full max-w-3xl rounded-2xl border bg-card p-6 shadow-sm">
          <div className="mb-6 flex items-start gap-4">
            <div className="flex size-12 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
              <Network className="size-6" />
            </div>
            <div>
              <p className="text-sm font-semibold">Sources</p>
              <p className="mt-1 text-sm text-muted-foreground">
                Add multiple Nautobot, Cisco ISE, Cisco Catalyst Center, Cisco ACI, pyATS, TTP, and
                agent connections. Each
                instance needs a unique source ID for workflow step references
                (e.g.{" "}
                <code className="rounded bg-muted px-1 text-xs">prod-lab</code>
                ). Git repositories are configured under Settings → Git
                Repositories.
              </p>
            </div>
          </div>

          <div className="space-y-8 rounded-xl border border-dashed bg-muted/30 p-6">
            <p className="text-sm text-muted-foreground">
              Nautobot connections are stored in PostgreSQL via{" "}
              <code className="rounded bg-muted px-1 py-0.5 text-xs">
                /api/settings
              </code>{" "}
              as{" "}
              <code className="rounded bg-muted px-1 py-0.5 text-xs">
                sources.nautobot.&lt;id&gt;
              </code>
              . Cisco ISE, Cisco Catalyst Center and Cisco ACI connections are stored the
              same way, with the password kept in the encrypted credentials
              store.
            </p>

            <SourceListSection
              title="Nautobot"
              description="Inventory and device API connections"
              icon={Network}
              isLoading={sources.isLoading}
              emptyLabel="No Nautobot sources yet."
              addLabel="Add Nautobot"
              items={sources.nautobot.map((item) => ({
                sourceId: item.sourceId,
                summary: item.url,
                detail: item.verifySsl ? undefined : "TLS verification disabled",
              }))}
              onAdd={() =>
                sources.setDialog({ type: "nautobot", mode: "create" })
              }
              onEdit={(sourceId) =>
                sources.setDialog({ type: "nautobot", mode: "edit", sourceId })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "nautobot",
                  sourceId,
                  key: buildSourceSettingKey("nautobot", sourceId),
                })
              }
            />

            <SourceListSection
              title="Cisco ISE"
              description="Identity Services Engine network device management"
              icon={ShieldCheck}
              isLoading={sources.isIseLoading}
              emptyLabel="No Cisco ISE sources yet."
              addLabel="Add Cisco ISE"
              items={sources.ise.map((item) => ({
                sourceId: item.source_id,
                summary: item.url,
                detail: item.verify_ssl ? undefined : "TLS verification disabled",
              }))}
              onAdd={() => sources.setDialog({ type: "ise", mode: "create" })}
              onEdit={(sourceId) =>
                sources.setDialog({ type: "ise", mode: "edit", sourceId })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "ise",
                  sourceId,
                  key: "",
                })
              }
            />

            <SourceListSection
              title="Cisco Catalyst Center"
              description="Network controller device inventory and command runner"
              icon={Server}
              isLoading={sources.isCatalystCenterLoading}
              emptyLabel="No Cisco Catalyst Center sources yet."
              addLabel="Add Cisco Catalyst Center"
              items={sources.catalystCenter.map((item) => ({
                sourceId: item.source_id,
                summary: item.url,
                detail: item.verify_ssl ? undefined : "TLS verification disabled",
              }))}
              onAdd={() =>
                sources.setDialog({ type: "catalyst_center", mode: "create" })
              }
              onEdit={(sourceId) =>
                sources.setDialog({
                  type: "catalyst_center",
                  mode: "edit",
                  sourceId,
                })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "catalyst_center",
                  sourceId,
                  key: "",
                })
              }
            />

            <SourceListSection
              title="Cisco ACI"
              description="APIC fabric switch inventory (read-only)"
              icon={Waypoints}
              isLoading={sources.isAciLoading}
              emptyLabel="No Cisco ACI sources yet."
              addLabel="Add Cisco ACI"
              items={sources.aci.map((item) => ({
                sourceId: item.source_id,
                summary: item.url,
                detail: item.verify_ssl ? undefined : "TLS verification disabled",
              }))}
              onAdd={() => sources.setDialog({ type: "aci", mode: "create" })}
              onEdit={(sourceId) =>
                sources.setDialog({ type: "aci", mode: "edit", sourceId })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "aci",
                  sourceId,
                  key: "",
                })
              }
            />

            <SourceListSection
              title="pyATS"
              description="Cisco pyATS/Genie shim for network testing steps"
              icon={FlaskConical}
              isLoading={sources.isPyatsLoading}
              emptyLabel="No pyATS sources yet."
              addLabel="Add pyATS"
              items={sources.pyats.map((item) => ({
                sourceId: item.source_id,
                summary: item.url,
                detail: item.verify_ssl ? undefined : "TLS verification disabled",
              }))}
              onAdd={() => sources.setDialog({ type: "pyats", mode: "create" })}
              onEdit={(sourceId) =>
                sources.setDialog({ type: "pyats", mode: "edit", sourceId })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "pyats",
                  sourceId,
                  key: "",
                })
              }
            />

            <SourceListSection
              title="TTP"
              description="TTP shim for parsing command output with your templates"
              icon={FlaskConical}
              isLoading={sources.isTtpLoading}
              emptyLabel="No TTP sources yet."
              addLabel="Add TTP"
              items={sources.ttp.map((item) => ({
                sourceId: item.source_id,
                summary: item.url,
                detail: item.verify_ssl ? undefined : "TLS verification disabled",
              }))}
              onAdd={() => sources.setDialog({ type: "ttp", mode: "create" })}
              onEdit={(sourceId) =>
                sources.setDialog({ type: "ttp", mode: "edit", sourceId })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "ttp",
                  sourceId,
                  key: "",
                })
              }
            />

            <SourceListSection
              title="Mattermost"
              description="Chat notifications for workflow runs"
              icon={MessageSquare}
              isLoading={sources.isMattermostLoading}
              emptyLabel="No Mattermost sources yet."
              addLabel="Add Mattermost"
              items={sources.mattermost.map((item) => ({
                sourceId: item.source_id,
                summary: item.url,
                detail: item.verify_ssl ? undefined : "TLS verification disabled",
              }))}
              onAdd={() => sources.setDialog({ type: "mattermost", mode: "create" })}
              onEdit={(sourceId) =>
                sources.setDialog({ type: "mattermost", mode: "edit", sourceId })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "mattermost",
                  sourceId,
                  key: "",
                })
              }
            />

            <SourceListSection
              title="Batfish"
              description="Offline network config analysis — routing, reachability, ACL checks"
              icon={Radar}
              isLoading={sources.isBatfishLoading}
              emptyLabel="No Batfish sources yet."
              addLabel="Add Batfish"
              items={sources.batfish.map((item) => ({
                sourceId: item.source_id,
                summary: `${item.host}:${item.port}`,
              }))}
              onManage={canManageBatfish ? setManageBatfishId : undefined}
              onAdd={() => sources.setDialog({ type: "batfish", mode: "create" })}
              onEdit={(sourceId) =>
                sources.setDialog({ type: "batfish", mode: "edit", sourceId })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "batfish",
                  sourceId,
                  key: "",
                })
              }
            />

            <SourceListSection
              title="Agents"
              description="Python agents that run custom handlers for the Route to Agent step"
              icon={Bot}
              isLoading={sources.isAgentLoading}
              emptyLabel="No agents yet."
              addLabel="Add agent"
              items={sources.agent.map((item) => ({
                sourceId: item.source_id,
                summary:
                  item.transport === "http"
                    ? (item.url ?? "HTTP")
                    : `Redis — agent ${item.agent_id}`,
              }))}
              onAdd={() => sources.setDialog({ type: "agent", mode: "create" })}
              onEdit={(sourceId) =>
                sources.setDialog({ type: "agent", mode: "edit", sourceId })
              }
              onDelete={(sourceId) =>
                sources.setDialog({
                  type: "delete",
                  sourceType: "agent",
                  sourceId,
                  key: "",
                })
              }
            />
          </div>
        </div>
      </div>

      <NautobotSourceDialog
        open={sources.nautobotDialogOpen !== null}
        mode={sources.nautobotDialogOpen?.mode ?? "create"}
        initialValue={sources.editingNautobot}
        existingSourceIds={sources.existingNautobotIds}
        isSaving={sources.upsertSettingIsPending}
        onClose={() => sources.setDialog({ type: "closed" })}
        onSave={sources.saveNautobot}
      />

      <ISESourceDialog
        open={sources.iseDialogOpen !== null}
        mode={sources.iseDialogOpen?.mode ?? "create"}
        initialValue={sources.editingIseValue}
        existingSourceIds={sources.existingIseIds}
        isSaving={sources.createIseSourceIsPending || sources.updateIseSourceIsPending}
        onClose={() => sources.setDialog({ type: "closed" })}
        onCreate={sources.saveIse}
        onUpdate={sources.updateIse}
      />

      <CatalystCenterSourceDialog
        open={sources.catalystCenterDialogOpen !== null}
        mode={sources.catalystCenterDialogOpen?.mode ?? "create"}
        initialValue={sources.editingCatalystCenterValue}
        existingSourceIds={sources.existingCatalystCenterIds}
        isSaving={
          sources.createCatalystCenterSourceIsPending ||
          sources.updateCatalystCenterSourceIsPending
        }
        onClose={() => sources.setDialog({ type: "closed" })}
        onCreate={sources.saveCatalystCenter}
        onUpdate={sources.updateCatalystCenter}
      />

      <AciSourceDialog
        open={sources.aciDialogOpen !== null}
        mode={sources.aciDialogOpen?.mode ?? "create"}
        initialValue={sources.editingAciValue}
        existingSourceIds={sources.existingAciIds}
        isSaving={sources.createAciSourceIsPending || sources.updateAciSourceIsPending}
        onClose={() => sources.setDialog({ type: "closed" })}
        onCreate={sources.saveAci}
        onUpdate={sources.updateAci}
      />

      <PyATSSourceDialog
        open={sources.pyatsDialogOpen !== null}
        mode={sources.pyatsDialogOpen?.mode ?? "create"}
        initialValue={sources.editingPyatsValue}
        existingSourceIds={sources.existingPyatsIds}
        isSaving={sources.createPyatsSourceIsPending || sources.updatePyatsSourceIsPending}
        onClose={() => sources.setDialog({ type: "closed" })}
        onCreate={sources.savePyats}
        onUpdate={sources.updatePyats}
      />

      <TtpSourceDialog
        open={sources.ttpDialogOpen !== null}
        mode={sources.ttpDialogOpen?.mode ?? "create"}
        initialValue={sources.editingTtpValue}
        existingSourceIds={sources.existingTtpIds}
        isSaving={sources.createTtpSourceIsPending || sources.updateTtpSourceIsPending}
        onClose={() => sources.setDialog({ type: "closed" })}
        onCreate={sources.saveTtp}
        onUpdate={sources.updateTtp}
      />

      <MattermostSourceDialog
        open={sources.mattermostDialogOpen !== null}
        mode={sources.mattermostDialogOpen?.mode ?? "create"}
        initialValue={sources.editingMattermostValue}
        existingSourceIds={sources.existingMattermostIds}
        isSaving={
          sources.createMattermostSourceIsPending || sources.updateMattermostSourceIsPending
        }
        onClose={() => sources.setDialog({ type: "closed" })}
        onCreate={sources.saveMattermost}
        onUpdate={sources.updateMattermost}
      />

      <BatfishSourceDialog
        open={sources.batfishDialogOpen !== null}
        mode={sources.batfishDialogOpen?.mode ?? "create"}
        initialValue={sources.editingBatfishValue}
        existingSourceIds={sources.existingBatfishIds}
        isSaving={sources.createBatfishSourceIsPending || sources.updateBatfishSourceIsPending}
        onClose={() => sources.setDialog({ type: "closed" })}
        onCreate={sources.saveBatfish}
        onUpdate={sources.updateBatfish}
      />

      <BatfishManageDialog
        sourceId={manageBatfishId}
        onClose={() => setManageBatfishId(null)}
      />

      <AgentSourceDialog
        open={sources.agentDialogOpen !== null}
        mode={sources.agentDialogOpen?.mode ?? "create"}
        initialValue={sources.editingAgentValue}
        existingSourceIds={sources.existingAgentIds}
        isSaving={sources.createAgentSourceIsPending || sources.updateAgentSourceIsPending}
        onClose={() => sources.setDialog({ type: "closed" })}
        onCreate={sources.saveAgent}
        onUpdate={sources.updateAgent}
      />

      <Dialog
        open={sources.deleteDialogOpen !== null}
        onOpenChange={(open: boolean) => !open && sources.setDialog({ type: "closed" })}
      >
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Delete source?</DialogTitle>
            <DialogDescription>
              {sources.deleteDialogOpen
                ? `Remove ${sources.deleteDialogOpen.sourceType} source "${sources.deleteDialogOpen.sourceId}"? Workflow steps referencing this ID will need to be updated.`
                : null}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => sources.setDialog({ type: "closed" })}
            >
              Cancel
            </Button>
            <Button
              disabled={sources.isDeletePending}
              type="button"
              variant="destructive"
              onClick={sources.confirmDelete}
            >
              {sources.isDeletePending ? "Deleting…" : "Delete"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
