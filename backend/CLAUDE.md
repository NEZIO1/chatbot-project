# Backend

API REST em FastAPI, pipeline de ingestão e o agente. Dono: @euvhmac. O agente (`app/agent/`) é feito em par pelos dois.

## Como as tarefas do backend são executadas

As tarefas do plano marcadas com dono @euvhmac são delegadas a subagentes: modelo Sonnet, esforço `xhigh`, um subagente por tarefa. O briefing é o texto da tarefa no plano mais as seções da spec que ela cita. A sessão principal revisa o diff, roda o comando de verificação e só então abre o PR. Tarefas feitas em par (agente e evals) não são delegadas.

## Stack

- Python 3.12 gerenciado com `uv`. Nunca use `pip install` direto: `uv add <pacote>`.
- FastAPI + Uvicorn. SQLAlchemy 2 com psycopg 3. Migrações com Alembic.
- Postgres 16 com a extensão `pgvector`. Localmente, via `docker compose`.
- Testes com `pytest`. Lint e formatação com `ruff`.

## Estrutura

```
backend/
  app/
    main.py          # FastAPI app, routers, error handlers
    config.py        # settings from env (pydantic-settings)
    auth.py          # Bearer API key check
    ratelimit.py     # in-memory rate limit per client and route
    openapi.py       # fixes FastAPI's generated OpenAPI so it matches the contract
    api/             # one router per resource (cidades, conversas, trechos)
    agent/           # agent loop, tools, system prompt, citation validation
    llm/             # LLMClient interface + one adapter per provider
    db/              # models, session, queries
    ingest/          # Querido Diario client, cleaning, chunking, extraction
    cli.py           # admin commands (create API key, backfill)
  migrations/        # Alembic
  tests/
```

## Regras

- O formato de entrada e saída de cada endpoint segue `contracts/openapi.yaml`. Se o FastAPI gerar algo diferente do contrato, o contrato ganha.
- Erros saem no formato Problem Details (RFC 9457), com `Content-Type: application/problem+json`. Nunca devolva stack trace para o cliente.
- Ferramentas do agente só executam SQL parametrizado escrito por nós. O modelo preenche filtros; ele nunca escreve SQL.
- Toda citação que o agente devolve passa pela validação em `app/agent/citations.py`: o `trecho_id` precisa ter vindo de uma ferramenta na mesma pergunta.
- O código fala com o LLM só através de `app/llm/LLMClient`. Nenhum módulo fora de `app/llm/` importa SDK de provedor.
- A ingestão é idempotente: rodar duas vezes no mesmo período não duplica nada. A chave natural de um diário é o hash que vem no nome do arquivo `.txt` do Querido Diário.
- Logs em JSON no stdout (o Cloud Run coleta sozinho). Nunca logue a API key, nem o texto completo de prompts com dados de usuário.
- Chaves de API ficam no banco só como hash SHA-256. A chave em texto aparece uma única vez, na saída do comando que a cria.

## Testes

- Teste unitário para lógica pura: chunking, limpeza de texto, validação de citações, fusão de rankings, parsing da extração.
- Teste de integração para endpoints e queries, contra um Postgres real do `docker compose`. Não use SQLite no lugar do Postgres: pgvector e full-text em português não existem lá.
- O LLM é substituído por um `FakeLLMClient` determinístico nos testes. Nenhum teste automatizado chama modelo de verdade; isso é trabalho dos evals.
