"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Eye, Search } from "lucide-react";
import { useEffect } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useGitRegexSearchMutation } from "@/hooks/queries/use-git-files-queries";

import type { GitFileSelection, GitRegexHit } from "../types/git-files";

const formSchema = z.object({
  pattern: z.string().trim().min(1, "Enter a regular expression").max(256),
  file_filter: z.string().trim().max(256),
  directory: z.string().trim().max(1024),
  ignore_case: z.boolean(),
  include_history: z.boolean(),
});
type FormValues = z.infer<typeof formSchema>;

interface AdvancedSearchDialogProps {
  repoId: number;
  open: boolean;
  /** Start value of "Ignore case" (the toolbar's Match case, inverted). */
  defaultIgnoreCase: boolean;
  onView: (item: GitFileSelection) => void;
  onClose: () => void;
}

const CHANGE_LABEL: Record<string, string> = {
  A: "Added",
  M: "Changed",
  D: "Removed",
};

function viewTarget(hit: GitRegexHit): GitFileSelection {
  if (hit.commit === null) {
    return {
      path: hit.path,
      ref: null,
      focus: hit.line_number === null ? undefined : { line: hit.line_number },
    };
  }
  // A commit hit names no line (git reports the commit, not where), so nothing is marked.
  return {
    path: hit.path,
    ref: hit.commit.view_ref,
    shortRef: hit.commit.short_hash,
    date: hit.commit.date,
  };
}

