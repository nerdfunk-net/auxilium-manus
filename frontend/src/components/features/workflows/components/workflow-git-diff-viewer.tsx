"use client";

import dynamic from "next/dynamic";
import { useEffect, useRef } from "react";
import { loader, type DiffOnMount } from "@monaco-editor/react";

// Self-hosted Monaco copy — see code-editor-panel.tsx for why this is
// required (the default jsdelivr CDN loader fails silently offline).
loader.config({ paths: { vs: "/vs" } });

const MonacoDiffEditor = dynamic(
  () => import("@monaco-editor/react").then((mod) => mod.DiffEditor),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full min-h-[300px] items-center justify-center bg-muted/30 text-sm text-muted-foreground">
        Loading diff…
      </div>
    ),
  },
);

interface WorkflowGitDiffViewerProps {
  original: string;
  modified: string;
  /** Monaco language id; workflows are JSON, the Git Files page guesses it from the file name. */
  language?: string;
  /** false renders one unified (inline) column instead of two. */
  sideBySide?: boolean;
  /** Collapse the unchanged regions so only the changes (and a little context) show. */
  hideUnchanged?: boolean;
}

export function WorkflowGitDiffViewer({
  original,
  modified,
  language = "json",
  sideBySide = true,
  hideUnchanged = false,
}: WorkflowGitDiffViewerProps) {
  const editorRef = useRef<Parameters<DiffOnMount>[0] | null>(null);

  // @monaco-editor/react disposes the two text models *before* the diff widget, so the widget's
  // pending diff update throws "TextModel got disposed before DiffEditorWidget model got reset".
  // This cleanup runs before the wrapper's own (parent effects unmount first): detach the models
  // from the widget, then dispose them. The wrapper then finds no model and only disposes the widget.
  useEffect(
    () => () => {
      const editor = editorRef.current;
      editorRef.current = null;
      const models = editor?.getModel();
      editor?.setModel(null);
      models?.original.dispose();
      models?.modified.dispose();
    },
    [],
  );

  return (
    <MonacoDiffEditor
      onMount={(editor) => {
        editorRef.current = editor;
      }}
      height="100%"
      language={language}
      original={original}
      modified={modified}
      theme="vs-dark"
      options={{
        readOnly: true,
        renderSideBySide: sideBySide,
        hideUnchangedRegions: { enabled: hideUnchanged },
        minimap: { enabled: false },
        fontSize: 12,
        scrollBeyondLastLine: false,
        automaticLayout: true,
      }}
    />
  );
}
