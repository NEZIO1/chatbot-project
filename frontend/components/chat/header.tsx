"use client";

import { useEffect, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { LOGIN_PATH } from "@/lib/access";
import { formatDateOnlyBR } from "@/lib/dates";
import type { Cidade } from "@/lib/types";

// The contract's `Cidade` only carries the last gazette's date, not the first — so the start
// of the coverage can't come from `GET /api/cidades`. Hardcoded for now: the current hml load
// (a portfolio snapshot, not the full backfill from the spec) starts 01/12/2026 for both
// cities. Update this once the real backfill (C1) runs further back, or move it to the API if
// it ever needs to change more than once.
const COBERTURA_DESDE = "01/12/2026";

/**
 * Fixed header (UI spec, "Layout da tela de chat"): product name plus a
 * discreet badge with the data coverage (cities and last gazette date, from
 * `GET /api/cidades`). Fetched client-side like every other screen data —
 * the browser never talks to the backend directly, only to our own
 * `/api/...` routes.
 *
 * The badge is purely informational: if the call fails, it just doesn't
 * render, the rest of the page still works.
 *
 * `userMenu` is a slot for the server-rendered email + "Sair" (`UserMenu`),
 * which a Client Component can't render itself because it reads the session.
 */
export function Header({ userMenu }: { userMenu?: ReactNode }) {
  const [cidades, setCidades] = useState<Cidade[] | null>(null);
  // On the login page there is no session, so `/api/cidades` would answer 401.
  const onLoginPage = usePathname() === LOGIN_PATH;

  useEffect(() => {
    if (onLoginPage) {
      return;
    }
    let active = true;

    async function loadCidades() {
      try {
        const response = await fetch("/api/cidades", { headers: { Accept: "application/json" } });
        if (!response.ok) {
          return;
        }
        const data = (await response.json()) as { cidades: Cidade[] };
        if (active) {
          setCidades(data.cidades);
        }
      } catch {
        // Informational badge only — silently stays hidden on failure.
      }
    }

    void loadCidades();
    return () => {
      active = false;
    };
  }, [onLoginPage]);

  return (
    <header className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-border bg-surface px-4 py-3 sm:px-6">
      <span className="text-sm font-semibold tracking-tight text-foreground">
        Chatbot dos Diários Oficiais
      </span>
      <div className="ml-auto flex min-w-0 items-center gap-4">
        {!onLoginPage && cidades && cidades.length > 0 && (
          <span className="hidden text-xs text-muted-foreground sm:inline">
            {cidades
              .map((cidade) =>
                cidade.ultimo_diario
                  ? `${cidade.nome} ${COBERTURA_DESDE} a ${formatDateOnlyBR(cidade.ultimo_diario)}`
                  : cidade.nome,
              )
              .join(" · ")}
          </span>
        )}
        {userMenu}
      </div>
    </header>
  );
}