export function AdvancedSearchDialog({
  repoId,
  open,
  defaultIgnoreCase,
  onView,
  onClose,
}: AdvancedSearchDialogProps) {
  const search = useGitRegexSearchMutation(repoId);
  const {
    register,
    handleSubmit,
    control,
    setValue,
    reset,
    formState: { errors },
  } = useForm<FormValues>({
    resolver: zodResolver(formSchema),
    defaultValues: {
      pattern: "",
      file_filter: "",
      directory: "",
      ignore_case: defaultIgnoreCase,
      include_history: false,
    },
  });
  const history = useWatch({ control, name: "include_history" });
  const ignoreCase = useWatch({ control, name: "ignore_case" });

  // A different repository means a different result set.
  useEffect(() => {
    search.reset();
    reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [repoId]);

  // "Ignore case" starts from the toolbar's Match case as it is when the dialog opens.
  useEffect(() => {
    if (open) setValue("ignore_case", defaultIgnoreCase);
  }, [open, defaultIgnoreCase, setValue]);

  const data = search.data;
  const incomplete = data !== undefined && (data.truncated || data.stopped_files > 0);

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent className="flex max-h-[85vh] max-w-5xl flex-col gap-4">
        <DialogHeader>
          <DialogTitle>Advanced search</DialogTitle>
          <DialogDescription>
            Search the text of the files with a regular expression, for example{" "}
            <code>.*ntp server 192\.168\.178\.1.*</code>.
          </DialogDescription>
        </DialogHeader>
        <form
          className="grid grid-cols-2 gap-3"
          onSubmit={handleSubmit((values) => search.mutate(values))}
        >
          <div className="col-span-2 space-y-1">
            <Label htmlFor="adv-pattern">Regular expression</Label>
            <Input
              id="adv-pattern"
              className="font-mono"
              autoFocus
              placeholder=".*ntp server 192\.168\.178\.1.*"
              aria-invalid={errors.pattern ? true : undefined}
              {...register("pattern")}
            />
            {errors.pattern ? (
              <p className="text-xs text-destructive">{errors.pattern.message}</p>
            ) : null}
          </div>
          <div className="space-y-1">
            <Label htmlFor="adv-files">File name filter</Label>
            <Input
              id="adv-files"
              placeholder="Glob, e.g. *.cfg or **/City A/*.cfg"
              {...register("file_filter")}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="adv-dir">Folder</Label>
            <Input id="adv-dir" placeholder="Whole repository" {...register("directory")} />
          </div>
          <div className="flex items-center gap-1.5">
            <Checkbox
              id="adv-ignore-case"
              checked={ignoreCase}
              onCheckedChange={(checked) => setValue("ignore_case", checked === true)}
            />
            <Label
              htmlFor="adv-ignore-case"
              className="font-normal"
              title="Applies to the file contents; the file name filter always ignores case."
            >
              Ignore case
            </Label>
          </div>
          <div className="flex items-center gap-1.5">
            <Checkbox
              id="adv-history"
              checked={history}
              onCheckedChange={(checked) => setValue("include_history", checked === true)}
            />
            <Label htmlFor="adv-history" className="font-normal">
              Search old versions (commits that added or removed a matching line)
            </Label>
          </div>
          {history ? (
            <p className="col-span-2 text-xs text-muted-foreground">
              History search uses git&apos;s POSIX extended regular expressions: <code>\d</code> and
              look-aheads are not available there; use <code>[0-9]</code>.
            </p>
          ) : null}
          <div className="col-span-2 flex items-center gap-3">
            <Button type="submit" disabled={search.isPending}>
              <Search className="mr-2 size-4" />
              {search.isPending ? "Searching…" : "Search"}
            </Button>
            {data ? (
              <span className="text-sm text-muted-foreground">
                {data.hits.length} {data.hits.length === 1 ? "hit" : "hits"}
                {data.files_scanned !== null ? ` in ${data.files_scanned} files searched` : ""}
                {data.skipped_files
                  ? `, ${data.skipped_files} skipped (binary, link or too large)`
                  : ""}
              </span>
            ) : null}
          </div>
        </form>
        {search.error ? (
          <Alert variant="destructive">
            <AlertDescription>{search.error.message}</AlertDescription>
          </Alert>
        ) : null}
        {data?.truncated ? (
          <Alert>
            <AlertDescription>
              The result is cut short (hit, file or time limit). Narrow the filter or the folder.
            </AlertDescription>
          </Alert>
        ) : null}
        {data && data.stopped_files > 0 ? (
          <Alert>
            <AlertDescription>
              {data.stopped_files} file(s) were not searched: the expression took too long on them,
              or the search was stopped.
            </AlertDescription>
          </Alert>
        ) : null}
        {data && data.hits.length > 0 && data.mode === "history" ? (
          <p className="text-xs text-muted-foreground">
            The file opens at that commit; git reports the commit, not the line, so no line is
            marked.
          </p>
        ) : null}
        {data && data.hits.length > 0 ? (
          <div className="min-h-0 flex-1 overflow-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>File</TableHead>
                  <TableHead>{data.mode === "history" ? "Commit" : "Line"}</TableHead>
                  <TableHead>{data.mode === "history" ? "Message" : "Match"}</TableHead>
                  <TableHead className="w-12" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.hits.map((hit, index) => (
                  <TableRow
                    key={`${hit.path}:${hit.commit?.hash ?? ""}:${hit.line_number ?? ""}:${index}`}
                  >
                    <TableCell className="font-mono text-xs">{hit.path}</TableCell>
                    <TableCell className="whitespace-nowrap text-xs">
                      {hit.commit ? (
                        <span className="flex items-center gap-2">
                          <code>{hit.commit.short_hash}</code>
                          <Badge variant="outline">
                            {CHANGE_LABEL[hit.commit.change] ?? hit.commit.change}
                          </Badge>
                          {hit.commit.date.slice(0, 10)}
                        </span>
                      ) : (
                        hit.line_number
                      )}
                    </TableCell>
                    <TableCell className="max-w-md truncate font-mono text-xs">
                      {hit.commit ? hit.commit.message : hit.line}
                    </TableCell>
                    <TableCell>
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={`View ${hit.path}`}
                        disabled={hit.commit !== null && hit.commit.view_ref === null}
                        onClick={() => onView(viewTarget(hit))}
                      >
                        <Eye className="size-4" />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        ) : data ? (
          <p className="text-sm text-muted-foreground">
            {incomplete
              ? "No hit in the part that was searched; the search is incomplete (see above)."
              : "Nothing matched."}
          </p>
        ) : null}
      </DialogContent>
    </Dialog>
  );
}
