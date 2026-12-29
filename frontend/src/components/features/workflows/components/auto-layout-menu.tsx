"use client";

import { ArrowDown, ArrowUp, Sparkles, Waypoints } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

import type { AutoLayoutStrategy } from "../utils/auto-layout";

const LAYOUTS: { strategy: AutoLayoutStrategy; label: string; icon: LucideIcon }[] = [
  { strategy: "top-down", label: "Top down", icon: ArrowDown },
  { strategy: "bottom-up", label: "Bottom up", icon: ArrowUp },
  { strategy: "snake", label: "Snake", icon: Waypoints },
  { strategy: "auto", label: "Auto", icon: Sparkles },
];

interface AutoLayoutMenuProps {
  /** The button that opens the menu. */
  children: ReactNode;
  onSelect: (strategy: AutoLayoutStrategy) => void;
}

export function AutoLayoutMenu({ children, onSelect }: AutoLayoutMenuProps) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent side="top" align="end">
        {LAYOUTS.map(({ strategy, label, icon: Icon }) => (
          <DropdownMenuItem key={strategy} onSelect={() => onSelect(strategy)}>
            <Icon aria-hidden />
            {label}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
