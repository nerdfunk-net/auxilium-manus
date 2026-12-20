"use client";

import { useCallback, useMemo } from "react";

import type {
  PersistedCanvasNode,
  WorkflowCanvasEdge,
} from "@/components/features/workflows/types/workflow-canvas";
import type {
  PluginConfigPanelProps,
  PluginUIComponent,
} from "@/components/features/workflows/types/plugin-ui";
import { useCredentialsQuery } from "@/components/features/settings/credentials/hooks/use-credentials-query";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import { CheckboxField } from "../shared/checkbox-field";
import { PlaceholderField } from "../shared/placeholder-field";
import { SwitchField } from "../shared/switch-field";
import { HeadersEditor, type WebhookHeader } from "./headers-editor";
import { SendWebhookHelpPanel } from "./help-panel";

// Mirrors backend workflow_steps/send_webhook/config.py get_config(): the panel shows these and
// writes only when the user edits.
const DEFAULTS = {
  method: "POST",
  auth_type: "none",
  auth_header_name: "X-API-Key",
  body_type: "json",
  timeout_seconds: 10,
} as const;

const METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"] as const;
const AUTH_TYPES = [
  { value: "none", label: "None" },
  { value: "basic", label: "Basic (username + password)" },
  { value: "bearer", label: "Bearer token" },
  { value: "header", label: "API key in a header" },
] as const;
const BODY_TYPES = [
  { value: "none", label: "No body" },
  { value: "json", label: "JSON" },
  { value: "text", label: "Plain text" },
  { value: "form", label: "Form (key=value lines)" },
] as const;

const EMPTY_NODES: PersistedCanvasNode[] = [];
const EMPTY_EDGES: WorkflowCanvasEdge[] = [];
const EMPTY_HEADERS: WebhookHeader[] = [];

function text(
  config: Record<string, unknown>,
  key: string,
  fallback = "",
): string {
  const raw = config[key];
  return typeof raw === "string" ? raw : fallback;
}

function flag(
  config: Record<string, unknown>,
  key: string,
  fallback: boolean,
): boolean {
  const raw = config[key];
  if (typeof raw === "boolean") return raw;
  if (typeof raw === "string")
    return raw.trim().toLowerCase() === "true"
      ? true
      : raw.trim().toLowerCase() === "false"
        ? false
        : fallback;
  return fallback;
}

function headersFrom(config: Record<string, unknown>): WebhookHeader[] {
  const raw = config.headers;
  if (!Array.isArray(raw)) return EMPTY_HEADERS;
  return raw.map((entry) => {
    const item = (entry ?? {}) as Record<string, unknown>;
    return {
      name: typeof item.name === "string" ? item.name : "",
      value: typeof item.value === "string" ? item.value : "",
    };
  });
}

interface SimpleSelectProps {
  label: string;
  value: string;
  onValueChange: (value: string) => void;
  options: readonly { value: string; label: string }[];
}

