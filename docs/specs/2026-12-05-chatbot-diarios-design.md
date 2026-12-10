# Spec: chatbot dos Diários Oficiais de Contagem e Betim

- Data: 2026-12-05
- Autores: @euvhmac, @NEZIO1
- Status: em revisão

## 1. Objetivo

Um chatbot que responde perguntas sobre os Diários Oficiais de Contagem e Betim, com citação clicável do trecho e do PDF oficial em toda resposta. Exemplos de pergunta:

- "Quais licitações de pavimentação Betim abriu em novembro?"
- "Qual a maior licitação de Contagem desde setembro?"
- "O que saiu sobre merenda escolar no diário de Contagem da semana passada?"

O projeto é peça de portfólio para vaga de AI Engineer. Por isso, além de funcionar, ele precisa mostrar engenharia: agente com ferramentas, busca híbrida, extração estruturada, avaliação com números e deploy de verdade.

### Critério de pronto do MVP

1. O app web está no ar em `https://chatbot.hml.vhmac.com` e a API em `https://api.chatbot.hml.vhmac.com`, publicados automaticamente a cada merge na `master`.
2. A API está documentada em `/docs` e a collection importa no Postman a partir de `/openapi.json`.
3. A ingestão roda sozinha uma vez por dia.
4. Os evals rodam com um comando e os números estão no README.

### Fora do escopo do MVP

Cadastro aberto de usuários, alertas por e-mail, outras cidades, app mobile, ambiente de produção separado (o MVP tem só homologação). Ficam no README como próximos passos.

O site, porém, não é público: só entram os e-mails liberados (seção 4, "Acesso ao site"). **Atualização (2026-12-09):** essa restrição foi revertida — o chat ficou aberto a qualquer visitante, ver a nota na seção 4.

## 2. Fonte de dados

API pública do Querido Diário (Open Knowledge Brasil). Fatos verificados em 2026-12-05:

- A API mudou de endereço. O correto é `https://api.queridodiario.org.br`. O domínio antigo `api.queridodiario.ok.org.br` falha no TLS.
- O texto completo de cada diário vem no campo `txt_url`, que ainda aponta para `data.queridodiario.ok.org.br`. Esse domínio responde (HTTP 200). O equivalente sem `.ok` falha. A ingestão usa o `txt_url` exatamente como a API devolve.
- Belo Horizonte (IBGE 3106200) ficou de fora: o diário mais recente na base é de 2026-03-25.
- Cobertura desde 2026-09-01: Contagem (IBGE 3118601) com 56 diários, último em 2026-12-03; Betim (IBGE 3106705) com 52 diários, último em 2026-12-04.
- Cada diário tem entre 180 KB e 470 KB de texto.
- Os diários de Contagem repetem um bloco longo sobre assinatura digital. A limpeza remove esse bloco antes do chunking.

Recorte do MVP: Contagem e Betim, diários publicados a partir de 2026-09-01, com atualização diária.

## 3. Arquitetura

```
 Cloud Scheduler (diário, 07:00 America/Sao_Paulo)
        |
        v
 Cloud Run Job: ingest
   coletar -> baixar .txt -> limpar -> chunk -> embed -> gravar
                                   \-> filtro de palavras-chave -> LLM extrai licitação
        |
        v
 Postgres + pgvector (VM e2-micro, sem IP externo)
   diarios | chunks | licitacoes | conversas | mensagens | api_clients
        ^
        |
 Cloud Run: api (FastAPI)  <-- Postman, evals
   /v1/... -> agente -> buscar_trechos, consultar_licitacoes, ler_trecho
        ^
        | HTTPS + Authorization: Bearer (servidor para servidor)
        |
 Cloud Run: web (Next.js)
   rotas BFF guardam a API key -> navegador recebe só o stream
```

### Divisão do trabalho

- @euvhmac: infra, ingestão, banco, API, autenticação, deploy.
- @NEZIO1: app Next.js, rotas BFF, streaming, painel de citações.
- Em par (@NEZIO1 no teclado, @euvhmac navegando): agente e evals.

O contrato `contracts/openapi.yaml` é escrito primeiro. Com ele pronto, o front trabalha contra um mock e o back implementa em paralelo.

## 4. API REST

Contrato completo em `contracts/openapi.yaml`. Resumo:

| Método e caminho | Descrição |
|---|---|
| `GET /health` | health check, sem autenticação |
| `GET /v1/cidades` | cidades cobertas, quantidade de diários e data do último |
| `POST /v1/conversas` | cria uma conversa |
| `GET /v1/conversas/{conversa_id}` | conversa com todas as mensagens |
| `POST /v1/conversas/{conversa_id}/mensagens` | envia uma pergunta e recebe a resposta |
| `POST /v1/mensagens/{mensagem_id}/feedback` | avaliação positiva ou negativa da resposta |
| `GET /v1/trechos/{trecho_id}` | texto de um trecho citado e dados do diário |

