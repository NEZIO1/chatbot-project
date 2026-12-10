# Frontend

Interface do chatbot em Next.js, com rotas BFF que falam com a API do backend. Dono: @NEZIO1.

Antes de cada tarefa, leia a tarefa no plano (`docs/plans/2026-12-05-plano-mvp.md`, F1 a F6 e I4) e o contrato `contracts/openapi.yaml`. As regras do projeto inteiro (git, PR, segredos, modo didático) estão no `CLAUDE.md` da raiz e valem aqui.

## Stack

Versões conferidas no npm e no site do Node em 2026-12-05. Use as que o `create-next-app@latest` instalar e não rebaixe versão para seguir exemplo antigo da internet.

| Peça | Escolha |
|---|---|
| Runtime | Node 26 (a LTS atual), fixado em `frontend/.nvmrc` |
| Framework | Next.js 16 com App Router e React 19 |
| Linguagem | TypeScript em modo `strict` |
| Pacotes | npm, com `package-lock.json` commitado e `npm ci` no CI |
| Lint | ESLint com `eslint-config-next`. O `create-next-app` gera o script `"lint": "eslint"`; não troque por `next lint` |
| Testes | Vitest |
| Tipos da API | `openapi-typescript`, gerando `lib/api-types.ts` a partir de `../contracts/openapi.yaml` (`npm run gen:api`). Não escreva à mão tipos que o contrato já define |

Detalhe do Next 16 que pega quem copia exemplo antigo: em páginas e rotas, `params` é uma Promise. Use `const { id } = await params`.

O `create-next-app` gera um `AGENTS.md`, que o `next dev` recria se for apagado. Ele aponta para a documentação da versão instalada, em `node_modules/next/dist/docs/`. Antes de usar uma API do Next de que não tenha certeza, leia o guia de lá, que corresponde exatamente à versão do projeto. Atualização de versão do Next vai num PR separado, nunca no meio de uma tarefa.

### Bibliotecas liberadas para a interface

O visual fica a critério do @NEZIO1. Estas bibliotecas podem entrar sem discussão:

- Tailwind CSS 4 para o estilo. O `create-next-app --tailwind` já instala; num app criado sem ele, siga o guia de instalação para Next.js no site do Tailwind.
- shadcn/ui para componentes (botão, campo de texto, painel lateral `Sheet`, tooltip, toast). Ele copia o código de cada componente para `components/ui/`, em cima do Radix, que já cuida de foco, teclado e leitor de tela. Comece com `npx shadcn@latest init`.
- lucide-react para ícones.
- `next/font` para as fontes. O Next baixa a fonte no build e serve do próprio servidor.
- react-markdown para mostrar a resposta do assistente, com as restrições da seção "Texto do modelo".
- `motion` para animação, com moderação (entrada de mensagem, abertura do painel), respeitando `prefers-reduced-motion`.
- `eventsource-parser`, se quiser, dentro de `lib/sse.ts`.
- `openapi-fetch`, se quiser, em `lib/backend.ts`, para ter um cliente tipado pelo mesmo `api-types.ts`.

Outra dependência entra com o motivo escrito no PR. Não misture outro sistema de componentes (MUI, Chakra, Bootstrap, Ant Design) com o Tailwind. Não use o `useChat` do Vercel AI SDK: ele espera o formato de stream do próprio SDK, e o nosso segue o contrato (`tool_call`, `token`, `citation`, `done`, `error`).

## A regra de segurança mais importante: BFF

O navegador nunca fala com a API do backend. Ele fala com as rotas do próprio Next.js (`app/api/...`), e essas rotas, rodando no servidor, chamam o backend com a API key. Esse padrão se chama BFF (Backend for Frontend).

O motivo: tudo que vai para o navegador pode ser lido por qualquer pessoa no DevTools. Se a chave chegar lá, qualquer um gasta o crédito do projeto.

Na prática:

