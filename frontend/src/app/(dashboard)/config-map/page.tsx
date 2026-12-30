import type { Metadata } from "next";

import { ConfigMapPage } from "@/components/features/config-map/config-map-page";

export const metadata: Metadata = { title: "Config Map" };

export default function ConfigMapRoute() {
  return <ConfigMapPage />;
}
