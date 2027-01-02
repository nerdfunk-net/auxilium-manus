"use client";

import {
  Building2,
  Globe,
  type LucideIcon,
  Server,
  Settings,
} from "lucide-react";
import { useState } from "react";

import { CategoryButton } from "@/components/shared/category-button";
import { DiscardDialog } from "@/components/shared/saved-items/discard-dialog";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/ui/dialog";

import { FunctionSettingsPane } from "../components/function-settings-pane";
import { TemplatePane } from "../components/template-pane";
import { useDeviceFunctionDraft } from "../hooks/use-device-function-draft";
import type { Diagram } from "../types/topology-map";

interface Category {
  key: "campus" | "datacenter" | "wan" | "settings";
  label: string;
  icon: LucideIcon;
}

const CATEGORIES: Category[] = [
  { key: "campus", label: "Campus", icon: Building2 },
  { key: "datacenter", label: "Datacenter", icon: Server },
  { key: "wan", label: "WAN", icon: Globe },
  { key: "settings", label: "Settings", icon: Settings },
];

interface AutoLayoutDialogProps {
  diagram: Diagram;
  onClose: () => void;
}

/** Mounted only while open, so the category and unsaved rules start afresh every time. */
export function AutoLayoutDialog({ diagram, onClose }: AutoLayoutDialogProps) {
  const [category, setCategory] = useState<Category["key"]>("campus");
  const [asking, setAsking] = useState(false);
  const functions = useDeviceFunctionDraft();

  const close = () => {
    if (functions.isDirty) setAsking(true);
    else onClose();
  };

  return (
    <>
      <Dialog open onOpenChange={(next) => !next && close()}>
        <DialogContent className="flex h-[80vh] max-h-[720px] flex-col gap-0 p-0 sm:max-w-4xl">
          <div className="shrink-0 border-b px-5 py-3.5">
            <DialogTitle>Auto layout</DialogTitle>
            <DialogDescription className="text-xs">
              Arrange the map by what its devices do.
            </DialogDescription>
          </div>
          <div className="grid min-h-0 flex-1 grid-cols-[220px_1fr]">
            <nav
              aria-label="Layout categories"
              className="flex min-h-0 flex-col gap-0.5 overflow-y-auto border-r p-2"
            >
              {CATEGORIES.map(({ key, label, icon: Icon }) => (
                <CategoryButton
                  key={key}
                  isSelected={category === key}
                  label={label}
                  onSelect={() => setCategory(key)}
                  tile={
                    <span className="flex size-[26px] shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
                      <Icon className="size-3.5" aria-hidden />
                    </span>
                  }
                />
              ))}
            </nav>
            {category === "settings" ? (
              <FunctionSettingsPane {...functions} />
            ) : (
              <TemplatePane
                category={category}
                diagram={diagram}
                unsaved={functions.isDirty}
                onApplied={close}
              />
            )}
          </div>
        </DialogContent>
      </Dialog>
      <DiscardDialog
        open={asking}
        confirmLabel="Discard"
        onCancel={() => setAsking(false)}
        onConfirm={onClose}
      >
        Your changes to the device functions are not saved.
      </DiscardDialog>
    </>
  );
}