- A chave fica em `BACKEND_API_KEY`, sem o prefixo `NEXT_PUBLIC_`. Variável com `NEXT_PUBLIC_` é gravada no código que vai para o navegador.
- O módulo que chama o backend começa com `import "server-only"`, para o build falhar se algum componente de cliente tentar importá-lo.
- Componentes de cliente chamam apenas `/api/...` do próprio Next.

Regras de toda rota BFF:

- Repasse o status, o corpo e o `Content-Type` do backend sem reescrever. Em 429, repasse também o header `Retry-After`.
- Monte a requisição para o backend do zero. Nunca repasse headers que vieram do navegador (cookies, `Authorization`).
- Antes de usar o `[id]` da rota na URL do backend, confira se ele é um UUID. Se não for, devolva 404 sem chamar o backend. Isso impede que um id como `..%2F..` mude o caminho chamado (path traversal).
- Chame o backend com `cache: "no-store"`. Nenhuma resposta da API pode ficar em cache no Next.
- Na rota de mensagens, passe `request.signal` para o `fetch` do backend. Se o usuário fechar a aba, o backend percebe a desconexão e para o agente.
- Se o backend não responder (fora do ar, URL errada), a rota devolve 503 em `application/problem+json`, com `detail` em português. O erro técnico vai para o log do servidor, nunca para a tela.

## Estrutura

```
frontend/
  .nvmrc                             # Node major version (26)
  .env.example                       # variable names, no values
  auth.ts                            # Auth.js: Google provider, JWT session, signIn callback
  proxy.ts                           # keeps the Auth.js session cookie read/rotated; no longer blocks anything
  app/
    page.tsx                         # chat screen
    entrar/page.tsx                  # login screen
    api/auth/[...nextauth]/route.ts  # Auth.js endpoints
    api/cidades/route.ts             # BFF: covered cities and last gazette date
    api/conversas/route.ts           # BFF: create conversation
    api/conversas/[id]/route.ts      # BFF: load history
    api/conversas/[id]/mensagens/route.ts  # BFF: send message, relay SSE stream
    api/trechos/[id]/route.ts        # BFF: citation panel
    api/mensagens/[id]/feedback/route.ts
  lib/
    backend.ts        # server-only client for the backend API
    allowlist.ts      # ALLOWED_EMAILS parsing and checks (pure), used by auth.ts's signIn callback
    access.ts         # LOGIN_PATH, safeCallbackUrl, publicOrigin (pure), used by the login action
    sse.ts            # parse SSE events from the stream
    api-types.ts      # generated from contracts/openapi.yaml
  components/
    ui/               # shadcn/ui components
```

## Variáveis de ambiente

| Variável | Valor local |
|---|---|
| `BACKEND_URL` | `http://127.0.0.1:4010` com o mock do Prism, ou `http://127.0.0.1:8000` com a API local |
| `BACKEND_API_KEY` | com o Prism, qualquer texto não vazio; com a API local, a chave do `criar-chave --nome web` |
| `AUTH_SECRET` | `npx auth secret` ou qualquer texto aleatório longo. Criptografa o cookie de sessão |
| `AUTH_GOOGLE_ID` | `client_id` do OAuth do Google. Só o login real precisa dele (ver "Acesso ao site") |
| `AUTH_GOOGLE_SECRET` | `client_secret` do mesmo OAuth |
| `AUTH_TRUST_HOST` | `true`. Em `next dev` já é o padrão; atrás do Cloud Run, sem isso a sessão nunca é lida |
| `ALLOWED_EMAILS` | e-mails liberados, separados por vírgula, sem diferenciar maiúsculas. Vazia ou ausente: ninguém entra |

Os valores locais ficam em `frontend/.env.local`, que o git ignora. O `.gitignore` gerado pelo `create-next-app` ignora `.env*`, e isso esconderia também o `.env.example`: acrescente a linha `!.env.example` logo abaixo.

