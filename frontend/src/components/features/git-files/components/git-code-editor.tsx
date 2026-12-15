"use client";

import { loader } from "@monaco-editor/react";
import dynamic from "next/dynamic";

// Self-hosted Monaco copy (see templates/components/code-editor-panel.tsx for why).
loader.config({ paths: { vs: "/vs" } });

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), {
  ssr: false,
  loading: () => (
    <div className="flex h-full min-h-[300px] items-center justify-center bg-muted/30 text-sm text-muted-foreground">
      Loading editor…
    </div>
  ),
});

interface GitCodeEditorProps {
  value: string;
  language: string;
  readOnly: boolean;
  onChange: (value: string) => void;
}

export function GitCodeEditor({ value, language, readOnly, onChange }: GitCodeEditorProps) {
  return (
    <MonacoEditor
      height="100%"
      language={language}
      theme="vs-dark"
      value={value}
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
