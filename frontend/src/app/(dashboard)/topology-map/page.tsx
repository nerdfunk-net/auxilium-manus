import type { Metadata } from "next";

import { TopologyMapPage } from "@/components/features/topology-map/topology-map-page";

export const metadata: Metadata = { title: "Topology Map" };

export default function TopologyMapRoute() {
  return <TopologyMapPage />;
}
