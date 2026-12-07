"""POST /v1/conversas/{conversa_id}/mensagens: question in, answer out as JSON or as SSE.

The agent is always a test double (`FakeAgentRunner` or a scripted runner): no test calls a model.
JSON responses are validated against the contract schemas; each SSE `data` is validated against
the `Evento*` schema of the same name.
"""

import asyncio
import json
from datetime import UTC, datetime

import anyio
import pytest
from sqlalchemy import select

from app.agent.fake import FakeAgentRunner
from app.agent.loop import ToolLoopRunner
from app.agent.runner import CitationEvent, DoneEvent, ErrorEvent, TokenEvent, ToolCallEvent
from app.api import mensagens
from app.api.mensagens import AnswerRun, get_agent_runner, wants_event_stream
from app.api.schemas import Mensagem as MensagemSchema
from app.api.schemas import Uso
from app.config import Settings, get_settings
from app.db.models import Mensagem
from app.db.session import get_session
from app.llm.base import LLMProviderError, TextDelta, ToolCallRequest, UsageReport
from app.llm.fake import FakeLLMClient
from tests.busca_seed import EmbedderFixo, vetor

PATH = "/v1/conversas/{conversa_id}/mensagens"
MISSING_ID = "a1b2c3d4-0000-4000-8000-000000000000"
SSE = "text/event-stream"

UNAVAILABLE = "O assistente está indisponível no momento. Tente novamente em instantes."
TIMEOUT = "O assistente demorou demais para responder. Tente novamente."
INTERNAL = "Erro interno do servidor. Tente novamente em instantes."

# Event name on the wire -> schema of the same name in contracts/openapi.yaml.
EVENT_SCHEMAS = {
    "tool_call": "EventoToolCall",
    "token": "EventoToken",
    "citation": "EventoCitation",
    "done": "EventoDone",
    "error": "EventoErro",
}


@pytest.fixture(autouse=True)
def _no_fake_delay(monkeypatch):
    # The default runner pauses between tokens so streaming is visible by hand; tests do not wait.
    monkeypatch.setattr(mensagens, "FAKE_TOKEN_DELAY_S", 0.0)


# --- helpers -----------------------------------------------------------------------------------


def past(minute: int) -> datetime:
    """Timestamps safely before any message the endpoint creates during a test."""
    return datetime(2020, 1, 1, 10, minute, tzinfo=UTC)


def post_message(http, caller, conversa, conteudo="Qual a maior licitação?", accept=None):
    headers = dict(caller.headers)
    if accept is not None:
        headers["Accept"] = accept
    return http.post(
        f"/v1/conversas/{conversa.id}/mensagens", headers=headers, json={"conteudo": conteudo}
    )


def parse_sse(text: str) -> list[tuple[str, dict]]:
    """Parse an SSE body into [(event name, decoded data)], checking the framing as it goes."""
    assert text.endswith("\n\n"), "the last event must be terminated by a blank line"
    events = []
    for block in text[:-2].split("\n\n"):
        lines = block.split("\n")
        assert len(lines) == 2, f"expected one 'event:' and one 'data:' line, got {lines!r}"
        assert lines[0].startswith("event: ") and lines[1].startswith("data: ")
        events.append(
            (lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: ")))
        )
    return events


def sse_events(http, contract, caller, conversa, conteudo="Qual a maior licitação?"):
    """POST asking for SSE; returns the events after checking each one against the contract."""
    response = post_message(http, caller, conversa, conteudo, accept=SSE)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].split(";")[0] == SSE
    events = parse_sse(response.text)
    for name, data in events:
        contract.validate_schema(EVENT_SCHEMAS[name], data)
    return events


def stored(db_session, conversa) -> list[Mensagem]:
    return list(
        db_session.scalars(
            select(Mensagem).where(Mensagem.conversa_id == conversa.id).order_by(Mensagem.criada_em)
        )
    )


def use_settings(app, **overrides):
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, **overrides)


HANG = object()  # a ScriptedRunner step: wait forever (until the timeout stops it)

DONE = DoneEvent(uso=Uso(tokens_entrada=3, tokens_saida=2))


class ScriptedRunner:
    """Test double: plays its steps in order (an event is yielded, an exception is raised)."""

    def __init__(self, *steps):
        self.steps = steps
        self.calls: list[tuple[str, list[MensagemSchema]]] = []

    async def run(self, pergunta, historico):
        self.calls.append((pergunta, historico))
        for step in self.steps:
            if step is HANG:
                await anyio.sleep_forever()
            elif isinstance(step, Exception):
                raise step
            else:
                yield step


def use_runner(app, runner):
    app.dependency_overrides[get_agent_runner] = lambda: runner
    return runner


@pytest.fixture
def conversa(caller, factories):
    return factories.conversa(caller)


