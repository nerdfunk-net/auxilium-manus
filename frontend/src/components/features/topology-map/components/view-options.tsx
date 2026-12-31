"use client";

import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";

import { useTopologyMapStore } from "../stores/topology-map-store";
import { OptionSelect } from "./option-select";

const DIRECTIONS = [
  { value: "LR", label: "Left to right" },
  { value: "TD", label: "Top to bottom" },
];

export function ViewOptions() {
  const view = useTopologyMapStore((state) => state.view);
  const setView = useTopologyMapStore((state) => state.setView);

  return (
    <section className="space-y-2 border-t pt-3">
      <h2 className="text-sm font-semibold">View</h2>
      <div className="flex items-center gap-2">
        <Switch
          id="topology-hide"
          checked={view.hideNeighbors}
          onCheckedChange={(hideNeighbors) => setView({ hideNeighbors })}
        />
        <Label htmlFor="topology-hide">
          Hide neighbours that were not added
        </Label>
      </div>
      <OptionSelect
        label="Direction"
        value={view.direction}
        options={DIRECTIONS}
        onChange={(direction) =>
          setView({ direction: direction as "LR" | "TD" })
        }
      />
    </section>
  );
}
