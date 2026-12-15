"use client";

import dynamic from "next/dynamic";

import { MonacoLoading } from "@/components/ui/monaco-setup";

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), {
  ssr: false,
  loading: () => <MonacoLoading />,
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
