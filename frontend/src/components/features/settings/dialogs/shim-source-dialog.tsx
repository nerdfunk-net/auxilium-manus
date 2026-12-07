"use client";

import { useCallback, useEffect, useMemo, useRef } from "react";
import { Controller, useForm } from "react-hook-form";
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
import { Switch } from "@/components/ui/switch";
import { CredentialSelect } from "../credentials/components/credential-select";
import { SOURCE_ID_REGEX } from "../constants/setting-keys";
import type {
  PyATSSourceCreatePayload,
  PyATSSourceUpdatePayload,
  SourceTestConnectionPayload,
} from "../types/settings-api";

const sourceIdSchema = z
  .string()
  .min(1, "Source ID is required")
  .max(64)
  .regex(
    SOURCE_ID_REGEX,
    "Use lowercase letters, numbers, underscores, and hyphens. Must start with a letter.",
  )
  .transform((value) => value.trim().toLowerCase());

function shimSchema(maxTimeout: number) {
  return z.object({
    sourceId: sourceIdSchema,
    url: z.string().min(1, "URL is required").url("Enter a valid URL"),
    credentialId: z.number().int().positive().optional(),
    verifySsl: z.boolean(),
    timeout: z.number().min(1).max(maxTimeout),
  });
}

type ShimFormValues = z.infer<ReturnType<typeof shimSchema>>;

/** What differs between the shim sources (pyATS, TTP). */
export interface ShimDialogText {
  name: string;
  idPrefix: string;
  sourceIdExample: string;
  urlExample: string;
  createDescription: string;
  testHint: string;
  defaultTimeout: number;
  maxTimeout: number;
}

export interface ShimSourceEditValue {
  sourceId: string;
  url: string;
  verifySsl: boolean;
  timeout: number;
  credentialId: number | null;
}

export interface ShimSourceDialogProps {
  open: boolean;
  mode: "create" | "edit";
  initialValue?: ShimSourceEditValue | null;
  existingSourceIds?: string[];
  isSaving?: boolean;
  onClose: () => void;
  onCreate: (values: PyATSSourceCreatePayload) => void;
  onUpdate: (sourceId: string, values: PyATSSourceUpdatePayload) => void;
}

const EMPTY_SOURCE_IDS: string[] = [];

