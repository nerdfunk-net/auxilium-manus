"use client";

import { Trash2 } from "lucide-react";
import { useCallback, useMemo } from "react";

import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type {
  NautobotContacts,
  NautobotNamedObject,
} from "@/hooks/queries/use-nautobot-contacts-query";

import type { Assignment, AssignmentKind } from "./config";

interface PickerProps {
  label: string;
  value: string;
  /** Shown while the options are not loaded (or the object is gone). */
  savedName: string;
  options: NautobotNamedObject[];
  onSelect: (id: string, name: string) => void;
}

function Picker({ label, value, savedName, options, onSelect }: PickerProps) {
  const items = useMemo(() => {
    const known = options.some((option) => option.id === value);
    return !value || known ? options : [{ id: value, name: savedName }, ...options];
  }, [options, savedName, value]);
  const handleChange = useCallback(
    (id: string) =>
      onSelect(id, items.find((item) => item.id === id)?.name ?? ""),
    [items, onSelect],
  );

  return (
    <Select value={value} onValueChange={handleChange}>
      <SelectTrigger
        className="h-8 text-xs focus:ring-step/40"
        aria-label={label}
      >
        <SelectValue placeholder={label} />
      </SelectTrigger>
      <SelectContent>
        {items.map((item) => (
          <SelectItem key={item.id} value={item.id} className="text-xs">
            {item.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

interface AssignmentRowProps {
  index: number;
  assignment: Assignment;
  targets: NautobotContacts;
  roles: NautobotNamedObject[];
  statuses: NautobotNamedObject[];
  onChange: (index: number, next: Assignment) => void;
  onRemove: (index: number) => void;
}

export function AssignmentRow({
  index,
  assignment,
  targets,
  roles,
  statuses,
  onChange,
  onRemove,
}: AssignmentRowProps) {
  const number = index + 1;
  const handleKind = useCallback(
    (kind: string) =>
      onChange(index, {
        ...assignment,
        kind: kind as AssignmentKind,
        id: "",
        name: "",
      }),
    [assignment, index, onChange],
  );
  const handleTarget = useCallback(
    (id: string, name: string) => onChange(index, { ...assignment, id, name }),
    [assignment, index, onChange],
  );
  const handleRole = useCallback(
    (role_id: string, role_name: string) =>
      onChange(index, { ...assignment, role_id, role_name }),
    [assignment, index, onChange],
  );
  const handleStatus = useCallback(
    (status_id: string, status_name: string) =>
      onChange(index, { ...assignment, status_id, status_name }),
    [assignment, index, onChange],
  );
  const handleRemove = useCallback(() => onRemove(index), [index, onRemove]);

  return (
    <div className="space-y-1.5 rounded-md border p-2">
      <div className="flex items-center gap-1.5">
        <Select value={assignment.kind} onValueChange={handleKind}>
          <SelectTrigger
            className="h-8 text-xs focus:ring-step/40"
            aria-label={`Type ${number}`}
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="contact" className="text-xs">
              Contact
            </SelectItem>
            <SelectItem value="team" className="text-xs">
              Team
            </SelectItem>
          </SelectContent>
        </Select>
        <Button
          type="button"
          variant="outline"
          size="icon"
          className="size-8 shrink-0"
          title={`Remove entry ${number}`}
          aria-label={`Remove entry ${number}`}
          onClick={handleRemove}
        >
          <Trash2 className="size-3.5" aria-hidden />
        </Button>
      </div>
      <Picker
        label={`${assignment.kind === "team" ? "Team" : "Contact"} ${number}`}
        value={assignment.id}
        savedName={assignment.name}
        options={assignment.kind === "team" ? targets.teams : targets.contacts}
        onSelect={handleTarget}
      />
      <Picker
        label={`Role ${number}`}
        value={assignment.role_id}
        savedName={assignment.role_name}
        options={roles}
        onSelect={handleRole}
      />
      <Picker
        label={`Status ${number}`}
        value={assignment.status_id}
        savedName={assignment.status_name}
        options={statuses}
        onSelect={handleStatus}
      />
    </div>
  );
}
