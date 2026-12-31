"use client";

import { type ReactNode, useCallback, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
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

import type { NameCheckResult, SaveAsValues, Visibility } from "./types";

const saveAsSchema = z.object({
  name: z.string().min(1, "Name is required").max(255),
  description: z.string().max(2000).optional(),
  folder: z.string().max(500).optional(),
  visibility: z.enum(["public", "private"]),
});

type SaveAsFormValues = z.infer<typeof saveAsSchema>;

interface SaveAsDialogProps {
  open: boolean;
  title: string;
  description: string;
  /** Singular, as in `A ${noun} with this name already exists.` */
  noun: string;
  namePlaceholder: string;
  idPrefix: string;
  defaultName?: string;
  defaultDescription?: string;
  defaultFolder?: string;
  defaultVisibility?: Visibility;
  isSaving?: boolean;
  checkName: (input: {
    name: string;
    folder: string;
    visibility: string;
  }) => Promise<NameCheckResult>;
  onSave: (values: SaveAsValues) => void;
  /** Left out where a taken name cannot be overwritten (renaming). */
  onOverwrite?: (values: SaveAsValues, existingId: number) => void;
  onClose: () => void;
  /** More fields of one kind of item, shown under the shared ones. */
  children?: ReactNode;
}

export function SaveAsDialog({
  open,
  title,
  description,
  noun,
  namePlaceholder,
  idPrefix,
  defaultName = "",
  defaultDescription = "",
  defaultFolder = "/",
  defaultVisibility = "private",
  isSaving = false,
  checkName,
  onSave,
  onOverwrite,
  onClose,
  children,
}: SaveAsDialogProps) {
  const [pendingOverwrite, setPendingOverwrite] = useState<{
    message: string;
    existingId: number;
    values: SaveAsValues;
  } | null>(null);
  // The name is taken but the server named no workflow to overwrite: say why, offer nothing.
  const [unavailableMessage, setUnavailableMessage] = useState<string | null>(null);
  const [isChecking, setIsChecking] = useState(false);

  const clearNameConflict = useCallback(() => {
    setPendingOverwrite(null);
    setUnavailableMessage(null);
  }, []);

  const {
    register,
    handleSubmit,
    setValue,
    control,
    formState: { errors },
  } = useForm<SaveAsFormValues>({
    resolver: zodResolver(saveAsSchema),
    values: {
      name: defaultName,
      description: defaultDescription,
      folder: defaultFolder,
      visibility: defaultVisibility,
    },
  });

  const visibility = useWatch({ control, name: "visibility" });

  const onSubmit = useCallback(
    async (formValues: SaveAsFormValues) => {
      clearNameConflict();
      setIsChecking(true);
      // The name check treats an empty folder as "/", but an overwrite stores whatever it
      // is sent; sending the same normalised value keeps both on one folder.
      const values = { ...formValues, folder: formValues.folder || "/" };
      try {
        const check = await checkName({
          name: values.name,
          folder: values.folder,
          visibility: values.visibility,
        });
        if (!check.available) {
          if (check.existing_id != null && onOverwrite) {
            setPendingOverwrite({
              message: check.message ?? `A ${noun} with this name already exists.`,
              existingId: check.existing_id,
              values,
            });
          } else {
            setUnavailableMessage(check.message ?? "This name is not available.");
          }
          return;
        }
      } catch {
        // Ignore check errors and let the save attempt handle it
      } finally {
        setIsChecking(false);
      }
      onSave(values);
    },
    [checkName, noun, onSave, onOverwrite, clearNameConflict],
  );

  return (
    <Dialog open={open} onOpenChange={(isOpen) => !isOpen && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit(onSubmit)} className="grid gap-4 py-2">
          <div className="grid gap-1.5">
            <Label htmlFor={`${idPrefix}-name`}>Name</Label>
            <Input
              id={`${idPrefix}-name`}
              placeholder={namePlaceholder}
              {...register("name", {
                onChange: () => clearNameConflict(),
              })}
            />
            {errors.name ? (
              <p className="text-xs text-destructive">{errors.name.message}</p>
            ) : null}
            {unavailableMessage ? (
              <p className="text-xs text-destructive">{unavailableMessage}</p>
            ) : null}
            {pendingOverwrite ? (
              <div className="rounded-md border border-destructive/50 bg-destructive/10 p-3 text-xs">
                <p className="text-destructive">{pendingOverwrite.message}</p>
                <div className="mt-2 flex gap-2">
                  <Button
                    type="button"
                    size="sm"
                    variant="destructive"
                    onClick={() => onOverwrite?.(pendingOverwrite.values, pendingOverwrite.existingId)}
                  >
                    Overwrite
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => clearNameConflict()}
                  >
                    Choose different name
                  </Button>
                </div>
              </div>
            ) : null}
          </div>

          <div className="grid gap-1.5">
            <Label htmlFor={`${idPrefix}-description`}>Description</Label>
            <Input
              id={`${idPrefix}-description`}
              placeholder="Optional description"
              {...register("description")}
            />
          </div>

          <div className="grid gap-1.5">
            <Label htmlFor={`${idPrefix}-folder`}>Folder</Label>
            <Input
              id={`${idPrefix}-folder`}
              placeholder="/"
              {...register("folder", {
                onChange: () => clearNameConflict(),
              })}
            />
          </div>

          <div className="grid gap-1.5">
            <Label htmlFor={`${idPrefix}-visibility`}>Visibility</Label>
            <Select
              value={visibility}
              onValueChange={(v) => {
                setValue("visibility", v as Visibility);
                clearNameConflict();
              }}
            >
              <SelectTrigger id={`${idPrefix}-visibility`}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="private">Private</SelectItem>
                <SelectItem value="public">Public</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {children}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={isSaving || isChecking}>
              {isChecking ? "Checking…" : isSaving ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
