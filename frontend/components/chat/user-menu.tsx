import { headers } from "next/headers";
import { io } from "next/cache";
import Image from "next/image";
import { auth } from "@/auth";
import { Button } from "@/components/ui/button";
import { GoogleIcon } from "@/components/icons/google-icon";
import { GoogleSignInForm } from "@/components/auth/google-sign-in-form";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { safeCallbackUrl } from "@/lib/access";
import { isAllowedSession } from "@/lib/allowlist";
import { signOutAction } from "@/lib/auth-actions";

/**
 * Logged-in name (falling back to the email) and the "Sair" button, for the
 * header. A Server Component
 * because it reads the session cookie: with `cacheComponents` it must be
 * rendered inside a `<Suspense>` boundary (see `app/layout.tsx`).
 *
 * Login no longer unlocks anything the anonymous chat doesn't already have
 * (frontend/CLAUDE.md, "Acesso ao site") — it only identifies Guilherme and
 * Vitor to themselves. Without a valid session this renders a "Login"
 * affordance instead of nothing, so it doesn't read as a locked feature.
 */
export async function UserMenu() {
  // Auth.js generates a random CSRF token while reading the session. Without
  // this, Next flags that random value as captured during prerendering
  // (blocking-prerender-crypto) and logs an error on every page request.
  await io();
  const session = await auth();
  const email = session?.user?.email;
  if (!email || !isAllowedSession(session)) {
    // `x-pathname` comes from `proxy.ts`, which runs ahead of every request —
    // sends the visitor back to the page they were actually on (an open
    // conversation, say) after signing in, not always `/` (Vitor's review on
    // #60). Still validated here: a header is server-set and trustworthy,
    // but `safeCallbackUrl` costs nothing and keeps the rule in one place.
    const currentPath = safeCallbackUrl((await headers()).get("x-pathname"));
    return (
      <Popover>
        <PopoverTrigger asChild>
          <Button type="button" variant="outline" size="sm">
            Login
          </Button>
        </PopoverTrigger>
        <PopoverContent>
          <div className="flex flex-col gap-3">
            <p className="text-sm text-muted-foreground">
              Entre para identificar sua conta. Não é necessário para usar o chat.
            </p>
            <GoogleSignInForm callbackUrl={currentPath} />
          </div>
        </PopoverContent>
      </Popover>
    );
  }
  // Google doesn't always return a photo, and a future provider might not
  // have one at all: fall back to no avatar instead of a broken image.
  const photoUrl = session.user?.image;
  // Auth.js copies `name` from the Google profile the same way it already
  // does `email` and `image` (no callback needed) — falls back to the
  // email's local part on the off chance a session somehow has none.
  const displayName = session.user?.name || email.split("@")[0];

  return (
    <form action={signOutAction} className="flex min-w-0 items-center gap-2">
      {photoUrl && (
        <span className="relative inline-flex h-6 w-6 shrink-0">
          <Image
            src={photoUrl}
            alt=""
            width={24}
            height={24}
            className="h-6 w-6 rounded-full"
          />
          {/* Corner badge: makes it obvious this photo comes from a Google
              account, now that login supports it. The background-colored
              ring keeps the badge from blending into the photo. */}
          <span className="absolute -bottom-0.5 -right-0.5 flex h-2.5 w-2.5 items-center justify-center rounded-full bg-background ring-1 ring-background">
            <GoogleIcon className="h-2.5 w-2.5" />
          </span>
        </span>
      )}
      {/* The Google account's own display name, not the email — more
          personal, and the full address is more than this corner needs to
          show. Still in `title` for anyone who wants to confirm the account. */}
      <span className="truncate text-xs text-muted-foreground" title={email}>
        {displayName}
      </span>
      <Button type="submit" variant="outline" size="sm">
        Sair
      </Button>
    </form>
  );
}
