import { Suspense } from "react";
import type { Metadata } from "next";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { LogoMark } from "@/components/brand/logo-mark";
import { GoogleSignInForm } from "@/components/auth/google-sign-in-form";
import { safeCallbackUrl } from "@/lib/access";

export const metadata: Metadata = {
  title: "Entrar | Chatbot dos Diários Oficiais",
};

type EntrarPageProps = {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
};

/**
 * Login screen. `error` comes from Auth.js (`pages.error` points here):
 * `AccessDenied` means Google accepted the account but it isn't on the
 * allowlist. Anything else is shown as a generic message, never the raw code.
 */
function describeError(error: string | string[] | undefined) {
  if (typeof error !== "string" || error.length === 0) {
    return null;
  }
  if (error === "AccessDenied") {
    return {
      title: "Este e-mail não tem acesso.",
      detail: "Tente com outra conta Google, a que foi liberada.",
    };
  }
  return {
    title: "Não foi possível entrar agora.",
    detail: "Tente de novo em alguns instantes.",
  };
}

// `searchParams` is request-time data: with `cacheComponents` it is read
// behind a Suspense boundary, so the heading below stays in the static shell.
async function LoginForm({ searchParams }: EntrarPageProps) {
  const { error, callbackUrl } = await searchParams;
  const message = describeError(error);

  return (
    <>
      {message && (
        <Alert variant="destructive">
          <AlertTitle>{message.title}</AlertTitle>
          <AlertDescription>{message.detail}</AlertDescription>
        </Alert>
      )}
      <GoogleSignInForm callbackUrl={safeCallbackUrl(callbackUrl)} />
    </>
  );
}

export default function EntrarPage({ searchParams }: EntrarPageProps) {
  return (
    <div className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-6 px-4 py-6 sm:px-6">
      <div className="flex flex-col items-center gap-2 text-center">
        <LogoMark className="size-12 text-primary" />
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">Entrar com Google</h1>
        {/* The chat itself needs no session (frontend/CLAUDE.md, "Acesso ao
            site") — this only identifies Guilherme and Vitor to themselves. */}
        <p className="text-sm text-muted-foreground">
          Isso identifica sua conta. Não é necessário para usar o chat.
        </p>
      </div>
      <Suspense fallback={<div className="h-10" aria-hidden="true" />}>
        <LoginForm searchParams={searchParams} />
      </Suspense>
    </div>
  );
}
