"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Disclaimer } from "@/components/chat/disclaimer";
import { MessageComposer } from "@/components/chat/message-composer";
import { ApiError, createConversation } from "@/lib/client-api";

// Dentro do período que o hml tem de verdade (01 a 04/12/2026 por enquanto — a carga
// completa da spec ainda não rodou). Uma pergunta fora desse período sempre volta "não
// encontrei", o que estraga a primeira impressão de quem acabou de abrir o site.
const PERGUNTAS_EXEMPLO = [
  "Quais licitações de saúde Contagem publicou em dezembro?",
  "Qual a maior licitação de Betim no começo de dezembro?",
  "O que saiu sobre medicamentos nos diários de Contagem?",
];

export default function Home() {
  const router = useRouter();
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function startConversation(pergunta: string) {
    const trimmed = pergunta.trim();
    if (trimmed.length === 0 || sending) {
      return;
    }
    setSending(true);
    setError(null);
    try {
      // The conversation is only created here, on the first question — not
      // when this page loads. Creating one on every visit (including a
      // search-engine crawler) would burn the shared 10-per-minute limit on
      // new conversations for nothing (UI spec, "Onde fica o id da
      // conversa").
      const conversa = await createConversation();
      router.push(`/c/${conversa.id}?q=${encodeURIComponent(trimmed)}`);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Não foi possível iniciar a conversa. Tente de novo.",
      );
      setSending(false);
    }
  }

  return (
    <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-6 px-4 py-6 sm:px-6">
      <div className="space-y-2 text-center">
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">
          Pergunte aos Diários Oficiais
        </h1>
        <p className="text-sm text-muted-foreground">
          Contagem e Betim (MG), com a citação do trecho e o PDF oficial em cada resposta.
        </p>
      </div>

      <Disclaimer />

      <div className="flex flex-wrap justify-center gap-2">
        {PERGUNTAS_EXEMPLO.map((pergunta) => (
          <button
            key={pergunta}
            type="button"
            onClick={() => startConversation(pergunta)}
            disabled={sending}
            className="rounded-full border border-border bg-surface px-3 py-1.5 text-xs text-foreground transition-colors hover:border-primary hover:text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 sm:text-sm"
          >
            {pergunta}
          </button>
        ))}
      </div>

      <MessageComposer
        value={draft}
        onChange={setDraft}
        onSubmit={() => startConversation(draft)}
        disabled={sending}
      />

      {error && (
        <p role="alert" className="text-center text-sm text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
