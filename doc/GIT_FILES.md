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
- **Advanced Search** (button beside "Match case"): a dialog that searches the *text* of the files with a
  regular expression (`.*ntp server 192\.168\.178\.1.*`), with a file name glob (same syntax as the
  toolbar), an optional folder and "Ignore case" (starts from the toolbar's Match case). With "Search old
  versions" it lists the commits where a matching line was added or removed (`git log -G`); a hit opens in
  the view dialog at that commit (the parent commit when the commit deleted the file); a hit in the current
  files opens with its line marked. See "Advanced search" below.
- Edit (`git.files:write`, working-tree version only; in a repository of a sensitive category,
  `templates`, `agent`, `workflow_steps`, `workflows` or `cicd_pipeline`, also the `admin` role, else
  403 and the page offers no Edit: `services/git/write_policy.py`; the workflow steps that push to a
  configured branch, `git-push`, `store-artifact` and `backup-aci-config`, are held to the same rule
  for the user the run acts for): save = write, commit, push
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
| `POST /regex-search` | body `{pattern, file_filter, directory, ignore_case, include_history}`; bucket `git-file-regex-search` (20/min); see "Advanced search" |
| `PUT /file` | `git.files:write`, bucket `git-file-write` (20/min) |

Code: `routers/git/browser.py`, `services/git/file_browser_service.py` (reads, take a root `Path`),
`services/git/file_save_service.py`. Containment and symlink refusal come from `services/git/paths.py`
and `safe_read.py`; last-commit lookups use a literal pathspec (`commit_info.LITERAL_PATHSPEC`).
Frontend: `components/features/git-files/`; the diff is `WorkflowGitDiffViewer` (now with
`language`, `sideBySide`, `hideUnchanged` props).

## Advanced search

Code: `services/git/regex_search_service.py`, route `regex_search_files` in `routers/git/browser.py`, frontend
`dialogs/advanced-search-dialog.tsx` (`useGitRegexSearchMutation`).

- **The lease is held only to read.** `collect_current` (or `history_head`, which names the checked-out commit)
  runs under `git_checkout`; the regex and `git log` run after the lease is released (`_unlocked` in the
  router), so a slow search never blocks a sync, a save or another reader.
- **Current files:** `collect_current` reads the visible files with `safe_read.read_text_under` (UTF-8 regular
  files up to 1 MiB, at most 5000 files / 32 MiB). Links, binary, non-UTF-8 and oversize files are *skipped*:
  the response returns them as `skipped_files`, apart from `files_scanned`. `scan_texts` sends the texts in
  chunks to `core.regex_isolated` (op `search_lines`: a killable child with CPU/memory limits). **A user regex
  never runs in the API process.** Python `re` syntax. At most 500 hits, 3 lines per file, 25 s overall.
- **What the answer says (never "nothing matched" when that is not known):**
  invalid pattern → 400, also when the filter leaves nothing to scan (one empty job compiles it); no free
  child slot (`RegexOutcome.busy`) → 503, nothing was searched; one file too slow → `stopped_files`, the rest
  is still answered; the child was killed → that chunk counts as `stopped_files`, the scan ends and the
  result is `truncated`. The dialog shows "search is incomplete" instead of "Nothing matched" then.
- **History:** `git log -z -G<regex> <head>` (500 commits, 20 s limit), one hit per file of a commit, with the
  commit and `view_ref` (the commit, or its parent when the commit deleted the file). `-z` makes git print raw
  paths, so non-ASCII names and names with quotes work whatever `core.quotepath` says. The dialect is git's
  **POSIX extended** regex (no `\d`, no look-ahead). A pattern git rejects (`fatal: invalid regex`) is a 400, a
  killed `git log` is a 504; any other git failure is a logged 500, never a "bad pattern".
- **Filters:** the file name glob is the toolbar's glob and **always ignores case**; "Ignore case" (it starts
  from the toolbar's Match case each time the dialog opens) applies to the contents. The folder is a literal
  prefix of whole path components (`\` is read as `/`), the same in both modes.
- **Opening a hit:** a current hit opens the working-tree file with its line scrolled to the middle and marked
  (`GitCodeEditor.highlightLine`, class `.git-match-line` in `globals.css`). A history hit opens at its
  `view_ref` with **no line marked**: git reports the commit, not the line, and re-running the pattern in the
  browser would use another regex engine with no time limit.
- Not built yet: invert match, context lines, CSV export, the matching line of a history hit (would need the
  diff from the backend).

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
