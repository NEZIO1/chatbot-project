# Frontend

Interface do chatbot em Next.js. Dono: @NEZIO1.

## Stack

- Next.js com App Router e TypeScript em modo `strict`.
- Tipos da API gerados a partir do contrato com `openapi-typescript`. Não escreva à mão tipos que o contrato já define.
- Testes com Vitest. Lint com ESLint.

## A regra de segurança mais importante: BFF

O navegador nunca fala com a API do backend. Ele fala com as rotas do próprio Next.js (`app/api/...`), e essas rotas, rodando no servidor, chamam o backend com a API key. Esse padrão se chama BFF (Backend for Frontend).

O motivo: tudo que vai para o navegador pode ser lido por qualquer pessoa no DevTools. Se a chave chegar lá, qualquer um gasta o crédito do projeto.

Na prática:

- A chave fica em `BACKEND_API_KEY`, sem o prefixo `NEXT_PUBLIC_`. Variável com `NEXT_PUBLIC_` vai para o navegador.
- O módulo que chama o backend começa com `import "server-only"`, para o build falhar se algum componente de cliente tentar importá-lo.
- Componentes de cliente chamam apenas `/api/...` do próprio Next.

## Estrutura

```
frontend/
  app/
    page.tsx                         # chat screen
    api/conversas/route.ts           # BFF: create conversation
    api/conversas/[id]/route.ts      # BFF: load history
    api/conversas/[id]/mensagens/route.ts  # BFF: send message, relay SSE stream
    api/trechos/[id]/route.ts        # BFF: citation panel
    api/mensagens/[id]/feedback/route.ts
  lib/
    backend.ts        # server-only client for the backend API
    sse.ts            # parse SSE events from the stream
    api-types.ts      # generated from contracts/openapi.yaml
  components/
```

## Streaming

A resposta do chat chega como Server-Sent Events, com os eventos `tool_call`, `token`, `citation`, `done` e `error` (definidos no contrato). A rota BFF repassa o stream sem acumular a resposta. O componente mostra cada `token` assim que chega, mostra `tool_call` como status ("buscando licitações...") e monta a lista de citações a partir dos eventos `citation`.

## Desenvolvimento sem o backend

Enquanto a API real não está pronta, aponte `BACKEND_URL` para o mock do Prism (`npx @stoplight/prism-cli mock contracts/openapi.yaml`). O mock responde em JSON. Para testar streaming, use a API real em modo de agente falso, que o backend entrega cedo no plano.

## Regras de UI

- Avise na tela que as respostas vêm dos diários de Contagem e Betim e que o usuário não deve digitar dados pessoais.
- Toda citação abre o trecho no painel lateral e tem link para o PDF oficial.
- Trate erro de forma visível: se o backend devolver erro, a mensagem diz o que aconteceu em português, sem mostrar `undefined` nem JSON cru.
