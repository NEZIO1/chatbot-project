import NextAuth from "next-auth";
import Google from "next-auth/providers/google";
import { isAllowedEmail } from "@/lib/allowlist";

/**
 * Auth.js v5 setup (frontend/CLAUDE.md, "Acesso ao site").
 *
 * - Google is the only provider. Its id and secret come from `AUTH_GOOGLE_ID`
 *   and `AUTH_GOOGLE_SECRET`, picked up by Auth.js from the environment, as
 *   do `AUTH_SECRET` and `AUTH_TRUST_HOST`. None of them is read at build time.
 * - The session is a JWT in an encrypted cookie: no database. It lasts 7 days.
 * - `signIn` is now the *only* allowlist check: the chat itself is open to
 *   anyone (frontend/CLAUDE.md, "Acesso ao site"), so this decides who can
 *   establish a Guilherme/Vitor session, not who can use the site.
 *
 * The session already carries `session.user.email` and `session.user.name`,
 * copied from the Google profile into the token on login.
 */
export const { handlers, auth, signIn, signOut } = NextAuth({
  providers: [Google],
  session: { strategy: "jwt", maxAge: 60 * 60 * 24 * 7 },
  // Both the login page and the error page are `/entrar`: a refused email
  // comes back as `/entrar?error=AccessDenied`.
  pages: { signIn: "/entrar", error: "/entrar" },
  callbacks: {
    signIn({ profile }) {
      // Only an email Google itself verified counts, and only if it is on
      // the list. `false` sends the visitor to `/entrar?error=AccessDenied`.
      return profile?.email_verified === true && isAllowedEmail(profile.email);
    },
  },
});
