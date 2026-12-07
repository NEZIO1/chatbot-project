import "server-only";
import { auth } from "@/auth";
import { isAllowedSession } from "./allowlist";
import { unauthorized } from "./problem";

/**
 * Second barrier for the BFF routes (frontend/CLAUDE.md, "Acesso ao site"):
 * `proxy.ts` already blocks anonymous requests, but a route must not depend
 * on it alone. Call this first in every handler and return its result when
 * it is not null, before touching the backend:
 *
 *   const denied = await requireSession();
 *   if (denied) return denied;
 *
 * Returns a 401 `problem+json` when there is no session or its email is no
 * longer on the allowlist, and `null` when the request may go on.
 */
export async function requireSession(): Promise<Response | null> {
  const session = await auth();
  return isAllowedSession(session) ? null : unauthorized();
}
