/** The text a signed proposal card shows (and sets as its error) once its token has run out. */
export const PROPOSAL_EXPIRED_TEXT =
  "This proposal expired. Ask the assistant again.";

/** True once the signed token of a proposal has expired (`expiresAt` is Unix seconds). */
export function isExpired(expiresAt: number): boolean {
  return Date.now() / 1000 >= expiresAt;
}