No Cloud Run, as duas primeiras vêm do Terraform (tarefa I4): `BACKEND_URL` aponta para o serviço `api` e `BACKEND_API_KEY` sai do Secret Manager. As de login entram no serviço `web` pelo mesmo caminho, e `AUTH_SECRET` e `AUTH_GOOGLE_SECRET` são segredos: não vão em variável comum. Nenhuma delas é lida no build, e `npm run build` passa sem variável alguma.

## Acesso ao site

**(2026-12-09) Decisão revertida:** o site abriu com login obrigatório para toda e qualquer pessoa (ver `docs/specs/2026-12-05-chatbot-diarios-design.md`, seção 4, para o histórico). Depois de confirmar que a allowlist tinha só os dois autores, decidimos abrir o chat: ele é de portfólio, e uma pessoa que chega pelo link não devia bater num login que não pode passar. O chat agora é aberto a qualquer visitante; a proteção de custo é o rate limit que a API já aplica (10 perguntas e 10 conversas novas por minuto, por chave, independente de sessão). O login com Google continua existindo, mas não libera mais nada: é só identidade, para Guilherme e Vitor saberem que é a própria conta.

- `auth.ts` configura o Auth.js v5 (`next-auth@beta`) com o Google e sessão em cookie JWT de 7 dias. O callback `signIn` ainda só aceita e-mail verificado pelo Google e presente em `ALLOWED_EMAILS` — isso decide quem consegue estabelecer uma sessão, não quem pode usar o chat. Quem é recusado volta para `/entrar?error=AccessDenied`.
- `proxy.ts` (no Next 16, o antigo `middleware.ts`) não bloqueia mais nada: toda requisição passa. Ele ainda chama `auth()`, só para o cookie de sessão continuar sendo lido e rotacionado.
- As rotas do BFF não chamam mais nenhuma verificação de sessão antes de falar com o backend. A única proteção contra abuso é o rate limit do backend, que vale igual com ou sem login.
- `ALLOWED_EMAILS` continua sendo lida na hora do uso, nunca no carregamento do módulo, e continua decidindo quem entra com a conta Google. Tirar um e-mail da lista só afeta quem pode logar, não quem pode usar o chat.
- Com `cacheComponents`, quem lê a sessão numa página ou layout fica dentro de `<Suspense>`. O `UserMenu` (`components/chat/user-menu.tsx`) mostra o e-mail e o botão "Sair" quando há sessão, e um botão "Login" (que abre um popover com "Entrar com Google") quando não há.
- `/entrar` continua existindo, mas não é mais a porta de entrada do site: nada redireciona para lá. Auth.js ainda manda alguém para `/entrar` se a conta Google for recusada (`AccessDenied`) ou se precisar de uma página própria de login/erro.

Para rodar local, `ALLOWED_EMAILS` só importa para testar o login em si (com um e-mail de teste, confira que o fluxo completa e grava a sessão). O resto do site, incluindo as rotas do BFF, funciona sem sessão alguma. O login real com o Google precisa do cliente OAuth, que fica com o @euvhmac: peça `AUTH_GOOGLE_ID` e `AUTH_GOOGLE_SECRET` a ele e coloque em `frontend/.env.local`, que o git ignora. O cliente OAuth também precisa da URL `http://localhost:3000/api/auth/callback/google` como URI de redirecionamento autorizado.

## O que a API faz e a tela precisa tratar

O contrato define os formatos. Esta seção descreve o comportamento da API que já está na `master` (tarefas B4 e B7), que o contrato sozinho não mostra.

### Streaming

