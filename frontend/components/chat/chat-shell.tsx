import type { ReactNode } from "react";

/**
 * Shared padding wrapper for `app/page.tsx` (empty landing state) and
 * `conversation-screen.tsx` (open conversation). Used to be a grid with a
 * citation dock as a second column — that's gone now (Guilherme's call: the
 * cited excerpt renders inline under the answer that cited it, via
 * `MessageAnswer`, not in a side panel), so the chat is simply full width,
 * always, on every screen size.
 */
export function ChatShell({ children }: { children: ReactNode }) {
  return <div className="flex w-full flex-1 flex-col px-4 py-6 sm:px-6">{children}</div>;
}
