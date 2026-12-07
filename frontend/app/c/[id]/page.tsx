import { ConversationScreen } from "@/components/chat/conversation-screen";

// A conversation's id is a random secret link (frontend/CLAUDE.md, "Conversas
// e cidades") and its content is never the same twice, so there is no static
// shell worth prerendering here. With `cacheComponents` enabled (next.config.ts),
// reading `params`/`searchParams` at the top of the component would otherwise
// fail the build with "uncached or runtime data during prerendering" — this
// opts the route out of that instant-navigation check instead of adding a
// `<Suspense>` boundary that would only wrap an empty shell anyway.
export const instant = false;

type ConversaPageProps = {
  params: Promise<{ id: string }>;
  // Next 16 passes `params`/`searchParams` as promises even to a page
  // whose own default export stays a Server Component (`frontend/CLAUDE.md`:
  // "em páginas e rotas, params é uma Promise"). The interactive part of
  // this screen lives in `ConversationScreen`, a Client Component this page
  // renders with plain string props.
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>;
};

export default async function ConversaPage({ params, searchParams }: ConversaPageProps) {
  const { id } = await params;
  const resolvedSearchParams = await searchParams;
  const q = resolvedSearchParams.q;
  const initialQuestion = typeof q === "string" ? q : null;

  return <ConversationScreen conversaId={id} initialQuestion={initialQuestion} />;
}
