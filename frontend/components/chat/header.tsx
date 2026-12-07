"use client";

import { useEffect, useState } from "react";
import { formatDateOnlyBR } from "@/lib/dates";
import type { Cidade } from "@/lib/types";

/**
 * Fixed header (UI spec, "Layout da tela de chat"): product name plus a
 * discreet badge with the data coverage (cities and last gazette date, from
 * `GET /api/cidades`). Fetched client-side like every other screen data —
 * the browser never talks to the backend directly, only to our own
 * `/api/...` routes.
 *
 * The badge is purely informational: if the call fails, it just doesn't
 * render, the rest of the page still works.
 */
export function Header() {
  const [cidades, setCidades] = useState<Cidade[] | null>(null);

  useEffect(() => {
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
  }, []);

  return (
    <header className="flex items-center justify-between border-b border-border bg-surface px-4 py-3 sm:px-6">
      <span className="text-sm font-semibold tracking-tight text-foreground">
        Chatbot dos Diários Oficiais
      </span>
      {cidades && cidades.length > 0 && (
        <span className="hidden text-xs text-muted-foreground sm:inline">
          {cidades
            .map((cidade) =>
              cidade.ultimo_diario
                ? `${cidade.nome} até ${formatDateOnlyBR(cidade.ultimo_diario)}`
                : cidade.nome,
            )
            .join(" · ")}
        </span>
      )}
    </header>
  );
}
