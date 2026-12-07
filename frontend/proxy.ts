import { NextResponse } from "next/server";
import { auth } from "@/auth";
import { LOGIN_PATH, decideAccess, publicOrigin, safeCallbackUrl } from "@/lib/access";
import { isAllowedSession } from "@/lib/allowlist";
import { unauthorized } from "@/lib/problem";

/**
 * First barrier of the site (frontend/CLAUDE.md, "Acesso ao site"). The rule
 * itself lives in `lib/access.ts`. The BFF routes check the session again
 * (`lib/require-session.ts`), so this file is never the only gate.
 *
 * "Valid session" means the cookie decodes AND its email is still on
 * `ALLOWED_EMAILS`, so removing an email cuts access without waiting for the
 * 7-day cookie to expire.
 */
export const proxy = auth((request) => {
  const { pathname, search } = request.nextUrl;
  const decision = decideAccess(pathname, isAllowedSession(request.auth));

  if (decision === "unauthorized") {
    return unauthorized();
  }

  if (decision === "redirect-login") {
    // Next requires an absolute URL here, so build it from the public host
    // (`request.url` is not reliable behind Cloud Run, see `publicOrigin`).
    const origin = publicOrigin(request.headers, request.nextUrl.origin);
    const callbackUrl = encodeURIComponent(safeCallbackUrl(pathname + search));
    return NextResponse.redirect(new URL(`${LOGIN_PATH}?callbackUrl=${callbackUrl}`, origin), 307);
  }

  return NextResponse.next();
});

export const config = {
  // Everything except Next's static files, image optimizer and the favicon.
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