@pytest.fixture
def chunk(factories):
    diario = factories.diario(cidade_ibge="3118601", data=datetime(2026, 10, 14).date())
    return factories.chunk(diario, texto="Aviso de licitação.", ordem=0)


# --- JSON mode ---------------------------------------------------------------------------------


@pytest.mark.parametrize("accept", [None, "", "application/json", "*/*"])
def test_json_is_the_answer_without_a_streaming_accept(http, contract, caller, conversa, accept):
    response = post_message(http, caller, conversa, accept=accept)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 200
    body = response.json()
    assert body["papel"] == "assistente"
    assert body["conteudo"]
    assert set(body["uso"]) == {"tokens_entrada", "tokens_saida"}


def test_the_question_and_the_answer_are_stored_in_order(http, caller, conversa, db_session):
    response = post_message(http, caller, conversa, "Qual a maior licitação?")

    pergunta, resposta = stored(db_session, conversa)
    assert (pergunta.papel, pergunta.conteudo) == ("usuario", "Qual a maior licitação?")
    assert resposta.papel == "assistente"
    assert str(resposta.id) == response.json()["id"]
    assert resposta.conteudo == response.json()["conteudo"]
    assert resposta.uso_tokens == response.json()["uso"]
    # Strictly ordered: the conversation order must never be a tie (spec, section 4).
    assert pergunta.criada_em < resposta.criada_em


def test_the_stored_conversation_shows_both_messages(http, contract, caller, conversa):
    answer = post_message(http, caller, conversa).json()

    response = http.get(f"/v1/conversas/{conversa.id}", headers=caller.headers)

    contract.assert_response(response, "GET", "/v1/conversas/{conversa_id}")
    assert [m["papel"] for m in response.json()["mensagens"]] == ["usuario", "assistente"]
    assert response.json()["mensagens"][1] == answer


def test_the_answer_cites_the_first_chunk_in_the_database(
    http, contract, caller, conversa, factories, db_session
):
    first = factories.diario(cidade_ibge="3118601", data=datetime(2026, 10, 14).date())
    second = factories.diario(cidade_ibge="3106705", data=datetime(2026, 10, 20).date())
    factories.chunk(second, ordem=0)
    cited = factories.chunk(first, ordem=0)
    factories.chunk(first, ordem=1)

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.json()["citacoes"] == [
        {
            "n": 1,
            "trecho_id": str(cited.id),
            "cidade": "Contagem",
            "data": "2026-10-14",
            "url_pdf": first.url_pdf,
        }
    ]
    assert "[1]" in response.json()["conteudo"]
    assert stored(db_session, conversa)[1].citacoes == response.json()["citacoes"]


def test_the_answer_has_no_citation_when_the_database_is_empty(http, contract, caller, conversa):
    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.json()["citacoes"] == []
    assert "[1]" not in response.json()["conteudo"]


def test_the_runner_gets_the_question_and_the_previous_messages(
    app, http, caller, conversa, factories
):
    # 8 earlier messages: only the 6 most recent (mensagens_contexto) go to the agent, oldest
    # first, and the question being asked is not part of them.
    for minute in (3, 0, 7, 1, 5, 2, 6, 4):
        factories.mensagem(conversa, conteudo=f"m{minute}", criada_em=past(minute))
    other = factories.conversa(caller)
    factories.mensagem(other, conteudo="de outra conversa", criada_em=past(8))
    runner = use_runner(app, ScriptedRunner(DONE))

    post_message(http, caller, conversa, "Nova pergunta?")

    [(pergunta, historico)] = runner.calls
    assert pergunta == "Nova pergunta?"
    assert [m.conteudo for m in historico] == ["m2", "m3", "m4", "m5", "m6", "m7"]
    assert all(isinstance(m, MensagemSchema) for m in historico)


def test_the_context_size_comes_from_the_settings(app, http, caller, conversa, factories):
    for minute in range(5):
        factories.mensagem(conversa, conteudo=f"m{minute}", criada_em=past(minute))
    use_settings(app, mensagens_contexto=2)
    runner = use_runner(app, ScriptedRunner(DONE))

    post_message(http, caller, conversa)

    assert [m.conteudo for m in runner.calls[0][1]] == ["m3", "m4"]


def test_the_question_is_trimmed_before_it_is_stored_and_sent_to_the_agent(
    app, http, caller, conversa, db_session
):
    runner = use_runner(app, ScriptedRunner(DONE))

    post_message(http, caller, conversa, "  Qual a maior licitação?\n")

    assert runner.calls[0][0] == "Qual a maior licitação?"
    assert stored(db_session, conversa)[0].conteudo == "Qual a maior licitação?"


