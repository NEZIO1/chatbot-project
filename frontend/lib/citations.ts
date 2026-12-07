import type { Citacao } from "./types";

/**
 * Matches a `[n]` citation marker in the assistant's text, same shape the
 * contract describes for `Citacao.n` (`contracts/openapi.yaml`: "Número
 * usado no texto, como em [1]").
 */
const CITATION_MARKER_PATTERN = /\[(\d+)\]/g;

/** `#cite-{n}`, the fragment href `linkifyCitations` writes for marker `n`. */
const CITE_HREF_PATTERN = /^#cite-(\d+)$/;

/**
 * Builds the `n -> Citacao` lookup `linkifyCitations` and the citation panel
 * need, from the array `Mensagem.citacoes` carries for an already-recorded
 * message. The live-streaming case builds the same kind of map incrementally
 * instead, one `citation` event at a time (`components/chat/
 * conversation-screen.tsx`).
 */
export function citationsByNumber(citacoes: Citacao[]): Map<number, Citacao> {
  return new Map(citacoes.map((citacao) => [citacao.n, citacao]));
}

/**
 * Rewrites every `[n]` marker in `text` that has a matching entry in
 * `citations` into a markdown link `[n](#cite-n)`, so `AssistantMarkdown`'s
 * `a` override (`components/chat/markdown.tsx`) can turn it into a clickable
 * pill that opens the citation panel.
 *
 * A `[n]` with no matching citation is left untouched and keeps rendering as
 * plain text inside the markdown — this is deliberate, not a gap: the real
 * agent removes citations that don't check out
 * (`frontend/CLAUDE.md`, "Citações e feedback"), and while streaming, a `[n]`
 * simply hasn't had its `citation` event arrive yet. Either way, nothing
 * should become clickable before there's a trecho behind it.
 *
 * The `#cite-n` fragment is never a real citation in `[n](#cite-n)` form
 * typed by the model — `AssistantMarkdown` strips every other link down to
 * plain text, so an `#cite-` href reaching react-markdown always came from
 * this function, never from untrusted model output.
 */
export function linkifyCitations(text: string, citations: Map<number, Citacao>): string {
  if (citations.size === 0) {
    return text;
  }
  return text.replace(CITATION_MARKER_PATTERN, (match, digits: string) => {
    const n = Number(digits);
    return citations.has(n) ? `[${digits}](#cite-${digits})` : match;
  });
}

/** Extracts `n` from a `#cite-n` href, or `null` for any other href (or none). */
export function parseCiteHref(href: string | undefined): number | null {
  if (!href) {
    return null;
  }
  const match = CITE_HREF_PATTERN.exec(href);
  return match ? Number(match[1]) : null;
}
