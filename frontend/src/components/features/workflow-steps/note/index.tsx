"use client";

import { useCallback, useLayoutEffect, useRef } from "react";
import {
  Bold,
  Code,
  Heading1,
  Heading2,
  Heading3,
  Italic,
  Link,
  List,
  ListOrdered,
  Quote,
  Strikethrough,
  type LucideIcon,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import type { PluginConfigPanelProps } from "@/components/features/workflows/types/plugin-ui";
import { DEFAULT_NOTE_CONFIG } from "@/components/features/workflows/types/workflow-canvas";
import { NoteMarkdown } from "@/components/features/workflows/components/nodes/note-markdown";
import {
  NOTE_LIMITS,
  normalizeNoteConfig,
  noteFontStack,
  type NoteConfig,
} from "@/components/features/workflows/utils/note-config";

import { ColorField } from "../shared/color-field";

import { NoteHelpPanel } from "./help-panel";
import { applyMarkdownFormat, type MarkdownFormat } from "./markdown-format";

interface ToolbarAction {
  format: MarkdownFormat;
  label: string;
  icon: LucideIcon;
}

const TOOLBAR: ToolbarAction[][] = [
  [
    { format: "bold", label: "Bold", icon: Bold },
    { format: "italic", label: "Italic", icon: Italic },
    { format: "strikethrough", label: "Strikethrough", icon: Strikethrough },
    { format: "code", label: "Inline code", icon: Code },
    { format: "link", label: "Link", icon: Link },
  ],
  [
    { format: "h1", label: "Heading 1", icon: Heading1 },
    { format: "h2", label: "Heading 2", icon: Heading2 },
    { format: "h3", label: "Heading 3", icon: Heading3 },
    { format: "bullet", label: "Bulleted list", icon: List },
    { format: "numbered", label: "Numbered list", icon: ListOrdered },
    { format: "quote", label: "Quote", icon: Quote },
  ],
];

function KeyHeader({ name, hint }: { name: string; hint: string }) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="font-mono text-xs font-medium">{name}</span>
      <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
        {hint}
      </Badge>
    </div>
  );
}

