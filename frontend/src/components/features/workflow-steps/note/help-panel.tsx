"use client";

import {
  HelpCode,
  HelpExample,
  HelpSection,
  HelpWarning,
} from "../shared/step-help";

export function NoteHelpPanel() {
  return (
    <div className="space-y-6">
      <HelpSection title="What this decoration does">
        <p>
          Places a sticky note with multiline text on the workflow canvas: explain a branch,
          document prerequisites, or leave a to-do for the next author. It is saved with the
          workflow layout but is never executed and cannot be connected to other steps.
        </p>
      </HelpSection>

      <HelpSection title="text">
        <p>
          The note in Markdown (GitHub flavour). Use the toolbar above the text box or type the
          syntax yourself; the Preview tab shows the note as it appears on the canvas. A single
          line break is kept as a line break.
        </p>
        <HelpExample>
          {"## Phase 1 — inventory\n**Source:** Nautobot, *location* filter\n- backup first\n- then deploy\n\n| Branch | Purpose |\n|---|---|\n| failure | notify |"}
        </HelpExample>
        <p>
          Supported: headings (<HelpCode>#</HelpCode> to <HelpCode>####</HelpCode>),{" "}
          <HelpCode>**bold**</HelpCode>, <HelpCode>*italic*</HelpCode>,{" "}
          <HelpCode>~~strikethrough~~</HelpCode>, <HelpCode>`code`</HelpCode> and fenced code
          blocks, bulleted / numbered / task lists, quotes, tables and links (open in a new tab).
        </p>
      </HelpSection>

      <HelpSection title="font_size">
        <p>
          Base font size in pixels (<HelpCode>8</HelpCode>–<HelpCode>48</HelpCode>, default{" "}
          <HelpCode>14</HelpCode>). Headings and code scale with it.
        </p>
      </HelpSection>

      <HelpSection title="font_family">
        <p>
          One of <HelpCode>sans</HelpCode>, <HelpCode>serif</HelpCode>, or{" "}
          <HelpCode>mono</HelpCode> — system font stacks only.
        </p>
      </HelpSection>

      <HelpSection title="color / background_color">
        <p>
          Text color and note (paper) color as hex values, e.g. <HelpCode>#0f172a</HelpCode> on{" "}
          <HelpCode>#fef9c3</HelpCode>.
        </p>
      </HelpSection>

      <HelpSection title="width / height">
        <p>
          Note size in pixels. Drag the resize handles on the canvas, or set exact values here.
          Text longer than the note can be scrolled while the note is selected.
        </p>
      </HelpSection>

      <HelpWarning title="Not a workflow step">
        <p>
          A note never appears in run results and is skipped by the execution engine. Raw HTML
          and images in the text are not rendered. Use Log Message if you need runtime logging.
        </p>
      </HelpWarning>
    </div>
  );
}
