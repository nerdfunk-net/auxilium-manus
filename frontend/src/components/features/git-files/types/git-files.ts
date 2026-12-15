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
  /** Where to scroll and what to mark when the file is opened (a search hit). */
  focus?: GitFileFocus;
}

/** The line of a search hit to scroll to and mark when the file is opened. */
export interface GitFileFocus {
  line: number;
}

export interface GitRegexSearchRequest {
  pattern: string;
  file_filter: string;
  directory: string;
  ignore_case: boolean;
  include_history: boolean;
}

export interface GitRegexHitCommit extends Omit<GitCommitSummary, "author"> {
  /** Revision to open: the commit, or its parent when the commit deleted the file (null: none). */
  view_ref: string | null;
  /** A (added), M (modified) or D (deleted) in that commit. */
  change: string;
}

export interface GitRegexHit {
  path: string;
  /** Null for a history hit (the commit, not a line, matched). */
  line_number: number | null;
  line: string | null;
  commit: GitRegexHitCommit | null;
}

export interface GitRegexSearchResponse {
  mode: "current" | "history";
  hits: GitRegexHit[];
  truncated: boolean;
  /** Files the regex runner had to stop (too slow); they are not "no match". */
  stopped_files: number;
  /** Files actually searched (current mode only). */
  files_scanned: number | null;
  /** Links, binary / non-UTF-8 and oversize files, which were never searched (current mode only). */
  skipped_files: number | null;
}