### Resposta em dois formatos

O endpoint de mensagens escolhe o formato pelo header `Accept` (content negotiation):

- `Accept: text/event-stream`: streaming SSE, usado pelo app. Eventos: `tool_call` (ferramenta chamada, para mostrar status), `token` (pedaço do texto), `citation` (uma citação validada), `done` (id da mensagem e uso de tokens) e `error`.
- `Accept: application/json`: a resposta inteira num objeto só, usado por Postman e evals.

### Autenticação

Header `Authorization: Bearer <chave>`. Uma chave por cliente (`web`, `postman`, `evals`), revogável uma a uma. O banco guarda só o hash SHA-256 de cada chave. As chaves são criadas por um comando de administração, que mostra o valor em texto uma única vez.

A API não habilita CORS, porque nenhum navegador a chama diretamente. Quem chama é o servidor do Next.js, o Postman e o script de evals, e nenhum deles passa por CORS.

Cada cliente só enxerga as conversas que ele criou. Conversa de outro cliente devolve 404.

### Acesso ao site

**Atualização (2026-12-09):** a decisão abaixo, de 2026-12-06, foi revertida pelo @NEZIO1 (@euvhmac: confira quando voltar, já que a seção original e o código de controle de acesso foram seus). Depois de confirmar que a allowlist tinha só os dois donos, ficou claro que o gate machucava o propósito de portfólio: um recrutador que acha o link em produção batia num login que não podia passar, sem conseguir nem experimentar o chat. A decisão nova é abrir o chat para qualquer visitante; a proteção de custo que resta é o rate limit já existente (seção "Limites" abaixo, 10 perguntas e 10 conversas novas por minuto, por chave — já valia independente de sessão). O login com Google continua existindo, mas deixou de liberar qualquer coisa: hoje só identifica os dois donos para eles mesmos, sem gatilho nenhum atrás dele. O comportamento atual está em `frontend/CLAUDE.md`, seção "Acesso ao site". O texto abaixo fica como registro da decisão original.

Decidido em 2026-12-06. O hml é demonstração de portfólio, e cada pergunta gasta a Gemini API, que é paga. Por isso o site só abria para uma lista de e-mails, então os dos dois donos.

- Login com Google pelo Auth.js v5 (`next-auth`, tag `beta` no npm) dentro do Next.js. A sessão fica num cookie criptografado (JWT), sem banco, e vale 7 dias.
- Os e-mails liberados vêm da variável `ALLOWED_EMAILS`, separados por vírgula e comparados em minúsculas. Só conta e-mail verificado pelo Google (`email_verified`). Lista vazia ou ausente: ninguém entra. Isso é falha fechada (fail closed).
- A lista é conferida no login e de novo a cada requisição. Tirar um e-mail da lista corta o acesso no deploy seguinte, sem esperar a sessão vencer.
- O `proxy.ts` do Next bloqueia tudo, menos `/entrar`, `/api/auth/*` e arquivos estáticos. Página sem sessão redireciona para `/entrar`. Rota `/api/*` sem sessão recebe 401 em `application/problem+json`. Cada rota BFF confere a sessão de novo, porque o proxy não deve ser a única barreira (defesa em profundidade).
- Segunda barreira, no Google: a tela de consentimento do OAuth fica em modo de teste, com os mesmos e-mails como usuários de teste. O Google recusa qualquer outra conta antes de ela chegar ao site.
- O serviço `web` continua aberto para `allUsers` no Cloud Run, porque a barreira fica no app. A API não muda: ela já só aceita a chave do BFF.
- Os e-mails não entram no repositório. Eles ficam na variável `WEB_ALLOWED_EMAILS` do GitHub, que o pipeline passa ao Terraform.

### Limites

- Pergunta com no máximo 1.000 caracteres.
- Rate limit de 10 perguntas por minuto por chave, em memória, por instância. Com no máximo 2 instâncias no Cloud Run, isso é aceitável para o MVP.
- O agente recebe as 6 mensagens mais recentes da conversa como contexto.

### Formato de erro

Problem Details (RFC 9457), `Content-Type: application/problem+json`, com `type`, `title`, `status` e `detail`. O `detail` é escrito em português, para o front poder mostrar direto ao usuário.

## 5. Dados

| Tabela | Colunas principais |
|---|---|
| `diarios` | `id`, `cidade_ibge`, `data`, `edicao`, `edicao_extra`, `url_pdf`, `url_txt`, `hash` (único) |
| `chunks` | `id`, `diario_id`, `ordem`, `texto`, `tsv` (tsvector em português), `embedding` (vector) |
| `licitacoes` | `id`, `chunk_id`, `diario_id`, `cidade_ibge`, `data`, `modalidade`, `numero`, `objeto`, `valor` (numeric, pode ser nulo) |
| `conversas` | `id` (UUID), `api_client_id`, `criada_em` |
| `mensagens` | `id` (UUID), `conversa_id`, `papel`, `conteudo`, `citacoes` (jsonb), `feedback`, `uso_tokens` (jsonb), `criada_em` |
| `api_clients` | `id`, `nome`, `key_hash`, `ativo`, `criado_em` |

