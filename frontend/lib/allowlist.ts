/**
 * Email allowlist for the site (frontend/CLAUDE.md, "Acesso ao site").
 *
 * Pure functions, no `server-only`, so Vitest can import them. The only
 * environment read (`getAllowedEmails`) happens when it is called, never at
 * module load: `next build` must pass without `ALLOWED_EMAILS`, and the same
 * image runs against a different list per environment.
 */

/** Splits a comma-separated list: trims, lowercases, drops empty entries. */
export function parseAllowedEmails(raw: string | undefined): string[] {
  if (!raw) {
    return [];
  }
  return raw
    .split(",")
    .map((email) => email.trim().toLowerCase())
    .filter((email) => email.length > 0);
}

/** The current `ALLOWED_EMAILS`. Missing or empty means nobody is allowed. */
export function getAllowedEmails(): string[] {
  return parseAllowedEmails(process.env.ALLOWED_EMAILS);
}

/**
 * True only if `email` is on the list, ignoring case and surrounding spaces.
 * Exact match, never by domain or substring. An empty list allows nobody
 * (fail closed).
 */
export function isAllowedEmail(
  email: string | null | undefined,
  list: readonly string[] = getAllowedEmails(),
): boolean {
  const normalized = email?.trim().toLowerCase();
  if (!normalized) {
    return false;
  }
  return list.includes(normalized);
}

/**
 * True if the session exists and its email is still allowed. The list is
 * re-read on every call, so removing an email cuts access at the next deploy
 * even while the 7-day cookie is still valid.
 */
export function isAllowedSession(
  session: { user?: { email?: string | null } } | null | undefined,
  list: readonly string[] = getAllowedEmails(),
): boolean {
  return isAllowedEmail(session?.user?.email, list);
}