def test_a_scripted_answer_is_assembled_from_tokens_citations_and_usage(
    app, http, contract, caller, conversa, chunk, db_session
):
    citation = CitationEvent(
        n=1,
        trecho_id=chunk.id,
        cidade="Contagem",
        data=datetime(2026, 10, 14).date(),
        url_pdf="https://data.queridodiario.ok.org.br/x.pdf",
    )
    use_runner(
        app,
        ScriptedRunner(
            ToolCallEvent(ferramenta="buscar_trechos", argumentos={"consulta": "x"}),
            TokenEvent(texto="A maior foi "),
            TokenEvent(texto="X [1]."),
            citation,
            DoneEvent(uso=Uso(tokens_entrada=1830, tokens_saida=142)),
        ),
    )

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    body = response.json()
    assert body["conteudo"] == "A maior foi X [1]."
    assert body["citacoes"] == [citation.model_dump(mode="json")]
    assert body["uso"] == {"tokens_entrada": 1830, "tokens_saida": 142}


# --- validation of the question ----------------------------------------------------------------


@pytest.mark.parametrize("conteudo", ["", " ", "   \n\t  ", " "])
def test_an_empty_question_is_422_with_a_specific_detail(
    http, contract, caller, conversa, db_session, conteudo
):
    response = post_message(http, caller, conversa, conteudo)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 422
    assert response.json()["detail"] == "A pergunta não pode ser vazia."
    assert stored(db_session, conversa) == []


def test_a_question_over_the_limit_is_422_with_a_specific_detail(
    http, contract, caller, conversa, db_session
):
    response = post_message(http, caller, conversa, "a" * 1001)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 422
    assert response.json()["detail"] == "A pergunta pode ter no máximo 1000 caracteres."
    assert stored(db_session, conversa) == []


def test_a_question_at_the_limit_is_accepted(http, caller, conversa):
    assert post_message(http, caller, conversa, "a" * 1000).status_code == 200


def test_the_limit_is_counted_in_characters_after_trimming(http, caller, conversa):
    assert post_message(http, caller, conversa, "ã" * 1000 + "   ").status_code == 200


def test_the_limit_comes_from_the_settings(app, http, caller, conversa):
    use_settings(app, max_caracteres_pergunta=20)

    response = post_message(http, caller, conversa, "a" * 21)

    assert response.status_code == 422
    assert response.json()["detail"] == "A pergunta pode ter no máximo 20 caracteres."


@pytest.mark.parametrize("body", [{}, {"conteudo": None}, {"conteudo": 42}, {"outro": "x"}])
def test_other_invalid_bodies_get_the_generic_422(http, contract, caller, conversa, body):
    response = http.post(
        f"/v1/conversas/{conversa.id}/mensagens", headers=caller.headers, json=body
    )

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 422
    assert response.json()["detail"] == "Requisição inválida. Confira os dados enviados."


def test_the_agent_is_not_called_for_an_invalid_question(app, http, caller, conversa):
    runner = use_runner(app, ScriptedRunner(DONE))

    post_message(http, caller, conversa, "   ")

    assert runner.calls == []


# --- ownership and authentication --------------------------------------------------------------


def test_another_clients_conversation_is_404_and_the_agent_is_not_called(
    app, http, contract, caller, other_caller, factories, db_session
):
    theirs = factories.conversa(other_caller)
    runner = use_runner(app, ScriptedRunner(DONE))

    response = post_message(http, caller, theirs)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 404
    assert response.json()["detail"] == "Conversa não encontrada."
    assert runner.calls == []
    assert stored(db_session, theirs) == []


@pytest.mark.parametrize("conversa_id", [MISSING_ID, "nao-e-um-uuid"])
def test_a_missing_or_malformed_conversation_id_is_404(http, contract, caller, conversa_id):
    response = http.post(
        f"/v1/conversas/{conversa_id}/mensagens",
        headers=caller.headers,
        json={"conteudo": "Oi?"},
    )

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 404


def test_requires_authentication(http, contract, conversa):
    response = http.post(f"/v1/conversas/{conversa.id}/mensagens", json={"conteudo": "Oi?"})

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 401


# --- failures: JSON mode -----------------------------------------------------------------------


def secret_failure() -> RuntimeError:
    return RuntimeError("secret internal failure at /srv/app/agent.py")


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param((secret_failure(),), id="raises-before-the-first-event"),
        pytest.param((TokenEvent(texto="meio"), secret_failure()), id="raises-after-some-tokens"),
        pytest.param((ErrorEvent(reason="secret upstream 500"),), id="error-event"),
        pytest.param((TokenEvent(texto="meio"),), id="ends-without-done"),
    ],
)
def test_a_runner_failure_is_503_and_keeps_only_the_question(
    app, http, contract, caller, conversa, db_session, steps
):
    use_runner(app, ScriptedRunner(*steps))

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 503
    assert response.json()["detail"] == UNAVAILABLE
    assert "secret" not in response.text
    assert "Traceback" not in response.text
    # The question stays stored; no answer is written.
    assert [m.papel for m in stored(db_session, conversa)] == ["usuario"]


