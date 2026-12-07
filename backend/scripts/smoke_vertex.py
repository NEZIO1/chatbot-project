"""Smoke test of the real Vertex AI providers. The ONLY place that calls the real model.

Run from backend/ with the Application Default Credentials of the notebook
(`gcloud auth application-default login`) and the project in the environment:

    GCP_PROJECT_ID=<project> uv run python scripts/smoke_vertex.py
    GCP_PROJECT_ID=<project> uv run python scripts/smoke_vertex.py --vazao

Without options it makes: one `complete_json` (with the real schema of the licitacao extraction),
a tool-calling chat in two rounds (the second one sends the tool result back, which proves the
Gemini 3 thought signature round-trips), a third round without tools over that same history, and
the embeddings (documents and a query). It prints times and token counts, never credentials.
Costs well under US$ 0.001 per run.

`--vazao` measures the embedding throughput: 50 short distinct texts in `us-central1` and then in
`global`, with the configured concurrency. `--locais a,b,c` replaces that list (for example to try
other regions when one of them answers an error). Costs about US$ 0.0001 per location.
"""

import argparse
import asyncio
import logging
import math
import os
import statistics
import sys
import time
import warnings
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from app.config import Settings
from app.ingest.extraction import EXTRACTION_SYSTEM_PROMPT, LicitacoesExtraidas
from app.llm.base import (
    ChatMessage,
    LLMError,
    LLMEvent,
    TextDelta,
    ToolCallRequest,
    ToolSpec,
    UsageReport,
)
from app.llm.vertex import VertexLLMClient
from app.llm.vertex_embeddings import VertexEmbedder

SAMPLE_TEXT = (
    "AVISO DE LICITAÇÃO. PREGÃO ELETRÔNICO Nº 045/2026. A Prefeitura Municipal de Betim torna "
    "público que realizará licitação na modalidade pregão eletrônico para a aquisição de gêneros "
    "alimentícios destinados à merenda escolar da rede municipal, no valor total estimado de "
    "R$ 1.234.567,89. As propostas poderão ser enviadas até o dia 10/12/2026."
)


class BuscarTrechosArgs(BaseModel):
    """Same shape as the `buscar_trechos` tool of the spec (section 7): optional filters, enum."""

    consulta: str = Field(description="Palavras-chave da busca, em português.")
    cidade: Literal["Contagem", "Betim"] | None = Field(
        default=None, description="Filtra a cidade."
    )
    desde: date | None = Field(default=None, description="Data inicial (AAAA-MM-DD).")
    ate: date | None = Field(default=None, description="Data final (AAAA-MM-DD).")


BUSCAR_TRECHOS = ToolSpec(
    name="buscar_trechos",
    description="Busca trechos dos diários oficiais de Contagem e Betim.",
    parameters=BuscarTrechosArgs.model_json_schema(),
)

