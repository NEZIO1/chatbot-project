import { io } from "next/cache";
import { auth } from "@/auth";
import { Button } from "@/components/ui/button";
import { isAllowedSession } from "@/lib/allowlist";
import { signOutAction } from "@/lib/auth-actions";

/**
 * Logged-in email and the "Sair" button, for the header. A Server Component
 * because it reads the session cookie: with `cacheComponents` it must be
 * rendered inside a `<Suspense>` boundary (see `app/layout.tsx`). Without a
 * valid session (the `/entrar` page) it renders nothing.
 */
export async function UserMenu() {
  // Auth.js generates a random CSRF token while reading the session. Without
  // this, Next flags that random value as captured during prerendering
  // (blocking-prerender-crypto) and logs an error on every page request.
  await io();
  const session = await auth();
  const email = session?.user?.email;
  if (!email || !isAllowedSession(session)) {
    return null;
  }

  return (
    <form action={signOutAction} className="flex min-w-0 items-center gap-2">
      <span className="truncate text-xs text-muted-foreground" title={email}>
        {email}
      </span>
      <Button type="submit" variant="outline" size="sm">
        Sair
      </Button>
    </form>
  );
}
