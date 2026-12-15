export interface GitCommitSummary {
  hash: string;
  short_hash: string;
  message: string;
  author: string;
  date: string;
}

export interface GitTreeNode {
  name: string;
  path: string;
  children: GitTreeNode[];
}

export interface GitTreeResponse extends GitTreeNode {
  truncated: boolean;
}

export interface GitFileEntry {
  name: string;
  path: string;
  size: number;
  last_commit: GitCommitSummary;
}

export interface GitDirectoryResponse {
  dir: string;
  files: GitFileEntry[];
  truncated: boolean;
}

export interface GitSearchResponse {
  pattern: string;
  files: GitFileEntry[];
  truncated: boolean;
}

export interface GitFileContent {
  path: string;
  ref: string | null;
  content: string;
  size: number;
  last_commit: GitCommitSummary | null;
}

export type GitHistoryType = "new" | "edit" | "deleted";

export interface GitHistoryEntry extends GitCommitSummary {
  type: GitHistoryType;
}

export interface GitHistoryResponse {
  path: string;
  commits: GitHistoryEntry[];
  truncated: boolean;
}

export interface GitSaveResult {
  path: string;
  commit_sha: string | null;
  pushed: boolean;
  message: string;
}

/** One side of a comparison: a file in the working tree (`ref` null) or at a commit. */
export interface GitFileSelection {
  path: string;
  ref: string | null;
  /** Short commit id for the label, when `ref` is set. */
  shortRef?: string;
  /** Commit date (ISO), when `ref` is set; orders a comparison oldest first. */
  date?: string;
}
