"use client";

import { useCallback } from "react";

import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { PluginConfigPanelProps } from "@/components/features/workflows/types/plugin-ui";
import { DEFAULT_LABEL_CONFIG } from "@/components/features/workflows/types/workflow-canvas";
import {
  LABEL_LIMITS,
  normalizeLabelConfig,
  type LabelConfig,
} from "@/components/features/workflows/utils/label-config";

import { ColorField } from "../shared/color-field";
import { LabelHelpPanel } from "./help-panel";

function LabelConfigPanel({ config, onChange }: PluginConfigPanelProps) {
  const {
    text,
    font_size: fontSize,
    font_family: fontFamily,
    bold,
    color,
    width,
    height,
  } = normalizeLabelConfig(config);

  const patch = useCallback(
    (partial: Partial<LabelConfig>) => {
      // Normalized first, so an out-of-range saved value is written back clamped.
      onChange({ ...normalizeLabelConfig(config), ...partial });
    },
    [config, onChange],
  );

  return (
    <div className="flex flex-col gap-4">
      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">text</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            string
          </Badge>
        </div>
        <Input
          value={text}
          onChange={(event) => patch({ text: event.target.value })}
          placeholder="Label"
          className="h-8 text-xs"
        />
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">font_size</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            px
          </Badge>
        </div>
        <Input
          type="number"
          min={LABEL_LIMITS.fontSize.min}
          max={LABEL_LIMITS.fontSize.max}
          value={fontSize}
          onChange={(event) =>
            patch({
              font_size: normalizeLabelConfig({
                font_size:
                  Number(event.target.value) || DEFAULT_LABEL_CONFIG.font_size,
              }).font_size,
            })
          }
          className="h-8 font-mono text-xs"
        />
      </div>

      <div className="space-y-1.5">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">font_family</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            sans | serif | mono
          </Badge>
        </div>
        <Select
          value={fontFamily}
          onValueChange={(value) => patch({ font_family: value })}
        >
          <SelectTrigger className="h-8 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="sans">Sans</SelectItem>
            <SelectItem value="serif">Serif</SelectItem>
            <SelectItem value="mono">Mono</SelectItem>
          </SelectContent>
        </Select>
      </div>

      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-xs font-medium">bold</span>
          <Badge className="h-4 rounded px-1 text-[10px]" variant="secondary">
            boolean
          </Badge>
        </div>
        <Switch
          checked={bold}
          onCheckedChange={(checked) => patch({ bold: checked })}
          aria-label="Bold text"
        />
      </div>

      <ColorField
        name="color"
        value={color}
        placeholder={DEFAULT_LABEL_CONFIG.color}
        ariaLabel="Text color"
        onChange={(value) => patch({ color: value })}
      />

      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1.5">
          <Label className="font-mono text-[11px] text-muted-foreground">
            width
          </Label>
          <Input
            type="number"
            min={LABEL_LIMITS.width.min}
            max={LABEL_LIMITS.width.max}
            value={width}
            onChange={(event) =>
              patch({
                width: normalizeLabelConfig({
                  width: Number(event.target.value) || LABEL_LIMITS.width.min,
                }).width,
              })
            }
            className="h-8 font-mono text-xs"
          />
        </div>
        <div className="space-y-1.5">
          <Label className="font-mono text-[11px] text-muted-foreground">
            height
          </Label>
          <Input
            type="number"
            min={LABEL_LIMITS.height.min}
            max={LABEL_LIMITS.height.max}
            value={height}
            onChange={(event) =>
              patch({
                height: normalizeLabelConfig({
                  height: Number(event.target.value) || LABEL_LIMITS.height.min,
                }).height,
              })
            }
            className="h-8 font-mono text-xs"
          />
        </div>
      </div>
      <p className="text-[11px] leading-4 text-muted-foreground">
        Canvas decoration only — not executed and not connectable. You can also
        resize the label on the canvas.
      </p>
    </div>
  );
}

export const LabelPlugin = {
  ConfigPanel: LabelConfigPanel,
  HelpPanel: LabelHelpPanel,
};
