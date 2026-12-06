import type { Mensagem } from "@/lib/types";
import { AssistantMarkdown } from "./markdown";

type MessageListProps = {
  messages: Mensagem[];
  /** The question just sent, shown optimistically while waiting for the reply. */
  pendingQuestion: string | null;
  sending: boolean;
};

export function MessageList({ messages, pendingQuestion, sending }: MessageListProps) {
  return (
    <div className="flex flex-col gap-6">
      {messages.map((mensagem) => (
        <MessageBubble key={mensagem.id} mensagem={mensagem} />
      ))}
      {pendingQuestion && (
        <>
          <UserBubble text={pendingQuestion} />
          {sending && <RespondingIndicator />}
        </>
      )}
    </div>
  );
}

function MessageBubble({ mensagem }: { mensagem: Mensagem }) {
  if (mensagem.papel === "usuario") {
    return <UserBubble text={mensagem.conteudo} />;
  }

  // The agent can fail after the question was already recorded
  // (frontend/CLAUDE.md, "Erros"): the history then has a user message with
  // no matching assistant reply yet, which this empty-content case covers.
  if (!mensagem.conteudo) {
    return <p className="text-sm italic text-muted-foreground">Sem resposta.</p>;
  }

  return <AssistantMarkdown content={mensagem.conteudo} />;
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

function RespondingIndicator() {
  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground">
      <span
        className="h-1.5 w-1.5 rounded-full bg-primary motion-safe:animate-pulse"
        aria-hidden="true"
      />
      Respondendo...
    </div>
  );
}
