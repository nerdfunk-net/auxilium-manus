"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef } from "react";

import { MonacoLoading } from "@/components/ui/monaco-setup";

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), {
  ssr: false,
  loading: () => <MonacoLoading />,
});

/** How long the first view of a hit keeps re-centring while the dialog and editor size up. */
const SETTLE_MS = 600;

interface GitCodeEditorProps {
  value: string;
  language: string;
  readOnly: boolean;
  onChange: (value: string) => void;
  /** 1-based line to scroll to and mark (a search hit); null or omitted for none. */
  highlightLine?: number | null;
}

export function GitCodeEditor({
  value,
  language,
  readOnly,
  onChange,
  highlightLine = null,
}: GitCodeEditorProps) {
  // The re-centring below outlives onMount; closing the dialog while it is still sizing must stop it.
  const stopCentering = useRef<(() => void) | null>(null);
  useEffect(() => () => stopCentering.current?.(), []);

  return (
    <MonacoEditor
      height="100%"
      language={language}
      theme="light"
      value={value}
      onMount={(editor) => {
        if (highlightLine === null) return;
        // The dialog is still opening (and the editor still sizing itself) when this runs, so the
        // centre is wrong. Centre again on every layout change of the first moments, then stop.
        const center = () => editor.revealLineInCenter(highlightLine);
        center();
        const onLayout = editor.onDidLayoutChange(center);
        const timer = window.setTimeout(() => onLayout.dispose(), SETTLE_MS);
        stopCentering.current = () => {
          window.clearTimeout(timer);
          onLayout.dispose();
        };
        // The collection follows the line while the text is edited; it is not cleared on purpose.
        editor.createDecorationsCollection([
          {
            range: {
              startLineNumber: highlightLine,
              startColumn: 1,
              endLineNumber: highlightLine,
              endColumn: 1,
            },
            options: { isWholeLine: true, className: "git-match-line" },
          },
        ]);
      }}
      onChange={(next) => {
        // A programmatic value change (refetch, saved text) is not an edit.
        if (!readOnly) onChange(next ?? "");
      }}
      options={{
        readOnly,
        minimap: { enabled: false },
        fontSize: 13,
        scrollBeyondLastLine: false,
        automaticLayout: true,
      }}
    />
  );
}