- A API só responde em SSE quando o `Accept` pede `text/event-stream`. Sem o header, ou com `*/*`, a resposta é um JSON `Mensagem`.
- O navegador não pode usar `EventSource`, que só faz GET. O componente chama `POST /api/conversas/{id}/mensagens` com `fetch` e lê `response.body` com um reader, entregando os pedaços para `lib/sse.ts`.
- Cada evento chega como uma linha `event: <nome>`, uma linha `data: <JSON numa linha só>` e uma linha em branco. Não há `id:` nem comentário de keep-alive. Um evento pode vir dividido entre dois pedaços do stream, e um pedaço pode trazer vários eventos.
- A ordem é: `tool_call` (zero ou mais), `token` (vários), `citation` (zero ou mais) e, no fim, `done` ou `error`. Mostre o `tool_call` como status: "Buscando trechos...", "Consultando licitações...", "Lendo o trecho...".

### Erros

- Erro antes de o stream começar (401, 404, 422, 429) chega como status HTTP, com corpo `application/problem+json`.
- Erro depois que o stream começou chega com status 200, como evento `error` no formato `Problema`, e o stream fecha. Alguns `token` podem já ter aparecido: mantenha o texto parcial, mostre o erro embaixo e ofereça tentar de novo.
- O `error` do stream vem com `status` 503 (modelo fora do ar, ou resposta acima de 60 segundos) ou 500.
- Em todos os casos, o `detail` já vem em português e pode ir direto para a tela. Se faltar `detail`, use uma frase genérica sua. Nunca mostre `undefined` nem JSON cru.
- A pergunta é gravada antes de o agente rodar. Quando o agente falha, o histórico (`GET /api/conversas/{id}`) mostra a pergunta sem resposta, e a tela precisa aceitar esse caso.

### Citações e feedback

- O `[n]` chega dentro dos `token`, antes do evento `citation` que traz os dados do trecho. Até a citação chegar, mostre o `[n]` como texto. Quando ela chegar, o `[n]` vira um botão que abre o painel.
- Um `[n]` sem citação correspondente continua como texto. O agente real remove as citações que não conferem.
- O `done` traz o `mensagem_id` da resposta gravada, que é o id usado no feedback. Na resposta JSON, é o `id` da `Mensagem`.
- No feedback, vale a última nota: o usuário pode trocar de positivo para negativo. Só respostas do assistente aceitam nota. Mensagem do usuário devolve 422.

### Limites

- A pergunta tem até 1.000 caracteres depois de tirar os espaços das pontas, e pergunta vazia devolve 422. Para contar igual ao backend, use `[...texto.trim()].length`, que conta emoji como 1, como o Python.
- Rate limit: 10 perguntas e 10 conversas novas por minuto, por chave. O site inteiro usa uma chave só (`web`), então esse limite é dividido entre todos os visitantes. Em 429, diga quantos segundos esperar, a partir do `Retry-After`.

### Conversas e cidades

- Não existe endpoint que liste conversas. Todos os visitantes usam a mesma chave, então quem tiver o id de uma conversa consegue abri-la. O id é um UUID aleatório e funciona como um link secreto.
- `GET /api/cidades` traz, por cidade, a quantidade de diários e a data do último. Serve para a tela dizer até quando vão os dados.

### Datas

Os campos `data` e `ultimo_diario` são só data (`2026-10-14`), sem hora. `new Date("2026-10-14")` lê esse texto como meia-noite em UTC, e no fuso de Brasília ele vira 13/10. Formate a partir do próprio texto ou use `timeZone: "UTC"` no `Intl.DateTimeFormat`. Campos com hora, como `criada_em`, podem passar por `Date` com `timeZone: "America/Sao_Paulo"`. Na tela, datas sempre em dd/mm/aaaa.

## Texto do modelo

A resposta do assistente é escrita por um modelo de linguagem a partir do texto dos diários, então é dado não confiável.

- Mostre o texto com react-markdown, sem HTML cru (não use `rehype-raw`), e nunca com `dangerouslySetInnerHTML`. Isso evita XSS se o modelo, ou um diário, trouxer HTML ou script.
- O único link clicável de uma resposta é o `url_pdf` das citações, que vem do banco. Link que o modelo escrever no meio do texto aparece como texto simples (troque o componente `a` do react-markdown). Links externos abrem em nova aba, com `rel="noopener noreferrer"`.

