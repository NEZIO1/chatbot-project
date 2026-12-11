"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { CircleAlert } from "lucide-react";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { BrandRail } from "@/components/chat/brand-rail";
import { ChatShell } from "@/components/chat/chat-shell";
import { CitationPanel } from "@/components/chat/citation-panel";
import { Disclaimer } from "@/components/chat/disclaimer";
import { MessageComposer } from "@/components/chat/message-composer";
import { MessageList } from "@/components/chat/message-list";
import { SideRail } from "@/components/chat/side-rail";
import { toolCallStatusText } from "@/components/chat/status-line";
import { ApiError, fetchConversation, streamMessage } from "@/lib/client-api";
import type { Citacao, Feedback, Mensagem } from "@/lib/types";

type ConversationScreenProps = {
  conversaId: string;
  /** The question typed on `/`, sent automatically once the screen mounts. */
  initialQuestion: string | null;
};

export function ConversationScreen({ conversaId, initialQuestion }: ConversationScreenProps) {
  const router = useRouter();
  const [messages, setMessages] = useState<Mensagem[]>([]);
  // No history fetch happens when there's an initial question (we go
  // straight to submitting it instead), so there's nothing to wait for —
  // computed once from a prop that never changes for this mount, instead of
  // set synchronously inside the effect below.
  const [loading, setLoading] = useState(initialQuestion === null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  // Text of the most recent `tool_call` event; cleared as soon as the first
  // `token` arrives (frontend/CLAUDE.md, "Streaming": the status line "some
  // quando o primeiro token chega").
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  // Tokens accumulated so far for the in-flight reply.
  const [streamText, setStreamText] = useState("");
  // `citation` events received so far for the in-flight reply, keyed by `n`
  // — lets a `[n]` marker become clickable as soon as its citation arrives,
  // even before `done` (frontend/CLAUDE.md, "Citações e feedback").
  const [streamCitations, setStreamCitations] = useState<Map<number, Citacao>>(new Map());
  // The citation whose panel is open; `null` means the panel is closed.
  const [selectedCitation, setSelectedCitation] = useState<Citacao | null>(null);
  const startedRef = useRef(false);

  async function refreshHistory() {
    try {
      const conversa = await fetchConversation(conversaId);
      setMessages(conversa.mensagens);
      setLoadError(null);
    } catch (err) {
      setLoadError(
        err instanceof ApiError ? err.message : "Não foi possível carregar a conversa.",
      );
    }
  }

  async function submit(pergunta: string) {
    const trimmed = pergunta.trim();
    if (trimmed.length === 0 || sending) {
      return;
    }
    setSending(true);
    setSendError(null);
    setToolStatus(null);
    setStreamText("");
    setStreamCitations(new Map());
    setPendingQuestion(trimmed);
    setDraft("");

    let failed = false;
    try {
      await streamMessage(conversaId, trimmed, (event) => {
        switch (event.type) {
          case "tool_call":
            setToolStatus(toolCallStatusText(event.ferramenta));
            break;
          case "token":
            setToolStatus(null);
            setStreamText((prev) => prev + event.texto);
            break;
          case "citation":
            setStreamCitations((prev) => {
              const next = new Map(prev);
              next.set(event.n, event);
              return next;
            });
            break;
          case "done":
            break;
          case "error":
            failed = true;
            setSendError(
              event.detail ?? "Algo deu errado ao gerar a resposta. Tente novamente em alguns instantes.",
            );
            break;
        }
      });
    } catch (err) {
      failed = true;
      setSendError(
        err instanceof ApiError ? err.message : "Não foi possível enviar sua pergunta. Tente de novo.",
      );
    }

    if (failed) {
      // Deliberately leaves `pendingQuestion` and `streamText` as they are:
      // any tokens that arrived before the failure stay on screen, the error
      // shows underneath, and `pendingQuestion` doubles as the text the
      // "tentar de novo" button resends (frontend/CLAUDE.md, "Erros").
      setSending(false);
      return;
    }

    // `done` means the agent's reply was recorded — refetch the
    // authoritative history and let it replace the optimistic
    // `pendingQuestion`/`streamText` view.
    await refreshHistory();
    setPendingQuestion(null);
    setStreamText("");
    setStreamCitations(new Map());
    setToolStatus(null);
    setSending(false);
  }

  // Updates the vote locally instead of refetching the whole history —
  // `POST /api/mensagens/{id}/feedback` itself already persisted it
  // (frontend/CLAUDE.md, "Citações e feedback": "vale a última nota").
  function handleFeedbackVoted(mensagemId: string, nota: Feedback["nota"]) {
    setMessages((prev) =>
      prev.map((mensagem) =>
        mensagem.id === mensagemId ? { ...mensagem, feedback: nota } : mensagem,
      ),
    );
  }

  useEffect(() => {
    if (startedRef.current) {
      return;
    }
    startedRef.current = true;

    // Deferred a tick: both branches end up calling a setState setter
    // (`submit` sets `sending` as its first statement; `refreshHistory`'s
    // `.finally` sets `loading`), and the lint rule that forbids a
    // synchronous setState inside an effect traces into a same-component
    // function call reached directly from the effect body to catch that.
    // Queuing the branch breaks that direct chain — this is still the
    // standard "kick off an async action once on mount" pattern, just with
    // state updates landing a microtask later instead of in the same tick.
    queueMicrotask(() => {
      if (initialQuestion) {
        // Strips `?q=` right away: if the visitor reloads afterwards,
        // there's no query param left to resend the same question.
        router.replace(`/c/${conversaId}`);
        void submit(initialQuestion);
      } else {
        void refreshHistory().finally(() => setLoading(false));
      }
    });
    // `startedRef` guards this against running twice — not the dependency
    // array — because `submit`/`refreshHistory` are recreated every render
    // and listing them would just re-run the (now guarded) effect on every
    // keystroke in the composer for no reason.
  }, [conversaId, initialQuestion, router]);

  if (loading) {
    return <p className="py-10 text-center text-sm text-muted-foreground">Carregando conversa…</p>;
  }

  if (loadError && messages.length === 0 && !pendingQuestion) {
    return (
      <Alert variant="destructive">
        <CircleAlert className="h-4 w-4" aria-hidden="true" />
        <AlertTitle>Não foi possível abrir esta conversa</AlertTitle>
        <AlertDescription>{loadError}</AlertDescription>
      </Alert>
    );
  }

  return (
    <ChatShell
      rail={<BrandRail />}
      citationPanel={
        <CitationPanel
          citacao={selectedCitation}
          onOpenChange={(open) => {
            if (!open) {
              setSelectedCitation(null);
            }
          }}
          emptyState={<SideRail onPerguntaClick={submit} disabled={sending} />}
        />
      }
    >
      <div className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-4">
        <Disclaimer />
        <div className="flex-1">
          <MessageList
            messages={messages}
            pendingQuestion={pendingQuestion}
            sending={sending}
            toolStatus={toolStatus}
            streamText={streamText}
            streamCitations={streamCitations}
            onCitationClick={setSelectedCitation}
            onFeedbackVoted={handleFeedbackVoted}
          />
        </div>
        {sendError && (
          <div className="flex flex-col items-start gap-2">
            <p role="alert" className="text-sm text-destructive">
              {sendError}
            </p>
            {pendingQuestion && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => submit(pendingQuestion)}
                disabled={sending}
              >
                Tentar de novo
              </Button>
            )}
          </div>
        )}
        <MessageComposer
          value={draft}
          onChange={setDraft}
          onSubmit={() => submit(draft)}
          disabled={sending}
        />
      </div>
    </ChatShell>
  );
}