SYSTEM = (
    "Você responde perguntas sobre os diários oficiais de Contagem e Betim. Use a ferramenta "
    "buscar_trechos antes de responder e cite a fonte no formato [n]. Responda em português, "
    "em uma frase."
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--vazao", action="store_true", help="mede a vazão dos embeddings (us-central1 e global)"
    )
    parser.add_argument(
        "--locais",
        default="us-central1,global",
        help="locais do --vazao, separados por vírgula (padrão: us-central1,global)",
    )
    args = parser.parse_args()

    project = os.environ.get("GCP_PROJECT_ID")
    if not project:
        print("Erro: defina GCP_PROJECT_ID no ambiente.", file=sys.stderr)
        return 2
    # database_url is required by Settings but the smoke never touches the database. The API key is
    # cleared on purpose: this script checks Vertex AI, and a GEMINI_API_KEY in the environment
    # would silently switch it to the Gemini Developer API.
    settings = Settings(
        database_url="postgresql+psycopg://unused", gcp_project_id=project, gemini_api_key=None
    )
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    # Expected on a laptop (ADC of `gcloud auth application-default login` has no quota project):
    # the project is passed explicitly to the SDK, so the warning only adds noise here.
    warnings.filterwarnings("ignore", message=".*without a quota project.*")
    logging.getLogger("google.auth._default").setLevel(logging.ERROR)

    try:
        if args.vazao:
            return throughput(settings, args.locais.split(","))
        return smoke(settings)
    except LLMError as exc:
        print(f"FALHA: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


# --- the smoke ------------------------------------------------------------------------------


def smoke(settings: Settings) -> int:
    llm = VertexLLMClient.from_settings(settings)
    embedder = VertexEmbedder.from_settings(settings)
    print(
        f"LLM {settings.llm_model} ({settings.llm_location}), "
        f"thinking={settings.llm_thinking_level} | embeddings {settings.embedding_model} "
        f"({settings.embedding_location})\n"
    )

    print("1. complete_json (schema real da extração de licitações)")
    started = time.monotonic()
    result = llm.complete_json(
        EXTRACTION_SYSTEM_PROMPT, f"<trecho>\n{SAMPLE_TEXT}\n</trecho>", LicitacoesExtraidas
    )
    print(f"   {time.monotonic() - started:.2f}s, tokens {_tokens(llm.last_usage)}")
    for item in result.licitacoes:
        print(f"   -> {item.modalidade.value} nº {item.numero} valor={item.valor}")
    ok = bool(result.licitacoes)

    print("\n2. stream_chat, rodada 1 (o modelo deve chamar buscar_trechos)")
    question = ChatMessage.user("O que os diários de Betim dizem sobre merenda escolar?")
    events, ttft, total = asyncio.run(_run_round(llm, [question], [BUSCAR_TRECHOS]))
    calls = [e for e in events if isinstance(e, ToolCallRequest)]
    print(f"   primeiro evento em {ttft:.2f}s, rodada em {total:.2f}s, {_summary(events)}")
    for call in calls:
        signature = "sim" if call.provider_state else "não"
        print(f"   -> {call.name}({call.args}) id={call.id!r} assinatura={signature}")
    ok = ok and bool(calls)

    history: list[ChatMessage] = [question]
    if calls:
        print("\n3. stream_chat, rodada 2 (devolve o resultado da ferramenta: prova a assinatura)")
        history += [ChatMessage.assistant(_text_of(events), tool_calls=calls)]
        history += [
            ChatMessage.tool(
                tool_call_id=call.id,
                tool_name=call.name,
                result={
                    "trechos": [
                        {
                            "fonte": 1,
                            "cidade": "Betim",
                            "data": "2026-11-25",
                            "texto": "Aviso de pregão eletrônico 045/2026 para merenda escolar.",
                        }
                    ]
                },
            )
            for call in calls
        ]
        events2, ttft2, total2 = asyncio.run(_run_round(llm, history, [BUSCAR_TRECHOS]))
        print(f"   primeiro evento em {ttft2:.2f}s, rodada em {total2:.2f}s, {_summary(events2)}")
        print(f"   -> {_text_of(events2)!r}")
        ok = ok and bool(_text_of(events2))

        print("\n4. stream_chat sem ferramentas sobre o mesmo histórico (rodada final do teto)")
        events3, _, total3 = asyncio.run(_run_round(llm, history, []))
        print(f"   rodada em {total3:.2f}s, {_summary(events3)}")
        print(f"   -> {_text_of(events3)!r}")
        ok = ok and bool(_text_of(events3))

    print("\n5. embeddings")
    docs = [
        "Aviso de pregão eletrônico para aquisição de gêneros alimentícios da merenda escolar.",
        "Portaria de nomeação de servidor para cargo comissionado na Secretaria de Saúde.",
    ]
    started = time.monotonic()
    doc_vectors = embedder.embed(docs)
    print(f"   embed({len(docs)} textos): {time.monotonic() - started:.2f}s")
    started = time.monotonic()
    query_vector = embedder.embed_query("merenda escolar")
    print(f"   embed_query: {time.monotonic() - started:.2f}s")
    norm = math.sqrt(sum(x * x for x in doc_vectors[0]))
    print(
        f"   dimensões: {len(doc_vectors[0])} (esperado {settings.embedding_dim}), norma {norm:.3f}"
    )
    similarities = [_cosine(query_vector, v) for v in doc_vectors]
    print(
        f"   similaridade de 'merenda escolar': merenda={similarities[0]:.3f}, "
        f"nomeação={similarities[1]:.3f}"
    )
    ok = ok and len(query_vector) == settings.embedding_dim and similarities[0] > similarities[1]

    print("\nRESULTADO:", "OK" if ok else "FALHOU")
    return 0 if ok else 1


async def _run_round(
    llm: VertexLLMClient, messages: list[ChatMessage], tools: list[ToolSpec]
) -> tuple[list[LLMEvent], float, float]:
    """One stream_chat round: its events, the time to the first event and the total time."""
    started = time.monotonic()
    first: float | None = None
    events: list[LLMEvent] = []
    async for event in llm.stream_chat(SYSTEM, messages, tools):
        if first is None:
            first = time.monotonic() - started
        events.append(event)
    return events, first or 0.0, time.monotonic() - started


def _text_of(events: list[LLMEvent]) -> str:
    return "".join(e.text for e in events if isinstance(e, TextDelta))


def _summary(events: list[LLMEvent]) -> str:
    deltas = sum(isinstance(e, TextDelta) for e in events)
    calls = sum(isinstance(e, ToolCallRequest) for e in events)
    usage = next((e for e in events if isinstance(e, UsageReport)), None)
    return f"{deltas} deltas, {calls} chamadas, tokens {_tokens(usage)}"


def _tokens(usage: UsageReport | None) -> str:
    if usage is None:
        return "?"
    return f"entrada={usage.tokens_entrada} saída={usage.tokens_saida}"


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


# --- the throughput -------------------------------------------------------------------------

OBJETOS = [
    "gêneros alimentícios",
    "material escolar",
    "medicamentos",
    "combustível",
    "serviços de limpeza",
    "equipamentos de informática",
    "obras de pavimentação",
    "transporte escolar",
    "material de construção",
    "uniformes",
]
MODALIDADES = [
    "pregão eletrônico",
    "concorrência",
    "tomada de preços",
    "dispensa",
    "inexigibilidade",
]


def short_texts(count: int) -> list[str]:
    """Distinct short Portuguese texts (about 20 tokens each)."""
    texts = [
        f"Aviso de {modalidade} nº {n:03d}/2026 para aquisição de {objeto} da prefeitura."
        for n, (modalidade, objeto) in enumerate(
            ((m, o) for m in MODALIDADES for o in OBJETOS), start=1
        )
    ]
    return texts[:count]


class _RetryCounter(logging.Handler):
    """Counts the retries the embedder logged (one WARNING per retried request)."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.retries = 0

    def emit(self, record: logging.LogRecord) -> None:
        if "retrying" in record.getMessage():
            self.retries += 1


def throughput(settings: Settings, locations: list[str], count: int = 50) -> int:
    texts = short_texts(count)
    print(
        f"Vazão: {len(texts)} textos curtos distintos, "
        f"concorrência {settings.embedding_concorrencia}, modelo {settings.embedding_model}\n"
    )
    counter = _RetryCounter()
    logging.getLogger("app.llm._vertex_common").addHandler(counter)
    rows: list[tuple[str, str]] = []
    for location in locations:
        local = settings.model_copy(update={"embedding_location": location})
        embedder = VertexEmbedder.from_settings(local)
        counter.retries = 0
        try:
            # A few sequential requests first: the latency of one request, without the pool.
            latencies = []
            for text in texts[:5]:
                started = time.monotonic()
                embedder.embed_query(text)
                latencies.append(time.monotonic() - started)
            started = time.monotonic()
            vectors = embedder.embed(texts)
            elapsed = time.monotonic() - started
        except LLMError as exc:
            result = f"ERRO após {time.monotonic() - started:.1f}s: {type(exc).__name__}: {exc}"
            rows.append((location, result))
            print(f"{location}: {result} (retentativas: {counter.retries})")
            continue
        result = (
            f"{len(vectors)} vetores em {elapsed:.2f}s = {len(vectors) / elapsed:.1f} textos/s, "
            f"latência sequencial mediana {statistics.median(latencies) * 1000:.0f} ms, "
            f"retentativas por 429/5xx: {counter.retries}"
        )
        rows.append((location, result))
        print(f"{location}: {result}")
    failed = [location for location, result in rows if result.startswith("ERRO")]
    return 1 if len(failed) == len(rows) else 0


if __name__ == "__main__":
    raise SystemExit(main())
