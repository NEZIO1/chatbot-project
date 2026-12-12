"use client";

import { useEffect, useState } from "react";
import { SquareArrowOutUpRight } from "lucide-react";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { useMediaQuery } from "@/lib/use-media-query";
import { ApiError, fetchTrecho } from "@/lib/client-api";
import { formatDateOnlyBR } from "@/lib/dates";
import type { Citacao, Trecho } from "@/lib/types";

type CitationPanelProps = {
  /** The citation whose panel is open, or `null` when the panel is closed. */
  citacao: Citacao | null;
  onOpenChange: (open: boolean) => void;
};

/**
 * Shows the selected citation's data (UI spec, "Layout da tela de chat"): the
 * trecho's text, plus cidade/data/link to the official PDF.
 *
 * Below `md` this is the Sheet slide-over it always was. At `md` and up — the
 * "Sala de Situação" layout's right-hand column — it's a persistent docked
 * `<aside>` instead: always visible, no overlay, showing an empty-state
 * placeholder when nothing is selected. `useMediaQuery` picks which chrome to
 * mount; the two don't coexist (just CSS-hiding one of them would leave a
 * Radix Dialog open-but-invisible on desktop whenever a citation is selected,
 * which traps focus and locks page scroll on a panel nobody can see).
 *
 * `citacao` already carries cidade, data and `url_pdf` — those render right
 * away, from whichever `Citacao` the caller passed in. The excerpt text
 * itself only exists behind `GET /api/trechos/{trecho_id}`, so it starts as
 * "loading" and fills in once that call resolves (F5 task notes: show the
 * citation's own data first, update with the trecho's text when it lands).
 */
export function CitationPanel({ citacao, onOpenChange }: CitationPanelProps) {
  const [trecho, setTrecho] = useState<Trecho | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const isDesktop = useMediaQuery("(min-width: 768px)");

  useEffect(() => {
    if (!citacao) {
      return;
    }
    let active = true;

    // Deferred past the lint boundary: a setState call directly and
    // synchronously inside an effect body trips `react-hooks/
    // set-state-in-effect` (same fix `conversation-screen.tsx`'s mount
    // effect already uses, via `queueMicrotask`). The fetch call itself
    // below isn't a setState call, so it doesn't need the same treatment.
    queueMicrotask(() => {
      if (active) {
        setTrecho(null);
        setError(null);
        setLoading(true);
      }
    });

    fetchTrecho(citacao.trecho_id)
      .then((result) => {
        if (active) {
          setTrecho(result);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(
            err instanceof ApiError ? err.message : "Não foi possível carregar o trecho.",
          );
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
    // Re-fetches whenever the trecho_id changes — a different citation
    // clicked while the panel is already open, not just open vs. closed.
  }, [citacao]);

  if (isDesktop) {
    // Nothing to dock: Guilherme's call after seeing the "nenhuma citação
    // selecionada" hint in a preview — it read as loose, floating space. No
    // citation means no dock at all now (`ChatShell` drops its column
    // accordingly), not an empty one, so the thread gets that width back
    // until there's an actual citation to show.
    if (!citacao) {
      return null;
    }
    return (
      <aside className="flex flex-col gap-4 rounded-lg border border-border bg-surface-2 p-4">
        <CitationContent citacao={citacao} trecho={trecho} loading={loading} error={error} />
      </aside>
    );
  }

  return (
    <Sheet open={citacao !== null} onOpenChange={onOpenChange}>
      <SheetContent>
        <SheetHeader>
          {/* Visually hidden: the visible heading lives in `CitationContent`
              itself (shared with the desktop dock); Radix still needs a
              `Dialog.Title` for the accessible name. */}
          <SheetTitle className="sr-only">Trecho citado</SheetTitle>
        </SheetHeader>
        {citacao && (
          <CitationContent citacao={citacao} trecho={trecho} loading={loading} error={error} />
        )}
      </SheetContent>
    </Sheet>
  );
}

type CitationContentProps = {
  citacao: Citacao;
  trecho: Trecho | null;
  loading: boolean;
  error: string | null;
};

/**
 * The citation's actual content — header/meta, excerpt text, link to the
 * official PDF — shared by the mobile Sheet body and the desktop docked
 * `<aside>` above, so a future change to how a citation is displayed only
 * happens here, once.
 */
function CitationContent({ citacao, trecho, loading, error }: CitationContentProps) {
  return (
    <>
      <div>
        <h2 className="text-base font-semibold text-foreground">Trecho citado</h2>
        <p className="text-sm text-muted-foreground">
          {citacao.cidade} · {formatDateOnlyBR(citacao.data)}
        </p>
      </div>

      <div className="flex-1 overflow-y-auto">
        {loading && <p className="text-sm text-muted-foreground">Carregando trecho...</p>}
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
        {trecho && (
          <blockquote className="border-l-2 border-primary pl-4 text-sm italic leading-relaxed text-foreground">
            {trecho.texto}
          </blockquote>
        )}
      </div>

      <a
        href={citacao.url_pdf}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1.5 text-sm font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        Abrir PDF oficial
        <SquareArrowOutUpRight className="h-3.5 w-3.5" aria-hidden="true" />
      </a>
    </>
  );
}
