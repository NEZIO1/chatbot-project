/**
 * Pure access rules for `proxy.ts`, kept free of Next/Auth.js imports so the
 * decision table can be unit-tested (frontend/CLAUDE.md, "Acesso ao site").
 */

export type AccessDecision = "allow" | "redirect-login" | "unauthorized";

/** Where an unauthenticated visitor is sent. */
export const LOGIN_PATH = "/entrar";

/**
 * A segment that could change which route a path resolves to once something
 * downstream decodes or normalizes it. Anything odd makes the path non-public.
 */
function isSuspiciousSegment(segment: string): boolean {
  let decoded: string;
  try {
    decoded = decodeURIComponent(segment);
  } catch {
    return true;
  }
  return decoded === "." || decoded === ".." || decoded.includes("/") || decoded.includes("\\");
}

function isPublicPath(pathname: string): boolean {
  if (pathname.split("/").some(isSuspiciousSegment)) {
    return false;
  }
  return (
    pathname === LOGIN_PATH ||
    pathname === `${LOGIN_PATH}/` ||
    // Auth.js endpoints: login callback, session, csrf, providers.
    pathname === "/api/auth" ||
    pathname.startsWith("/api/auth/") ||
    // The proxy matcher already skips these; repeated here so the rule
    // still holds if the matcher is ever widened.
    pathname.startsWith("/_next/static/") ||
    pathname === "/_next/image" ||
    pathname === "/favicon.ico"
  );
}

function isApiPath(pathname: string): boolean {
  return pathname === "/api" || pathname.startsWith("/api/");
}

/**
 * Decides what the proxy does with a request. `hasValidSession` means a
 * session exists AND its email is still on the allowlist (the caller checks
 * both, see `isAllowedSession`). API routes get a 401 instead of a redirect:
 * `fetch` callers can't follow a login page.
 */
export function decideAccess(pathname: string, hasValidSession: boolean): AccessDecision {
  if (hasValidSession || isPublicPath(pathname)) {
    return "allow";
  }
  return isApiPath(pathname) ? "unauthorized" : "redirect-login";
}

/**
 * Returns `value` only if it is a same-origin relative path, else `/`.
 * Used for `callbackUrl`, which comes from the query string and must never
 * become an open redirect: no scheme, no `//host`, no backslash tricks
 * (browsers read `/\host` as `//host`), no control characters.
 */
export function safeCallbackUrl(value: unknown): string {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")) {
    return "/";
  }
  if (value.includes("\\") || /[\u0000-\u001f\u007f]/.test(value)) {
    return "/";
  }
  return value;
}

/**
 * The origin the visitor typed (`https://site.example`), for absolute
 * redirects. `request.url` can't be used: the standalone server binds to
 * `HOSTNAME=0.0.0.0` (Dockerfile) and then reports `http://0.0.0.0:<port>`
 * whatever the `Host` header says. Same headers Auth.js trusts for its own
 * URLs (`x-forwarded-host`, then `host`; `x-forwarded-proto`). Falls back to
 * `fallbackOrigin` when the headers are missing or malformed.
 */
export function publicOrigin(headers: Pick<Headers, "get">, fallbackOrigin: string): string {
  const first = (value: string | null) => value?.split(",")[0]?.trim() || undefined;
  const host = first(headers.get("x-forwarded-host")) ?? first(headers.get("host"));
  const protocol =
    first(headers.get("x-forwarded-proto")) ?? new URL(fallbackOrigin).protocol.slice(0, -1);
  if (!host || (protocol !== "http" && protocol !== "https")) {
    return fallbackOrigin;
  }
  try {
    const url = new URL(`${protocol}://${host}`);
    // A bare host[:port] only: userinfo, path, query or fragment mean the header was crafted.
    const bare = !url.username && !url.password && url.pathname === "/" && !url.search && !url.hash;
    return bare ? url.origin : fallbackOrigin;
  } catch {
    return fallbackOrigin;
  }
}
