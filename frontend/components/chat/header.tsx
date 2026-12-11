"use client";

import type { ReactNode } from "react";
import { LogoMark } from "@/components/brand/logo-mark";
import { useCobertura } from "@/lib/use-cobertura";

/**
 * Fixed header (UI spec, "Layout da tela de chat"): product name plus a
 * discreet badge with the data coverage (cities and last gazette date, from
 * `GET /api/cidades`, via `useCobertura` — shared with `side-rail.tsx`'s own
 * coverage line, one fetch+format implementation instead of two).
 *
 * The badge is purely informational: if the call fails, it just doesn't
 * render, the rest of the page still works.
 *
 * `userMenu` is a slot for the server-rendered email + "Sair" (`UserMenu`),
 * which a Client Component can't render itself because it reads the session.
 */
export function Header({ userMenu }: { userMenu?: ReactNode }) {
  const cobertura = useCobertura();

  return (
    <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-border bg-surface px-4 py-3 sm:px-6">
      <span className="flex items-center gap-2 text-sm font-semibold tracking-tight text-foreground">
        <LogoMark className="size-6 text-primary" />
        Chatbot dos Diários Oficiais
      </span>
      <div className="ml-auto flex min-w-0 items-center gap-4">
        {cobertura && (
          <span className="hidden text-xs text-muted-foreground sm:inline">{cobertura}</span>
        )}
        {userMenu}
      </div>
    </header>
  );
}