def test_a_runner_that_fails_on_the_call_itself_is_503(app, http, contract, caller, conversa):
    # `run` is a plain function here (not a generator), so it raises before returning a stream.
    class Broken:
        def run(self, pergunta, historico):
            raise secret_failure()

    use_runner(app, Broken())

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 503
    assert "secret" not in response.text


def test_exceeding_the_timeout_is_503(app, http, contract, caller, conversa, db_session):
    use_settings(app, timeout_pergunta_s=0)
    use_runner(app, ScriptedRunner(HANG))

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 503
    assert response.json()["detail"] == TIMEOUT
    assert [m.papel for m in stored(db_session, conversa)] == ["usuario"]


def test_the_question_is_committed_before_the_agent_runs(app, http, caller, conversa, db_session):
    seen = {}

    class Probe:
        async def run(self, pergunta, historico):
            # A commit ended the transaction that auth and the lookup had opened.
            seen["in_transaction"] = db_session.in_transaction()
            seen["stored"] = [m.conteudo for m in db_session.scalars(select(Mensagem))]
            yield DONE

    use_runner(app, Probe())

    post_message(http, caller, conversa, "Pergunta gravada antes?")

    assert seen == {"in_transaction": False, "stored": ["Pergunta gravada antes?"]}


def test_a_failure_while_saving_the_answer_is_a_500_problem(
    app, http, contract, caller, conversa, monkeypatch
):
    def broken(*args, **kwargs):
        raise RuntimeError("database exploded")

    monkeypatch.setattr(mensagens, "_save_answer", broken)

    response = post_message(http, caller, conversa)

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["detail"] == INTERNAL
    assert "exploded" not in response.text


# --- SSE mode ----------------------------------------------------------------------------------


def test_sse_streams_tool_call_tokens_citation_and_done(
    http, contract, caller, conversa, chunk, db_session
):
    events = sse_events(http, contract, caller, conversa)

    names = [name for name, _ in events]
    assert names[0] == "tool_call"
    assert names[-1] == "done"
    assert names[1:-2] == ["token"] * (len(names) - 3) and len(names) - 3 >= 2
    assert names[-2] == "citation"
    assert events[0][1]["ferramenta"] == "buscar_trechos"
    assert events[-2][1]["trecho_id"] == str(chunk.id)

    # `done` carries the id of the message the endpoint stored, with the same usage and text.
    resposta = stored(db_session, conversa)[1]
    assert events[-1][1] == {"mensagem_id": str(resposta.id), "uso": resposta.uso_tokens}
    assert resposta.conteudo == "".join(data["texto"] for name, data in events if name == "token")
    assert resposta.citacoes == [events[-2][1]]


def test_sse_without_chunks_has_no_citation_event(http, contract, caller, conversa):
    events = sse_events(http, contract, caller, conversa)

    assert "citation" not in [name for name, _ in events]
    assert [name for name, _ in events][-1] == "done"


def test_sse_headers_avoid_caching_and_proxy_buffering(http, caller, conversa):
    response = post_message(http, caller, conversa, accept=SSE)

    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"


def test_sse_stores_the_question_and_the_answer_like_json_mode(
    http, contract, caller, conversa, db_session
):
    sse_events(http, contract, caller, conversa, "Pergunta por SSE?")

    pergunta, resposta = stored(db_session, conversa)
    assert (pergunta.papel, pergunta.conteudo) == ("usuario", "Pergunta por SSE?")
    assert resposta.papel == "assistente"
    assert pergunta.criada_em < resposta.criada_em


def test_sse_validation_errors_are_plain_422_problems(http, contract, caller, conversa):
    # The stream only starts once the request is valid: nothing to stream for a bad question.
    response = post_message(http, caller, conversa, "  ", accept=SSE)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 422
    assert response.json()["detail"] == "A pergunta não pode ser vazia."


def test_sse_unknown_conversation_is_a_plain_404_problem(http, contract, caller):
    response = http.post(
        f"/v1/conversas/{MISSING_ID}/mensagens",
        headers={**caller.headers, "Accept": SSE},
        json={"conteudo": "Oi?"},
    )

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 404


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param((secret_failure(),), id="raises-before-the-first-event"),
        pytest.param((ErrorEvent(reason="secret upstream 500"),), id="error-event"),
        pytest.param((TokenEvent(texto="meio"),), id="ends-without-done"),
    ],
)
def test_sse_runner_failure_is_an_error_event_and_the_stream_closes(
    app, http, contract, caller, conversa, db_session, steps
):
    use_runner(app, ScriptedRunner(*steps))

    events = sse_events(http, contract, caller, conversa)

    name, data = events[-1]
    assert name == "error"
    assert data["status"] == 503
    assert data["detail"] == UNAVAILABLE
    assert "done" not in [n for n, _ in events]
    assert [m.papel for m in stored(db_session, conversa)] == ["usuario"]


