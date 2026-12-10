/**
 * Pure helpers still used by the login action (`frontend/CLAUDE.md`, "Acesso
 * ao site"), kept free of Next/Auth.js imports so they stay unit-testable.
 * The old `decideAccess` gate (plus `isPublicPath` / `isApiPath`) was deleted
 * with the mandatory-login redesign: nothing blocks access anymore, so there
 * was no decision left for them to make. `publicOrigin` — originally needed
 * to build the login-redirect's absolute URL — was deleted for the same
 * reason: that redirect is gone, and nothing else called it. This project's
 * convention is to not keep speculative dead code around.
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
