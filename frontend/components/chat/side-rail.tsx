"use client";

import { PERGUNTAS_EXEMPLO } from "@/lib/example-questions";
import { useCobertura } from "@/lib/use-cobertura";

type SideRailProps = {
  /**
   * Called with one of `PERGUNTAS_EXEMPLO` when the visitor clicks it. The
   * parent decides what that means: `app/page.tsx` starts a new conversation
   * with it (there's no conversation yet to send it in), `ConversationScreen`
   * sends it in the one already open — same split as the two screens'
   * existing example-question chips.
   */
  onPerguntaClick: (pergunta: string) => void;
  disabled?: boolean;
};

/**
 * Left rail of the "Sala de Situação" layout (hidden below `md`: there's no
 * room for a persistent rail down at the 360px width this project still has
 * to support — see `frontend/CLAUDE.md`, "Interface"). Two static-ish cards:
 * example questions + data coverage, and a short "how this works" blurb.
 */
export function SideRail({ onPerguntaClick, disabled }: SideRailProps) {
  const cobertura = useCobertura();

  return (
    <aside className="hidden md:flex md:flex-col md:gap-4">
      <div className="flex flex-col gap-3 rounded-lg border border-border bg-surface-2 p-4">
        <h2 className="text-sm font-semibold text-foreground">Perguntas de exemplo</h2>
        <ul className="flex flex-col gap-1.5">
          {PERGUNTAS_EXEMPLO.map((pergunta) => (
            <li key={pergunta}>
              <button
                type="button"
                onClick={() => onPerguntaClick(pergunta)}
                disabled={disabled}
                className="w-full rounded-md px-2 py-1.5 text-left text-xs text-muted-foreground transition-colors hover:bg-surface hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
              >
                {pergunta}
              </button>
            </li>
          ))}
        </ul>
        {cobertura && (
          <p className="border-t border-border pt-3 text-xs text-muted-foreground">{cobertura}</p>
        )}
      </div>

      <div className="flex flex-col gap-2 rounded-lg border border-border bg-surface-2 p-4">
        <h2 className="text-sm font-semibold text-foreground">Como funciona</h2>
        <p className="text-xs leading-relaxed text-muted-foreground">
          O agente procura o trecho certo no texto oficial dos diários antes de responder.
          Cada citação <strong className="text-foreground">[n]</strong> na resposta é
          conferida contra o que foi encontrado: se não bater com um trecho real, ela não
          aparece. Por isso toda resposta vem com a fonte para você checar.
        </p>
      </div>
    </aside>
  );
}
