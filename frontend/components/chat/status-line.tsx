import type { components } from "@/lib/api-types";

type Ferramenta = components["schemas"]["EventoToolCall"]["ferramenta"];

/**
 * Exact wording from `docs/plans/2026-12-05-plano-mvp.md` (F4) for each tool
 * the agent can call (`contracts/openapi.yaml`, `EventoToolCall.ferramenta`
 * enum) — shown as the status line while that `tool_call` event is the most
 * recent thing that happened, until the first `token` arrives.
 */
const STATUS_BY_TOOL: Record<Ferramenta, string> = {
  buscar_trechos: "Buscando trechos...",
  consultar_licitacoes: "Consultando licitações...",
  ler_trecho: "Lendo o trecho...",
};

export function toolCallStatusText(ferramenta: Ferramenta): string {
  return STATUS_BY_TOOL[ferramenta];
}

/**
 * A status line with a pulsing dot — the one piece of "functional" motion
 * the UI spec allows outside of streaming text itself and the citation
 * panel (`docs/specs/2026-12-05-frontend-ui-design.md`, "Direção geral").
 * `motion-safe:animate-pulse` is pure CSS and already a no-op under
 * `prefers-reduced-motion: reduce`, same as the indicator this replaces.
 */
export function StatusLine({ text }: { text: string }) {
  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground">
      <span
        className="h-1.5 w-1.5 rounded-full bg-primary motion-safe:animate-pulse"
        aria-hidden="true"
      />
      {text}
    </div>
  );
}
