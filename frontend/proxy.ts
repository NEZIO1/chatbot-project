import { NextResponse } from "next/server";
import { auth } from "@/auth";

/**
 * The chat is open to anyone now (frontend/CLAUDE.md, "Acesso ao site"): this
 * no longer gates access. It still wraps every request in `auth()` so the
 * session cookie keeps being read and rotated the normal Auth.js way for the
 * two allowlisted accounts that do log in, but every request simply passes
 * through.
 *
 * Also forwards the current path as `x-pathname`, the standard way a Server
 * Component reads it (there's no `usePathname()` outside Client Components):
 * `UserMenu` uses it so the login popover's `callbackUrl` sends someone back
 * to the page they were actually on (an open conversation, say) instead of
 * always `/` (Vitor's review on #60).
 */
export const proxy = auth((request) => {
  const headers = new Headers(request.headers);
  headers.set("x-pathname", request.nextUrl.pathname);
  return NextResponse.next({ request: { headers } });
});

export const config = {
  // Everything except Next's static files, image optimizer and the favicon.
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
