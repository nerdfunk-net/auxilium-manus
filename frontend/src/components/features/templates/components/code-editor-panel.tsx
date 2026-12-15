"use client";

import dynamic from "next/dynamic";

import { MonacoLoading } from "@/components/ui/monaco-setup";

import type { TemplateType } from "../types";

const MonacoEditor = dynamic(() => import("@monaco-editor/react"), {
  ssr: false,
  loading: () => <MonacoLoading className="min-h-[400px]" />,
});

interface CodeEditorPanelProps {
  value: string;
  language: TemplateType;
  onChange: (value: string) => void;
}

function monacoLanguage(templateType: TemplateType): string {
  if (templateType === "jinja2") {
    return "jinja";
  }
  return "plaintext";
}

export function CodeEditorPanel({ value, language, onChange }: CodeEditorPanelProps) {
  return (
    <MonacoEditor
      height="100%"
      defaultLanguage={monacoLanguage(language)}
      language={monacoLanguage(language)}
      theme="vs-dark"
      value={value}
      onChange={(next) => onChange(next ?? "")}
      options={{
        minimap: { enabled: false },
        fontSize: 13,
        wordWrap: "on",
        scrollBeyondLastLine: false,
        automaticLayout: true,
      }}
    />
  );
}
