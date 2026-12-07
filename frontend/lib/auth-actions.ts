"use server";

import { signIn, signOut } from "@/auth";
import { LOGIN_PATH, safeCallbackUrl } from "@/lib/access";

/** Starts the Google login, then comes back to `callbackUrl` (same-origin path). */
export async function signInWithGoogle(formData: FormData): Promise<void> {
  // The value comes from a hidden field the visitor can edit, so it is
  // validated here, on the server, before Auth.js sees it.
  const redirectTo = safeCallbackUrl(formData.get("callbackUrl"));
  await signIn("google", { redirectTo });
}

/** Clears the session cookie and goes back to the login page. */
export async function signOutAction(): Promise<void> {
  await signOut({ redirectTo: LOGIN_PATH });
}
