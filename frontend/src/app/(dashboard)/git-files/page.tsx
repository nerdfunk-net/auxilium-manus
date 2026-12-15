import type { Metadata } from "next";

import { GitFilesPage } from "@/components/features/git-files/git-files-page";

export const metadata: Metadata = { title: "Git Files" };

export default function GitFilesRoute() {
  return <GitFilesPage />;
}