function SimpleSelect({
  label,
  value,
  onValueChange,
  options,
}: SimpleSelectProps) {
  return (
    <div className="space-y-1.5">
      <span className="font-mono text-xs font-medium">{label}</span>
      <Select value={value} onValueChange={onValueChange}>
        <SelectTrigger className="h-8 text-xs" aria-label={label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((option) => (
            <SelectItem
              key={option.value}
              value={option.value}
              className="text-xs"
            >
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

interface CredentialPickerProps {
  authType: string;
  value: string;
  onValueChange: (value: string) => void;
}

/** Credentials usable for the auth type: `generic` for basic, `token` for bearer / API key. */
function CredentialPicker({
  authType,
  value,
  onValueChange,
}: CredentialPickerProps) {
  const { data, isLoading } = useCredentialsQuery();
  const wanted = authType === "basic" ? "generic" : "token";
  const usable = useMemo(
    () =>
      (data?.credentials ?? []).filter(
        (credential) =>
          credential.type === wanted && credential.status !== "expired",
      ),
    [data?.credentials, wanted],
  );
  const names = usable.some((credential) => credential.name === value || !value)
    ? usable.map((credential) => credential.name)
    : [value, ...usable.map((credential) => credential.name)];

  return (
    <div className="space-y-1.5">
      <span className="font-mono text-xs font-medium">
        credential_reference
      </span>
      {isLoading ? (
        <p className="text-[11px] text-muted-foreground">
          Loading credentials…
        </p>
      ) : names.length === 0 ? (
        <p className="text-[11px] text-warning-foreground">
          No {wanted} credentials in Settings → Credentials
        </p>
      ) : (
        <Select value={value} onValueChange={onValueChange}>
          <SelectTrigger
            className="h-8 text-xs"
            aria-label="credential_reference"
          >
            <SelectValue placeholder={`Select ${wanted} credential`} />
          </SelectTrigger>
          <SelectContent>
            {names.map((name) => (
              <SelectItem key={name} value={name} className="text-xs">
                {name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {!value && !isLoading && names.length > 0 && (
        <p className="text-[11px] text-warning-foreground">Not configured</p>
      )}
    </div>
  );
}

function SendWebhookConfigPanel({
  nodeId,
  config,
  onChange,
  workflowNodes = EMPTY_NODES,
  workflowEdges = EMPTY_EDGES,
}: PluginConfigPanelProps) {
  const patch = useCallback(
    (values: Record<string, unknown>) => onChange({ ...config, ...values }),
    [config, onChange],
  );
  const authType = text(config, "auth_type", DEFAULTS.auth_type);
  const bodyType = text(config, "body_type", DEFAULTS.body_type);
  const fieldProps = { nodeId, workflowNodes, workflowEdges };

  return (
    <div className="flex flex-col gap-4">
      <PlaceholderField
        {...fieldProps}
        configKey="url"
        placeholder="https://hooks.example.com/notify?device={device.name}"
        value={text(config, "url")}
        onValueChange={(value) => patch({ url: value })}
      >
        <p className="text-[11px] leading-4 text-muted-foreground">
          Placeholders are allowed after the host only; their values are
          URL-encoded.
        </p>
      </PlaceholderField>
      <SimpleSelect
        label="method"
        value={text(config, "method", DEFAULTS.method).toUpperCase()}
        onValueChange={(value) => patch({ method: value })}
        options={METHODS.map((method) => ({ value: method, label: method }))}
      />
      <SimpleSelect
        label="auth_type"
        value={authType}
        onValueChange={(value) => patch({ auth_type: value })}
        options={AUTH_TYPES}
      />
      {authType !== "none" && (
        <CredentialPicker
          authType={authType}
          value={text(config, "credential_reference")}
          onValueChange={(value) => patch({ credential_reference: value })}
        />
      )}
      {authType === "header" && (
        <div className="space-y-1.5">
          <span className="font-mono text-xs font-medium">
            auth_header_name
          </span>
          <Input
            className="h-8 font-mono text-xs focus-visible:ring-step/40"
            aria-label="auth_header_name"
            value={text(config, "auth_header_name", DEFAULTS.auth_header_name)}
            onChange={(event) =>
              patch({ auth_header_name: event.target.value })
            }
          />
        </div>
      )}
      <HeadersEditor
        {...fieldProps}
        headers={headersFrom(config)}
        onChange={(headers) => patch({ headers })}
      />
      <SimpleSelect
        label="body_type"
        value={bodyType}
        onValueChange={(value) => patch({ body_type: value })}
        options={BODY_TYPES}
      />
      {bodyType !== "none" && (
        <PlaceholderField
          {...fieldProps}
          multiline
          optional
          configKey="body"
          placeholder={
            '{"device": "{device.name}", "ip": "{device.primary_ip4}"}'
          }
          value={text(config, "body")}
          onValueChange={(value) => patch({ body: value })}
        >
          <p className="text-[11px] leading-4 text-muted-foreground">
            {bodyType === "json"
              ? "Values are JSON-escaped; the result must be valid JSON."
              : bodyType === "form"
                ? "One key=value per line; values are URL-encoded."
                : "Sent as written."}
          </p>
        </PlaceholderField>
      )}
      <SwitchField
        id={`${nodeId}-per-device`}
        label="per_device"
        checked={flag(config, "per_device", false)}
        onCheckedChange={(checked) => patch({ per_device: checked })}
        description="One request per device (max 50) instead of one per run."
      />
      <div className="space-y-1.5">
        <span className="font-mono text-xs font-medium">timeout_seconds</span>
        <Input
          type="number"
          min={1}
          max={60}
          className="h-8 font-mono text-xs focus-visible:ring-step/40"
          aria-label="timeout_seconds"
          value={String(config.timeout_seconds ?? DEFAULTS.timeout_seconds)}
          onChange={(event) => {
            const next = Math.trunc(Number(event.target.value));
            // Keep the last valid value while the field is empty or out of range.
            if (Number.isFinite(next) && next >= 1 && next <= 60)
              patch({ timeout_seconds: next });
          }}
        />
      </div>
      <CheckboxField
        id={`${nodeId}-verify-ssl`}
        label="verify_ssl"
        checked={flag(config, "verify_ssl", true)}
        onCheckedChange={(checked) => patch({ verify_ssl: checked })}
        description="Verify the server certificate (turning it off works in development only)."
      />
    </div>
  );
}

export const SendWebhookPlugin: PluginUIComponent = {
  ConfigPanel: SendWebhookConfigPanel,
  HelpPanel: SendWebhookHelpPanel,
};
