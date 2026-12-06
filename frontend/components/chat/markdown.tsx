"use client";

import ReactMarkdown, { type Components } from "react-markdown";
import { linkifyCitations, parseCiteHref } from "@/lib/citations";
import type { Citacao } from "@/lib/types";

/**
 * The assistant's text is written by a language model from gazette text, so
 * it's untrusted (`frontend/CLAUDE.md`, "Texto do modelo"). react-markdown
 * already refuses to render raw HTML without the `rehype-raw` plugin (which
 * we don't use), so script/HTML injection isn't reachable here.
 *
 * The one thing to override is links. `linkifyCitations` (lib/citations.ts)
 * rewrites a `[n]` marker into a real markdown link `[n](#cite-n)` only when
 * `citations` has a matching entry — that's the only way an `#cite-` href
 * ever reaches this component. So the `a` override below only has two cases
 * to tell apart: an `#cite-n` href, which becomes a clickable pill that opens
 * the citation panel, or anything else — including a link the model itself
 * tried to write inline — which stays plain text, exactly like before F5.
 */
export function AssistantMarkdown({
  content,
  citations,
  onCitationClick,
}: {
  content: string;
  citations: Map<number, Citacao>;
  onCitationClick: (citacao: Citacao) => void;
}) {
  const markdownComponents: Components = {
    a: ({ href, children }) => {
      const n = parseCiteHref(href);
      const citacao = n !== null ? citations.get(n) : undefined;
      if (!citacao) {
        return <>{children}</>;
      }
      return (
        <button
          type="button"
          onClick={() => onCitationClick(citacao)}
          className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-primary px-1.5 align-text-top text-xs font-medium text-primary-foreground hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {children}
        </button>
      );
    },
  };

  return (
    <div className="text-sm leading-relaxed text-foreground [&>*+*]:mt-2 [&_ol]:list-decimal [&_ol]:pl-5 [&_ul]:list-disc [&_ul]:pl-5">
      <ReactMarkdown components={markdownComponents}>
        {linkifyCitations(content, citations)}
      </ReactMarkdown>
    </div>
  );
}
