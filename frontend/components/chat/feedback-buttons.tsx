"use client";

import { useState } from "react";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ApiError, sendFeedback } from "@/lib/client-api";
import { cn } from "@/lib/utils";
import type { Feedback } from "@/lib/types";

type Nota = Feedback["nota"];

type FeedbackButtonsProps = {
  mensagemId: string;
  /** The message's current feedback, straight from the history (or `null` after a fresh reply). */
  feedback: Nota | null;
  /** Called after a vote is recorded, so the caller can update its own copy of the message. */
  onVoted: (nota: Nota) => void;
};

/**
 * 👍/👎 below every assistant reply (never a user message —
 * `frontend/CLAUDE.md`, "Citações e feedback": "só respostas do assistente
 * aceitam nota"). Swapping from one note to the other is allowed — "vale a
 * última nota" — so both buttons stay clickable regardless of the current
 * `feedback`; only the active one is filled in with the accent color.
 */
export function FeedbackButtons({ mensagemId, feedback, onVoted }: FeedbackButtonsProps) {
  const [submitting, setSubmitting] = useState<Nota | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function vote(nota: Nota) {
    if (submitting) {
      return;
    }
    setSubmitting(nota);
    setError(null);
    try {
      await sendFeedback(mensagemId, nota);
      onVoted(nota);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Não foi possível registrar sua avaliação.",
      );
    } finally {
      setSubmitting(null);
    }
  }

  return (
    <div className="flex items-center gap-1">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-pressed={feedback === "positivo"}
        aria-label="Avaliar resposta como útil"
        disabled={submitting !== null}
        onClick={() => vote("positivo")}
        className={cn("h-8 w-8", feedback === "positivo" && "text-primary")}
      >
        <ThumbsUp
          className="h-4 w-4"
          aria-hidden="true"
          fill={feedback === "positivo" ? "currentColor" : "none"}
        />
      </Button>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-pressed={feedback === "negativo"}
        aria-label="Avaliar resposta como não útil"
        disabled={submitting !== null}
        onClick={() => vote("negativo")}
        className={cn("h-8 w-8", feedback === "negativo" && "text-primary")}
      >
        <ThumbsDown
          className="h-4 w-4"
          aria-hidden="true"
          fill={feedback === "negativo" ? "currentColor" : "none"}
        />
      </Button>
      {error && (
        <span role="alert" className="ml-1 text-xs text-destructive">
          {error}
        </span>
      )}
    </div>
  );
}
