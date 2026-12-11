import { LogoMark } from "@/components/brand/logo-mark";

/**
 * Left rail of the "Sala de Situação" layout, hidden below `md` (no room for
 * a persistent rail at the 360px width this project still has to support —
 * `frontend/CLAUDE.md`, "Interface"). A vertical brand lockup — the inline
 * header already has the horizontal one — plus a reserved spot for recent
 * conversations.
 *
 * The recent-conversations list itself isn't built yet: it needs the
 * backend to know who asked a question, which today it doesn't (the whole
 * site shares one API key — see `frontend/CLAUDE.md`, "Acesso ao site"; a
 * Google login identifies Guilherme or Vitor to the *frontend* only). This
 * placeholder reserves the spot and says so, rather than silently having
 * nothing there.
 */
export function BrandRail() {
  return (
    <aside className="hidden flex-col gap-6 md:flex">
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
          Em breve, pra quem entrar com o Google: suas últimas perguntas aqui, como no Claude.
        </p>
      </div>
    </aside>
  );
}
