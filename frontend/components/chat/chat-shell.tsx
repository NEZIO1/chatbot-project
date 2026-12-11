import type { ReactNode } from "react";

type ChatShellProps = {
  /** `SideRail`, already hidden below `md` on its own. */
  rail: ReactNode;
  /** `CitationPanel`, already deciding Sheet vs. docked `<aside>` on its own. */
  citationPanel: ReactNode;
  /** The thread/composer column. Its own max-width is the caller's call (see
   * `frontend/CLAUDE.md`'s PR notes on `app/page.tsx` vs. `conversation-screen.tsx`). */
  children: ReactNode;
};

/**
 * Three-column "Sala de Situação" grid shared by `app/page.tsx` (empty
 * landing state) and `conversation-screen.tsx` (open conversation): a left
 * rail, the center thread, and a right citation dock. Below `md` it collapses
 * to a single column — `rail` and `citationPanel` already hide/switch
 * themselves at that breakpoint, so this wrapper only has to stop forcing the
 * grid once there isn't room for it.
 */
export function ChatShell({ rail, citationPanel, children }: ChatShellProps) {
  return (
    <div className="flex w-full flex-1 flex-col gap-6 px-4 py-6 sm:px-6 md:grid md:grid-cols-[220px_minmax(0,1fr)_320px] md:items-stretch">
      {rail}
      <div className="flex min-w-0 flex-1 flex-col">{children}</div>
      {citationPanel}
    </div>
  );
}
