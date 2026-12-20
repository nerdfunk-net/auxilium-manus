"use client";

import { CredentialVisibilityBadge } from "@/components/features/settings/credentials/components/credential-visibility-badge";
import type { Credential } from "@/components/features/settings/credentials/types";
import type { CredentialVisibility } from "@/components/features/settings/credentials/types";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

import type { CredentialRemapRequirement } from "../utils/workflow-import";

interface WorkflowImportCredentialRemapProps {
  requirements: CredentialRemapRequirement[];
  credentials: Credential[];
  value: Record<string, string>;
  onChange: (oldName: string, newName: string) => void;
  isLoading?: boolean;
  /** The credential list could not be fetched (for example a 403). */
  loadFailed?: boolean;
}

/** Mirrors backend/workflow_steps/common/credential_resolver.py's acceptance
 * rules: resolve_ssh_credential only accepts "ssh", resolve_generic_credential
 * accepts "ssh" or "generic", resolve_shared_secret_credential only accepts
 * "shared_secret". */
function credentialMatchesType(
  credential: Credential,
  requiredType: CredentialRemapRequirement["credentialType"],
): boolean {
  if (requiredType === "generic") {
    return credential.type === "ssh" || credential.type === "generic";
  }
  if (requiredType === "generic_only") return credential.type === "generic";
  return credential.type === requiredType;
}

export function WorkflowImportCredentialRemap({
  requirements,
  credentials,
  value,
  onChange,
  isLoading = false,
  loadFailed = false,
}: WorkflowImportCredentialRemapProps) {
  return (
    <div className="grid gap-3 rounded-md border p-3">
      <div className="grid gap-1">
        <Label>Credential mapping</Label>
        <p className="text-xs text-muted-foreground">
          A credential of the same name that you can use is preselected. Choose a
          replacement for each that belongs to another user or is not available
          in your vault, or to use a different one.
        </p>
      </div>
      {isLoading ? (
        <p className="text-xs text-muted-foreground">Loading credentials…</p>
      ) : (
        requirements.map((requirement) => {
          const options = credentials.filter((credential) =>
            credentialMatchesType(credential, requirement.credentialType),
          );
          return (
            <div key={requirement.name} className="grid gap-1.5">
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <span className="font-mono font-medium">{requirement.name}</span>
                <Badge className="h-4 rounded px-1 text-[10px]" variant="outline">
                  {requirement.credentialType}
                </Badge>
                {requirement.visibility === "unknown" ? (
                  <Badge
                    className="h-4 rounded px-1 text-[10px]"
                    variant="secondary"
                  >
                    Unknown
                  </Badge>
                ) : (
                  <CredentialVisibilityBadge
                    className="h-4 rounded px-1 text-[10px]"
                    visibility={requirement.visibility as CredentialVisibility}
                  />
                )}
                {requirement.exists ? (
                  <span className="text-muted-foreground">exists here, preselected</span>
                ) : null}
                {requirement.owner_username ? (
                  <span className="text-muted-foreground">
                    owner: {requirement.owner_username}
                  </span>
                ) : null}
              </div>
              {options.length === 0 ? (
                <p className="text-xs text-warning-foreground">
                  {loadFailed
                    ? "The credential list could not be loaded, probably because you don't have permission to view credentials. Ask an administrator for access."
                    : `No ${requirement.credentialType} credentials available. Add one in Settings → Credentials first.`}
                </p>
              ) : (
                <Select
                  value={value[requirement.name] ?? ""}
                  onValueChange={(selected) => onChange(requirement.name, selected)}
                >
                  <SelectTrigger className="h-8 text-xs">
                    <SelectValue placeholder="Select replacement credential" />
                  </SelectTrigger>
                  <SelectContent>
                    {options.map((credential) => (
                      <SelectItem key={credential.id} value={credential.name}>
                        {credential.name} ({credential.username}) ·{" "}
                        {credential.visibility === "global" ? "Global" : "Private"}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
          );
        })
      )}
    </div>
  );
}
