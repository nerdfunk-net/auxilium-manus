"use client";

import { FolderGit2 } from "lucide-react";
import { useCallback, useMemo, useState } from "react";

import { useGitFileDownload } from "@/hooks/queries/use-git-file-download";
import {
  useGitDirectoryQuery,
  useGitSearchQuery,
  useGitTreeQuery,
} from "@/hooks/queries/use-git-files-queries";
import { useGitRepositoriesQuery } from "@/hooks/queries/use-git-repositories-query";
import { useGitRepositoriesMutations } from "@/hooks/queries/use-git-repositories-mutations";
import { useResizableWidth } from "@/hooks/use-resizable-width";
import { useToast } from "@/hooks/use-toast";
import { useAuthStore } from "@/lib/auth-store";
import { hasPermission } from "@/lib/permissions";

import { DirectoryTree } from "./components/directory-tree";
import { FileTable } from "./components/file-table";
import { GitFilesToolbar } from "./components/git-files-toolbar";
import { AdvancedSearchDialog } from "./dialogs/advanced-search-dialog";
import { FileCompareDialog } from "./dialogs/file-compare-dialog";
import { FileHistoryDialog } from "./dialogs/file-history-dialog";
import { FileViewDialog } from "./dialogs/file-view-dialog";
import type { GitFileEntry, GitFileSelection } from "./types/git-files";
import {
  MAX_COMPARE_SELECTION,
  canEditRepository,
  orderForCompare,
  selectionKey,
  toggleSelection,
} from "./utils/git-files-utils";

const TREE_PANEL = {
  storageKey: "manus.git-files.tree-width",
  defaultWidth: 220,
  minWidth: 180,
  maxWidth: 640,
  handleEdge: "right",
} as const;

const NO_SELECTION: readonly GitFileSelection[] = [];

function workingTree(file: GitFileEntry): GitFileSelection {
  return { path: file.path, ref: null };
}

