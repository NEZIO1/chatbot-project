"""`ToolLoopRunner`: the agent loop over a scripted `FakeLLMClient` and a seeded Postgres.

No test calls a model. The LLM plays back rounds programmed upfront; the tools are the real ones,
over the test database.
"""

import asyncio
import json
import logging
import re
import threading
import uuid
from datetime import date, datetime

import pytest
from sqlalchemy.exc import OperationalError

from app.agent import loop
from app.agent.loop import ToolLoopRunner
from app.agent.prompt import AVISO_ULTIMA_RODADA
from app.agent.runner import (
    CitationEvent,
    DoneEvent,
    ErrorEvent,
    TokenEvent,
    ToolCallEvent,
)
from app.agent.tools import TOOL_SPECS
from app.api.schemas import Mensagem, Uso
from app.config import Settings
from app.llm.base import (
    ChatMessage,
    LLMProviderError,
    LLMResponseError,
    TextDelta,
    ToolCallRequest,
    UsageReport,
)
from app.llm.fake import FakeLLMClient
from tests.busca_seed import EmbedderFixo, vetor

HOJE = date(2026, 12, 6)
UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"


# --- helpers -----------------------------------------------------------------------------------


def make_runner(session, llm, embedder=None, **settings):
    embedder = embedder if embedder is not None else EmbedderFixo(vetor(1.0))
    return ToolLoopRunner(
        session, llm, embedder, Settings(_env_file=None, **settings), hoje=lambda: HOJE
    )


def run_all(runner, pergunta="Qual a maior licitação?", historico=()):
    async def collect():
        return [event async for event in runner.run(pergunta, list(historico))]

    return asyncio.run(collect())


def kinds(events):
    return [type(event) for event in events]


def text_of(events) -> str:
    return "".join(e.texto for e in events if isinstance(e, TokenEvent))


def usage(entrada=10, saida=5) -> UsageReport:
    return UsageReport(entrada, saida)


def call(name, args, id="call-1", state=None) -> ToolCallRequest:
    return ToolCallRequest(id=id, name=name, args=args, provider_state=state)


def answer_round(*pieces, uso=None) -> list:
    return [*(TextDelta(p) for p in pieces), uso or usage()]


def tool_round(*calls, uso=None) -> list:
    return [*calls, uso or usage()]


def historico_msg(papel, conteudo) -> Mensagem:
    return Mensagem(
        id=uuid.uuid4(),
        papel=papel,
        conteudo=conteudo,
        citacoes=[],
        criada_em=datetime(2026, 12, 5, 10, 0).astimezone(),
    )


@pytest.fixture
def chunk(seed):
    """One gazette of Contagem with one chunk that the fake embedder's vector finds."""
    diario = seed.diario(data=date(2026, 11, 10))
    return seed.chunk(diario, "Pregão 12/2026 para merenda escolar.", embedding=vetor(1.0))


# --- a direct answer ---------------------------------------------------------------------------


def test_an_answer_without_tools_streams_its_tokens_and_ends_with_done(db_session):
    llm = FakeLLMClient(rounds=[answer_round("Os diários ", "não trazem isso.", uso=usage(7, 3))])

    events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [TokenEvent, TokenEvent, DoneEvent]
    assert [e.texto for e in events[:2]] == ["Os diários ", "não trazem isso."]
    assert events[-1].uso == Uso(tokens_entrada=7, tokens_saida=3)


def test_every_round_offers_the_three_tools_and_the_prompt_with_today(db_session):
    llm = FakeLLMClient(rounds=[answer_round("Oi.")])

    run_all(make_runner(db_session, llm), "Qual a maior licitação?")

    (stream_call,) = llm.stream_calls
    assert stream_call.tools == tuple(TOOL_SPECS)
    assert "domingo, 06/12/2026" in stream_call.system
    assert stream_call.messages == (ChatMessage.user("Qual a maior licitação?"),)


def test_the_history_goes_in_as_text_messages_before_the_question(db_session):
    llm = FakeLLMClient(rounds=[answer_round("Oi.")])
    historico = [
        historico_msg("usuario", "Quais licitações de Betim?"),
        historico_msg("assistente", "Há duas [1][2]."),
        historico_msg("usuario", "   "),  # nothing to tell the model
    ]

    run_all(make_runner(db_session, llm), "E as de Contagem?", historico)

    assert llm.stream_calls[0].messages == (
        ChatMessage.user("Quais licitações de Betim?"),
        ChatMessage.assistant("Há duas [1][2]."),
        ChatMessage.user("E as de Contagem?"),
    )