Índices: GIN em `chunks.tsv`, HNSW em `chunks.embedding`, B-tree em `licitacoes (cidade_ibge, data)` e em `licitacoes (valor)`.

A dimensão da coluna `embedding` depende do modelo de embedding escolhido (seção 8).

## 6. Ingestão

1. Para cada cidade, buscar no Querido Diário os diários publicados desde o último já gravado. Na primeira execução, desde 2026-09-01.
2. Pular diários cujo `hash` já existe. Isso deixa a ingestão idempotente.
3. Baixar o `.txt`, remover blocos repetidos (assinatura digital), normalizar espaços.
4. Quebrar em chunks de até 2.000 caracteres com 250 de sobreposição, respeitando quebras de seção quando houver. O limite vem do modelo de embedding, que corta o texto depois de 2.048 tokens: tabelas de números chegam a 1,1 caractere por token, e 2.000 caracteres ficam abaixo do limite mesmo assim (seção 8). Texto comum dá de 700 a 1.000 tokens por chunk.
5. Gerar embeddings em lote e gravar diário e chunks numa transação.
6. Extração de licitações:
   - um filtro de palavras-chave seleciona os chunks candidatos (pregão, concorrência, tomada de preços, dispensa, inexigibilidade, aviso de licitação);
   - só os candidatos vão para o LLM, que devolve JSON no schema da tabela `licitacoes`;
   - o JSON é validado com Pydantic. Se falhar, tenta uma vez. Se falhar de novo, o chunk é registrado no log e segue sem extração;
   - campo que não aparece no texto fica nulo. O prompt proíbe estimar valor.

Comandos: `ingest run` (incremental, usado pelo job) e `ingest backfill --desde AAAA-MM-DD`. Com `GEMINI_API_KEY` ou `GCP_PROJECT_ID` definido, os dois usam o embedder e o LLM reais (a chave da Gemini API vale primeiro, ver seção 8). Sem nenhum dos dois, só rodam com `--dev`, usando provedores falsos. Sem a flag eles se recusam a rodar, para o job agendado não gravar dado falso no banco de produção: o diário gravado é pulado pelo hash e nunca seria refeito.

## 7. Agente

### Loop

O modelo recebe o prompt de sistema, as mensagens recentes e a pergunta. A cada rodada, ele pode chamar ferramentas ou responder. Há um teto de 5 rodadas de ferramenta por pergunta. Ao atingir o teto, o agente responde com o que já tem ou diz que não encontrou.

### Ferramentas

1. `buscar_trechos(consulta, cidade?, desde?, ate?)`: busca híbrida. Roda a busca full-text do Postgres e a busca vetorial, junta os dois rankings com Reciprocal Rank Fusion e devolve os 8 melhores trechos com id, cidade, data e texto.
2. `consultar_licitacoes(cidade?, modalidade?, desde?, ate?, texto_objeto?, ordenar_por?, limite?)`: consulta a tabela `licitacoes` com SQL parametrizado. `cidade`, `modalidade` e `ordenar_por` são `enum`. `limite` vai no máximo a 20. Cada linha traz a fonte do trecho de origem, para poder ser citada. Junto das linhas vem um resumo de todas as licitações que passam no filtro (total, quantas têm valor, soma, maior e menor valor), para que perguntas de total e contagem não dependam de o modelo somar linhas.
3. `ler_trecho(fonte)`: devolve o trecho inteiro e os vizinhos, para o agente conferir antes de afirmar.

O modelo nunca escreve SQL. Ele só preenche filtros de uma consulta escrita por nós, o que evita injection e consultas imprevisíveis.

O modelo também nunca vê o id de um trecho. Cada trecho que uma ferramenta devolve ganha um número de fonte (1, 2, 3...), que vale só para a pergunta atual, e o servidor guarda a relação entre número e trecho.

### Citações

O prompt pede que toda afirmação tirada dos diários cite a fonte no formato `[n]`, com o número de fonte que a ferramenta devolveu. No fim da resposta, o servidor confere cada `[n]`. Número que veio de uma ferramenta nesta pergunta vira citação: evento `citation` e item em `citacoes`. Número que não veio não vira citação e vai para o log. O marcador continua no texto como texto comum, porque o texto já saiu no streaming. A taxa de citações válidas é uma das métricas dos evals.

### Quando não sabe

O agente responde somente com base no que as ferramentas trouxeram. Sem evidência, a resposta diz que não encontrou a informação nos diários de Contagem e Betim desde setembro de 2026, sem completar com conhecimento próprio.

## 8. Modelos

