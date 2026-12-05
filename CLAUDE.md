# Chatbot dos Diários Oficiais

Chatbot que responde perguntas sobre os Diários Oficiais de Contagem e Betim (MG), sempre citando o trecho e o PDF oficial de onde tirou a resposta. Projeto de portfólio feito em dupla, cada pessoa com o seu Claude.

Antes de qualquer tarefa, leia a spec: `docs/specs/2026-12-05-chatbot-diarios-design.md`. O plano de implementação fica em `docs/plans/`. Se o pedido não está coberto por nenhum dos dois, pergunte antes de inventar escopo.

## Quem cuida do quê

| Pasta | Dono | Stack |
|---|---|---|
| `backend/` | @euvhmac | Python 3.12, uv, FastAPI, Postgres + pgvector |
| `frontend/` | @NEZIO1 | Next.js (App Router), TypeScript strict |
| `backend/app/agent/` | os dois, em par | agente, ferramentas, prompt |
| `evals/` | os dois, em par | Python, chama a API como cliente |
| `contracts/openapi.yaml` | os dois | contrato REST entre front e back |
| `infra/` | @euvhmac | Terraform |

Cada pasta tem um `CLAUDE.md` próprio com as convenções daquele lado.

## Processo: SDD simples

O projeto segue um Spec-Driven Development enxuto, em três peças:

1. Spec (`docs/specs/`): o que construir e por quê. Muda por PR, como código.
2. Plano (`docs/plans/`): tarefas numeradas, cada uma com dono, arquivos, critérios de aceite e comando de verificação.
3. Tarefa: uma branch, implementação com testes, um PR. A tarefa está pronta quando todos os critérios de aceite passam e o comando de verificação mostra a saída esperada.

Não use as skills do plugin superpowers neste projeto (brainstorming, writing-plans, executing-plans, subagent-driven-development e afins). O processo é este acima, mais leve de propósito, para gastar menos token e andar mais rápido.

Se durante uma tarefa aparecer algo que a spec não cobre, pare e pergunte. Não decida escopo sozinho.

## Regras que valem para os dois agentes

### Contrato primeiro

`contracts/openapi.yaml` é a fronteira entre front e back. Nenhum dos lados usa campo, endpoint ou status code que não esteja nele. Quando precisar mudar o contrato, a mudança vai num PR separado, só com o yaml, e o outro dono aprova antes de alguém implementar.

### Git

- Nunca faça commit ou push direto na `master`. Todo trabalho nasce numa branch: `feat/<assunto>`, `fix/<assunto>`, `docs/<assunto>` ou `chore/<assunto>`.
- Mensagens de commit em inglês, no padrão Conventional Commits (`feat(backend): add hybrid search tool`).
- PRs pequenos, de preferência abaixo de 400 linhas alteradas. Se passou disso, quebre.
- Todo PR precisa da aprovação do outro dono, que pode pedir ao próprio agente para revisar, aprovar e fazer merge. O agente nunca usa `--force` em branch compartilhada.
- Preencha o template de PR (`.github/pull_request_template.md`), incluindo como você testou.

### O humano responde pelo código

O Claude escreve, mas quem abre o PR precisa conseguir explicar cada arquivo alterado. Se a pessoa não entendeu algo que o agente gerou, o agente explica antes do PR sair. Código que ninguém sabe explicar não entra.

### Modo didático

Este projeto também serve para ensinar. Ao tomar uma decisão que não é óbvia, explique o motivo em uma a três linhas e dê o nome do conceito (por exemplo: "isso é idempotência", "isso é SQL parametrizado, evita injection"). Quando um comando de terminal não for trivial, diga o que ele faz antes de rodar. Prefira explicar e deixar a pessoa decidir a esconder a decisão dentro do código.

### Como trabalhar numa tarefa

1. Leia a tarefa no plano e o trecho relevante da spec.
2. Para lógica de backend, escreva o teste antes (TDD). No front, teste a lógica que não é visual (parsing do stream, formatação de citações).
3. Rode testes e lint antes de dizer que terminou. "Deve funcionar" não vale: mostre a saída.
4. Mantenha o escopo da tarefa. Melhorias que apareceram no caminho viram issue ou item no plano.

### Segredos

- Nunca coloque chave, senha ou token em código, commit, log ou print. Use `.env` (ignorado pelo git) e mantenha o `.env.example` atualizado com os nomes das variáveis, sem valores.
- A API key do backend só existe no servidor. Ela nunca chega ao navegador (ver `frontend/CLAUDE.md`).

### Google Cloud

- O projeto GCP é do @euvhmac e roda com crédito limitado. Agente nenhum cria, altera ou apaga recurso no GCP sem aprovação explícita do dono, mostrando o comando antes.
- Comandos de leitura (`list`, `describe`, logs) estão liberados.
- A infra é mínima de propósito (lista na spec, seção "Infra"). Não proponha recurso novo sem um motivo concreto escrito na spec.

### Idioma

- Interface, documentação, spec e comentários de PR: português.
- Código, nomes de variáveis, comentários no código e mensagens de log: inglês.
- Exceção: nomes de domínio que vêm da fonte de dados ficam em português quando traduzir confunde (`licitacao`, `diario`, `trecho`).

## Comandos

```bash
# backend (from backend/)
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run fastapi dev app/main.py

# frontend (from frontend/)
npm install
npm run dev
npm test
npm run lint
npm run gen:api   # regenerate lib/api-types.ts from the contract

# contract mock for frontend work (from repo root), on http://127.0.0.1:4010
npx @stoplight/prism-cli mock contracts/openapi.yaml
```

O backend já está em FastAPI. O `frontend/` continua com o esqueleto Vite até a tarefa F1, e os comandos de front acima valem depois dela. Como subir a API local para o front está no `frontend/CLAUDE.md`, seção "Desenvolvimento local".
