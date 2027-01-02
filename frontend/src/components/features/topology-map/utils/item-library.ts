/** What "Add new Item" offers. */
import {
  Frame,
  type LucideIcon,
  Minus,
  Router,
  Shapes,
  Type,
} from "lucide-react";

import type { AnnotationKind } from "../types/annotations";

/** dataTransfer MIME type used when dragging the "Add new Item" button onto the map. */
export const ADD_ITEM_DRAG_MIME_TYPE = "application/x-am-add-map-item";

export type ItemCategory = "device" | "visuals";

export const ITEM_CATEGORIES: {
  key: ItemCategory;
  label: string;
  icon: LucideIcon;
}[] = [
  { key: "device", label: "Device", icon: Router },
  { key: "visuals", label: "Visuals", icon: Shapes },
];

export interface LibraryItem {
  kind: AnnotationKind;
  category: ItemCategory;
  title: string;
  description: string;
  icon: LucideIcon;
}

export const LIBRARY_ITEMS: LibraryItem[] = [
  {
    kind: "label",
    category: "visuals",
    title: "Label",
    description: "Free text, such as the name of a site or a note.",
    icon: Type,
  },
  {
    kind: "line",
    category: "visuals",
    title: "Line",
    description: "A line at any angle, such as a divider between areas.",
    icon: Minus,
  },
  {
    kind: "box",
    category: "visuals",
    title: "Frame",
    description: "A box with a title around devices that belong together.",
    icon: Frame,
  },
];