Escolhidos em 2026-12-05. Listamos o Model Garden do projeto e chamamos cada candidato uma vez, com uma pergunta em português e a ferramenta `buscar_trechos` declarada.

| Uso | Modelo | Endpoint (Vertex) | Preço de tabela |
|---|---|---|---|
| LLM (agente e extração de licitações) | `gemini-3.1-flash-lite` | `global` | US$ 0,25 por 1M tokens de entrada e US$ 1,50 por 1M de saída |
| Embeddings | `gemini-embedding-001`, com `outputDimensionality = 768` | `us-central1` | US$ 0,15 por 1M tokens |

- Provedor: o projeto usa a Gemini API (Google AI Studio, pré-pago), autenticada por chave de API, e não o Vertex AI. A conta de faturamento do projeto é de teste gratuito, e o crédito de teste não paga chamadas generativas do Vertex AI (regra do Google para contas de teste abertas depois de 2026-11-16). O sintoma é o 403 "Access requires an eligible paid billing account", descrito mais abaixo. Na Gemini API, com a chave, o `gemini-3.1-flash-lite` e o `gemini-3.5-flash` responderam 200 em todas as chamadas de teste, e o `gemini-embedding-001` devolveu 768 dimensões.
- A chave fica no Secret Manager, no segredo `gemini-api-key`, e entra no `api` e no job `ingest` como `GEMINI_API_KEY`. Com a chave definida, o backend usa a Gemini API para o LLM e para os embeddings. O `GCP_PROJECT_ID` (Vertex) só vale quando a chave não existe, então o Vertex continua no código como caminho de volta, para quando a conta tiver faturamento pago. Os nomes dos modelos são os mesmos nos dois provedores. O endpoint e o local da tabela acima só valem no Vertex: na Gemini API não há escolha de local.
- O LLM fica atrás da interface `LLMClient` e o embedder atrás de `Embedder`. Trocar de modelo é mudança de configuração (nome do modelo e endpoint em `Settings`), não de código.
- O endpoint `global` do Gemini custa 10% menos que o regional. Os dados são públicos, então não há exigência de região para o processamento.
- O vetor tem 768 dimensões, o mesmo tamanho da coluna `vector(768)` do banco. Os trechos são gravados com `task_type = RETRIEVAL_DOCUMENT` e a pergunta é convertida com `RETRIEVAL_QUERY`.
- A API `aiplatform.googleapis.com` foi ligada à mão no dia da escolha. Ela e o papel `roles/aiplatform.user` da service account `backend` estão no Terraform (`infra/apis.tf` e `infra/iam.tf`).
- No Vertex, o `gemini-embedding-001` aceita um texto por requisição, com até 2.048 tokens. O que passa disso é cortado sem erro (documentação do Vertex). No endpoint `global` ele respondeu 404 para este projeto (medido na A1), então os embeddings ficam no `us-central1`, onde a cota é de 50 mil tokens de entrada por minuto.
- No Vertex, as chamadas de embedding usam o método `predict` da API, e não o `embedContent`. Em 2026-12-06, o `embedContent` respondeu 403 ("an eligible paid billing account") para esse modelo, e o `predict` respondeu 200.
- Na Gemini API, o embedder chama o `embed_content` público do SDK, com `outputDimensionality = 768` e os mesmos `task_type`. Continua sendo um texto por requisição, em paralelo, para manter o ritmo, as tentativas e a falha de um texto separados dos demais. Essa API não devolve contagem de tokens por texto (nem `statistics` nem `usage_metadata`, medido em 2026-12-06), então o controle de ritmo fica com a estimativa de caracteres por token, sem o ajuste que o Vertex permite. Um texto de 12 mil caracteres, cerca de três vezes o limite, voltou com 200 e sem sinal de corte, então o corte também não é detectável. Os chunks de até 2.000 caracteres ficam abaixo do limite.
- A cota de 50 mil tokens por minuto é do Vertex, no `us-central1`. A Gemini API tem a sua, que depende do nível do projeto e aparece no AI Studio, e que ainda não conferimos. Enquanto isso, o ritmo segue em 45 mil tokens por minuto (`embedding_tokens_por_minuto`), que é seguro e pode subir por variável de ambiente quando a cota for conhecida.
- O texto dos diários é mais denso do que a seção 6 supunha. Na A1 passamos dois diários inteiros de novembro pelo embedder: o de Contagem teve 1,98 caracteres por token e o de Betim, 2,92. A mediana por chunk ficou em 1.202 e 1.011 tokens. No de Contagem, 20 dos 81 chunks eram tabelas de números com 2.186 a 2.889 tokens e foram cortados no limite; no de Betim, nenhum. Isso foi com chunks de 3.200 caracteres. Com 2.000, os seis chunks mais numéricos de um diário de cada cidade ficaram em no máximo 1.765 tokens, sem corte.
- Com essa densidade, a cota comporta cerca de 35 chunks por minuto. O embedder controla o próprio ritmo a 45 mil tokens por minuto (`embedding_tokens_por_minuto`), 10% abaixo da cota: cada requisição reserva a sua vez, em vez de disparar e esperar o 429. Na medição, o ritmo real ficou em 44 mil tokens por minuto.