export function ShimSourceDialog({
  text,
  testConnection,
  open,
  mode,
  initialValue,
  existingSourceIds = EMPTY_SOURCE_IDS,
  isSaving = false,
  onClose,
  onCreate,
  onUpdate,
}: ShimSourceDialogProps & {
  text: ShimDialogText;
  testConnection: {
    mutate: (payload: SourceTestConnectionPayload) => void;
    isPending: boolean;
  };
}) {
  const schema = useMemo(() => shimSchema(text.maxTimeout), [text.maxTimeout]);

  const {
    register,
    control,
    handleSubmit,
    reset,
    getValues,
    formState: { errors },
  } = useForm<ShimFormValues>({
    resolver: zodResolver(schema),
    defaultValues: {
      sourceId: "",
      url: "",
      credentialId: undefined,
      verifySsl: false,
      timeout: text.defaultTimeout,
    },
  });

  const wasOpenRef = useRef(false);
  useEffect(() => {
    if (open && !wasOpenRef.current) {
      reset({
        sourceId: initialValue?.sourceId ?? "",
        url: initialValue?.url ?? "",
        credentialId: initialValue?.credentialId ?? undefined,
        verifySsl: initialValue?.verifySsl ?? false,
        timeout: initialValue?.timeout ?? text.defaultTimeout,
      });
    }
    wasOpenRef.current = open;
  }, [open, initialValue, reset, text.defaultTimeout]);

  const isEdit = mode === "edit";

  const onSubmit = useCallback(
    (values: ShimFormValues) => {
      if (mode === "create" && existingSourceIds.includes(values.sourceId)) {
        return;
      }

      if (mode === "create") {
        if (!values.credentialId) {
          return;
        }
        onCreate({
          source_id: values.sourceId,
          url: values.url.trim(),
          credential_id: values.credentialId,
          verify_ssl: values.verifySsl,
          timeout: values.timeout,
        });
        return;
      }

      const update: PyATSSourceUpdatePayload = {
        url: values.url.trim(),
        verify_ssl: values.verifySsl,
        timeout: values.timeout,
      };
      if (values.credentialId) {
        update.credential_id = values.credentialId;
      }
      onUpdate(initialValue?.sourceId ?? values.sourceId, update);
    },
    [existingSourceIds, initialValue?.sourceId, mode, onCreate, onUpdate],
  );

  const handleTestConnection = useCallback(() => {
    const values = getValues();
    if (isEdit && initialValue?.sourceId) {
      testConnection.mutate({ source_id: initialValue.sourceId });
      return;
    }
    if (!values.url?.trim() || !values.credentialId) {
      return;
    }
    testConnection.mutate({
      url: values.url.trim(),
      credential_id: values.credentialId,
      verify_ssl: values.verifySsl,
      timeout: values.timeout,
    });
  }, [getValues, isEdit, initialValue, testConnection]);

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>
            {isEdit ? `Edit ${text.name}: ${initialValue?.sourceId}` : `Add ${text.name}`}
          </DialogTitle>
          <DialogDescription>
            {isEdit
              ? "Update connection details. The source ID cannot be changed."
              : text.createDescription}
          </DialogDescription>
        </DialogHeader>

        <form className="space-y-4" onSubmit={handleSubmit(onSubmit)}>
          <div className="space-y-2">
            <Label htmlFor={`${text.idPrefix}-source-id`}>Source ID</Label>
            <Input
              id={`${text.idPrefix}-source-id`}
              placeholder={text.sourceIdExample}
              disabled={isEdit}
              {...register("sourceId", {
                validate: (value) => {
                  const normalized = value?.trim().toLowerCase() ?? "";
                  if (mode === "edit") {
                    return true;
                  }
                  if (existingSourceIds.includes(normalized)) {
                    return "This source ID is already in use";
                  }
                  return true;
                },
              })}
            />
            {errors.sourceId ? (
              <p className="text-xs text-destructive">{errors.sourceId.message}</p>
            ) : null}
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${text.idPrefix}-url`}>URL</Label>
            <Input
              id={`${text.idPrefix}-url`}
              placeholder={text.urlExample}
              {...register("url")}
            />
            {errors.url ? (
              <p className="text-xs text-destructive">{errors.url.message}</p>
            ) : null}
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${text.idPrefix}-credential`}>Token credential</Label>
            <Controller
              control={control}
              name="credentialId"
              render={({ field }) => (
                <CredentialSelect
                  id={`${text.idPrefix}-credential`}
                  value={field.value ?? null}
                  onChange={(next) => field.onChange(next ?? undefined)}
                  credentialType="token"
                />
              )}
            />
            {errors.credentialId ? (
              <p className="text-xs text-destructive">Select a credential.</p>
            ) : null}
          </div>

          <div className="flex items-center justify-between rounded-lg border px-4 py-3">
            <div>
              <Label htmlFor={`${text.idPrefix}-verify-ssl`} className="mb-0">
                Verify TLS certificate
              </Label>
              <p className="text-xs text-muted-foreground">
                Leave off for the default plain-HTTP shim on the internal Docker network.
              </p>
            </div>
            <Controller
              control={control}
              name="verifySsl"
              render={({ field }) => (
                <Switch
                  id={`${text.idPrefix}-verify-ssl`}
                  checked={field.value}
                  onCheckedChange={field.onChange}
                />
              )}
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor={`${text.idPrefix}-timeout`}>Timeout (seconds)</Label>
            <Input
              id={`${text.idPrefix}-timeout`}
              type="number"
              min={1}
              max={text.maxTimeout}
              {...register("timeout", { valueAsNumber: true })}
            />
            {errors.timeout ? (
              <p className="text-xs text-destructive">{errors.timeout.message}</p>
            ) : null}
          </div>

          <div className="flex items-center justify-between rounded-lg border border-dashed px-4 py-3">
            <p className="text-xs text-muted-foreground">
              {text.testHint}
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

          <DialogFooter>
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
