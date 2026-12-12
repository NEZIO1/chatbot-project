import type { ReactNode } from "react";

type ChatShellProps = {
  /** `CitationPanel`, already deciding Sheet vs. docked `<aside>` on its own. */
  citationPanel: ReactNode;
  /**
   * Whether the citation dock currently has something to show — the caller
   * knows this already (it owns the `citacao` state `CitationPanel` reads),
   * and the grid needs it too: with no citation, `citationPanel` renders
   * nothing on desktop (see `citation-panel.tsx`), but a CSS grid still
   * reserves an empty track for an absent child unless the template itself
   * changes. `false` gives the thread the full width back instead of
   * leaving a blank 320px gap next to it.
   */
  showDock: boolean;
  /** The thread/composer column. Its own max-width is the caller's call (see
   * `frontend/CLAUDE.md`'s PR notes on `app/page.tsx` vs. `conversation-screen.tsx`). */
  children: ReactNode;
};

/**
 * Two-column "Sala de Situação" grid shared by `app/page.tsx` (empty landing
 * state) and `conversation-screen.tsx` (open conversation): the center
 * thread and, once there's a citation, a right dock. Below `md` it collapses
 * to a single column — `citationPanel` already switches itself to a `Sheet`
 * at that breakpoint, so this wrapper only has to stop forcing the grid once
 * there isn't room for it.
 *
 * The brand/login rail used to be a third column here, but it's now
 * `AppSidebar` in the root layout instead — a persistent part of the page
 * shell, not something each screen renders for itself (Guilherme's call:
 * a full-height vertical rail next to everything, not scoped per screen).
 */
export function ChatShell({ citationPanel, showDock, children }: ChatShellProps) {
  return (
    <div
      className={`flex w-full flex-1 flex-col gap-6 px-4 py-6 sm:px-6 md:grid md:items-stretch ${
        showDock ? "md:grid-cols-[minmax(0,1fr)_320px]" : "md:grid-cols-[minmax(0,1fr)]"
      }`}
    >
      <div className="flex min-w-0 flex-1 flex-col">{children}</div>
      {citationPanel}
    </div>
  );
}
