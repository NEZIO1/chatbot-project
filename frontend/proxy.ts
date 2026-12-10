import { NextResponse } from "next/server";
import { auth } from "@/auth";

/**
 * The chat is open to anyone now (frontend/CLAUDE.md, "Acesso ao site"): this
 * no longer gates access. It still wraps every request in `auth()` so the
 * session cookie keeps being read and rotated the normal Auth.js way for the
 * two allowlisted accounts that do log in, but every request simply passes
 * through.
 */
export const proxy = auth(() => {
  return NextResponse.next();
});

export const config = {
  // Everything except Next's static files, image optimizer and the favicon.
  matcher: ["/((?!_next/static|_next/image|favicon.ico).*)"],
};
