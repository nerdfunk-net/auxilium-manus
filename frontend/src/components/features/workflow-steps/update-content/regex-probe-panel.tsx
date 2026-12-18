"use client";

import { useCallback, useMemo, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import {
  useUpdateContentProbeMutation,
  type UpdateContentProbeResult,
} from "@/hooks/queries/use-update-content-mutations";

import type { RegexFlags } from "./update-content-config";

const EMPTY_PROBE_RESULT: UpdateContentProbeResult | null = null;
const DEFAULT_SAMPLE_TEXT = "ntp server 192.168.1.10\nhostname r1\n";

interface RegexProbePanelProps {
  pattern: string;
  replacement: string;
  regexFlags: RegexFlags;
  replaceAll: boolean;
  /** A rendered-template rule: the replacement is sample text, inserted exactly as typed. */
  literal?: boolean;
}

const DEFAULT_SAMPLE_RENDERED_TEXT = "interface Loopback0\n description Rendered by Jinja\n";

function ProbeResultView({ result }: { result: UpdateContentProbeResult }) {
  return (
    <div className="space-y-2 rounded-lg border border-step-border bg-step-surface p-3 text-step-surface-foreground">
      <div className="flex items-center gap-2">
        <Badge
          className={
            result.matched
              ? "bg-step-hover text-step-foreground hover:bg-step-hover"
              : "bg-warning text-warning-foreground hover:bg-warning"
          }
        >
          {result.matched ? `${result.match_count} match(es)` : "No match"}
        </Badge>
      </div>

      {result.updated_text !== null ? (
        <div className="space-y-1">
          <p className="text-[11px] font-medium">Result</p>
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-md border bg-card p-2 font-mono text-[11px] leading-4">
            {result.updated_text}
          </pre>
        </div>
      ) : null}

      {!result.matched ? (
        <p className="text-[11px] leading-4">
          The pattern did not match the sample text. At runtime, this rule leaves the content
          unchanged and the step continues.
        </p>
      ) : null}
    </div>
  );
}

export function RegexProbePanel({
  pattern,
  replacement,
  regexFlags,
  replaceAll,
  literal = false,
}: RegexProbePanelProps) {
  const [sampleText, setSampleText] = useState(DEFAULT_SAMPLE_TEXT);
  const [renderedText, setRenderedText] = useState(DEFAULT_SAMPLE_RENDERED_TEXT);
  const [result, setResult] = useState<UpdateContentProbeResult | null>(EMPTY_PROBE_RESULT);

  const probeMutation = useUpdateContentProbeMutation();
  // useMutation returns a new object every render; only `mutateAsync` is stable.
  const { mutateAsync: probe } = probeMutation;

  const probePayload = useMemo(
    () => ({
      pattern,
      replacement: literal ? renderedText : replacement,
      regex_flags: regexFlags,
      replace_all: replaceAll,
      literal,
    }),
    [pattern, replacement, regexFlags, replaceAll, literal, renderedText],
  );

  const handleProbe = useCallback(async () => {
    const next = await probe({
      sample_text: sampleText,
      ...probePayload,
    });
    setResult(next);
  }, [probe, probePayload, sampleText]);

  return (
    <div className="space-y-4">
      {literal ? (
        <div className="space-y-2">
          <p className="text-[11px] leading-4 text-muted-foreground">
            This rule inserts the output of a Render Jinja Template step, which exists only at run
            time. Paste a sample of that output: it is inserted exactly as typed (no backrefs, no
            line break added or removed).
          </p>
          <Textarea
            value={renderedText}
            onChange={(event) => setRenderedText(event.target.value)}
            rows={4}
            className="font-mono text-xs"
            aria-label="Sample rendered template text"
          />
        </div>
      ) : (
        <p className="text-[11px] leading-4 text-muted-foreground">
          Test your rule against a sample config snippet before running the workflow. Replacements
          support Python backrefs such as <span className="font-mono">{"\\1"}</span> and{" "}
          <span className="font-mono">{"\\g<name>"}</span>.
        </p>
      )}

      <div className="space-y-2 rounded-lg border bg-background p-3">
        <Textarea
          value={sampleText}
          onChange={(event) => setSampleText(event.target.value)}
          rows={6}
          className="font-mono text-xs"
        />
        <Button
          type="button"
          size="sm"
          className="bg-step text-step-foreground hover:bg-step-hover"
          onClick={() => void handleProbe()}
          disabled={probeMutation.isPending}
        >
          Probe sample text
        </Button>
        {result ? <ProbeResultView result={result} /> : null}
        {probeMutation.error ? (
          <p className="text-[11px] text-destructive">{probeMutation.error.message}</p>
        ) : null}
      </div>
    </div>
  );
}
