"use client";

import { useCallback, useEffect, useState } from "react";
import { Controller, useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import type {
  GitRepositoryAuthType,
  GitRepositoryRecord,
} from "@/hooks/queries/use-git-repositories-query";
import {
  useGitRepositoriesMutations,
  type GitConnectionTestPayload,
  type GitRepositoryUpsertPayload,
} from "@/hooks/queries/use-git-repositories-mutations";

import { useCredentialsQuery } from "../credentials/hooks/use-credentials-query";
import { GIT_CATEGORIES } from "../git-repositories/utils/git-repository-utils";

const repositorySchema = z.object({
  name: z.string().min(1, "Name is required").max(255),
  category: z.string().min(1, "Category is required"),
  url: z.string().min(1, "URL is required"),
  branch: z.string().min(1, "Branch is required").max(255),
  authType: z.enum(["token", "ssh_key"]),
  credentialName: z.string().optional(),
  verifySsl: z.boolean(),
  description: z.string().max(1000).optional(),
  configPathRunning: z.string().max(500).optional(),
  configPathStartup: z.string().max(500).optional(),
  backupMarkerKey: z.string().max(255).optional(),
  webhookSecret: z.string().optional(),
  webhookAutoDeploy: z.boolean(),
});

type RepositoryFormValues = z.infer<typeof repositorySchema>;

const EMPTY_DEFAULTS: RepositoryFormValues = {
  name: "",
  category: "workflow_steps",
  url: "",
  branch: "main",
  authType: "token",
  credentialName: "",
  verifySsl: true,
  description: "",
  configPathRunning: "",
  configPathStartup: "",
  backupMarkerKey: "",
  webhookSecret: "",
  webhookAutoDeploy: false,
};

interface GitRepositoryDialogProps {
  open: boolean;
  repository: GitRepositoryRecord | null;
  onClose: () => void;
}

function credentialTypeForAuth(authType: GitRepositoryAuthType): string {
  return authType === "ssh_key" ? "ssh_key" : "token";
}

export function GitRepositoryDialog({
  open,
  repository,
  onClose,
}: GitRepositoryDialogProps) {
  const { createRepository, updateRepository, testConnection } =
    useGitRepositoriesMutations();
  const { data: credentialsData } = useCredentialsQuery();
  const isEdit = repository != null;

  const {
    register,
    control,
    handleSubmit,
    reset,
    getValues,
    formState: { errors },
  } = useForm<RepositoryFormValues>({
    resolver: zodResolver(repositorySchema),
    defaultValues: EMPTY_DEFAULTS,
  });

  const authType = useWatch({ control, name: "authType" });
  const category = useWatch({ control, name: "category" });

  useEffect(() => {
    if (!open) return;
    reset({
      name: repository?.name ?? "",
      category: repository?.category ?? "workflow_steps",
      url: repository?.url ?? "",
      branch: repository?.branch ?? "main",
      authType: repository?.auth_type === "ssh_key" ? "ssh_key" : "token",
      credentialName: repository?.credential_name ?? "",
      verifySsl: repository?.verify_ssl ?? true,
      description: repository?.description ?? "",
      configPathRunning: repository?.config_path_running ?? "",
      configPathStartup: repository?.config_path_startup ?? "",
      backupMarkerKey: repository?.backup_marker_key ?? "",
      webhookSecret: "",
      webhookAutoDeploy: repository?.webhook_auto_deploy ?? false,
    });
  }, [open, repository, reset]);

  const credentialsOfType = (credentialsData?.credentials ?? []).filter(
    (cred) => cred.type === credentialTypeForAuth(authType),
  );
  const hasPrivateOnly =
    credentialsOfType.length > 0 &&
    credentialsOfType.every((cred) => cred.visibility !== "global");

  const onSubmit = useCallback(
    (values: RepositoryFormValues) => {
      const webhookSecret = values.webhookSecret?.trim() ?? "";
      const payload: GitRepositoryUpsertPayload = {
        name: values.name.trim(),
        category: values.category,
        url: values.url.trim(),
        branch: values.branch.trim(),
        auth_type: values.authType,
        credential_name: values.credentialName || null,
        verify_ssl: values.verifySsl,
        description: values.description?.trim() || null,
        // An empty string clears a stored template on update (omitting would keep it); only
        // device_configs repositories may carry one, so other categories always send "".
        config_path_running:
          values.category === "device_configs"
            ? (values.configPathRunning?.trim() ?? "")
            : "",
        config_path_startup:
          values.category === "device_configs"
            ? (values.configPathStartup?.trim() ?? "")
            : "",
        backup_marker_key:
          values.category === "device_configs"
            ? (values.backupMarkerKey?.trim() ?? "")
            : "",
        webhook_auto_deploy: values.webhookAutoDeploy,
        // On edit, an empty field means "keep the stored secret" — only send it
        // when the user typed something. On create, send it (or empty).
        ...(webhookSecret || !isEdit ? { webhook_secret: webhookSecret } : {}),
      };

      if (isEdit && repository) {
        updateRepository.mutate(
          { id: repository.id, data: payload },
          { onSuccess: onClose },
        );
      } else {
        createRepository.mutate(payload, { onSuccess: onClose });
      }
    },
    [createRepository, isEdit, onClose, repository, updateRepository],
  );

  const handleTestConnection = useCallback(() => {
    const values = getValues();
    const payload: GitConnectionTestPayload = {
      url: values.url.trim(),
      branch: values.branch.trim(),
      auth_type: values.authType,
      credential_name: values.credentialName || null,
      verify_ssl: values.verifySsl,
    };
    testConnection.mutate(payload);
  }, [getValues, testConnection]);

  const isSaving = createRepository.isPending || updateRepository.isPending;

  const [copiedWebhookUrl, setCopiedWebhookUrl] = useState(false);
  const webhookUrl =
    isEdit && repository && typeof window !== "undefined"
      ? `${window.location.origin}/api/proxy/webhooks/git/${repository.id}`
      : null;
  const copyWebhookUrl = useCallback(() => {
    if (!webhookUrl) return;
    void navigator.clipboard?.writeText(webhookUrl).then(() => {
      setCopiedWebhookUrl(true);
      setTimeout(() => setCopiedWebhookUrl(false), 1500);
    });
  }, [webhookUrl]);

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="flex max-h-[85vh] flex-col sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {isEdit ? "Edit Git repository" : "Add Git repository"}
          </DialogTitle>
          <DialogDescription>
            Referenced by ID from workflow steps (git-clone, get-git-devices, …)
            and, when category is &quot;Workflow Version Control&quot;, by the
            workflow Manage dialog.
          </DialogDescription>
        </DialogHeader>

        <form
          className="flex min-h-0 flex-1 flex-col"
          onSubmit={handleSubmit(onSubmit)}
        >
          <div className="flex-1 space-y-4 overflow-y-auto px-1 py-1">
            <div className="space-y-2">
              <Label htmlFor="git-repo-name">Name</Label>
              <Input
                id="git-repo-name"
                placeholder="network-configs"
                {...register("name")}
              />
              {errors.name ? (
                <p className="text-xs text-destructive">
                  {errors.name.message}
                </p>
              ) : null}
            </div>

            <div className="space-y-2">
              <Label htmlFor="git-repo-category">Category</Label>
              <Controller
                control={control}
                name="category"
                render={({ field }) => (
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="git-repo-category">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {GIT_CATEGORIES.map((category) => (
                        <SelectItem key={category.value} value={category.value}>
                          {category.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              />
              {category === "templates" ? (
                <p className="text-xs text-muted-foreground">
                  Your own TextFSM templates: an <code>index</code> file (ntc-templates
                  format) at the root or in <code>templates/</code>, with the{" "}
                  <code>.textfsm</code> files beside it. They win over ntc-templates.
                  TTP templates go in a <code>ttp/</code> folder. Press Sync after you
                  push a change. Only one such repository can be active.
                </p>
              ) : null}
            </div>

            <div className="space-y-2">
              <Label htmlFor="git-repo-url">Repository URL</Label>
              <Input
                id="git-repo-url"
                placeholder="https://github.com/org/repo.git"
                {...register("url")}
              />
              {errors.url ? (
                <p className="text-xs text-destructive">{errors.url.message}</p>
              ) : null}
            </div>

            <div className="space-y-2">
              <Label htmlFor="git-repo-branch">Branch</Label>
              <Input
                id="git-repo-branch"
                placeholder="main"
                {...register("branch")}
              />
              {errors.branch ? (
                <p className="text-xs text-destructive">
                  {errors.branch.message}
                </p>
              ) : null}
            </div>

            <div className="space-y-2">
              <Label htmlFor="git-repo-auth-type">Authentication</Label>
              <Controller
                control={control}
                name="authType"
                render={({ field }) => (
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="git-repo-auth-type">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="token">Token / password</SelectItem>
                      <SelectItem value="ssh_key">SSH key</SelectItem>
                    </SelectContent>
                  </Select>
                )}
              />
            </div>

            <div className="space-y-2">
              <Label htmlFor="git-repo-credential">Credential</Label>
              <Controller
                control={control}
                name="credentialName"
                render={({ field }) => (
                  <Select
                    value={field.value || ""}
                    onValueChange={field.onChange}
                  >
                    <SelectTrigger id="git-repo-credential">
                      <SelectValue placeholder="Select a credential" />
                    </SelectTrigger>
                    <SelectContent>
                      {credentialsOfType.length === 0 ? (
                        <div className="px-2 py-1.5 text-xs text-muted-foreground">
                          No {authType === "ssh_key" ? "SSH key" : "token"}{" "}
                          credentials found. Add one in Settings → Credentials.
                        </div>
                      ) : (
                        credentialsOfType.map((cred) => (
                          <SelectItem
                            key={cred.id}
                            value={cred.name}
                            disabled={cred.visibility !== "global"}
                          >
                            {cred.name} ({cred.username})
                            {cred.visibility !== "global"
                              ? " — private, must be global"
                              : ""}
                          </SelectItem>
                        ))
                      )}
                    </SelectContent>
                  </Select>
                )}
              />
              <p className="text-xs text-muted-foreground">
                Only <strong>global</strong> credentials are usable here — Git
                operations run in the background, not as the signed-in user, so
                private credentials are not readable.
                {hasPrivateOnly
                  ? " Edit the credential in Settings → Credentials and turn on “Make this credential global”."
                  : ""}
              </p>
            </div>

            <div className="space-y-2">
              <Label htmlFor="git-repo-description">
                Description (optional)
              </Label>
              <Input
                id="git-repo-description"
                placeholder="Optional"
                {...register("description")}
              />
            </div>

            {category === "device_configs" ? (
              <div className="space-y-3 rounded-lg border px-4 py-3">
                <div>
                  <p className="text-sm font-medium">Config backup paths</p>
                  <p className="text-xs text-muted-foreground">
                    Where a device&apos;s backed-up configuration lives in this
                    repository. Ask the Net reads it from here without opening an
                    SSH session. Placeholders: {"{device.name}"},{" "}
                    {"{nautobot.location.name}"}, {"{nautobot.role.name}"}.
                    Example:{" "}
                    {"{nautobot.location.name}/{device.name}.running.cfg"}
                  </p>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="git-repo-config-path-running">
                    Running config path (optional)
                  </Label>
                  <Input
                    id="git-repo-config-path-running"
                    className="font-mono text-xs"
                    placeholder="{nautobot.location.name}/{device.name}.running.cfg"
                    {...register("configPathRunning")}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="git-repo-config-path-startup">
                    Startup config path (optional)
                  </Label>
                  <Input
                    id="git-repo-config-path-startup"
                    className="font-mono text-xs"
                    placeholder="{nautobot.location.name}/{device.name}.startup.cfg"
                    {...register("configPathStartup")}
                  />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="git-repo-backup-marker-key">
                    Backup marker key (optional)
                  </Label>
                  <Input
                    id="git-repo-backup-marker-key"
                    className="font-mono text-xs"
                    placeholder="backup_checked"
                    {...register("backupMarkerKey")}
                  />
                  <p className="text-xs text-muted-foreground">
                    Storage key the backup workflow writes with Store in DB. Ask
                    the Net reads from it when a device was last checked; this is
                    the last successful backup only if the workflow stores it
                    after the backup succeeded.
                  </p>
                </div>
              </div>
            ) : null}

            <div className="flex items-center justify-between rounded-lg border px-4 py-3">
              <div>
                <Label htmlFor="git-repo-verify-ssl" className="mb-0">
                  Verify TLS certificate
                </Label>
                <p className="text-xs text-muted-foreground">
                  Disable for self-signed Git server certificates.
                </p>
              </div>
              <Controller
                control={control}
                name="verifySsl"
                render={({ field }) => (
                  <Switch
                    id="git-repo-verify-ssl"
                    checked={field.value}
                    onCheckedChange={field.onChange}
                  />
                )}
              />
            </div>

            <div className="flex items-center justify-between rounded-lg border border-dashed px-4 py-3">
              <p className="text-xs text-muted-foreground">
                Test with the URL, branch, and credential entered above.
              </p>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={testConnection.isPending}
                onClick={handleTestConnection}
              >
                {testConnection.isPending ? "Testing…" : "Test connection"}
              </Button>
            </div>

            <div className="space-y-3 rounded-lg border px-4 py-3">
              <div>
                <Label className="mb-0">Inbound webhook (CI/CD pipeline)</Label>
                <p className="text-xs text-muted-foreground">
                  Lets GitHub/GitLab advance a staged change request. See
                  doc/CICD_PIPELINE.md.
                </p>
              </div>

              <div className="space-y-2">
                <Label htmlFor="git-repo-webhook-secret">
                  Webhook secret
                  {isEdit && repository?.has_webhook_secret ? " (set — leave blank to keep)" : ""}
                </Label>
                <Input
                  id="git-repo-webhook-secret"
                  type="password"
                  autoComplete="new-password"
                  placeholder={
                    isEdit && repository?.has_webhook_secret ? "••••••••" : "GitHub HMAC secret / GitLab token"
                  }
                  {...register("webhookSecret")}
                />
              </div>

              <div className="flex items-center justify-between">
                <div>
                  <Label htmlFor="git-repo-webhook-auto-deploy" className="mb-0">
                    Auto-deploy on webhook
                  </Label>
                  <p className="text-xs text-muted-foreground">
                    On: a verified webhook queues the deploy run immediately. Off: it
                    only marks the change request reviewed.
                  </p>
                </div>
                <Controller
                  control={control}
                  name="webhookAutoDeploy"
                  render={({ field }) => (
                    <Switch
                      id="git-repo-webhook-auto-deploy"
                      checked={field.value}
                      onCheckedChange={field.onChange}
                    />
                  )}
                />
              </div>

              {webhookUrl ? (
                <div className="space-y-1.5">
                  <Label htmlFor="git-repo-webhook-url">Webhook URL</Label>
                  <div className="flex gap-2">
                    <Input
                      id="git-repo-webhook-url"
                      readOnly
                      value={webhookUrl}
                      className="font-mono text-xs"
                    />
                    <Button type="button" size="sm" variant="outline" onClick={copyWebhookUrl}>
                      {copiedWebhookUrl ? "Copied" : "Copy"}
                    </Button>
                  </div>
                </div>
              ) : (
                <p className="text-xs text-muted-foreground">
                  Save the repository to get its webhook URL.
                </p>
              )}
            </div>
          </div>

          <DialogFooter className="shrink-0 pt-4">
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button disabled={isSaving} type="submit">
              {isSaving ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
