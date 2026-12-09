import { createContext, useContext } from "react";

/** Lets a step panel tell the config modal that it wrote a seed (derived defaults) into the
 * node, so "Cancel" restores to the seeded state instead of the pre-seed one. A no-op outside
 * the modal (panel tests, other hosts). */
export const ConfigBaselineContext = createContext<() => void>(() => undefined);

export function useMarkConfigSeeded(): () => void {
  return useContext(ConfigBaselineContext);
}
