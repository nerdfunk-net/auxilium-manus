/**
 * Repositories whose files are used as code or as the definition of what runs. A direct edit of one
 * (the Git Files editor) and a workflow step that pushes to its configured branch both need the
 * admin role as well as git.files:write. Mirrors `SENSITIVE_WRITE_CATEGORIES` in
 * backend/services/git/write_policy.py; the server decides, this is for what the UI offers and says.
 */
export const SENSITIVE_GIT_WRITE_CATEGORIES: readonly string[] = [
  "templates",
  "agent",
  "workflow_steps",
  "workflows",
  "cicd_pipeline",
];

export function isSensitiveGitCategory(category: string | undefined | null): boolean {
  return SENSITIVE_GIT_WRITE_CATEGORIES.includes((category ?? "").trim().toLowerCase());
}