## Desenvolvimento local

São dois modos.

### Mock do Prism, sem backend

Da raiz do repositório:

```bash
npx @stoplight/prism-cli mock contracts/openapi.yaml   # http://127.0.0.1:4010
```

O Prism responde com os exemplos do contrato. Serve para montar as rotas BFF e a tela em JSON (F2 e F3), mas não simula o stream evento por evento.

### API local com o agente falso

A API real roda na sua máquina com o `FakeAgentRunner`, um agente de mentira que não chama modelo nenhum e não custa nada. Ele responde sempre o mesmo texto, em pedaços, com um `tool_call` e uma citação do primeiro trecho do banco. É o modo da F4 e da F5. Depois que o agente real entrar (A3), a API local continua usando o agente falso quando não houver projeto do Google configurado.

Precisa de Docker e do `uv` (https://docs.astral.sh/uv/).

```bash
cd backend
cp .env.example .env                    # local database URL; the CLI fails without it
docker compose up -d                    # Postgres + pgvector on 127.0.0.1:5433
uv sync
uv run alembic upgrade head             # create the tables
uv run chatbot criar-chave --nome web   # prints the key once: put it in frontend/.env.local
uv run chatbot ingest backfill --desde 2026-11-25 --dev   # real gazettes, fake embeddings
uv run fastapi dev app/main.py          # http://127.0.0.1:8000, docs at /docs
```

O `ingest` com `--dev` baixa alguns diários de verdade do Querido Diário e grava embeddings falsos. Sem ele, o banco fica vazio e o agente falso não tem trecho para citar.

## Testes

- Vitest para a lógica que não é visual: `lib/sse.ts` (evento dividido entre pedaços, vários eventos num pedaço, evento `error`), a quebra do texto com `[n]` em pedaços de texto e de citação, a leitura do `problem+json` e a formatação de datas.
- Teste de componente com Testing Library é opcional. Teste de ponta a ponta no navegador fica fora do MVP.

## Interface

- Avise na tela que as respostas vêm dos diários de Contagem e Betim e que o usuário não deve digitar dados pessoais.
- Toda citação abre o trecho no painel lateral e tem link para o PDF oficial.
- Mostre o estado de cada etapa: criando a conversa, ferramenta em uso, resposta chegando, erro.
- A tela funciona no celular a partir de 360 px de largura.
- Dá para usar tudo só com o teclado, com o foco sempre visível.
- Interface toda em português.

## Deploy (tarefa I4)

- O `frontend/Dockerfile` entra só na I4, depois da F5. Assim que ele existe, todo merge na `master` faz o pipeline (`deploy-hml.yml`) gerar e publicar a imagem `web`.
- `output: "standalone"` no `next.config.ts`. A imagem final usa Node 26, roda com usuário sem root e escuta na porta da variável `PORT` (o Cloud Run usa 8080), com `HOSTNAME=0.0.0.0`.
- `BACKEND_URL` e `BACKEND_API_KEY` são lidas pelas rotas do servidor quando o app roda, não no build. Por isso a mesma imagem serve para qualquer ambiente.

## CI

A F1 cria `.github/workflows/frontend.yml`, no molde do `backend.yml`. Ele roda em PR que mexe em `frontend/` ou em `contracts/`, com `permissions: contents: read` e Node lido do `.nvmrc`. Os passos são `npm ci`, `npm run lint`, `npx tsc --noEmit`, `npm test`, `npm run build` e `npm run gen:api` seguido de `git diff --exit-code lib/api-types.ts`. O último passo falha se o contrato mudou e os tipos não foram gerados de novo. O CodeQL (`codeql.yml`) já analisa JavaScript e TypeScript.

O limite de 400 linhas por PR não conta arquivos gerados: `package-lock.json`, `lib/api-types.ts` e os componentes que o shadcn copia para `components/ui/`.