Candidatos que ficaram de fora:

| Modelo | Motivo |
|---|---|
| `gemini-2.5-flash-lite` | Respondeu 404: não está liberado para projeto novo |
| `gemini-3.5-flash-lite` | Respondeu 403, pedindo "an eligible paid billing account". Vale testar de novo quando a conta tiver histórico |
| `gemini-3.5-flash` | Funciona, mas custa 6 vezes mais (US$ 1,50 e US$ 9,00 por 1M tokens). É o plano B se os evals mostrarem acerto baixo |
| `text-multilingual-embedding-002` | Funciona com 768 dimensões e custa menos. É o plano B de embedding |

Custo estimado com o volume do Querido Diário (39,9 MB de texto em 110 diários desde 2026-09-01, cerca de 35 diários por mês nas duas cidades) e com a densidade medida na A1 (0,41 token por byte de texto). Com chunks de 2.000 caracteres, um diário tem cerca de 1,6 vez mais chunks que com 3.200, e a extração faz 1,6 vez mais chamadas:

| Uso | Estimativa |
|---|---|
| Embeddings da ingestão | cerca de US$ 0,80 por mês (5,2 milhões de tokens) |
| Extração de licitações | cerca de US$ 1,00 por mês, supondo 30% dos trechos candidatos e 800 tokens de instrução por chamada |
| Perguntas no chat | cerca de US$ 0,0033 por pergunta (10 mil tokens de entrada e 500 de saída, com até 5 rodadas), ou US$ 3,30 a cada mil perguntas |
| Carga inicial desde 2026-09-01 | cerca de US$ 5,50, uma vez: 110 diários, US$ 2,50 de embeddings e US$ 3,00 de extração |

Os preços vêm da Cloud Billing Catalog API, consultada em 2026-12-05. O SKU do `gemini-embedding-001` aparece no catálogo como "Large Text Embedding Model", e a ligação entre os dois nomes é inferência nossa.

A conta de faturamento pode barrar os modelos de geração. Em 2026-12-06 todos os modelos Gemini testados (`gemini-3.1-flash-lite`, `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-3.7-flash`, `gemini-3.8-flash`, `gemini-3-flash-preview`, `gemini-4-argon` e `gemini-4-hydrogen`) responderam 403 com a mensagem "Access requires an eligible paid billing account in a supported region". Os embeddings continuaram funcionando pelo `predict`. Sem o LLM, a ingestão para no primeiro chunk candidato e o diário não é gravado. É o motivo da troca para a Gemini API descrita no início desta seção.

Risco conhecido: modelos pequenos são mais fracos em tool calling. No teste de escolha, o `gemini-3.1-flash-lite` chamou a ferramenta certa com os argumentos certos (`cidade: "Betim"`, `consulta: "merenda escolar"`), mas uma chamada não é uma avaliação. Os evals (seção 9) medem o acerto. Se ele ficar baixo, a primeira troca é para o `gemini-3.5-flash`, e o README registra a comparação.

## 9. Evals

Pasta `evals/`, script Python que chama a API com `Accept: application/json` usando a chave `evals`.

Casos em `evals/casos.yaml`, cerca de 30, em três tipos:

- factual: a resposta precisa citar um diário de uma cidade e data esperadas e conter termos esperados;
- agregação: perguntas de maior, menor, total ou contagem, que dependem de `consultar_licitacoes`. A resposta precisa conter o número esperado;
- sem resposta: perguntas sobre algo que não está nos diários. O agente precisa dizer que não encontrou.

As verificações são determinísticas (citação esperada presente, termo esperado presente, recusa presente). Isso deixa a nota reproduzível e barata.

Métricas: acerto por tipo, taxa de citações válidas, taxa de recusa correta, tokens médios por pergunta.

Mensagens com feedback negativo no app são revisadas e, quando fizer sentido, viram casos novos.

## 10. Erros e testes (em revisão)

Esta seção não foi discutida em conversa e precisa da aprovação dos dois.

### Erros

| Situação | Comportamento |
|---|---|
| Sem chave ou chave inválida | 401 |
| Rate limit estourado | 429 com header `Retry-After` |
| Conversa, mensagem ou trecho inexistente (ou de outro cliente) | 404 |
| Pergunta vazia ou acima do limite | 422 |
| LLM fora do ar ou com timeout | 503 em JSON. Em SSE, evento `error` e o stream fecha |
| Agente atinge o teto de rodadas | responde com o que tem, sem erro |
| Querido Diário fora do ar durante a ingestão | o job registra o erro e termina com falha. O Cloud Run Job tenta de novo e, se não der, o próximo dia recupera o período |
| Extração com JSON inválido | uma nova tentativa, depois log e segue |

