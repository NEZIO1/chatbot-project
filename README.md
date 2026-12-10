# Chatbot dos Diários Oficiais de Contagem e Betim

[![backend](https://github.com/NEZIO1/chatbot-project/actions/workflows/backend.yml/badge.svg)](https://github.com/NEZIO1/chatbot-project/actions/workflows/backend.yml)
[![frontend](https://github.com/NEZIO1/chatbot-project/actions/workflows/frontend.yml/badge.svg)](https://github.com/NEZIO1/chatbot-project/actions/workflows/frontend.yml)
[![deploy hml](https://github.com/NEZIO1/chatbot-project/actions/workflows/deploy-hml.yml/badge.svg)](https://github.com/NEZIO1/chatbot-project/actions/workflows/deploy-hml.yml)
[![CodeQL](https://github.com/NEZIO1/chatbot-project/actions/workflows/codeql.yml/badge.svg)](https://github.com/NEZIO1/chatbot-project/actions/workflows/codeql.yml)

Um chatbot que responde perguntas sobre os Diários Oficiais de Contagem e Betim (MG) e cita, em toda resposta, o trecho exato e o PDF oficial de onde tirou a informação.

> "Qual a maior licitação de Betim em dezembro?"
> "Quais licitações de saúde Contagem publicou neste mês?"
> "O que saiu sobre medicamentos nos diários de Contagem?"

O diário oficial é onde a prefeitura publica licitações, contratos, nomeações e decretos. É informação pública, mas chega em PDFs longos, sem busca boa e sem estrutura. O projeto lê esses diários todos os dias, organiza o conteúdo e deixa qualquer pessoa perguntar em português, com a fonte sempre à vista para conferir.

**No ar:** [chatbot.hml.vhmac.com](https://chatbot.hml.vhmac.com) (acesso livre, veja [Estado atual](#estado-atual)) · **API:** [api.chatbot.hml.vhmac.com/docs](https://api.chatbot.hml.vhmac.com/docs)

| Resposta com citação | Trecho citado, com o link para o PDF oficial |
|---|---|
| ![Resposta do chatbot à pergunta "Qual a maior licitação de Betim em dezembro?", com a citação [1]](docs/img/resposta.png) | ![Painel lateral com o trecho do diário de Betim de 02/12/2026 que sustenta a resposta](docs/img/citacao.png) |

A resposta acima é real, do ambiente de homologação. O painel da direita mostra o trecho do diário de Betim de 02/12/2026 de onde saíram o número da concorrência e o valor, e o botão "Abrir PDF oficial" leva ao documento publicado pela prefeitura.

---

## Sumário

1. [Em um minuto](#em-um-minuto)
2. [O que o projeto demonstra](#o-que-o-projeto-demonstra)
3. [Arquitetura](#arquitetura)
4. [Como uma pergunta é respondida](#como-uma-pergunta-é-respondida)
5. [Como os diários entram no sistema](#como-os-diários-entram-no-sistema)
6. [Stack](#stack)
7. [Infraestrutura e custo](#infraestrutura-e-custo)
8. [Segurança](#segurança)
9. [Qualidade: testes e evals](#qualidade-testes-e-evals)
10. [Decisões de engenharia](#decisões-de-engenharia)
11. [Como o projeto foi feito](#como-o-projeto-foi-feito)
12. [Rodando localmente](#rodando-localmente)
13. [API](#api)
14. [Estrutura do repositório](#estrutura-do-repositório)
15. [Estado atual](#estado-atual)
16. [Roteiro para apresentar o projeto](#roteiro-para-apresentar-o-projeto)
17. [Autores](#autores)

---

## Em um minuto

| | |
|---|---|
| **Problema** | Diários oficiais são públicos, mas difíceis de consultar: PDFs de 180 a 470 KB de texto por edição, publicados quase todo dia. |
| **Solução** | Um agente de IA com ferramentas de busca e de consulta a uma base estruturada de licitações. Ele responde em português e cita a fonte de cada afirmação. |
| **Diferencial** | O servidor confere cada citação antes de entregar a resposta. Se o modelo citar uma fonte que nenhuma ferramenta devolveu, a citação é descartada. |
| **Fonte dos dados** | API pública do [Querido Diário](https://queridodiario.ok.org.br) (Open Knowledge Brasil). |
| **Onde roda** | Google Cloud: Cloud Run, Postgres com pgvector numa VM da cota grátis e Gemini API. Deploy automático a cada merge. |
| **Equipe** | Duas pessoas, cada uma com o seu Claude Code, num processo de Spec-Driven Development com PRs revisados. |

---

## O que o projeto demonstra

O escopo é pequeno de propósito, mas a engenharia vai do dado bruto ao deploy, com as práticas de um sistema de produção.

| Competência | Como aparece no projeto | Onde ver |
|---|---|---|
| Agente com ferramentas | Loop de até 5 rodadas em que o modelo escolhe entre busca nos trechos, consulta SQL às licitações e leitura do trecho completo | [`backend/app/agent/`](backend/app/agent) |
| Busca híbrida | Full-text do Postgres em português e busca vetorial (pgvector, HNSW), combinadas com Reciprocal Rank Fusion | [`backend/app/db/busca.py`](backend/app/db/busca.py) |
| Extração estruturada com LLM | Um filtro de palavras-chave escolhe os trechos candidatos, o LLM devolve JSON e o Pydantic valida antes de gravar | [`backend/app/ingest/extraction.py`](backend/app/ingest/extraction.py) |
| Citações verificáveis | O modelo nunca vê ids internos, só números de fonte válidos para a pergunta atual. O servidor confere cada `[n]` | [`backend/app/agent/citations.py`](backend/app/agent/citations.py) |
| Streaming | Server-Sent Events com eventos tipados (`tool_call`, `token`, `citation`, `done`, `error`) do agente até a tela | [`frontend/lib/sse.ts`](frontend/lib/sse.ts) |
| Contrato primeiro | OpenAPI escrito antes do código. O front trabalhou contra um mock enquanto o back era implementado, e um teste falha se a API divergir do contrato | [`contracts/openapi.yaml`](contracts/openapi.yaml) |
| Infraestrutura como código | Todo recurso do GCP declarado em Terraform, com estado remoto e `plan` comentado em cada PR | [`infra/`](infra) |
| CI/CD sem chave estática | GitHub Actions entra no GCP por Workload Identity Federation, com uma identidade que só lê (PRs) e outra que escreve (só na `master`) | [`.github/workflows/`](.github/workflows) |
| Engenharia de custo | Postgres numa VM `e2-micro` da cota grátis em vez de Cloud SQL, Cloud Run escalando a zero, custo de cada etapa medido antes de rodar | [Infraestrutura e custo](#infraestrutura-e-custo) |

---

## Arquitetura

```mermaid
flowchart TB
    subgraph ingestao["Ingestão (todo dia, 07:00)"]
        SCH["Cloud Scheduler"] -.-> JOB
        QD["API do Querido Diário"] --> JOB["Cloud Run Job: ingest<br/>limpa, quebra em trechos,<br/>gera embeddings"]
        JOB -->|"trechos candidatos"| EXT["LLM extrai licitações<br/>JSON validado com Pydantic"]
    end

    subgraph consulta["Consulta"]
        U["Navegador"] -->|"login Google"| WEB["Cloud Run: web<br/>Next.js + BFF"]
        WEB -->|"HTTPS + Bearer<br/>servidor para servidor"| API["Cloud Run: api<br/>FastAPI + agente"]
    end

    JOB --> DB[("Postgres 16 + pgvector<br/>VM e2-micro sem IP público")]
    EXT --> DB
    API -->|"ferramentas:<br/>busca híbrida e SQL parametrizado"| DB
    API <-->|"Gemini API"| LLM["gemini-3.1-flash-lite<br/>gemini-embedding-001"]
    JOB <-->|"Gemini API"| LLM
```

São dois caminhos que se encontram no banco. Na ingestão, um job agendado busca os diários novos, prepara o texto, gera os embeddings e extrai as licitações para uma tabela própria. Na consulta, o navegador só fala com o servidor do Next.js, que guarda a chave da API e chama o FastAPI. Lá o agente decide quais ferramentas usar e responde em streaming.

---

## Como uma pergunta é respondida

```mermaid
sequenceDiagram
    autonumber
    actor U as Usuário
    participant W as Next.js (BFF)
    participant A as FastAPI (agente)
    participant G as Gemini
    participant D as Postgres

    U->>W: "Qual a maior licitação de Betim em dezembro?"
    W->>A: POST /v1/conversas/ID/mensagens (text/event-stream)
    A->>G: prompt de sistema + histórico + ferramentas
    G-->>A: chamar consultar_licitacoes(cidade=Betim, desde=2026-12-01, ordenar_por=valor)
    A-->>W: evento tool_call ("Consultando licitações...")
    A->>D: SQL parametrizado
    D-->>A: linhas + resumo (total, soma, maior e menor valor)
    A->>G: resultados, cada um com um número de fonte [1], [2]...
    G-->>A: resposta citando [1]
    A-->>W: eventos token (o texto aparece aos poucos)
    A->>A: confere se cada [n] veio de uma ferramenta nesta pergunta
    A-->>W: eventos citation e done
    W-->>U: resposta com citação clicável, trecho e link do PDF oficial
```

O exemplo acima mostra o fluxo, não uma resposta gravada. Alguns detalhes que fazem diferença:

- **O modelo nunca escreve SQL.** Ele só preenche filtros (cidade, modalidade, período, ordenação) de uma consulta escrita por nós. Campos como cidade e ordenação são `enum`. Isso elimina SQL injection e consultas imprevisíveis.
- **Perguntas de soma e contagem não dependem do modelo fazer conta.** A ferramenta de licitações devolve, junto das linhas, um resumo calculado pelo banco: total de licitações, quantas têm valor, soma, maior e menor.
- **Citação inventada não passa.** Cada trecho que uma ferramenta devolve ganha um número válido só naquela pergunta. Um `[n]` que não corresponde a nenhum deles não vira citação e vai para o log. A taxa de citações válidas é uma das métricas dos evals.
- **Sem evidência, sem resposta.** O agente só usa o que as ferramentas trouxeram. Se não encontrar, diz que não encontrou nos diários de Contagem e Betim, em vez de completar com conhecimento próprio.

As três ferramentas do agente:

| Ferramenta | O que faz |
|---|---|
| `buscar_trechos(consulta, cidade?, desde?, ate?)` | Busca híbrida: full-text e vetorial em paralelo, rankings fundidos por RRF, devolve os 8 melhores trechos |
| `consultar_licitacoes(cidade?, modalidade?, desde?, ate?, texto_objeto?, ordenar_por?, limite?)` | Consulta a tabela de licitações com SQL parametrizado, no máximo 20 linhas, mais o resumo agregado |
| `ler_trecho(fonte)` | Devolve o trecho inteiro e os vizinhos, para o agente conferir antes de afirmar |

---

## Como os diários entram no sistema

```mermaid
flowchart TB
    A["Busca diários novos<br/>no Querido Diário"] --> B{"hash já<br/>existe?"}
    B -->|sim| X["pula<br/>(idempotente)"]
    B -->|não| C["Baixa o .txt e limpa<br/>blocos repetidos"]
    C --> D["Quebra em trechos de até<br/>2.000 caracteres,<br/>250 de sobreposição"]
    D --> E["Embeddings de<br/>768 dimensões"]
    D --> F{"tem palavra de<br/>licitação?"}
    F -->|sim| G["LLM extrai<br/>modalidade, número,<br/>objeto e valor"]
    G --> H["Pydantic valida<br/>(1 nova tentativa)"]
    E --> I[("grava diário e trechos<br/>numa transação")]
    H --> I
```

- **Idempotente.** Um diário é identificado pelo hash do arquivo. Rodar a ingestão duas vezes no mesmo período não duplica nada.
- **Tamanho do trecho medido, não chutado.** O modelo de embedding corta o texto depois de 2.048 tokens sem avisar. Medimos a densidade dos diários reais (tabelas de números chegam a 1,1 caractere por token) e fixamos 2.000 caracteres para nenhum trecho ser cortado.
- **LLM só onde precisa.** Um filtro de palavras-chave (pregão, concorrência, dispensa, inexigibilidade...) escolhe os trechos candidatos. Só eles vão para o modelo, e o prompt proíbe estimar valor: campo ausente no texto fica nulo.
- **Ritmo controlado.** O embedder reserva a vez de cada requisição para ficar abaixo da cota de tokens por minuto, em vez de disparar tudo e esperar o erro 429.

---

## Stack

| Camada | Tecnologia |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript strict, Tailwind CSS 4, shadcn/ui, Auth.js v5 |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Alembic, Pydantic Settings, Typer, httpx |
| IA | Gemini API: `gemini-3.1-flash-lite` (agente e extração) e `gemini-embedding-001` (768 dimensões), via SDK `google-genai`, atrás de interfaces próprias (`LLMClient`, `Embedder`) |
| Banco | Postgres 16 + pgvector: full-text em português (GIN), vetores (HNSW) |
| Infra | Google Cloud: Cloud Run (serviços e jobs), Compute Engine, Cloud Scheduler, Secret Manager, Artifact Registry, Cloud Storage |
| IaC | Terraform, com estado remoto num bucket versionado |
| CI/CD | GitHub Actions, Workload Identity Federation, CodeQL |
| Qualidade | pytest contra Postgres real, Vitest, Ruff, ESLint, `terraform test` |
| Ferramentas | `uv` (Python), npm, Docker, Prism (mock do contrato) |

---

## Infraestrutura e custo

```mermaid
flowchart TB
    subgraph gcp["Google Cloud (us-central1)"]
        direction TB
        WEB["Cloud Run: web"] --> API["Cloud Run: api"]
        JOBS["Cloud Run Jobs:<br/>ingest e migrate"]
        SCH["Cloud Scheduler"] -.-> JOBS
        subgraph vpc["VPC privada"]
            VM[("VM e2-micro<br/>Postgres + pgvector")]
        end
        API -->|"Direct VPC egress"| VM
        JOBS -->|"Direct VPC egress"| VM
        VM -->|"pg_dump diário"| GCS["Cloud Storage<br/>backups, 14 dias"]
        SM["Secret Manager"] -.-> WEB
        SM -.-> API
        SM -.-> JOBS
        AR["Artifact Registry"] -.-> WEB
        AR -.-> API
    end
    GH["GitHub Actions"] -->|"Workload Identity<br/>Federation"| gcp
    DNS["DNS na Hostinger"] -->|"CNAME"| WEB
```

O orçamento entrou como requisito desde a spec. Algumas escolhas e o que cada uma economiza:

| Escolha | Alternativa comum | Efeito |
|---|---|---|
| Postgres numa VM `e2-micro` com 30 GB de disco `pd-standard` | Cloud SQL `db-f1-micro` | Dentro da cota grátis do Google, contra cerca de US$ 9,40 por mês do Cloud SQL, que cobra mesmo parado |
| Mapeamento de domínio do Cloud Run | Load balancer | Gratuito. O load balancer tem custo fixo mensal |
| Direct VPC egress | Conector Serverless VPC Access | O conector cobra como VMs ligadas o mês inteiro |
| Cloud Run com mínimo de 0 instâncias | Instância sempre ligada | Sem custo quando ninguém está usando |
| `gemini-3.1-flash-lite` | `gemini-3.5-flash` | Seis vezes mais barato. O modelo maior fica como plano B, se os evals mostrarem acerto baixo |

Estimativas feitas antes de rodar, com preços do Cloud Billing Catalog e a densidade medida dos diários:

| Uso | Estimativa |
|---|---|
| Uma pergunta no chat (até 5 rodadas de ferramenta) | cerca de US$ 0,0033 |
| Embeddings da ingestão diária | cerca de US$ 0,80 por mês |
| Extração de licitações | cerca de US$ 1,00 por mês |

---

## Segurança

- **A chave da API nunca chega ao navegador.** O front segue o padrão BFF (Backend for Frontend): o navegador chama as rotas do próprio Next.js, e só o servidor chama a API com a chave. O módulo que fala com o backend importa `server-only`, então o build falha se um componente de cliente tentar usá-lo.
- **Chaves de API com hash.** Uma chave por cliente (`web`, `postman`, `evals`), revogável uma a uma. O banco guarda só o SHA-256. Cada cliente só enxerga as conversas que criou.
- **Chat aberto, protegido por rate limit.** Qualquer pessoa usa o chat sem login; o limite de 10 perguntas e 10 conversas novas por minuto, por chave de API, é a proteção de custo. Login com Google pelo Auth.js ainda existe, mas só identifica os dois autores: só e-mails de uma lista entram na conta, e não é preciso logar para usar o site.
- **Banco fora da internet.** A VM do Postgres não tem IP público. A administração passa por um túnel IAP.
- **Sem chave JSON no CI.** O GitHub Actions usa Workload Identity Federation. Código de um PR ainda não revisado roda com uma identidade que só lê, e a que escreve só é aceita na `master`.
- **Segredos no Secret Manager.** Nenhum segredo no repositório, nos logs ou nos metadados das VMs.
- **Rate limit** de 10 perguntas por minuto por chave, e pergunta com no máximo 1.000 caracteres.
- **CodeQL** analisa Python e TypeScript em todo PR.

---

## Qualidade: testes e evals

Os testes automatizados rodam em todo PR, no GitHub Actions:

- **Backend:** 789 testes em pytest (contagem de 06/12/2026). Os de integração rodam contra um Postgres real com pgvector, sem SQLite no lugar. O LLM é trocado por um cliente falso determinístico, então nenhum teste gasta crédito.
- **Contrato:** um teste compara o OpenAPI gerado pelo FastAPI com `contracts/openapi.yaml` e falha se divergirem.
- **Frontend:** Vitest para a lógica que não é visual, como a leitura do stream SSE, a montagem das citações, as datas e a lista de acesso.
- **Infra:** `terraform fmt`, `validate` e `plan` em todo PR, com o plano comentado no próprio PR. O `terraform test` roda localmente, offline e com o provider mockado, e confere as regras da cota grátis e do firewall.

Os evals medem a qualidade do agente, e o desenho deles está na [spec, seção 9](docs/specs/2026-12-05-chatbot-diarios-design.md#9-evals). São cerca de 30 casos em três tipos:

| Tipo | O que verifica |
|---|---|
| Factual | A resposta cita um diário da cidade e da data esperadas e contém os termos esperados |
| Agregação | Perguntas de maior, menor, total ou contagem trazem o número certo |
| Sem resposta | O agente diz que não encontrou, em vez de inventar |

As verificações são determinísticas, sem LLM como juiz, para a nota ser reproduzível e barata. As métricas são acerto por tipo, taxa de citações válidas, taxa de recusa correta e tokens por pergunta. Os números entram aqui quando a primeira rodada for feita.

---

## Decisões de engenharia

Cada escolha relevante está registrada na [spec, seção 12](docs/specs/2026-12-05-chatbot-diarios-design.md#12-decisões), com o motivo. As principais:

| Decisão | Motivo |
|---|---|
| Agente com ferramentas em vez de RAG simples | RAG puro não ordena nem soma. A ferramenta SQL resolve perguntas de maior, menor e total |
| SQL parametrizado em vez de text-to-SQL | Segurança e previsibilidade |
| Querido Diário em vez de scraping próprio | API aberta, texto já extraído, sem parser de PDF |
| Contagem e Betim em vez de Belo Horizonte | A coleta de BH no Querido Diário parou em março de 2026 |
| Next.js com BFF em vez de SPA | O navegador não guarda segredo |
| API key por cliente em vez de JWT | Quem chama a API são programas, não pessoas. É o modelo de Stripe e OpenAI |
| Gemini API por chave em vez do Vertex AI | A conta de teste gratuito do GCP não paga chamadas generativas do Vertex. O código mantém o Vertex como caminho alternativo, trocado por configuração |
| Login no app em vez do IAP | Sem confirmação oficial de que o IAP direto no Cloud Run funciona em projeto sem organização e com domínio próprio. O caminho garantido seria um load balancer pago |
| Terraform para toda a infra | Infra reproduzível e revisada em PR, ao custo de algumas horas a mais que um script |

---

## Como o projeto foi feito

O projeto foi feito em dupla, cada pessoa com o seu Claude Code, num Spec-Driven Development enxuto:

1. **Spec** ([`docs/specs/`](docs/specs)): o que construir e por quê. Muda por PR, como código.
2. **Plano** ([`docs/plans/`](docs/plans)): tarefas numeradas, cada uma com dono, arquivos, critérios de aceite e um comando de verificação.
3. **Tarefa:** uma branch, implementação com testes e um PR revisado pelo outro dono. A tarefa só termina quando todos os critérios passam.

Regras que valeram o projeto inteiro:

- **Contrato primeiro.** Nenhum lado usa campo ou endpoint que não esteja no `openapi.yaml`. Mudança no contrato vai num PR próprio.
- **Ninguém faz push na `master`.** Todo PR precisa da aprovação do outro dono, e o merge publica no ambiente de homologação.
- **TDD no backend.** O teste vem antes da implementação.
- **Quem abre o PR responde pelo código.** A IA escreve, mas a pessoa precisa saber explicar cada arquivo alterado.

Divisão: [@euvhmac](https://github.com/euvhmac) cuidou do backend, da ingestão e da infra. [@NEZIO1](https://github.com/NEZIO1) cuidou do frontend. O agente e os evals foram feitos em par.

---

## Rodando localmente

Precisa de Docker, [`uv`](https://docs.astral.sh/uv/) e Node 26. Sem nenhuma chave de IA configurada, a API usa um agente falso que responde sempre o mesmo texto, então dá para rodar tudo sem gastar nada.

**Backend**

```bash
cd backend
cp .env.example .env                    # local database URL
docker compose up -d                    # Postgres + pgvector on 127.0.0.1:5433
uv sync
uv run alembic upgrade head             # create the tables
uv run chatbot criar-chave --nome web   # prints the key once: put it in frontend/.env.local
uv run chatbot ingest backfill --desde 2026-11-25 --dev   # real gazettes, fake embeddings
uv run fastapi dev app/main.py          # http://127.0.0.1:8000, docs at /docs
```

**Frontend**

```bash
cd frontend
cp .env.example .env.local   # BACKEND_URL=http://127.0.0.1:8000 and the key printed above
npm install
npm run dev                  # http://localhost:3000
```

Para trabalhar no front sem subir o backend, o contrato vira um mock: `npx @stoplight/prism-cli mock contracts/openapi.yaml`.

**Testes**

```bash
cd backend && uv run pytest && uv run ruff check .
cd frontend && npm test && npm run lint
```

---

## API

Documentação interativa em `/docs`. A collection do Postman é importada direto de `/openapi.json` (Import, colar a URL, Auth do tipo Bearer Token).

| Método e caminho | Descrição |
|---|---|
| `GET /health` | Health check, sem autenticação |
| `GET /v1/cidades` | Cidades cobertas, quantidade de diários e data do último |
| `POST /v1/conversas` | Cria uma conversa |
| `GET /v1/conversas/{conversa_id}` | Conversa com todas as mensagens |
| `POST /v1/conversas/{conversa_id}/mensagens` | Envia uma pergunta. Responde em SSE (`Accept: text/event-stream`) ou num JSON só (`Accept: application/json`) |
| `POST /v1/mensagens/{mensagem_id}/feedback` | Avaliação positiva ou negativa da resposta |
| `GET /v1/trechos/{trecho_id}` | Texto de um trecho citado e os dados do diário |

Erros seguem o Problem Details (RFC 9457), com `detail` em português, pronto para aparecer na tela.

---

## Estrutura do repositório

```
.
├── backend/              FastAPI, agente, ingestão (Python)
│   ├── app/agent/        loop, ferramentas, prompt, validação de citações
│   ├── app/ingest/       cliente do Querido Diário, limpeza, chunking, extração
│   ├── app/llm/          interfaces LLMClient e Embedder, adapters Gemini
│   ├── app/db/           modelos, sessão, busca híbrida
│   └── tests/
├── frontend/             Next.js: telas, rotas BFF, login
├── contracts/            openapi.yaml, o contrato entre front e back
├── infra/                Terraform do GCP
│   ├── bootstrap/        projeto, billing, estado remoto, identidades do CI
│   └── dominio/          DNS e mapeamentos de domínio (aplicado localmente)
├── docs/
│   ├── specs/            o que construir e por quê
│   └── plans/            tarefas, critérios de aceite e verificação
└── .github/workflows/    CI do back e do front, plan do Terraform, deploy, CodeQL
```

---

## Estado atual

- **Ambiente:** homologação no ar em [chatbot.hml.vhmac.com](https://chatbot.hml.vhmac.com), publicado automaticamente a cada merge na `master`.
- **Acesso:** o chat é aberto, sem login, com o rate limit da API como proteção de custo. O login com Google continua no ar, mas é decorativo: só identifica os autores, não libera nada que o chat anônimo já não tenha.
- **Dados carregados:** diários de 01/12 a 04/12/2026 das duas cidades (9 diários, 1.144 trechos e 67 licitações). O sistema aceita qualquer período desde 01/09/2026. A ingestão diária está pausada por decisão de custo, porque o objetivo do projeto é demonstrar o sistema funcionando. Para retomar, basta reativar o agendamento.
- **Evals:** desenhados, com a primeira rodada pendente.

Fora do escopo desta versão: cadastro aberto de usuários, alertas por e-mail, outras cidades e ambiente de produção separado.

---

## Roteiro para apresentar o projeto

Um caminho de cerca de 5 minutos para mostrar o projeto a alguém:

1. **O problema (30 s).** Diário oficial é público, mas ninguém consegue achar nada nele. Abra um PDF de diário para mostrar o tamanho.
2. **A demo (2 min).** No site, pergunte "Qual a maior licitação de Betim em dezembro?". Mostre:
   - o status da ferramenta enquanto o agente trabalha;
   - o texto chegando em streaming;
   - o clique na citação, que abre o trecho e o link do PDF oficial.

   Depois, pergunte algo fora dos diários e mostre que o agente diz que não encontrou.
3. **Como funciona (1 min).** Use o diagrama de [Arquitetura](#arquitetura). Os pontos fortes: o agente escolhe ferramentas, o modelo nunca escreve SQL e o servidor confere cada citação.
4. **A engenharia (1 min).** Infra toda em Terraform, deploy automático com Workload Identity, banco na cota grátis, testes contra Postgres real e o processo de spec, plano e PR revisado.
5. **Os próximos passos (30 s).** Rodar os evals e publicar os números, comparar o `flash-lite` com o `flash` e abrir para mais cidades.

---

## Autores

- [@euvhmac](https://github.com/euvhmac): backend, ingestão e infraestrutura
- [@NEZIO1](https://github.com/NEZIO1): frontend
- Agente e evals: os dois, em par

Dados: [Querido Diário](https://queridodiario.ok.org.br), da Open Knowledge Brasil.
