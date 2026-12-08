"use client";

import { useEffect, useState } from "react";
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
 * Fetches `GET /api/cidades` and formats the data-coverage line ("Contagem
 * 01/12/2026 a 04/12/2026 · Betim..."), shared by `components/chat/header.tsx`
 * (the header badge) and `components/chat/side-rail.tsx` (the rail's coverage
 * blurb) — one fetch+format implementation instead of two that could drift.
 *
 * Returns `null` while loading, on the login page (no session, `/api/cidades`
 * would answer 401), on fetch failure, or when there's no coverage data yet —
 * callers simply skip rendering in that case, same "informational only, fails
 * silently" behavior the header already had.
 */
export function useCobertura(): string | null {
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
        // Informational only — silently stays null on failure.
      }
    }

    void loadCidades();
    return () => {
      active = false;
    };
  }, [onLoginPage]);

  if (!cidades || cidades.length === 0) {
    return null;
  }

  return cidades
    .map((cidade) =>
      cidade.ultimo_diario
        ? `${cidade.nome} ${COBERTURA_DESDE} a ${formatDateOnlyBR(cidade.ultimo_diario)}`
        : cidade.nome,
    )
    .join(" · ");
}