Timeout total de uma pergunta: 60 segundos.

### Testes

- Backend: pytest com unitários para lógica pura e integração contra Postgres real no `docker compose`. O LLM é trocado por um cliente falso determinístico.
- Frontend: Vitest para parsing do SSE e montagem das citações.
- Contrato: um teste no backend compara o OpenAPI gerado pelo FastAPI com `contracts/openapi.yaml` e falha se divergirem.
- Qualidade do agente: evals (seção 9), rodados manualmente antes de cada PR que mexe no agente ou no prompt.
- CI no GitHub Actions em todo PR: lint, typecheck e testes do backend e do frontend, validação e `plan` do Terraform, e análise de segurança com CodeQL (seção 11, "CI/CD").

## 11. Infra no GCP

Lista completa. Recurso fora dela precisa de motivo escrito nesta seção.

| Recurso | Quantidade | Uso |
|---|---|---|
| Projeto dedicado | 1 | isola custo e permissões |
| VM Compute Engine `e2-micro` (Container-Optimized OS) com Postgres 16 + pgvector em container | 1 | banco e busca vetorial. Dentro da cota grátis do Google, custo próximo de zero. Sem IP externo |
| Discos persistentes `pd-standard` | 2 | boot de 10 GB (descartável) e dados de 20 GB (`prevent_destroy`). Os 30 GB somados são o limite grátis |
| VPC `chatbot`, 1 sub-rede, 2 regras de firewall, 1 endereço interno reservado | 1 | o banco fica fora da internet. Porta 5432 só da sub-rede (Cloud Run) e do IAP, porta 22 só do IAP |
| Bucket no Cloud Storage, backups do banco | 1 | `pg_dump` diário da VM, retenção de 14 dias, dentro dos 5 GB grátis |
| Artifact Registry, repositório remoto do Docker Hub | 1 | cache da imagem `pgvector/pgvector`, para a VM puxar a imagem sem IP externo |
| Cloud Run, serviço `api` | 1 | FastAPI e agente |
| Cloud Run, serviço `web` | 1 | Next.js com BFF |
| Cloud Run, jobs `ingest` e `migrate` | 2 | ingestão diária e migrações do banco a cada deploy |
| Cloud Scheduler | 1 gatilho | dispara o job |
| Secret Manager | 6 segredos | URL do banco com a senha (`database-url`), a senha pura que a VM lê no boot (`db-password`), chave `web` do BFF (`api-key-web`), chave da Gemini API (`gemini-api-key`, exigida pelo provedor que o projeto passou a usar, ver seção 8), chave que assina as sessões do site (`auth-secret`) e segredo do cliente OAuth do Google (`google-oauth-client-secret`), os dois do login (seção 4, "Acesso ao site") |
| Service accounts | 3 | `backend` (Gemini API pela chave, Vertex como reserva, segredos `database-url` e `gemini-api-key`), `web` (a chave do BFF e os dois segredos do login) e `db` (a VM do banco: lê `db-password`, grava backups, puxa a imagem) |
| Alerta de orçamento | 1 | avisos em 50%, 90% e 100% do orçamento mensal |
| Artifact Registry | 1 repositório | imagens Docker da `api` e do `web` |
| Bucket no Cloud Storage | 1 | estado remoto do Terraform, com versionamento e acesso público bloqueado |
| Workload Identity Federation | 1 pool + 1 provider | o GitHub Actions entra no GCP sem chave JSON |
| Service accounts do CI | 2 | `github-planner` (leitura, usada nos PRs) e `github-deployer` (escrita, só na `master`) |
| Mapeamento de domínio do Cloud Run | 2 | `chatbot.hml.vhmac.com` (web) e `api.chatbot.hml.vhmac.com` (api) |
| Cliente OAuth do Google (Google Auth Platform) | 1 | login do site. Criado à mão no console, porque não tem recurso no Terraform nem comando no `gcloud`. Público externo em modo de teste, com os e-mails liberados como usuários de teste |
| Registros DNS na Hostinger | 2 CNAME | apontam os subdomínios para o Google (a verificação do domínio é manual, ver "Domínio") |

O Cloud Run se conecta ao banco pela VPC, com Direct VPC egress: cada instância pega um IP da sub-rede e fala com o IP interno fixo da VM. Só o tráfego para endereços privados entra na VPC (`PRIVATE_RANGES_ONLY`), então a Gemini API, o Vertex AI e a API do Querido Diário seguem pelo caminho normal e não existe Cloud NAT. Os serviços rodam com no máximo 2 instâncias e escalam a zero.

### Banco

Postgres em VM, e não Cloud SQL, por custo. O Cloud SQL `db-f1-micro` custa cerca de US$ 9,40 por mês, parado ou não (US$ 0,0105 por hora mais US$ 0,17 por GB-mês de SSD, pelo catálogo oficial de preços). A cota grátis do Google cobre uma VM `e2-micro` não preemptível por mês em `us-west1`, `us-central1` ou `us-east1` e 30 GB-mês de disco `pd-standard`.

