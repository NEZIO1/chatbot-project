"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ChevronUp } from "lucide-react";
import { ApiError, createConversation } from "@/lib/client-api";
import { PERGUNTAS_EXEMPLO } from "@/lib/example-questions";

/**
 * "Perguntas de exemplo" and "como funciona", as two collapsed-by-default
 * sections in the sidebar instead of the right-hand dock's empty state.
 * Guilherme's call after seeing the "searching" preview: once a question is
 * in flight, that dock should only ever be about the citation, not compete
 * with examples/explanation for the same space — so those move here, tucked
 * away until asked for instead of always taking up room.
 *
 * Clicking an example question always starts a *new* conversation, even if
 * one is already open — the sidebar is global (`app/layout.tsx`), so it
 * can't reach into whichever screen's own "send in this conversation" logic
 * is currently mounted. Same two-step `POST /api/conversas` then navigate
 * with `?q=` that `app/page.tsx`'s empty state already does.
 */
export function SidebarAccordion() {
  const router = useRouter();
  const [openSection, setOpenSection] = useState<"exemplos" | "como-funciona" | null>(null);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function askExample(pergunta: string) {
    if (starting) {
      return;
    }
    setStarting(true);
    setError(null);
    try {
      const conversa = await createConversation();
      router.push(`/c/${conversa.id}?q=${encodeURIComponent(pergunta)}`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Não foi possível iniciar a conversa.");
      setStarting(false);
    }
  }

  return (
    <div className="flex flex-col gap-1">
      <AccordionRow
        label="Perguntas de exemplo"
        open={openSection === "exemplos"}
        onToggle={() => setOpenSection((prev) => (prev === "exemplos" ? null : "exemplos"))}
      >
        <ul className="flex flex-col gap-1">
          {PERGUNTAS_EXEMPLO.map((pergunta) => (
            <li key={pergunta}>
              <button
                type="button"
                onClick={() => askExample(pergunta)}
                disabled={starting}
                className="w-full rounded-md px-2 py-1.5 text-left text-xs text-muted-foreground transition-colors hover:bg-surface-2 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
              >
                {pergunta}
              </button>
            </li>
          ))}
        </ul>
        {error && (
          <p role="alert" className="px-2 text-xs text-destructive">
            {error}
          </p>
        )}
      </AccordionRow>

      <AccordionRow
        label="Como funciona"
        open={openSection === "como-funciona"}
        onToggle={() => setOpenSection((prev) => (prev === "como-funciona" ? null : "como-funciona"))}
      >
        <p className="px-2 text-xs leading-relaxed text-muted-foreground">
          O agente procura o trecho certo no texto oficial dos diários antes de responder.
          Cada citação <strong className="text-foreground">[n]</strong> na resposta é
          conferida contra o que foi encontrado: se não bater com um trecho real, ela não
          aparece.
        </p>
      </AccordionRow>
    </div>
  );
}

function AccordionRow({
  label,
  open,
  onToggle,
  children,
}: {
  label: string;
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  return (
    <div>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-sm font-medium text-foreground transition-colors hover:bg-surface-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        {label}
        <ChevronUp
          className={`h-4 w-4 text-muted-foreground transition-transform ${open ? "" : "rotate-180"}`}
          aria-hidden="true"
        />
      </button>
      {open && <div className="pb-2 pt-1">{children}</div>}
    </div>
  );
}