def test_sse_failure_after_tokens_keeps_the_tokens_and_ends_with_error(
    app, http, contract, caller, conversa, db_session
):
    use_runner(app, ScriptedRunner(TokenEvent(texto="A maior "), secret_failure()))

    response = post_message(http, caller, conversa, accept=SSE)

    events = parse_sse(response.text)
    assert [name for name, _ in events] == ["token", "error"]
    assert "secret" not in response.text
    assert [m.papel for m in stored(db_session, conversa)] == ["usuario"]


def test_sse_exceeding_the_timeout_is_an_error_event(
    app, http, contract, caller, conversa, db_session
):
    use_settings(app, timeout_pergunta_s=0)
    use_runner(app, ScriptedRunner(HANG))

    events = sse_events(http, contract, caller, conversa)

    assert [name for name, _ in events] == ["error"]
    assert events[0][1]["status"] == 503
    assert events[0][1]["detail"] == TIMEOUT
    assert [m.papel for m in stored(db_session, conversa)] == ["usuario"]


def test_sse_failure_while_saving_the_answer_is_an_error_event(
    http, contract, caller, conversa, monkeypatch
):
    def broken(*args, **kwargs):
        raise RuntimeError("database exploded")

    monkeypatch.setattr(mensagens, "_save_answer", broken)

    events = sse_events(http, contract, caller, conversa)

    assert events[-1][0] == "error"
    assert events[-1][1]["status"] == 500
    assert events[-1][1]["detail"] == INTERNAL
    assert "done" not in [name for name, _ in events]


def test_the_session_stays_open_while_the_stream_is_produced(
    app, http, caller, conversa, db_session
):
    # The handler returns before the body is produced. The session must outlive the handler.
    closed: list[bool] = []

    def session_dependency():
        try:
            yield db_session
        finally:
            closed.append(True)

    app.dependency_overrides[get_session] = session_dependency
    seen: list[bool] = []

    class Probe:
        async def run(self, pergunta, historico):
            yield TokenEvent(texto="a")
            seen.append(bool(closed))
            yield DONE

    use_runner(app, Probe())

    response = post_message(http, caller, conversa, accept=SSE)

    assert response.status_code == 200
    assert [name for name, _ in parse_sse(response.text)] == ["token", "done"]
    assert seen == [False]


# --- the stream as it is produced -------------------------------------------------------------


def make_run(runner, session, conversa, timeout_s=5.0) -> AnswerRun:
    return AnswerRun(
        runner=runner,
        session=session,
        conversa_id=conversa.id,
        pergunta="Pergunta?",
        historico=[],
        timeout_s=timeout_s,
    )


def test_events_are_forwarded_as_the_runner_produces_them(db_session, conversa):
    # If the endpoint collected everything first, the first event would never arrive: the runner
    # only finishes after the consumer got the first token.
    class Gated:
        def __init__(self):
            self.gate = None

        async def run(self, pergunta, historico):
            yield TokenEvent(texto="primeiro")
            await self.gate.wait()
            yield DONE

    async def scenario():
        runner = Gated()
        runner.gate = anyio.Event()
        events = make_run(runner, db_session, conversa).events()
        first = await asyncio.wait_for(anext(events), timeout=2)
        runner.gate.set()
        rest = [item async for item in events]
        return first, rest

    first, rest = asyncio.run(scenario())

    assert first[0] == "token" and first[1].texto == "primeiro"
    assert [name for name, _ in rest] == ["done"]


def test_closing_the_stream_early_closes_the_runner(db_session, conversa):
    closed = []

    class Tracked:
        async def run(self, pergunta, historico):
            try:
                yield TokenEvent(texto="a")
                yield TokenEvent(texto="b")
                yield DONE
            finally:
                closed.append(True)

    async def scenario():
        events = make_run(Tracked(), db_session, conversa).events()
        await anext(events)
        await events.aclose()  # what happens when the client disconnects

    asyncio.run(scenario())

    assert closed == [True]
    assert stored(db_session, conversa) == []  # no answer for a stream nobody finished


def test_a_timeout_in_the_middle_of_the_stream_ends_with_error(db_session, conversa):
    async def scenario():
        runner = ScriptedRunner(TokenEvent(texto="a"), HANG)
        return [item async for item in make_run(runner, db_session, conversa, 0.05).events()]

    events = asyncio.run(scenario())

    assert [name for name, _ in events] == ["token", "error"]
    assert events[1][1].detail == TIMEOUT


# --- the fake agent ----------------------------------------------------------------------------


def run_fake(session, pergunta="Qual a maior licitação?", historico=()) -> list:
    async def collect():
        return [e async for e in FakeAgentRunner(session).run(pergunta, list(historico))]

    return asyncio.run(collect())


