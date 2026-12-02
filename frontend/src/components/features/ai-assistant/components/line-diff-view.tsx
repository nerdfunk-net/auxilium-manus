import type { DiffRow } from "../utils/line-diff";

const ROW_STYLES = {
  added: "bg-primary/10",
  removed: "bg-destructive/10",
  context: "",
  gap: "text-muted-foreground italic",
} as const;

const ROW_MARKERS = {
  added: "+",
  removed: "-",
  context: " ",
  gap: " ",
} as const;

interface LineDiffViewProps {
  rows: DiffRow[];
  /** The accessible name of the diff ("Proposed changes"). */
  label: string;
}

/** The rows of a line diff (`buildLineDiff`) as plain text with +/- markers, long unchanged runs collapsed. */
export function LineDiffView({ rows, label }: LineDiffViewProps) {
  return (
    <pre
      className="max-h-72 overflow-auto rounded border bg-muted/30 font-mono text-xs"
      aria-label={label}
    >
      {rows.map((row, index) => (
        <div key={index} className={`flex px-2 ${ROW_STYLES[row.kind]}`}>
          <span className="w-4 shrink-0 select-none" aria-hidden>
            {ROW_MARKERS[row.kind]}
          </span>
          <span className="whitespace-pre-wrap break-all">
            {row.kind === "gap"
              ? `… ${row.hidden} unchanged lines …`
              : row.text}
          </span>
        </div>
      ))}
    </pre>
  );
}