export function GitFilesPage() {
  const { toast } = useToast();
  const user = useAuthStore((state) => state.user);
  const canSync = hasPermission(user, "git.operations", "execute");

  const repositoriesQuery = useGitRepositoriesQuery({ activeOnly: true });
  const repositories = useMemo(
    () => repositoriesQuery.data?.repositories ?? [],
    [repositoriesQuery.data],
  );
  const [chosenRepoId, setChosenRepoId] = useState<number | null>(null);
  const repoId = chosenRepoId ?? repositories[0]?.id ?? null;
  const canEdit = canEditRepository(
    user,
    repositories.find((repo) => repo.id === repoId)?.category,
  );

  const [dir, setDir] = useState("");
  const [pattern, setPattern] = useState("");
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [selection, setSelection] =
    useState<readonly GitFileSelection[]>(NO_SELECTION);
  const [viewTarget, setViewTarget] = useState<GitFileSelection | null>(null);
  const [historyPath, setHistoryPath] = useState<string | null>(null);
  const [comparing, setComparing] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  const { width: treeWidth, separatorProps } = useResizableWidth(TREE_PANEL);
  const treeQuery = useGitTreeQuery(repoId);
  const searching = pattern.length > 0;
  const directoryQuery = useGitDirectoryQuery(repoId, dir, !searching);
  const searchQuery = useGitSearchQuery(repoId, pattern, caseSensitive);
  const activeQuery = searching ? searchQuery : directoryQuery;
  const files = activeQuery.data?.files ?? [];

  const download = useGitFileDownload();
  const { syncRepository } = useGitRepositoriesMutations();

  const handleRepoChange = useCallback((next: number) => {
    setChosenRepoId(next);
    setDir("");
    setPattern("");
    setSelection(NO_SELECTION);
  }, []);

  const handleToggle = useCallback(
    (item: GitFileSelection) =>
      setSelection((current) => toggleSelection(current, item)),
    [],
  );

  const handleDownload = useCallback(
    (item: GitFileSelection) => {
      if (repoId === null) return;
      download.mutate(
        { repoId, path: item.path, ref: item.ref },
        {
          onError: (err) =>
            toast({
              title: "Download failed",
              description: err.message,
              variant: "destructive",
            }),
        },
      );
    },
    [download, repoId, toast],
  );

  const handleSync = useCallback(() => {
    if (repoId === null) return;
    // The mutation invalidates every ["git-repositories", ...] key, which includes the files queries.
    syncRepository.mutate(repoId);
  }, [repoId, syncRepository]);

  const selectedKeys = useMemo(
    () => new Set(selection.map(selectionKey)),
    [selection],
  );
  const isSelected = useCallback(
    (file: GitFileEntry) => selectedKeys.has(selectionKey(workingTree(file))),
    [selectedKeys],
  );
  const canSelectMore = selection.length < MAX_COMPARE_SELECTION;
  const [compareLeft, compareRight] = orderForCompare(selection);

  if (repositoriesQuery.isLoading) {
    return (
      <p className="p-6 text-sm text-muted-foreground">Loading repositories…</p>
    );
  }

  return (
    <div className="h-full overflow-hidden p-6">
      <div className="mx-auto flex h-full max-w-6xl flex-col gap-6">
        <header className="flex items-center gap-4">
          <div className="flex size-12 items-center justify-center rounded-xl bg-primary/10 text-primary">
            <FolderGit2 className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-3xl font-bold text-foreground">Git Files</h1>
            <p className="mt-1 text-muted-foreground">
              Browse, edit and compare files of a configured git repository.
            </p>
          </div>
        </header>
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border">
          <GitFilesToolbar
            key={repoId ?? "none"}
            repositories={repositories}
            repoId={repoId}
            onRepoChange={handleRepoChange}
            pattern={pattern}
            onSearch={setPattern}
            onAdvancedSearch={() => setAdvancedOpen(true)}
            caseSensitive={caseSensitive}
            onCaseSensitiveChange={setCaseSensitive}
            selectedCount={selection.length}
            onCompare={() => setComparing(true)}
            onSync={canSync ? handleSync : null}
            syncing={syncRepository.isPending}
          />
          {repoId === null ? (
            <p className="p-6 text-sm text-muted-foreground">
              No active git repository is configured.
            </p>
          ) : (
            <div className="flex min-h-0 flex-1">
              <aside
                style={{ width: treeWidth }}
                className="shrink-0 overflow-auto p-2"
                aria-label="Directories"
              >
                {treeQuery.isLoading ? (
                  <p className="p-2 text-sm text-muted-foreground">Loading…</p>
                ) : treeQuery.error ? (
                  <p className="p-2 text-sm text-destructive">
                    {treeQuery.error.message}
                  </p>
                ) : treeQuery.data ? (
                  <>
                    <DirectoryTree
                      key={repoId}
                      root={treeQuery.data}
                      selectedPath={dir}
                      onSelect={(path) => {
                        setPattern("");
                        setDir(path);
                      }}
                    />
                    {treeQuery.data.truncated ? (
                      <p className="p-2 text-xs text-muted-foreground">
                        Very large repository: not every directory is shown.
                      </p>
                    ) : null}
                  </>
                ) : null}
              </aside>
              <div
                {...separatorProps}
                aria-label="Resize directory tree"
                className="w-1.5 shrink-0 cursor-col-resize touch-none select-none border-x bg-border/40 transition-colors hover:bg-primary/30 focus-visible:bg-primary/40 focus-visible:outline-none active:bg-primary/40"
              />
              <section className="min-w-0 flex-1 overflow-auto">
                <p className="border-b px-4 py-2 text-sm text-muted-foreground">
                  {searching ? `Search results for “${pattern}”` : `/${dir}`}
                </p>
                {activeQuery.isLoading ? (
                  <p className="p-6 text-sm text-muted-foreground">Loading…</p>
                ) : activeQuery.error ? (
                  <p className="p-6 text-sm text-destructive">
                    {activeQuery.error.message}
                  </p>
                ) : (
                  <>
                    <FileTable
                      files={files}
                      isSelected={isSelected}
                      canSelectMore={canSelectMore}
                      showPath={searching}
                      onToggle={(file) => handleToggle(workingTree(file))}
                      onView={(file) => setViewTarget(workingTree(file))}
                      onHistory={(file) => setHistoryPath(file.path)}
                      onDownload={(file) => handleDownload(workingTree(file))}
                    />
                    {activeQuery.data?.truncated ? (
                      <p className="p-3 text-xs text-muted-foreground">
                        Only the first entries are shown; narrow the directory
                        or the glob.
                      </p>
                    ) : null}
                  </>
                )}
              </section>
            </div>
          )}
        </div>
      </div>
      {repoId !== null ? (
        <>
          <AdvancedSearchDialog
            repoId={repoId}
            open={advancedOpen}
            defaultIgnoreCase={!caseSensitive}
            onView={setViewTarget}
            onClose={() => setAdvancedOpen(false)}
          />
          <FileViewDialog
            repoId={repoId}
            target={viewTarget}
            canEdit={canEdit}
            onClose={() => setViewTarget(null)}
          />
          <FileHistoryDialog
            repoId={repoId}
            path={historyPath}
            selection={selection}
            canSelectMore={canSelectMore}
            onToggle={handleToggle}
            onView={setViewTarget}
            onDownload={handleDownload}
            onCompare={() => setComparing(true)}
            onClose={() => setHistoryPath(null)}
          />
          <FileCompareDialog
            repoId={repoId}
            left={comparing ? compareLeft : null}
            right={comparing ? compareRight : null}
            onClose={() => setComparing(false)}
          />
        </>
      ) : null}
    </div>
  );
}
