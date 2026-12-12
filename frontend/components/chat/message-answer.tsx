"use client";

import { useEffect, useState } from "react";
import { SquareArrowOutUpRight } from "lucide-react";
import { ApiError, fetchTrecho } from "@/lib/client-api";
import { formatDateOnlyBR } from "@/lib/dates";
import type { Citacao, Trecho } from "@/lib/types";
import { AssistantMarkdown } from "./markdown";

/**
 * An assistant answer plus, right underneath it, the cited excerpt when a
 * `[n]` is clicked — one piece, not a separate side panel (Guilherme's call
 * after seeing the citation dock in a preview: "a gente respondeu e esse
 * trecho tem que ficar embaixo", question/answer/excerpt as a single thing).
 *
 * This replaces the old `CitationPanel` — no more `Sheet` on mobile vs. a
 * docked `<aside>` on desktop, since there's no separate panel location to
 * choose between anymore; the excerpt always renders in the same place,
 * right here, on every screen size.
 *
 * State is local to each answer on purpose: two different messages can each
 * have their own citation open at once, which reads better than one global
 * "the citation panel" that only ever shows one thing across the whole
 * conversation.
 */
export function MessageAnswer({
  content,
  citations,
}: {
  content: string;
  citations: Map<number, Citacao>;
}) {
  const [selected, setSelected] = useState<Citacao | null>(null);
  const [trecho, setTrecho] = useState<Trecho | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!selected) {
      return;
    }
    let active = true;

    // Deferred past the lint boundary: a setState call directly and
    // synchronously inside an effect body trips `react-hooks/
    // set-state-in-effect` (same fix used elsewhere in this project, e.g.
    // `conversation-screen.tsx`'s mount effect, via `queueMicrotask`).
    queueMicrotask(() => {
      if (active) {
        setTrecho(null);
        setError(null);
        setLoading(true);
      }
    });

    fetchTrecho(selected.trecho_id)
      .then((result) => {
        if (active) {
          setTrecho(result);
        }
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof ApiError ? err.message : "Não foi possível carregar o trecho.");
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
    // Re-fetches whenever the selected citation's trecho_id changes — a
    // different one clicked while the excerpt is already open, not just
    // open vs. closed.
  }, [selected]);

  function handleCitationClick(citacao: Citacao) {
    // Clicking the one already open closes it instead of re-fetching the
    // same thing — same "toggle" feel a disclosure control has.
    setSelected((prev) => (prev?.trecho_id === citacao.trecho_id ? null : citacao));
  }

  return (
    <div className="flex flex-col gap-3">
      <AssistantMarkdown content={content} citations={citations} onCitationClick={handleCitationClick} />
      {selected && (
        <div className="flex flex-col gap-3 rounded-lg border border-border bg-surface-2 p-4">
          <div>
            <h2 className="text-sm font-semibold text-foreground">Trecho citado</h2>
            <p className="text-sm text-muted-foreground">
              {selected.cidade} · {formatDateOnlyBR(selected.data)}
            </p>
          </div>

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

          <a
            href={selected.url_pdf}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex w-fit items-center gap-1.5 text-sm font-medium text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Abrir PDF oficial
            <SquareArrowOutUpRight className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        </div>
      )}
    </div>
  );
}
