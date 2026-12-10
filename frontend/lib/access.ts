/**
 * Pure helpers still used by the login action and the OAuth redirect
 * (frontend/CLAUDE.md, "Acesso ao site"), kept free of Next/Auth.js imports
 * so they stay unit-testable. The old `decideAccess` gate (plus `isPublicPath`
 * / `isApiPath`) was deleted with the mandatory-login redesign: nothing
 * blocks access anymore, so there was no decision left for them to make, and
 * this project's convention is to not keep speculative dead code around.
 */

/** Where Auth.js sends someone it needs its own sign-in page for. */
export const LOGIN_PATH = "/entrar";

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
