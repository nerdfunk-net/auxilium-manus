"use client";

import { useTtpSourcesMutations } from "@/hooks/queries/use-ttp-sources-mutations";

import {
  ShimSourceDialog,
  type ShimDialogText,
  type ShimSourceDialogProps,
  type ShimSourceEditValue,
} from "./shim-source-dialog";

export type TtpSourceEditValue = ShimSourceEditValue;

const TEXT: ShimDialogText = {
  name: "TTP",
  idPrefix: "ttp",
  sourceIdExample: "lab-ttp",
  urlExample: "http://ttp-shim:8101",
  createDescription:
    "Choose a unique source ID (e.g. lab-ttp). Points at the TTP shim container; the bearer token comes from a credential in the vault.",
  testHint: "Checks that the shim answers and accepts the token.",
  defaultTimeout: 90,
  maxTimeout: 300,
};

export function TtpSourceDialog(props: ShimSourceDialogProps) {
  const { testConnection } = useTtpSourcesMutations();
  return <ShimSourceDialog {...props} text={TEXT} testConnection={testConnection} />;
}
