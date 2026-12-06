"use client";

import ReactMarkdown, { type Components } from "react-markdown";

/**
 * The assistant's text is written by a language model from gazette text, so
 * it's untrusted (`frontend/CLAUDE.md`, "Texto do modelo"). react-markdown
 * already refuses to render raw HTML without the `rehype-raw` plugin (which
 * we don't use), so script/HTML injection isn't reachable here.
 *
 * The one thing to override is links: only a citation's `url_pdf` — not
 * part of F3 — should ever be a real, clickable link. A link the model
 * writes inline becomes plain text instead of an `<a>`.
 */
const markdownComponents: Components = {
  a: ({ children }) => <>{children}</>,
};

export function AssistantMarkdown({ content }: { content: string }) {
  return (
    <div className="text-sm leading-relaxed text-foreground [&>*+*]:mt-2 [&_ol]:list-decimal [&_ol]:pl-5 [&_ul]:list-disc [&_ul]:pl-5">
      <ReactMarkdown components={markdownComponents}>{content}</ReactMarkdown>
    </div>
  );
}
