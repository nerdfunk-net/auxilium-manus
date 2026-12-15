"use client";

import { GitCompare, RefreshCw, Search, SearchCode, X } from "lucide-react";
import { useCallback, useState } from "react";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { GitRepositoryRecord } from "@/hooks/queries/use-git-repositories-query";

interface GitFilesToolbarProps {
  repositories: readonly GitRepositoryRecord[];
  repoId: number | null;
  onRepoChange: (repoId: number) => void;
  /** The active glob; "" when browsing. */
  pattern: string;
  onSearch: (pattern: string) => void;
  caseSensitive: boolean;
  onCaseSensitiveChange: (value: boolean) => void;
  onAdvancedSearch: () => void;
  selectedCount: number;
  onCompare: () => void;
  /** Null hides the button (the user may not sync repositories). */
  onSync: (() => void) | null;
  syncing: boolean;
}

export function GitFilesToolbar({
  repositories,
  repoId,
  onRepoChange,
  pattern,
  onSearch,
  caseSensitive,
  onCaseSensitiveChange,
  onAdvancedSearch,
  selectedCount,
  onCompare,
  onSync,
  syncing,
}: GitFilesToolbarProps) {
  const [draft, setDraft] = useState(pattern);
  const submit = useCallback(() => onSearch(draft.trim()), [draft, onSearch]);
  const clear = useCallback(() => {
    setDraft("");
    onSearch("");
  }, [onSearch]);

  return (
    <div className="flex flex-wrap items-center gap-2 border-b p-3">
      <Select
        value={repoId === null ? "" : String(repoId)}
        onValueChange={(value) => onRepoChange(Number(value))}
      >
        <SelectTrigger className="w-64" aria-label="Repository">
          <SelectValue placeholder="Select a repository" />
        </SelectTrigger>
        <SelectContent>
          {repositories.map((repository) => (
            <SelectItem key={repository.id} value={String(repository.id)}>
              {repository.name}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      {onSync ? (
        <Button
          variant="outline"
          size="icon"
          aria-label="Sync repository"
          title="Pull the latest changes"
          disabled={repoId === null || syncing}
          onClick={onSync}
        >
          <RefreshCw className={syncing ? "size-4 animate-spin" : "size-4"} />
        </Button>
      ) : null}
      <form
        className="flex items-center gap-1"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Input
          aria-label="Search files by glob"
          placeholder="Glob, e.g. *City A* or **/*.cfg"
          title="Without a / the pattern matches the file name or path anywhere; with a / it is a path glob (** spans directories)."
          className="w-64"
          value={draft}
          disabled={repoId === null}
          onChange={(event) => setDraft(event.target.value)}
        />
        <Button type="submit" variant="outline" size="icon" aria-label="Search" disabled={repoId === null}>
          <Search className="size-4" />
        </Button>
        <div className="ml-1 flex items-center gap-1.5">
          <Checkbox
            id="git-files-match-case"
            checked={caseSensitive}
            disabled={repoId === null}
            onCheckedChange={(checked) => onCaseSensitiveChange(checked === true)}
          />
          <Label htmlFor="git-files-match-case" className="text-sm font-normal">
            Match case
          </Label>
        </div>
        <Button
          type="button"
          variant="outline"
          disabled={repoId === null}
          title="Search file contents with a regular expression, also in old versions"
          onClick={onAdvancedSearch}
        >
          <SearchCode className="mr-2 size-4" />
          Advanced Search
        </Button>
        {pattern ? (
          <Button type="button" variant="ghost" size="icon" aria-label="Clear search" onClick={clear}>
            <X className="size-4" />
          </Button>
        ) : null}
      </form>
      <span className="flex-1" />
      {selectedCount === 2 ? (
        <Button onClick={onCompare}>
          <GitCompare className="mr-2 size-4" />
          Compare Selected
        </Button>
      ) : selectedCount === 1 ? (
        <span className="text-sm text-muted-foreground">Select one more file to compare</span>
      ) : null}
    </div>
  );
}
