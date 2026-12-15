# Git Files

Page `/git-files` (sidebar "Git Files", needs `git.files:read`): browse a configured git repository,
view / edit / download files, see a file's history and compare any two files.

## Behaviour

- Left: directory tree. Right: files of the selected directory (select, filename, size, last commit
  id + message, date, actions view / history / download). A glob in the search box replaces the
  directory list with the matches. Case-insensitive unless "Match case" is ticked. A pattern with a
  `/` is a path glob (`config/*.cfg`, `**/City A/**`: `*` stays in one directory, `**` spans them);
  one without is matched against the file name or the whole path with `*` spanning directories
  (`*.cfg`, `*City A*`).
- Reads use the **local checkout** (no pull). The Sync button (needs `git.operations:execute`)
  pulls. Reads hold the repository lease (`git_checkout(refresh=False)`), so they never see a
  branch a change-request deploy switched to.
- The tree panel is resizable (drag or arrow keys on the divider) and so are the Filename, Size, Last commit and Date columns (double-click a handle to reset them). Widths are remembered per browser (`localStorage`). Shared code: `hooks/use-resizable-width.ts`, `hooks/use-resizable-columns.ts`, `components/ui/column-resize-handle.tsx`.
- Select two files (the list, or versions in a file's history dialog; same file at two commits
  works) and press **Compare Selected**: Monaco diff, *Side by side* or *Unified*, *Changes only*.
- Edit (`git.files:write`, working-tree version only): save = write, commit, push
  (`services/git/file_save_service.py`). The commit message is the user's; the repository's
  configured author is used and "Edited in Auxilium Manus by <user>" is appended. The save sends
  the commit the editor loaded (`base_commit`, a full hash or a prefix of 7+ hex digits, resolved by
  git and compared for equality): a file changed since then answers `409`. The save commits only that
  path (`git commit --only`) and **refuses** (409) a checkout that already has staged changes or an
  uncommitted edit of that file; an ignored path is refused. On any failure after the write, or a
  refused push, only that path (and the local commit) is undone: the shared tree is never
  `reset --hard`, so another step's uncommitted files survive. A commit that fails locally answers
  502 "Committing ... failed ... nothing was pushed", distinct from a pull / push failure.
- Listings, the tree and the search come from `git ls-files` (tracked plus untracked, ignored files
  left out). Last commits of a listing come from one `git log --name-only` pass over the newest 2000
  commits (older files fall back to a lookup each, at most 200). The tree is built iteratively and
  stops at depth 64 / 5000 directories (`truncated`). A search is `truncated` when more than 500
  paths match **or** the 100000-path scan cap stopped it.
- A pull that stops on a conflict inside `git_work_tree` is followed by `merge --abort`.

## API (`/git/{repo_id}`, paths are query parameters)

| Endpoint | Notes |
|---|---|
| `GET /tree` | directories only; skips `.git` and symlinks; at most 5000 |
| `GET /files?dir=` | files with size and last commit; at most 1000; bucket `git-file-list` (120/min) |
| `GET /file?path=&ref=` | UTF-8 text, 2 MB cap; `ref` = commit; binary → 400 |
| `GET /file/download?path=&ref=` | attachment, 25 MB cap, bucket `git-file-download` (60/min) |
| `GET /file/history?path=` | type `new` / `edit` / `deleted`, newest 200 |
| `GET /search?pattern=&case_sensitive=` | glob, 500 results, scans at most 100000 files, bucket `git-file-search` (60/min) |
| `PUT /file` | `git.files:write`, bucket `git-file-write` (20/min) |

Code: `routers/git/browser.py`, `services/git/file_browser_service.py` (reads, take a root `Path`),
`services/git/file_save_service.py`. Containment and symlink refusal come from `services/git/paths.py`
and `safe_read.py`; last-commit lookups use a literal pathspec (`commit_info.LITERAL_PATHSPEC`).
Frontend: `components/features/git-files/`; the diff is `WorkflowGitDiffViewer` (now with
`language`, `sideBySide`, `hideUnchanged` props).

## Status

Built 2026-12-15 and confirmed working live by the user (browse, view, compare, search, resizing).

## Shared code (what used to be duplicated)

History has one implementation, `file_browser_service.repo_file_history(repo, path)`. The browser opens the
checkout under the lease and calls it through `file_history`; `workflow_git_service.get_history` calls it on the
repository `get_git_repo_by_id` opens (no lease, as before) and maps the result to the workflow contract
(`author: {name}`, `change_type`: new / edit / deleted). The older helpers of `services/git/file_service.py`
(listing, search, last commit, history), `GitCacheService.get_file_history` and
`GitVersionControlService.get_commits` were deleted on 2026-12-15 (`doc/plans/DUPLICATED_CODE.md`).

Frontend: the file downloads use `lib/proxy-download.ts::downloadFromProxy` (fetch through the proxy, error message, save)
and `lib/file-utils.ts::saveBlob` / `saveTextFile`; every Monaco wrapper imports `components/ui/monaco-setup.tsx`
(one `loader.config` for the self-hosted copy in `/vs`, and the shared `MonacoLoading` placeholder).

The view, compare and workflow-history dialogs close directly, with no delay to let Monaco unmount first: they were
removed after 20 open/close cycles per dialog in a browser showed no error. What prevents the Monaco error
"TextModel got disposed before DiffEditorWidget model got reset" is the cleanup inside `WorkflowGitDiffViewer`
(detach and dispose the two models before the wrapper does); with that cleanup disabled the error appeared on every
close, delay or not. Do not remove that cleanup, and do not add a `setTimeout` to a dialog to hide the error.