- Fica dentro da cota: `e2-micro`, discos `pd-standard` somando 30 GB, nenhum snapshot, nenhuma VM extra. A VM não tem IP externo, por segurança: banco sem endereço público não pode ser atacado pela internet. Ela acessa as APIs do Google pelo Private Google Access e puxa a imagem de um repositório remoto do Artifact Registry. A variável `db_external_ip` liga um IP como plano B, se esse caminho falhar. O custo seria zero: pelo Cloud Billing Catalog, as primeiras 744 horas de IP por mês, por conta de billing, são grátis.
- Container `pgvector/pgvector` com tag fixa, iniciado por `cloud-init` e `systemd` (o agente de containers do COS está obsoleto). Subir de versão é um PR que muda a tag, e o deploy recria a VM. Os dados ficam no disco separado e sobrevivem.
- A senha vem do Secret Manager no boot, pelo token do servidor de metadados. Nunca passa pelos metadados da instância, que o planner do CI consegue ler.
- Backup diário por `pg_dump` para um bucket, com 14 dias de retenção. A service account da VM só cria objetos, então uma VM comprometida não apaga os backups.
- Administração (criar chave de API, `psql`) pelo notebook, por um túnel IAP, sem abrir o banco para a internet e sem imprimir a chave no Cloud Logging.
- Não existe mais backup, patch nem rede gerenciados. O que isso exige está em `infra/DB.md`.

### Terraform

Toda a infra é declarada em Terraform, em `infra/`. Nenhum recurso é criado pelo console ou por `gcloud` solto, para que o projeto inteiro possa ser recriado do zero e cada mudança de infra passe por PR.

- `infra/bootstrap/`: projeto, vínculo com o billing, bucket do estado, alerta de orçamento e as identidades do GitHub Actions. Roda uma vez, com estado local, que depois é migrado para o bucket que ele mesmo criou (prefixo `bootstrap`).
- `infra/`: o resto (APIs, rede, VM do banco, bucket de backup, Artifact Registry, service accounts, segredos, Cloud Run, Scheduler), com estado remoto no bucket (prefixo `infra`). É a camada que o CI aplica.
- `infra/dominio/`: registros DNS na Hostinger (provider `hostinger/hostinger`) e mapeamentos de domínio do Cloud Run. Aplicada só localmente por @euvhmac, porque o token da Hostinger controla o domínio inteiro, inclusive o e-mail, e não pode virar segredo de um repositório de outra pessoa. Esses registros quase nunca mudam.
- Arquivos planos por assunto (`db.tf`, `run_api.tf`, `iam.tf`...), sem módulos próprios. Com um ambiente só, módulo é abstração sem uso.
- A senha do banco é gerada pelo Terraform (`random_password`) e gravada no Secret Manager. Ela também fica no estado, que por isso mora num bucket privado e versionado. As API keys não passam pelo Terraform: o Terraform cria o segredo vazio e o valor é gravado depois, pelo comando de criação de chave. A chave da Gemini API segue a mesma regra, com uma diferença: o segredo `gemini-api-key` foi criado à mão antes de existir no Terraform, e um bloco `import` o adota no primeiro `apply`. O valor continua sendo gravado à mão e nunca entra no estado.
- `infra/bootstrap/` e `infra/dominio/` são aplicadas por @euvhmac na máquina dele, sempre depois de um `plan` revisado. `infra/` é aplicada pelo CI no merge.

### CI/CD

GitHub Actions, com o GCP acessado por Workload Identity Federation (sem chave JSON).

```
PR para master:  testes, lint e typecheck (back e front)
                 terraform fmt, validate e plan (o plan vira comentário no PR)
                 CodeQL
merge na master: build das imagens (tag = SHA do commit) -> push no Artifact Registry
                 -> terraform apply em infra/ com as tags novas
                 -> job migrate -> smoke test em /health
```

- O deploy roda no ambiente `hml` do GitHub. A homologação é o único ambiente do MVP.
- Duas identidades. Nos PRs, o CI usa `github-planner`, que só lê. Assim, código de um PR ainda não revisado não consegue alterar a nuvem. Na `master`, usa `github-deployer`, que escreve, e o provider do Workload Identity só aceita essa identidade quando o ref é `refs/heads/master`.
- Consequência: quem faz merge na `master` muda a infra. Proteção da `master` com review obrigatório é requisito de segurança, não só boa prática.
- O `github-planner` lê o estado, e o estado contém a senha do banco. Num repositório de duas pessoas, isso é aceitável e fica registrado aqui.
- As variáveis do Actions (provider do Workload Identity, e-mails das service accounts, projeto, bucket do estado) não são segredos e ficam como variáveis do repositório, cadastradas pelo dono do repo.

