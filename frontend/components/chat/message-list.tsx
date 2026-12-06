import { citationsByNumber } from "@/lib/citations";
import type { Citacao, Feedback, Mensagem } from "@/lib/types";
import { FeedbackButtons } from "./feedback-buttons";
import { AssistantMarkdown } from "./markdown";
import { StatusLine } from "./status-line";

type MessageListProps = {
  messages: Mensagem[];
  /** The question just sent, shown optimistically while waiting for the reply. */
  pendingQuestion: string | null;
  sending: boolean;
  /** Text of the most recent `tool_call` event, or `null` once a token arrives. */
  toolStatus: string | null;
  /** Tokens accumulated so far for the in-flight reply, shown as they stream in. */
  streamText: string;
  /** `citation` events received so far for the in-flight reply, keyed by `n`. */
  streamCitations: Map<number, Citacao>;
  onCitationClick: (citacao: Citacao) => void;
  onFeedbackVoted: (mensagemId: string, nota: Feedback["nota"]) => void;
};

export function MessageList({
  messages,
  pendingQuestion,
  sending,
  toolStatus,
  streamText,
  streamCitations,
  onCitationClick,
  onFeedbackVoted,
}: MessageListProps) {
  return (
    <div className="flex flex-col gap-6">
      {messages.map((mensagem) => (
        <MessageBubble
          key={mensagem.id}
          mensagem={mensagem}
          onCitationClick={onCitationClick}
          onFeedbackVoted={onFeedbackVoted}
        />
      ))}
      {pendingQuestion && (
        <>
          <UserBubble text={pendingQuestion} />
          {streamText ? (
            <AssistantMarkdown
              content={streamText}
              citations={streamCitations}
              onCitationClick={onCitationClick}
            />
          ) : toolStatus ? (
            <StatusLine text={toolStatus} />
          ) : (
            sending && <StatusLine text="Respondendo..." />
          )}
        </>
      )}
    </div>
  );
}

function MessageBubble({
  mensagem,
  onCitationClick,
  onFeedbackVoted,
}: {
  mensagem: Mensagem;
  onCitationClick: (citacao: Citacao) => void;
  onFeedbackVoted: (mensagemId: string, nota: Feedback["nota"]) => void;
}) {
  if (mensagem.papel === "usuario") {
    return <UserBubble text={mensagem.conteudo} />;
  }

  // The agent can fail after the question was already recorded
  // (frontend/CLAUDE.md, "Erros"): the history then has a user message with
  // no matching assistant reply yet, which this empty-content case covers.
  if (!mensagem.conteudo) {
    return <p className="text-sm italic text-muted-foreground">Sem resposta.</p>;
  }

  return (
    <div className="flex flex-col gap-2">
      <AssistantMarkdown
        content={mensagem.conteudo}
        citations={citationsByNumber(mensagem.citacoes)}
        onCitationClick={onCitationClick}
      />
      <FeedbackButtons
        mensagemId={mensagem.id}
        feedback={mensagem.feedback ?? null}
        onVoted={(nota) => onFeedbackVoted(mensagem.id, nota)}
      />
    </div>
  );
}

function UserBubble({ text }: { text: string }) {
  return (
    <div className="flex justify-end">
      <p className="max-w-[80%] whitespace-pre-wrap rounded-2xl border border-border bg-surface px-4 py-2 text-sm text-foreground">
        {text}
      </p>
    </div>
  );
}
