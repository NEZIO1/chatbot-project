"use client";

import { useEffect, useState } from "react";
import { SquareArrowOutUpRight } from "lucide-react";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { ApiError, fetchTrecho } from "@/lib/client-api";
import { formatDateOnlyBR } from "@/lib/dates";
import type { Citacao, Trecho } from "@/lib/types";

type CitationPanelProps = {
  /** The citation whose panel is open, or `null` when the panel is closed. */
  citacao: Citacao | null;
  onOpenChange: (open: boolean) => void;
};

/**
 * Side panel a `[n]` pill opens (UI spec, "Layout da tela de chat"): the
 * trecho's text, plus cidade/data/link to the official PDF.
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

  return (
    <Sheet open={citacao !== null} onOpenChange={onOpenChange}>
      <SheetContent>
        <SheetHeader>
          <SheetTitle>Trecho citado</SheetTitle>
          <SheetDescription>
            {citacao ? `${citacao.cidade} · ${formatDateOnlyBR(citacao.data)}` : null}
          </SheetDescription>
        </SheetHeader>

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

        {citacao && (
          <a
            href={citacao.url_pdf}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Abrir PDF oficial
            <SquareArrowOutUpRight className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        )}
      </SheetContent>
    </Sheet>
  );
}