### Domínio

- Região `us-central1`, uma das que têm mapeamento de domínio nativo e gratuito no Cloud Run. São Paulo não tem. O mapeamento ainda é recurso em preview, e o risco foi aceito para não pagar um load balancer.
- Domínio `vhmac.com`, com DNS na Hostinger. O Terraform cria um CNAME por subdomínio apontando para o Google.
- A verificação de propriedade no Google Search Console é feita à mão, de preferência por CNAME. O provider da Hostinger, ao remover um registro, apaga todos os registros de mesmo nome e tipo e recria os outros numa segunda chamada. Um TXT gerenciado na raiz poria nesse caminho o SPF do e-mail do domínio.

Ordem de criação: bootstrap, APIs e orçamento primeiro, porque não custam nada. A VM do banco também cabe na cota grátis, então não espera a ingestão: nasce junto com o resto de `infra/`, no primeiro `apply`, e o Postgres leva de 1 a 3 minutos para responder. O domínio entra depois que os serviços do Cloud Run existirem.

Não fazem parte do MVP: load balancer, Cloud NAT, conector Serverless VPC Access, Cloud Armor, GKE, Redis, Pub/Sub e ambiente de produção. A VPC entrou só para isolar o banco (decisão na seção 12) e não tem nenhum desses itens.

## 12. Decisões

| Decisão | Motivo |
|---|---|
| Querido Diário em vez de scraping próprio | API aberta, texto já extraído, sem parser de PDF |
| Contagem e Betim em vez de BH | BH sem coleta desde março de 2026 |
| Agente com ferramentas em vez de RAG simples | RAG puro não ordena nem soma. A ferramenta SQL resolve perguntas de maior, menor e total |
| SQL parametrizado em vez de text-to-SQL | segurança e previsibilidade |
| Next.js com BFF em vez de SPA | o navegador não guarda segredo. A chave fica no servidor do Next |
| API key Bearer por cliente em vez de JWT | quem chama são programas, não pessoas. É o modelo de Stripe e OpenAI. Trocar para JWT depois usa o mesmo header |
| Histórico no servidor | front mais simples e log real para os evals |
| Terraform para toda a infra | infra reproduzível e revisada em PR. Custa algumas horas a mais que um script `gcloud`, e a dupla aceitou esse custo |
| Deploy contínuo para homologação no merge | cada merge vira uma versão testável no domínio, e o pipeline é parte do portfólio |
| Workload Identity Federation com duas identidades | sem chave JSON para vazar, e PR não revisado não altera a nuvem |
| `us-central1` | tem mapeamento de domínio gratuito no Cloud Run e boa oferta de modelos no Vertex |
| Health check em `/health`, não `/healthz` | o Cloud Run reserva caminhos que terminam em "z" e responde 404 sem chamar o container. Descoberto no primeiro deploy |
| Mapeamento de domínio do Cloud Run em vez de load balancer | gratuito. O load balancer tem custo fixo mensal |
| VM `e2-micro` com Postgres em vez de Cloud SQL | custo próximo de US$ 0, contra cerca de US$ 9,40 por mês do Cloud SQL `db-f1-micro`, que cobra mesmo parado. Contrapartida aceita: backup, atualização do sistema e rede passam a ser nossos (`infra/DB.md`) |
| Banco sem IP externo, imagem por repositório remoto do Artifact Registry | não existe endereço público para atacar. O custo é zero com ou sem IP: o Cloud Billing Catalog não cobra as primeiras 744 horas de IP por mês, por conta de billing |
| Direct VPC egress em vez do conector Serverless VPC Access | o conector cobra como VMs ligadas o mês inteiro. O Direct VPC egress não tem recurso próprio para cobrar |
| Disco de dados separado do disco de boot | a VM pode ser recriada (sistema novo, `cloud-init` novo) sem perder dados |
| Túnel IAP para administrar o banco | criar chave de API e rodar `psql` no notebook, sem abrir a porta 5432 para a internet e sem imprimir a chave no Cloud Logging, como faria um job do Cloud Run |
| Login Google com lista de e-mails no app em vez do IAP | não conseguimos confirmar na documentação oficial que o IAP direto no Cloud Run funciona em projeto sem organização e com mapeamento de domínio. O caminho garantido seria um load balancer, por cerca de US$ 18 por mês. O login no app é grátis e funciona nos dois endereços do site |
| Auth.js v5 em vez de Better Auth | sessão sem banco e callback `signIn` documentado para recusar e-mail fora da lista. O Better Auth é o recomendado para projeto novo desde que absorveu o Auth.js (setembro de 2025), mas a forma de recusar login no modo sem banco não está documentada. Contrapartida aceita: o v5 ainda sai com a tag `beta` no npm |
| DNS da Hostinger aplicado só localmente | o token controla o domínio inteiro e não deve ficar num repositório de terceiros |