def test_fake_runner_emits_tool_call_tokens_citation_and_done(db_session, factories, chunk):
    events = run_fake(db_session)

    kinds = [type(e) for e in events]
    assert kinds[0] is ToolCallEvent
    assert kinds[-1] is DoneEvent
    assert kinds[-2] is CitationEvent
    assert set(kinds[1:-2]) == {TokenEvent} and len(kinds) >= 5
    assert events[0].ferramenta == "buscar_trechos"
    assert events[-2].trecho_id == chunk.id


def test_fake_runner_has_no_citation_for_an_empty_database(db_session):
    events = run_fake(db_session)

    assert CitationEvent not in [type(e) for e in events]
    assert type(events[-1]) is DoneEvent


def test_fake_runner_is_deterministic(db_session, chunk):
    assert run_fake(db_session) == run_fake(db_session)


def test_fake_runner_counts_usage_from_what_it_received_and_sent(db_session):
    historico = [
        MensagemSchema(
            id="0b7e6f0a-5c1d-4e2f-8a9b-0c1d2e3f4a5b",
            papel="usuario",
            conteudo="duas palavras",
            citacoes=[],
            criada_em=past(0),
        )
    ]

    events = run_fake(db_session, "uma duas três", historico)

    sent = [e for e in events if isinstance(e, TokenEvent)]
    assert events[-1].uso == Uso(tokens_entrada=5, tokens_saida=len(sent))


# --- content negotiation -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("accept", "streams"),
    [
        (None, False),
        ("", False),
        ("application/json", False),
        ("*/*", False),
        ("text/html", False),  # nothing we offer: the default is JSON, not an error
        ("text/event-stream", True),
        ("TEXT/EVENT-STREAM", True),
        ("text/event-stream; charset=utf-8", True),
        ("text/*", True),
        ("text/event-stream, application/json", False),  # tie: JSON is the default
        ("application/json, text/event-stream;q=0.9", False),
        ("application/json;q=0.5, text/event-stream", True),
        ("text/event-stream;q=0", False),  # q=0 means "not acceptable"
        ("text/event-stream, */*;q=0.1", True),
        ("text/event-stream;q=abc", True),  # unreadable q is ignored (counts as 1)
    ],
)
def test_wants_event_stream(accept, streams):
    assert wants_event_stream(accept) is streams


# --- rate limit --------------------------------------------------------------------------------

LIMIT = 3
COLLECTION = "/v1/conversas"


@pytest.fixture
def limited(app):
    use_settings(app, rate_limit_por_minuto=LIMIT)


def create_conversation(http, caller):
    return http.post(COLLECTION, headers=caller.headers)


def test_the_message_after_the_limit_is_429_with_retry_after(
    limited, http, contract, caller, conversa, clock
):
    for _ in range(LIMIT):
        assert post_message(http, caller, conversa).status_code == 200
    clock.advance(20)

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    # The oldest question leaves the 60 s window 40 s from now.
    assert response.headers["retry-after"] == "40"
    assert "40 segundos" in response.json()["detail"]


def test_a_blocked_message_reaches_neither_the_database_nor_the_agent(
    app, limited, http, caller, conversa, db_session
):
    runner = use_runner(app, ScriptedRunner(DONE))
    for _ in range(LIMIT):
        post_message(http, caller, conversa)
    before = len(stored(db_session, conversa))

    post_message(http, caller, conversa)

    assert len(runner.calls) == LIMIT
    assert len(stored(db_session, conversa)) == before


def test_questions_are_allowed_again_when_the_window_slides(limited, http, caller, conversa, clock):
    for _ in range(LIMIT):
        post_message(http, caller, conversa)
    assert post_message(http, caller, conversa).status_code == 429

    clock.advance(60)

    assert post_message(http, caller, conversa).status_code == 200


def test_the_limit_is_per_client(limited, http, caller, other_caller, conversa, factories):
    theirs = factories.conversa(other_caller)
    for _ in range(LIMIT):
        post_message(http, caller, conversa)
    assert post_message(http, caller, conversa).status_code == 429

    assert post_message(http, other_caller, theirs).status_code == 200


def test_messages_and_conversations_have_separate_buckets(limited, http, caller, conversa, clock):
    for _ in range(LIMIT):
        assert post_message(http, caller, conversa).status_code == 200
    assert post_message(http, caller, conversa).status_code == 429

    # Creating a conversation is a different route with its own budget.
    assert create_conversation(http, caller).status_code == 201

    for _ in range(LIMIT - 1):
        assert create_conversation(http, caller).status_code == 201
    assert create_conversation(http, caller).status_code == 429
    clock.advance(60)
    assert post_message(http, caller, conversa).status_code == 200


def test_creating_conversations_is_limited_too(limited, http, contract, caller, clock):
    for _ in range(LIMIT):
        assert create_conversation(http, caller).status_code == 201
    clock.advance(5)

    response = create_conversation(http, caller)

    contract.assert_response(response, "POST", COLLECTION)
    assert response.status_code == 429
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["retry-after"] == "55"


