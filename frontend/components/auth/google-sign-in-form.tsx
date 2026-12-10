import { Button } from "@/components/ui/button";
import { GoogleIcon } from "@/components/icons/google-icon";
import { safeCallbackUrl } from "@/lib/access";
import { signInWithGoogle } from "@/lib/auth-actions";

/**
 * The "Entrar com Google" button plus its hidden `callbackUrl` field, shared
 * between the dedicated `/entrar` page and the header's login popover
 * (`components/chat/user-menu.tsx`) so the markup only lives in one place.
 */
export function GoogleSignInForm({
  callbackUrl,
  className,
}: {
  callbackUrl: string;
  className?: string;
}) {
  return (
    <form action={signInWithGoogle} className={className}>
      <input type="hidden" name="callbackUrl" value={safeCallbackUrl(callbackUrl)} />
      <Button type="submit" className="w-full">
        <GoogleIcon />
        Entrar com Google
      </Button>
    </form>
  );
}
