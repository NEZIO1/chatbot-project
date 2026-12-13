import type { ReactNode } from "react";
import { LogoMark } from "@/components/brand/logo-mark";

/**
 * Shared padding wrapper for `app/page.tsx` (empty landing state) and
 * `conversation-screen.tsx` (open conversation). Used to be a grid with a
 * citation dock as a second column — that's gone now (Guilherme's call: the
 * cited excerpt renders inline under the answer that cited it, via
 * `MessageAnswer`, not in a side panel), so the chat is simply full width,
 * always, on every screen size.
 *
 * `LogoMark` behind everything else: a large, very faint watermark, centered,
 * purely decorative (Guilherme's call — "pra dar um ar de coisa única").
 * `pointer-events-none` so it never steals a click meant for the content on
 * top of it; `overflow-hidden` on this wrapper clips it instead of letting
 * it poke out and force a scrollbar when the content above is short.
 */
export function ChatShell({ children }: { children: ReactNode }) {
  return (
    <div className="relative flex w-full flex-1 flex-col overflow-hidden px-4 py-6 sm:px-6">
      <LogoMark className="pointer-events-none absolute left-1/2 top-1/2 h-[34rem] w-[34rem] max-w-[85vw] -translate-x-1/2 -translate-y-1/2 text-primary/5" />
      <div className="relative z-10 flex w-full flex-1 flex-col">{children}</div>
    </div>
  );
}
