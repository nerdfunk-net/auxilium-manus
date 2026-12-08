"use client";

interface NautobotListHintProps {
  sourceId: string;
  isLoading: boolean;
  isError: boolean;
  count: number;
  /** What is being listed, e.g. "tags". */
  what: string;
}

/** Says why a Nautobot list is empty; renders nothing once it has entries. */
export function NautobotListHint({
  sourceId,
  isLoading,
  isError,
  count,
  what,
}: NautobotListHintProps) {
  let text = "";
  if (!sourceId) {
    text = `Choose a Nautobot source in the step panel to list the ${what}.`;
  } else if (isLoading) {
    text = `Loading ${what}…`;
  } else if (isError) {
    text = `Could not load the ${what}.`;
  } else if (count === 0) {
    // The backend answers a failed Nautobot read with an empty list.
    text = `No ${what} found, or Nautobot could not be read.`;
  }
  return text ? <p className="text-[11px] text-muted-foreground">{text}</p> : null;
}