function NoteConfigPanel({ config, onChange }: PluginConfigPanelProps) {
  const note = normalizeNoteConfig(config);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const pendingSelection = useRef<[number, number] | null>(null);

  const patch = useCallback(
    (partial: Partial<NoteConfig>) => {
      onChange({ ...normalizeNoteConfig(config), ...partial });
    },
    [config, onChange],
  );

  // A toolbar edit replaces the text through `onChange`; restore the selection once the new
  // text is rendered, so the formatted words stay selected and typing continues in place.
  useLayoutEffect(() => {
    const selection = pendingSelection.current;
    const textarea = textareaRef.current;
    if (!selection || !textarea) return;
    pendingSelection.current = null;
    textarea.focus();
    textarea.setSelectionRange(selection[0], selection[1]);
  }, [note.text]);

  const handleFormat = useCallback(
    (format: MarkdownFormat) => {
      const textarea = textareaRef.current;
      const start = textarea?.selectionStart ?? note.text.length;
      const end = textarea?.selectionEnd ?? note.text.length;
      const result = applyMarkdownFormat(note.text, start, end, format);
      pendingSelection.current = [result.selectionStart, result.selectionEnd];
      patch({ text: result.text });
    },
    [note.text, patch],
  );

  const fontFamily = noteFontStack(note);

  return (
    <div className="flex flex-col gap-4">
      <div className="space-y-1.5">
        <KeyHeader name="text" hint="markdown" />
        <Tabs defaultValue="write" className="gap-2">
          <TabsList className="h-8 w-fit">
            <TabsTrigger value="write" className="text-xs">
              Write
            </TabsTrigger>
            <TabsTrigger value="preview" className="text-xs">
              Preview
            </TabsTrigger>
          </TabsList>
          <TabsContent value="write" className="space-y-1.5">
            <div
              role="toolbar"
              aria-label="Markdown formatting"
              className="flex flex-wrap items-center gap-1"
            >
              {TOOLBAR.map((group, groupIndex) => (
                <div
                  key={groupIndex}
                  className="flex items-center gap-0.5 rounded-md border border-input bg-card p-0.5"
                >
                  {group.map(({ format, label, icon: Icon }) => (
                    <Button
                      key={format}
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="size-7"
                      title={label}
                      aria-label={label}
                      // Keep the textarea's selection: a click would otherwise blur it first.
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => handleFormat(format)}
                    >
                      <Icon className="size-3.5" aria-hidden />
                    </Button>
                  ))}
                </div>
              ))}
            </div>
            <Textarea
              ref={textareaRef}
              value={note.text}
              onChange={(event) => patch({ text: event.target.value })}
              rows={10}
              placeholder="Write Markdown…"
              aria-label="Note text"
              className="min-h-[200px] resize-y font-mono text-xs focus-visible:ring-step/40"
            />
            <p className="text-[11px] leading-4 text-muted-foreground">
              <code>**bold**</code>, <code>*italic*</code>,{" "}
              <code>~~struck~~</code>, <code># heading</code>,{" "}
              <code>- list</code>, <code>[link](https://…)</code>, tables. A
              single line break is kept.
            </p>
          </TabsContent>
          <TabsContent value="preview">
            <div
              className="max-h-[320px] min-h-[120px] overflow-auto rounded-md border border-black/10 px-3 py-2"
              style={{ backgroundColor: note.background_color }}
            >
              <NoteMarkdown
                markdown={note.text}
                style={{
                  color: note.color,
                  fontSize: note.font_size,
                  fontFamily,
                }}
              />
            </div>
          </TabsContent>
        </Tabs>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1.5">
          <KeyHeader name="font_size" hint="px" />
          <Input
            type="number"
            min={NOTE_LIMITS.fontSize.min}
            max={NOTE_LIMITS.fontSize.max}
            value={note.font_size}
            onChange={(event) =>
              patch({
                font_size: normalizeNoteConfig({
                  font_size:
                    Number(event.target.value) || DEFAULT_NOTE_CONFIG.font_size,
                }).font_size,
              })
            }
            className="h-8 font-mono text-xs focus-visible:ring-step/40"
          />
        </div>
        <div className="space-y-1.5">
          <KeyHeader name="font_family" hint="font" />
          <Select
            value={note.font_family}
            onValueChange={(value) => patch({ font_family: value })}
          >
            <SelectTrigger className="h-8 text-xs" aria-label="Font family">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="sans">Sans</SelectItem>
              <SelectItem value="serif">Serif</SelectItem>
              <SelectItem value="mono">Mono</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      <ColorField
        name="color"
        value={note.color}
        placeholder={DEFAULT_NOTE_CONFIG.color}
        ariaLabel="Text color"
        onChange={(color) => patch({ color })}
      />
      <ColorField
        name="background_color"
        value={note.background_color}
        placeholder={DEFAULT_NOTE_CONFIG.background_color}
        ariaLabel="Note color"
        onChange={(background_color) => patch({ background_color })}
      />

      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1.5">
          <Label className="font-mono text-[11px] text-muted-foreground">
            width
          </Label>
          <Input
            type="number"
            min={NOTE_LIMITS.width.min}
            max={NOTE_LIMITS.width.max}
            value={note.width}
            onChange={(event) =>
              patch({
                width: normalizeNoteConfig({
                  width: Number(event.target.value) || NOTE_LIMITS.width.min,
                }).width,
              })
            }
            className="h-8 font-mono text-xs focus-visible:ring-step/40"
          />
        </div>
        <div className="space-y-1.5">
          <Label className="font-mono text-[11px] text-muted-foreground">
            height
          </Label>
          <Input
            type="number"
            min={NOTE_LIMITS.height.min}
            max={NOTE_LIMITS.height.max}
            value={note.height}
            onChange={(event) =>
              patch({
                height: normalizeNoteConfig({
                  height: Number(event.target.value) || NOTE_LIMITS.height.min,
                }).height,
              })
            }
            className="h-8 font-mono text-xs focus-visible:ring-step/40"
          />
        </div>
      </div>
      <p className="text-[11px] leading-4 text-muted-foreground">
        Canvas decoration only — not executed and not connectable. You can also
        resize the note on the canvas.
      </p>
    </div>
  );
}

export const NotePlugin = {
  ConfigPanel: NoteConfigPanel,
  HelpPanel: NoteHelpPanel,
};
