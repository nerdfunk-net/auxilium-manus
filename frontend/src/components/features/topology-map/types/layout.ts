/** A map arranged by a layout template (backend `models/topology_maps.py::SavedLayout`). */
export type TemplateId =
  "three-tier" | "spine-leaf" | "campus-edge" | "ha-campus";

export interface AppliedLayout {
  template: TemplateId;
}

export interface DeviceFunction {
  function: string;
  /** The number of the rule that decided, from 1; `null` when none matched. */
  rule: number | null;
  /** Why the rules could not look at everything about this device. */
  note?: string | null;
}