def test_the_default_limit_is_ten_per_minute(http, caller, conversa):
    codes = [post_message(http, caller, conversa).status_code for _ in range(11)]

    assert codes == [200] * 10 + [429]


def test_a_request_without_a_key_does_not_use_up_anyones_budget(limited, http, caller, conversa):
    for _ in range(LIMIT * 2):
        assert (
            http.post(f"/v1/conversas/{conversa.id}/mensagens", json={"conteudo": "x"}).status_code
            == 401
        )

    assert post_message(http, caller, conversa).status_code == 200


def test_nul_characters_are_dropped_from_the_question():
    # Postgres cannot store NUL in a text column; keeping it would turn a typo into a 500.
    assert mensagens.validar_pergunta("licita\x00ção", 1000) == "licitação"


def test_a_question_of_only_nul_and_spaces_is_empty():
    with pytest.raises(mensagens.ProblemError) as excinfo:
        mensagens.validar_pergunta(" \x00 \x00 ", 1000)
    assert excinfo.value.detail == "A pergunta não pode ser vazia."


# --- the real agent behind the endpoint ----------------------------------------------------------
#
# `ToolLoopRunner` over a scripted LLM and the test database: the whole path from the HTTP request
# to the stored answer, with no model and no network.


def tool_round(consulta="licitação", id="call-1"):
    call = ToolCallRequest(id=id, name="buscar_trechos", args={"consulta": consulta})
    return [call, UsageReport(100, 10)]


def answer_round(*pieces):
    return [*(TextDelta(piece) for piece in pieces), UsageReport(50, 5)]


def use_tool_loop(app, db_session, *rounds):
    """Wire a real `ToolLoopRunner` into the endpoint, over an LLM that plays `rounds`."""
    llm = FakeLLMClient(rounds=rounds)
    runner = ToolLoopRunner(db_session, llm, EmbedderFixo(vetor(1.0)), Settings(_env_file=None))
    use_runner(app, runner)
    return llm


@pytest.fixture
def aviso(factories):
    """A chunk whose embedding is the vector the test embedder gives to every question."""
    diario = factories.diario(cidade_ibge="3118601", data=datetime(2026, 10, 14).date())
    return factories.chunk(diario, texto="Aviso de licitação.", ordem=0)


def test_the_real_agent_streams_tool_call_tokens_citation_and_done_in_order(
    app, http, contract, caller, conversa, aviso, db_session
):
    use_tool_loop(app, db_session, tool_round(), answer_round("Há um aviso ", "de licitação [1]."))

    events = sse_events(http, contract, caller, conversa)

    assert [name for name, _ in events] == ["tool_call", "token", "token", "citation", "done"]
    assert events[0][1] == {"ferramenta": "buscar_trechos", "argumentos": {"consulta": "licitação"}}
    citation = events[3][1]
    assert citation["trecho_id"] == str(aviso.id)
    assert events[4][1]["uso"] == {"tokens_entrada": 150, "tokens_saida": 15}
    # The citation opens the chunk it points to.
    trecho = http.get(f"/v1/trechos/{citation['trecho_id']}", headers=caller.headers)
    assert trecho.status_code == 200
    assert trecho.json()["texto"] == "Aviso de licitação."


def test_the_real_agent_answers_json_with_the_text_citations_and_usage(
    app, http, contract, caller, conversa, aviso, db_session
):
    use_tool_loop(app, db_session, tool_round(), answer_round("Há um aviso [1]."))

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    body = response.json()
    assert body["conteudo"] == "Há um aviso [1]."
    assert [c["trecho_id"] for c in body["citacoes"]] == [str(aviso.id)]
    assert body["uso"] == {"tokens_entrada": 150, "tokens_saida": 15}
    resposta = stored(db_session, conversa)[1]
    assert (resposta.conteudo, resposta.citacoes) == (body["conteudo"], body["citacoes"])


def test_a_marker_the_tools_never_returned_stays_in_the_text_without_a_citation(
    app, http, contract, caller, conversa, aviso, db_session
):
    use_tool_loop(app, db_session, tool_round(), answer_round("Um fato [1] e um inventado [9]."))

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.json()["conteudo"] == "Um fato [1] e um inventado [9]."
    assert [c["n"] for c in response.json()["citacoes"]] == [1]


def test_a_provider_failure_is_a_503_in_json_and_the_question_stays(
    app, http, contract, caller, conversa, db_session
):
    use_tool_loop(app, db_session, [LLMProviderError("HTTP 503 UNAVAILABLE: secret detail")])

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.status_code == 503
    assert response.json()["detail"] == UNAVAILABLE
    assert "secret" not in response.text
    assert [m.papel for m in stored(db_session, conversa)] == ["usuario"]


