// Dentro do período que o hml tem de verdade (01 a 04/12/2026 por enquanto — a carga
// completa da spec ainda não rodou). Uma pergunta fora desse período sempre volta "não
// encontrei", o que estraga a primeira impressão de quem acabou de abrir o site.
//
// Shared by `app/page.tsx` (empty landing state) and `components/chat/side-rail.tsx`
// (same list, shown again once a conversation is open) — one source of truth instead
// of two arrays that could drift apart.
export const PERGUNTAS_EXEMPLO: string[] = [
  "Quais licitações de saúde Contagem publicou em dezembro?",
  "Qual a maior licitação de Betim no começo de dezembro?",
  "O que saiu sobre medicamentos nos diários de Contagem?",
];
