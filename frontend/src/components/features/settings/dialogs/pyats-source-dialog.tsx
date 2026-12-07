"use client";

import { usePyATSSourcesMutations } from "@/hooks/queries/use-pyats-sources-mutations";

import {
  ShimSourceDialog,
  type ShimDialogText,
  type ShimSourceDialogProps,
  type ShimSourceEditValue,
} from "./shim-source-dialog";

export type PyATSSourceEditValue = ShimSourceEditValue;

const TEXT: ShimDialogText = {
  name: "pyATS",
  idPrefix: "pyats",
  sourceIdExample: "lab-pyats",
  urlExample: "http://pyats-shim:8100",
  createDescription:
    "Choose a unique source ID (e.g. lab-pyats). Points at a pyATS shim container; the bearer token comes from a credential in the vault.",
  testHint: "Checks the shim's HTTP layer, then whether pyATS is functional inside it.",
  defaultTimeout: 30,
  maxTimeout: 120,
};

export function PyATSSourceDialog(props: ShimSourceDialogProps) {
  const { testConnection } = usePyATSSourcesMutations();
  return <ShimSourceDialog {...props} text={TEXT} testConnection={testConnection} />;
}
