"use client";

import type { CSSProperties } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { remarkLineBreaks } from "@/components/ui/remark-line-breaks";
import { cn } from "@/lib/utils";

const PLUGINS = [remarkGfm, remarkLineBreaks];
const DISALLOWED = ["img"];

/**
 * Markdown structure for a note. Every size is in `em`, so headings, code and spacing scale with
 * the note's `font_size`; every color derives from `currentColor` or a translucent black, so the
 * text stays readable on any paper color the author picks.
 */
const NOTE_MARKDOWN_CLASSES =
  "break-words leading-snug " +
  "[&_h1]:mb-[0.4em] [&_h1]:text-[1.6em] [&_h1]:font-bold [&_h1]:leading-tight " +
  "[&_h2]:mb-[0.4em] [&_h2]:text-[1.35em] [&_h2]:font-semibold [&_h2]:leading-tight " +
  "[&_h3]:mb-[0.3em] [&_h3]:text-[1.15em] [&_h3]:font-semibold " +
  "[&_h4]:mb-[0.3em] [&_h4]:font-semibold " +
  "[&_p]:mb-[0.5em] [&_ul]:mb-[0.5em] [&_ul]:list-disc [&_ul]:pl-[1.3em] " +
  "[&_ol]:mb-[0.5em] [&_ol]:list-decimal [&_ol]:pl-[1.4em] [&_li]:mb-[0.15em] " +
  "[&_a]:underline [&_del]:opacity-70 [&_hr]:my-[0.6em] [&_hr]:border-current/30 " +
  "[&_code]:rounded [&_code]:bg-black/10 [&_code]:px-[0.3em] [&_code]:font-mono [&_code]:text-[0.9em] " +
  "[&_pre]:mb-[0.5em] [&_pre]:overflow-x-auto [&_pre]:rounded [&_pre]:bg-black/10 [&_pre]:p-[0.5em] " +
  "[&_pre_code]:bg-transparent [&_pre_code]:p-0 " +
  "[&_blockquote]:mb-[0.5em] [&_blockquote]:border-l-2 [&_blockquote]:border-current/40 " +
  "[&_blockquote]:pl-[0.7em] [&_blockquote]:opacity-80 " +
  "[&_table]:mb-[0.5em] [&_table]:border-collapse [&_th]:border [&_th]:border-current/30 " +
  "[&_th]:px-[0.4em] [&_th]:text-left [&_th]:font-semibold [&_td]:border [&_td]:border-current/30 " +
  "[&_td]:px-[0.4em] [&>*:last-child]:mb-0";

interface NoteMarkdownProps {
  markdown: string;
  className?: string;
  style?: CSSProperties;
}

/**
 * Renders a note's Markdown. Raw HTML is ignored (react-markdown's default), images are dropped
 * so a saved workflow cannot make every viewer's browser fetch an outside address, and links open
 * in a new tab without a referrer. A single newline stays a line break, as in a sticky note.
 */
export function NoteMarkdown({
  markdown,
  className,
  style,
}: NoteMarkdownProps) {
  return (
    <div className={cn(NOTE_MARKDOWN_CLASSES, className)} style={style}>
      <ReactMarkdown
        remarkPlugins={PLUGINS}
        disallowedElements={DISALLOWED}
        components={{
          a: ({ href, children }) => (
            // `nodrag`: pressing a link must open it, not start dragging the note.
            <a
              href={href}
              target="_blank"
              rel="noopener noreferrer nofollow"
              className="nodrag"
            >
              {children}
            </a>
          ),
        }}
      >
        {markdown}
      </ReactMarkdown>
    </div>
  );
}
