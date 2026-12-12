import type { ReactNode } from "react";
import { LogoMark } from "@/components/brand/logo-mark";

/**
 * Desktop-only (`md:` up) full-height vertical sidebar, replacing the
 * horizontal `Header` entirely from that breakpoint — Guilherme's call after
 * seeing the horizontal one in a preview: brand and login live in one
 * vertical rail, top to bottom of the screen, like Claude's own sidebar.
 * `Header` still covers mobile, where a persistent sidebar doesn't fit
 * (frontend/CLAUDE.md, "Interface", 360px).
 *
 * `md:sticky md:top-0 md:h-screen`: pinned to the viewport instead of
 * scrolling away with a long conversation — `self-start` stops the
 * surrounding flex row from stretching it to match a taller `<main>` and
 * fighting the sticky positioning.
 *
 * `userMenu` is a slot for the server-rendered email + "Sair" or the
 * logged-out "Login" popover (`UserMenu`, a Server Component reading the
 * session — a Client Component like this one can't render it directly).
 * Pinned to the bottom via `justify-between`, per Guilherme's placement.
 */
export function AppSidebar({ userMenu }: { userMenu?: ReactNode }) {
  return (
    <aside className="hidden md:sticky md:top-0 md:flex md:h-screen md:w-[220px] md:shrink-0 md:flex-col md:justify-between md:gap-6 md:self-start md:border-r md:border-border md:bg-surface md:p-4">
      <div className="flex flex-col gap-4">
        <div className="flex flex-col items-center gap-2 rounded-lg border border-border bg-surface-2 p-4 text-center">
          <LogoMark className="size-8 text-primary" />
          <div className="flex flex-col leading-tight">
            <span className="text-sm font-semibold text-foreground">Diários Oficiais</span>
            <span className="text-xs text-muted-foreground/70">Contagem e Betim</span>
          </div>
        </div>

        <div className="flex flex-col gap-2 rounded-lg border border-border bg-surface-2 p-4">
          <h2 className="text-sm font-semibold text-foreground">Perguntas recentes</h2>
          <p className="text-xs leading-relaxed text-muted-foreground">
            Em breve, pra quem entrar com o Google: suas últimas perguntas aqui, como no
            Claude.
          </p>
        </div>
      </div>

      {userMenu}
    </aside>
  );
}