def test_a_provider_failure_in_the_middle_of_a_stream_ends_with_an_error_event(
    app, http, contract, caller, conversa, db_session
):
    use_tool_loop(app, db_session, [TextDelta("Começo "), LLMProviderError("stream cut")])

    events = sse_events(http, contract, caller, conversa)

    assert [name for name, _ in events] == ["token", "error"]
    assert events[1][1]["detail"] == UNAVAILABLE
    assert [m.papel for m in stored(db_session, conversa)] == ["usuario"]


# --- which agent the endpoint uses ---------------------------------------------------------------


@pytest.fixture
def no_providers_built(monkeypatch):
    """Every call that would build a real provider client is counted, and returns a stub."""
    built = []

    def fake_llm(cls, settings, **kwargs):
        built.append(("llm", settings.gcp_project_id))
        return FakeLLMClient(rounds=[answer_round("Resposta do agente real.")])

    def fake_embedder(cls, settings, **kwargs):
        built.append(("embedder", settings.gcp_project_id))
        return EmbedderFixo(vetor(1.0))

    monkeypatch.setattr(mensagens.VertexLLMClient, "from_settings", classmethod(fake_llm))
    monkeypatch.setattr(mensagens.VertexEmbedder, "from_settings", classmethod(fake_embedder))
    monkeypatch.setattr(mensagens, "_providers", {})  # a cache of its own for the test
    return built


def test_without_a_google_project_the_endpoint_keeps_the_fake_agent(db_session, no_providers_built):
    runner = get_agent_runner(db_session, Settings(_env_file=None))

    assert isinstance(runner, FakeAgentRunner)
    assert no_providers_built == []


def test_with_a_google_project_the_endpoint_uses_the_tool_loop(db_session, no_providers_built):
    runner = get_agent_runner(db_session, Settings(_env_file=None, gcp_project_id="meu-projeto"))

    assert isinstance(runner, ToolLoopRunner)
    assert sorted(no_providers_built) == [("embedder", "meu-projeto"), ("llm", "meu-projeto")]


def test_the_provider_clients_are_built_once_and_shared_by_the_requests(
    db_session, no_providers_built
):
    settings = Settings(_env_file=None, gcp_project_id="meu-projeto")

    first = get_agent_runner(db_session, settings)
    second = get_agent_runner(db_session, settings)

    assert first is not second  # the runner holds the session of its request
    assert len(no_providers_built) == 2  # one LLM client and one embedder, not four


def test_another_project_gets_its_own_clients(db_session, no_providers_built):
    get_agent_runner(db_session, Settings(_env_file=None, gcp_project_id="um"))
    get_agent_runner(db_session, Settings(_env_file=None, gcp_project_id="dois"))

    assert len(no_providers_built) == 4


def test_with_a_gemini_api_key_alone_the_endpoint_uses_the_tool_loop(
    db_session, no_providers_built
):
    runner = get_agent_runner(db_session, Settings(_env_file=None, gemini_api_key="chave-de-teste"))

    assert isinstance(runner, ToolLoopRunner)
    # Built with no project: the adapters pick the API-key client from the key alone.
    assert sorted(no_providers_built) == [("embedder", None), ("llm", None)]


def test_with_a_key_and_a_project_both_are_handed_to_the_adapters_once(
    db_session, no_providers_built
):
    settings = Settings(_env_file=None, gemini_api_key="chave-de-teste", gcp_project_id="meu")

    get_agent_runner(db_session, settings)
    get_agent_runner(db_session, settings)

    assert sorted(no_providers_built) == [("embedder", "meu"), ("llm", "meu")]


def test_the_api_key_and_the_project_modes_do_not_share_clients(db_session, no_providers_built):
    get_agent_runner(db_session, Settings(_env_file=None, gcp_project_id="meu-projeto"))
    get_agent_runner(db_session, Settings(_env_file=None, gemini_api_key="chave-de-teste"))

    assert len(no_providers_built) == 4  # a client made for Vertex never serves the key mode


def test_the_provider_cache_does_not_hold_the_api_key(db_session, no_providers_built):
    get_agent_runner(db_session, Settings(_env_file=None, gemini_api_key="chave-de-teste"))

    assert "chave-de-teste" not in repr(mensagens._providers)


def test_the_endpoint_answers_with_the_real_agent_when_a_google_project_is_set(
    app, http, contract, caller, conversa, no_providers_built
):
    use_settings(app, gcp_project_id="meu-projeto")  # no runner override: the real dependency

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.json()["conteudo"] == "Resposta do agente real."


def test_the_endpoint_answers_with_the_real_agent_when_a_gemini_api_key_is_set(
    app, http, contract, caller, conversa, no_providers_built
):
    use_settings(app, gemini_api_key="chave-de-teste")

    response = post_message(http, caller, conversa)

    contract.assert_response(response, "POST", PATH)
    assert response.json()["conteudo"] == "Resposta do agente real."
