"use client";

import { createContext } from "react";

const noRecord: (ids: string[]) => void = () => {};

/** Lets a canvas element that writes its own layout (edge bend points) record it first. */
export const LayoutRecordContext = createContext(noRecord);
