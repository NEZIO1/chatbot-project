# Chatbot dos Diários Oficiais

Chatbot que responde perguntas sobre os Diários Oficiais de Contagem e Betim (MG). Cada resposta cita o trecho usado e traz o link para o PDF oficial.

> Em construção. A spec está em [`docs/specs/2026-12-05-chatbot-diarios-design.md`](docs/specs/2026-12-05-chatbot-diarios-design.md).

## Como funciona

Um job diário baixa os diários novos da API do [Querido Diário](https://queridodiario.ok.org.br), quebra o texto em trechos, gera embeddings e extrai as licitações para uma tabela estruturada. Quando alguém pergunta, um agente decide entre três ferramentas: busca híbrida nos trechos (texto e vetor), consulta às licitações com SQL parametrizado e leitura do trecho completo. O servidor confere cada citação antes de devolver a resposta.

```
Next.js (BFF)  --Bearer-->  FastAPI + agente  -->  Postgres + pgvector
                                                       ^
                               Cloud Run Job diário ---+
```

Tudo roda no Google Cloud: Cloud Run, Postgres numa VM da cota grátis (Compute Engine) e Vertex AI.

## Estrutura

| Pasta | Conteúdo |
|---|---|
| `backend/` | API FastAPI, agente e ingestão (Python) |
| `frontend/` | app Next.js com rotas BFF (TypeScript) |
| `contracts/openapi.yaml` | contrato REST entre front e back |
| `evals/` | perguntas de referência e script de avaliação do agente |
| `docs/` | spec e plano de implementação |

## Testar a API no Postman

No Postman, use Import e cole a URL `<api>/openapi.json`. A collection é criada com todos os endpoints. Em Auth, escolha Bearer Token e use a chave do cliente `postman`.

## Avaliação

Os números dos evals entram aqui quando a primeira versão do agente estiver pronta.

## Autores

- [@euvhmac](https://github.com/euvhmac): backend, ingestão e infra
- [@NEZIO1](https://github.com/NEZIO1): frontend
- Agente e evals: os dois, em par