def test_an_empty_answer_is_an_error_not_a_blank_message(db_session):
    llm = FakeLLMClient(rounds=[[usage()]])

    events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [ErrorEvent]
    assert "without any text" in events[0].reason


# --- one tool round, then the answer ------------------------------------------------------------


def test_one_tool_then_the_answer_in_the_order_the_front_expects(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda escolar"})),
            answer_round("O pregão 12/2026 ", "é de merenda [1]."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [ToolCallEvent, TokenEvent, TokenEvent, CitationEvent, DoneEvent]
    assert events[0].ferramenta == "buscar_trechos"
    assert events[0].argumentos == {"consulta": "merenda escolar"}
    citation = events[3]
    assert (citation.n, citation.trecho_id) == (1, chunk.id)
    assert (citation.cidade, citation.data) == ("Contagem", date(2026, 11, 10))
    assert citation.url_pdf.endswith("diario.pdf")


def test_the_model_gets_the_tool_result_back_with_its_call_and_provider_state(db_session, chunk):
    pedido = call("buscar_trechos", {"consulta": "merenda"}, id="abc", state=b"signature")
    llm = FakeLLMClient(rounds=[tool_round(pedido), answer_round("Achei [1].")])

    run_all(make_runner(db_session, llm))

    primeira, segunda = llm.stream_calls
    assert len(primeira.messages) == 1
    # Round 2 sees: the question, the assistant turn with the call (the same object, so the
    # provider state travels untouched) and the result of the call.
    pergunta, assistente, resultado = segunda.messages
    assert pergunta == ChatMessage.user("Qual a maior licitação?")
    assert assistente.role == "assistant" and assistente.tool_calls == (pedido,)
    assert assistente.tool_calls[0].provider_state == b"signature"
    assert (resultado.role, resultado.tool_call_id, resultado.tool_name) == (
        "tool",
        "abc",
        "buscar_trechos",
    )
    (trecho,) = resultado.result["trechos"]
    assert trecho["fonte"] == 1 and trecho["texto"] == "Pregão 12/2026 para merenda escolar."


def test_the_model_never_sees_a_chunk_id(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[tool_round(call("buscar_trechos", {"consulta": "merenda"})), answer_round("Ok.")]
    )

    run_all(make_runner(db_session, llm))

    resultado = llm.stream_calls[1].messages[-1].result
    assert not re.search(UUID_RE, json.dumps(resultado))


def test_tokens_leave_as_they_arrive_not_at_the_end_of_the_round(db_session):
    # The fake LLM holds the stream after its first piece until the test lets it go. If the loop
    # collected the whole round before forwarding, the first token would never come out.
    liberar = asyncio.Event()

    class SegurandoOFim:
        def stream_chat(self, system, messages, tools):
            return self._play()

        async def _play(self):
            yield TextDelta("primeiro ")
            await liberar.wait()
            yield TextDelta("segundo")
            yield usage()

    async def scenario():
        stream = ToolLoopRunner(
            db_session,
            SegurandoOFim(),
            EmbedderFixo(vetor(1.0)),
            Settings(_env_file=None),
            hoje=lambda: HOJE,
        ).run("Pergunta?", [])
        first = await asyncio.wait_for(anext(stream), timeout=2)
        liberar.set()
        rest = [event async for event in stream]
        return first, rest

    first, rest = asyncio.run(scenario())

    assert first == TokenEvent(texto="primeiro ")
    assert kinds(rest) == [TokenEvent, DoneEvent]


def test_text_written_before_a_tool_call_is_sent_and_kept_apart_from_the_next_text(
    db_session, chunk
):
    llm = FakeLLMClient(
        rounds=[
            [TextDelta("Vou buscar."), call("buscar_trechos", {"consulta": "merenda"}), usage()],
            answer_round("Achei [1]."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    # What the endpoint stores is the join of all tokens: the two texts must not run together.
    assert text_of(events) == "Vou buscar.\n\nAchei [1]."
    # The model gets back its own text, not the separator.
    assert llm.stream_calls[1].messages[1].content == "Vou buscar."


def test_the_two_texts_are_not_separated_when_the_first_already_ends_in_a_space(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            [TextDelta("Buscando.\n"), call("buscar_trechos", {"consulta": "merenda"}), usage()],
            answer_round("Achei."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    assert text_of(events) == "Buscando.\nAchei."


# --- several calls in one round -----------------------------------------------------------------


def test_parallel_calls_each_get_an_event_and_a_result_in_the_order_of_the_calls(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(
                call("buscar_trechos", {"consulta": "merenda"}, id="a"),
                call("consultar_licitacoes", {"cidade": "Contagem"}, id="b"),
            ),
            answer_round("Pronto."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    assert [e.ferramenta for e in events if isinstance(e, ToolCallEvent)] == [
        "buscar_trechos",
        "consultar_licitacoes",
    ]
    _, assistente, primeiro, segundo = llm.stream_calls[1].messages
    assert [call.id for call in assistente.tool_calls] == ["a", "b"]
    assert [(m.role, m.tool_call_id, m.tool_name) for m in (primeiro, segundo)] == [
        ("tool", "a", "buscar_trechos"),
        ("tool", "b", "consultar_licitacoes"),
    ]
    assert "resumo" in segundo.result


def test_the_tools_of_a_round_run_off_the_event_loop_in_order_and_in_one_thread(
    db_session, monkeypatch
):
    seen: list[tuple[str, int, bool]] = []

    def fake_execute(nome, args, *, session, embedder, fontes):
        seen.append((nome, threading.get_ident(), session is db_session))
        return {"ok": nome}

    monkeypatch.setattr(loop, "executar_ferramenta", fake_execute)
    llm = FakeLLMClient(
        rounds=[
            tool_round(
                call("buscar_trechos", {"consulta": "a"}, id="1"),
                call("ler_trecho", {"fonte": 1}, id="2"),
            ),
            answer_round("Ok."),
        ]
    )
    loop_thread = threading.get_ident()

    run_all(make_runner(db_session, llm))

    assert [name for name, _, _ in seen] == ["buscar_trechos", "ler_trecho"]
    assert all(thread != loop_thread for _, thread, _ in seen)
    assert len({thread for _, thread, _ in seen}) == 1
    assert all(same_session for _, _, same_session in seen)


def test_the_sources_of_later_tools_continue_the_numbering_of_the_question(db_session, seed):
    diario = seed.diario()
    seed.chunk(diario, "Merenda escolar.", ordem=0, embedding=vetor(1.0))
    seed.chunk(diario, "Pavimentação.", ordem=1, embedding=vetor(0.0, 1.0))
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"}, id="a")),
            tool_round(call("ler_trecho", {"fonte": 1}, id="b")),
            answer_round("Veja [1] e [2]."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    assert [e.n for e in events if isinstance(e, CitationEvent)] == [1, 2]


def test_a_new_question_starts_numbering_again_from_one(db_session, chunk):
    runner = make_runner(
        db_session,
        FakeLLMClient(
            rounds=[
                tool_round(call("buscar_trechos", {"consulta": "merenda"})),
                answer_round("A [1]."),
                tool_round(call("buscar_trechos", {"consulta": "merenda"})),
                answer_round("B [1]."),
            ]
        ),
    )

    first = run_all(runner)
    second = run_all(runner)

    assert [e.n for e in first if isinstance(e, CitationEvent)] == [1]
    assert [e.n for e in second if isinstance(e, CitationEvent)] == [1]


# --- a bad call is the model's problem, not the user's -------------------------------------------


def test_invalid_arguments_go_back_to_the_model_and_the_loop_goes_on(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("consultar_licitacoes", {"limite": 500}, id="x")),
            tool_round(call("buscar_trechos", {"consulta": "merenda"}, id="y")),
            answer_round("Achei [1]."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    resultado = llm.stream_calls[1].messages[-1]
    assert resultado.tool_call_id == "x"
    assert set(resultado.result) == {"erro"} and "limite" in resultado.result["erro"]
    # The front still sees the call, and the answer is not an error.
    assert kinds(events) == [
        ToolCallEvent,
        ToolCallEvent,
        TokenEvent,
        CitationEvent,
        DoneEvent,
    ]


def test_a_tool_that_does_not_exist_gets_an_error_and_no_event(db_session):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("apagar_tudo", {}, id="z")),
            answer_round("Não achei."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    # `tool_call` is only for the three tools of the contract.
    assert kinds(events) == [TokenEvent, DoneEvent]
    resultado = llm.stream_calls[1].messages[-1]
    assert resultado.tool_name == "apagar_tudo" and "desconhecida" in resultado.result["erro"]


# --- the cap on rounds --------------------------------------------------------------------------


def test_after_five_rounds_with_tools_the_sixth_call_has_no_tools_and_asks_for_an_answer(
    db_session, chunk
):
    rodadas = [
        tool_round(call("buscar_trechos", {"consulta": f"assunto {i}"}, id=f"c{i}"))
        for i in range(5)
    ]
    llm = FakeLLMClient(rounds=[*rodadas, answer_round("Com o que achei: [1].")])

    events = run_all(make_runner(db_session, llm))

    assert len(llm.stream_calls) == 6
    assert [c.tools for c in llm.stream_calls[:5]] == [tuple(TOOL_SPECS)] * 5
    ultima = llm.stream_calls[5]
    assert ultima.tools == ()
    assert ultima.system.endswith(AVISO_ULTIMA_RODADA)
    assert all(AVISO_ULTIMA_RODADA not in c.system for c in llm.stream_calls[:5])
    assert kinds(events)[-3:] == [TokenEvent, CitationEvent, DoneEvent]
    assert sum(isinstance(e, ToolCallEvent) for e in events) == 5


def test_a_round_that_answers_ends_the_loop_before_the_cap(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"})),
            answer_round("Achei [1]."),
        ]
    )

    run_all(make_runner(db_session, llm))

    assert len(llm.stream_calls) == 2


def test_the_cap_comes_from_the_settings(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"})),
            answer_round("Chega [1]."),
        ]
    )

    run_all(make_runner(db_session, llm, agente_max_rodadas=1))

    assert [c.tools for c in llm.stream_calls] == [tuple(TOOL_SPECS), ()]


def test_a_tool_call_in_the_call_without_tools_is_ignored_and_what_it_said_is_kept(
    db_session, chunk, caplog
):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"})),
            [TextDelta("Resumo [1]."), call("buscar_trechos", {"consulta": "mais"}), usage()],
        ]
    )

    with caplog.at_level(logging.WARNING, logger="app.agent.loop"):
        events = run_all(make_runner(db_session, llm, agente_max_rodadas=1))

    assert kinds(events) == [ToolCallEvent, TokenEvent, CitationEvent, DoneEvent]
    assert "asked for a tool" in caplog.text


# --- citations ----------------------------------------------------------------------------------


def test_a_marker_for_a_source_that_does_not_exist_is_logged_and_not_emitted(
    db_session, chunk, caplog
):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"})),
            answer_round("Um fato [1] e outro inventado [9]."),
        ]
    )

    with caplog.at_level(logging.WARNING, logger="app.agent.loop"):
        events = run_all(make_runner(db_session, llm))

    assert [e.n for e in events if isinstance(e, CitationEvent)] == [1]
    # The text already went out and does not change.
    assert text_of(events) == "Um fato [1] e outro inventado [9]."
    (registro,) = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "[9]" in registro.getMessage()
    assert "inventado" not in caplog.text  # numbers only, never the text of the answer


def test_a_marker_without_any_tool_call_cites_nothing(db_session, caplog):
    llm = FakeLLMClient(rounds=[answer_round("Segundo o diário [1].")])

    with caplog.at_level(logging.WARNING, logger="app.agent.loop"):
        events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [TokenEvent, DoneEvent]
    assert "[1]" in caplog.text


def test_a_repeated_marker_is_one_citation_in_order_of_first_appearance(db_session, seed):
    diario = seed.diario()
    seed.chunk(diario, "Merenda escolar.", ordem=0, embedding=vetor(1.0))
    seed.chunk(diario, "Merenda das creches.", ordem=1, embedding=vetor(0.9, 0.4))
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"})),
            answer_round("Veja [2], depois [1], de novo [2] e [1]."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    assert [e.n for e in events if isinstance(e, CitationEvent)] == [2, 1]


def test_a_marker_split_across_tokens_is_still_found(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"})),
            answer_round("Fato [", "1", "] fim."),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    assert [e.n for e in events if isinstance(e, CitationEvent)] == [1]


def test_citations_come_after_the_last_token_and_right_before_done(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"})),
            answer_round("A [1]", " e B [1]."),
        ]
    )

    names = [type(e).__name__ for e in run_all(make_runner(db_session, llm))]

    assert names == ["ToolCallEvent", "TokenEvent", "TokenEvent", "CitationEvent", "DoneEvent"]


# --- usage --------------------------------------------------------------------------------------


def test_done_sums_the_usage_of_every_round(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "a"}), uso=usage(100, 10)),
            tool_round(call("buscar_trechos", {"consulta": "b"}, id="2"), uso=usage(200, 20)),
            answer_round("Fim [1].", uso=usage(300, 30)),
        ]
    )

    events = run_all(make_runner(db_session, llm))

    assert events[-1].uso == Uso(tokens_entrada=600, tokens_saida=60)


# --- errors -------------------------------------------------------------------------------------


def test_a_provider_error_on_the_first_call_becomes_an_error_event(db_session, caplog):
    llm = FakeLLMClient(rounds=[[LLMProviderError("HTTP 503 UNAVAILABLE")]])

    with caplog.at_level(logging.ERROR, logger="app.agent.loop"):
        events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [ErrorEvent]
    assert "LLMProviderError" in events[0].reason
    assert "503" in events[0].reason
    # Logged with the exception, so the stack is in the server log and only there.
    assert any(r.exc_info for r in caplog.records)


def test_an_error_in_the_middle_of_the_stream_ends_with_an_error_event_after_the_tokens(db_session):
    llm = FakeLLMClient(rounds=[[TextDelta("Começo "), LLMProviderError("stream cut")]])

    events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [TokenEvent, ErrorEvent]


def test_an_unusable_answer_of_the_model_becomes_an_error_event(db_session):
    llm = FakeLLMClient(rounds=[[LLMResponseError("malformed tool call")]])

    events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [ErrorEvent]


def test_an_error_after_a_tool_round_has_no_done_and_no_citation(db_session, chunk):
    llm = FakeLLMClient(
        rounds=[
            tool_round(call("buscar_trechos", {"consulta": "merenda"})),
            [TextDelta("Achei [1]"), LLMProviderError("cut")],
        ]
    )

    events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [ToolCallEvent, TokenEvent, ErrorEvent]


def test_a_database_error_in_a_tool_becomes_an_error_without_the_query_or_its_parameters(
    db_session, monkeypatch, caplog
):
    def broken(nome, args, *, session, embedder, fontes):
        raise OperationalError(
            "SELECT ... WHERE consulta = %(c)s",
            {"c": "pergunta secreta do usuario"},
            Exception("connection refused"),
        )

    monkeypatch.setattr(loop, "executar_ferramenta", broken)
    llm = FakeLLMClient(rounds=[tool_round(call("buscar_trechos", {"consulta": "x"}))])

    with caplog.at_level(logging.ERROR, logger="app.agent.loop"):
        events = run_all(make_runner(db_session, llm))

    assert kinds(events) == [ToolCallEvent, ErrorEvent]
    assert "OperationalError" in events[1].reason
    for text in (events[1].reason, caplog.text):
        assert "pergunta secreta" not in text
        assert "SELECT" not in text
    assert "connection refused" in caplog.text


def test_an_error_of_the_embedding_provider_becomes_an_error_event(db_session):
    class EmbedderQuebrado:
        def embed_query(self, text):
            raise LLMProviderError("HTTP 429 RESOURCE_EXHAUSTED")

    llm = FakeLLMClient(rounds=[tool_round(call("buscar_trechos", {"consulta": "merenda"}))])

    events = run_all(make_runner(db_session, llm, EmbedderQuebrado()))

    assert kinds(events) == [ToolCallEvent, ErrorEvent]
    assert "429" in events[1].reason


def test_a_bug_is_not_swallowed_as_a_provider_error(db_session):
    # An unprogrammed round makes the fake raise RuntimeError: that is a bug of the test or of the
    # code, not a failure of the provider, and the endpoint logs it as an unexpected error.
    llm = FakeLLMClient(rounds=[])

    with pytest.raises(RuntimeError):
        run_all(make_runner(db_session, llm))


def test_closing_the_run_early_closes_the_stream_of_the_model(db_session):
    closed: list[bool] = []

    class Tracked:
        def stream_chat(self, system, messages, tools):
            return self._play()

        async def _play(self):
            try:
                yield TextDelta("a")
                yield TextDelta("b")
                yield usage()
            finally:
                closed.append(True)

    async def scenario():
        runner = ToolLoopRunner(
            db_session, Tracked(), EmbedderFixo(vetor(1.0)), Settings(_env_file=None)
        )
        stream = runner.run("Pergunta?", [])
        await anext(stream)
        await stream.aclose()  # what the endpoint does when the client disconnects

    asyncio.run(scenario())

    assert closed == [True]


# --- the database session -----------------------------------------------------------------------


def test_the_read_transaction_ends_after_the_tools_so_the_connection_goes_back_to_the_pool(
    db_session, chunk
):
    estados: list[bool] = []

    class Observando:
        """Asks the session, at the start of round 2, if a transaction is still open."""

        def __init__(self):
            self.chamadas = 0

        def stream_chat(self, system, messages, tools):
            self.chamadas += 1
            return self._play(self.chamadas)

        async def _play(self, numero):
            if numero == 1:
                yield call("buscar_trechos", {"consulta": "merenda"})
            else:
                estados.append(db_session.in_transaction())
                yield TextDelta("Pronto.")
            yield usage()

    run_all(make_runner(db_session, Observando()))

    assert estados == [False]
