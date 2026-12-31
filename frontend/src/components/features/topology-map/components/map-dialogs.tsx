"use client";

import { ConflictDialog } from "@/components/shared/saved-items/conflict-dialog";
import { DiscardDialog } from "@/components/shared/saved-items/discard-dialog";
import { SaveAsDialog } from "@/components/shared/saved-items/save-as-dialog";

import type { MapPersistence } from "../hooks/use-map-persistence";
import { MapOpenDialog } from "./map-open-dialog";

/** The dialogs of saving and opening; only the one in use is mounted. */
export function MapDialogs({ persistence }: { persistence: MapPersistence }) {
  const { dialog, setDialog, savedMap } = persistence;
  const close = () => setDialog(null);

  return (
    <>
      {dialog === "open" || dialog === "manage" ? (
        <MapOpenDialog persistence={persistence} manage={dialog === "manage"} />
      ) : null}
      {dialog === "save-as" ? (
        <SaveAsDialog
          open
          title="Save Map As"
          description="Save the current map with a name and location."
          noun="map"
          namePlaceholder="My map"
          idPrefix="map"
          defaultName={savedMap?.name}
          defaultDescription={savedMap?.description}
          defaultFolder={savedMap?.folder}
          defaultVisibility={savedMap?.visibility}
          isSaving={persistence.isSaving}
          checkName={persistence.checkName}
          onSave={(values) => void persistence.saveAs(values)}
          onOverwrite={(values, id) => void persistence.saveAs(values, id)}
          onClose={close}
        />
      ) : null}
      <ConflictDialog
        open={dialog === "conflict"}
        title="This map changed"
        description="A newer version was saved after you opened it. Reload to discard your changes, save your map as a new one, or overwrite the newer version."
        saveAsNewLabel="Save as new map"
        onOpenChange={(open) => !open && close()}
        onReload={() => savedMap && void persistence.open(savedMap.id)}
        onSaveAsNew={() => setDialog("save-as")}
        onOverwrite={() => void persistence.save(true)}
      />
      <DiscardDialog
        open={dialog === "discard-for-new" || dialog === "discard-for-open"}
        confirmLabel="Discard"
        onCancel={close}
        onConfirm={() =>
          dialog === "discard-for-new"
            ? persistence.confirmNew()
            : setDialog("open")
        }
      >
        This map has unsaved changes. They will be lost.
      </DiscardDialog>
    </>
  );
}
