/** What every saved thing with folders has: workflows and topology maps. */
export type Visibility = "public" | "private";

export interface SavedItem {
  id: number;
  name: string;
  folder: string | null;
  creator_username: string | null;
  updated_at: string;
}

export interface SaveAsValues {
  name: string;
  description?: string;
  folder: string;
  visibility: Visibility;
}

export interface NameCheckResult {
  available: boolean;
  message?: string;
  existing_id?: number | null;
}
