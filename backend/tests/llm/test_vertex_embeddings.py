import threading
import time

import pytest
from google.genai import types

from app.ingest.embeddings import Embedder
from app.llm.base import LLMProviderError, LLMResponseError
from app.llm.vertex_embeddings import VertexEmbedder
from tests.llm.fake_genai import FakeGenaiClient, api_error, embedding_response

DIM = 8


class Sleeper:
    def __init__(self) -> None:
        self.delays: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)  # list.append is atomic: safe from several threads


def vector_of(text: str, dim: int = DIM) -> list[float]:
    """A vector that identifies the text: the first value is its length, the rest is constant."""
    return [float(len(text))] + [0.5] * (dim - 1)


def echo(text, config):
    return embedding_response(vector_of(text))


def make_embedder(fake: FakeGenaiClient, sleeper: Sleeper | None = None, **kwargs):
    kwargs.setdefault("dim", DIM)
    kwargs.setdefault("concurrency", 4)
    return VertexEmbedder(fake, model="embed-test", sleep=sleeper or Sleeper(), **kwargs)


def test_adapter_satisfies_the_embedder_protocol():
    embedder: Embedder = make_embedder(FakeGenaiClient())  # static check

    assert embedder is not None


def test_one_request_per_text_for_documents_with_the_document_task_type_and_dimension():
    fake = FakeGenaiClient(embed=echo)

    make_embedder(fake).embed(["um", "dois", "três"])

    assert sorted(c.contents for c in fake.embed_calls) == ["dois", "três", "um"]  # one text each
    for call in fake.embed_calls:
        assert call.model == "embed-test"
        assert call.config.task_type == "RETRIEVAL_DOCUMENT"
        assert call.config.output_dimensionality == DIM


def test_embed_query_uses_the_query_task_type_and_returns_one_flat_vector():
    fake = FakeGenaiClient(embed=echo)

    vector = make_embedder(fake).embed_query("merenda escolar")

    assert vector == vector_of("merenda escolar")
    (call,) = fake.embed_calls
    assert call.contents == "merenda escolar"
    assert call.config.task_type == "RETRIEVAL_QUERY"
    assert call.config.output_dimensionality == DIM


def test_vectors_come_back_in_the_order_of_the_texts_not_of_the_responses():
    texts = [f"{'x' * n}" for n in range(1, 13)]

    def slow_for_the_first_ones(text, config):
        time.sleep(0.03 * (13 - len(text)))  # the first texts finish last
        return embedding_response(vector_of(text))

    fake = FakeGenaiClient(embed=slow_for_the_first_ones)

    vectors = make_embedder(fake, concurrency=6).embed(texts)

    assert [v[0] for v in vectors] == [float(len(t)) for t in texts]


def test_requests_really_run_in_parallel_up_to_the_limit():
    # A barrier of 3 only opens when 3 requests are in flight together: it times out (and the test
    # fails) if the embedder sends them one at a time.
    barrier = threading.Barrier(3, timeout=5)

    def wait_for_the_others(text, config):
        barrier.wait()
        return embedding_response(vector_of(text))

    fake = FakeGenaiClient(embed=wait_for_the_others)

    vectors = make_embedder(fake, concurrency=3).embed(["a", "b", "c"])

    assert len(vectors) == 3


def test_never_more_requests_in_flight_than_the_limit():
    lock = threading.Lock()
    state = {"now": 0, "peak": 0}

    def track(text, config):
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
        time.sleep(0.02)
        with lock:
            state["now"] -= 1
        return embedding_response(vector_of(text))

    fake = FakeGenaiClient(embed=track)

    make_embedder(fake, concurrency=3).embed([str(n) for n in range(20)])

    assert 1 < state["peak"] <= 3


def test_an_empty_batch_makes_no_request():
    fake = FakeGenaiClient(embed=echo)

    assert make_embedder(fake).embed([]) == []
    assert fake.embed_calls == []


# --- the dimension is checked -------------------------------------------------------------------


@pytest.mark.parametrize("wrong", [DIM - 1, DIM + 1, 3072])
def test_a_vector_with_another_dimension_is_an_error_not_something_stored(wrong):
    fake = FakeGenaiClient(embed=lambda text, config: embedding_response(vector_of(text, wrong)))

    with pytest.raises(LLMResponseError, match=f"{wrong}"):
        make_embedder(fake).embed(["a"])


def test_the_dimension_is_checked_for_a_query_too():
    fake = FakeGenaiClient(embed=lambda text, config: embedding_response(vector_of(text, 3)))

    with pytest.raises(LLMResponseError):
        make_embedder(fake).embed_query("a")


@pytest.mark.parametrize(
    "answer",
    [embedding_response(), embedding_response([1.0] * DIM, [1.0] * DIM)],
    ids=["no embedding", "two embeddings for one text"],
)
def test_an_answer_that_does_not_hold_exactly_one_vector_is_an_error(answer):
    fake = FakeGenaiClient(embed=lambda text, config: answer)

    with pytest.raises(LLMResponseError):
        make_embedder(fake).embed(["a"])


def test_a_vector_without_values_is_an_error():
    from google.genai import types

    answer = types.EmbedContentResponse(embeddings=[types.ContentEmbedding(values=None)])
    fake = FakeGenaiClient(embed=lambda text, config: answer)

    with pytest.raises(LLMResponseError):
        make_embedder(fake).embed(["a"])


def test_the_error_message_does_not_contain_the_text():
    fake = FakeGenaiClient(embed=lambda text, config: embedding_response(vector_of(text, 3)))

    with pytest.raises(LLMResponseError) as excinfo:
        make_embedder(fake).embed(["texto-do-diario-sigiloso"])

    assert "sigiloso" not in str(excinfo.value)


# --- retry --------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", [429, 503])
def test_a_transient_error_retries_only_that_request_with_growing_waits(code):
    attempts: dict[str, int] = {}

    def flaky(text, config):
        attempts[text] = attempts.get(text, 0) + 1
        if text == "b" and attempts[text] <= 2:
            raise api_error(code)
        return embedding_response(vector_of(text))

    fake = FakeGenaiClient(embed=flaky)
    sleeper = Sleeper()

    vectors = make_embedder(fake, sleeper, backoff_s=0.5).embed(["a", "b", "c"])

    assert [v[0] for v in vectors] == [1.0, 1.0, 1.0]
    assert attempts == {"a": 1, "b": 3, "c": 1}
    assert sleeper.delays == [0.5, 1.0]


def test_after_three_attempts_the_provider_error_is_raised():
    fake = FakeGenaiClient(embed=lambda text, config: (_ for _ in ()).throw(api_error(429)))
    sleeper = Sleeper()

    with pytest.raises(LLMProviderError, match="429") as excinfo:
        make_embedder(fake, sleeper, max_attempts=3).embed_query("a")

    assert len(fake.embed_calls) == 3
    assert len(sleeper.delays) == 2
    assert "SECRET-PROMPT-ECHO" not in str(excinfo.value)


def test_a_400_fails_at_once_and_the_pending_requests_are_not_sent():
    def reject(text, config):
        time.sleep(0.005)  # slow enough that the main thread cancels the queue before it drains
        raise api_error(400, "INVALID_ARGUMENT")

    fake = FakeGenaiClient(embed=reject)
    sleeper = Sleeper()

    with pytest.raises(LLMProviderError, match="400"):
        make_embedder(fake, sleeper, concurrency=1).embed([str(n) for n in range(50)])

    assert sleeper.delays == []
    assert len(fake.embed_calls) < 50  # cancelled instead of sending the rest of the batch


def test_invalid_settings_are_rejected_upfront():
    with pytest.raises(ValueError):
        make_embedder(FakeGenaiClient(), concurrency=0)
    with pytest.raises(ValueError):
        make_embedder(FakeGenaiClient(), dim=0)


class RecordingPacer:
    def __init__(self) -> None:
        self.reserved: list[int] = []
        self.settled: list[tuple[int, int]] = []

    def reserve(self, tokens: int) -> None:
        self.reserved.append(tokens)

    def settle(self, estimated: int, actual: int) -> None:
        self.settled.append((estimated, actual))


def test_each_request_reserves_quota_and_settles_with_the_real_token_count():
    fake = FakeGenaiClient(
        embed=lambda text, config: embedding_response(vector_of(text), token_count=7)
    )
    pacer = RecordingPacer()

    make_embedder(fake, pacer=pacer, concurrency=1).embed(["x" * 25, "y" * 5])

    assert pacer.reserved == [10, 2]
    assert pacer.settled == [(10, 7), (2, 7)]


def test_without_a_token_count_the_estimate_stands():
    fake = FakeGenaiClient(embed=echo)
    pacer = RecordingPacer()

    make_embedder(fake, pacer=pacer).embed_query("x" * 25)

    assert pacer.reserved == [10]
    assert pacer.settled == []


def test_by_default_a_429_is_retried_for_about_a_minute():
    # The quota is counted per minute: three quick tries would give up inside the same window.
    fake = FakeGenaiClient(embed=lambda text, config: (_ for _ in ()).throw(api_error(429)))
    sleeper = Sleeper()

    with pytest.raises(LLMProviderError):
        VertexEmbedder(fake, model="embed-test", dim=DIM, sleep=sleeper).embed_query("a")

    assert len(fake.embed_calls) == 6
    assert sleeper.delays == [2.0, 4.0, 8.0, 16.0, 32.0]


def test_requests_go_through_the_predict_method_not_embed_content():
    # On this project `embedContent` answers 403 ("eligible paid billing account") for
    # gemini-embedding-001 while `predict` works; the public SDK call always picks embedContent.
    fake = FakeGenaiClient(embed=echo)

    make_embedder(fake).embed(["a", "b"])
    make_embedder(fake).embed_query("c")

    assert fake.models.embed_api_types == [types.EmbeddingApiType.PREDICT] * 3


# --- API-key mode (Gemini Developer API) --------------------------------------------------------


def api_key_fake(**kwargs) -> FakeGenaiClient:
    return FakeGenaiClient(vertexai=False, **kwargs)


def test_with_an_api_key_requests_use_the_public_embed_content_never_the_predict_entry_point():
    fake = api_key_fake(embed=echo)

    make_embedder(fake).embed(["a", "b"])
    make_embedder(fake).embed_query("c")

    assert len(fake.embed_calls) == 3
    assert fake.models.embed_api_types == []  # the private `_embed_content` was not touched


def test_with_an_api_key_it_is_still_one_text_per_request_with_the_same_task_types_and_dimension():
    fake = api_key_fake(embed=echo)
    embedder = make_embedder(fake)

    embedder.embed(["um", "dois"])
    vector = embedder.embed_query("merenda")

    documents = [c for c in fake.embed_calls if c.config.task_type == "RETRIEVAL_DOCUMENT"]
    queries = [c for c in fake.embed_calls if c.config.task_type == "RETRIEVAL_QUERY"]
    assert sorted(c.contents for c in documents) == ["dois", "um"]  # a plain string, one per call
    assert [c.contents for c in queries] == ["merenda"]
    for call in fake.embed_calls:
        assert call.model == "embed-test"
        assert call.config.output_dimensionality == DIM
    assert vector == vector_of("merenda")


def test_with_an_api_key_the_vectors_come_back_in_the_order_of_the_texts():
    texts = [f"{'x' * n}" for n in range(1, 13)]

    def slow_for_the_first_ones(text, config):
        time.sleep(0.02 * (13 - len(text)))
        return embedding_response(vector_of(text))

    fake = api_key_fake(embed=slow_for_the_first_ones)

    vectors = make_embedder(fake, concurrency=6).embed(texts)

    assert [v[0] for v in vectors] == [float(len(t)) for t in texts]


def test_with_an_api_key_the_pacer_runs_on_the_estimate_alone():
    # The Gemini Developer API answers no per-text token statistics (measured on 2026-12-06: no
    # `statistics`, no `usage_metadata`), so there is nothing to settle the estimate with.
    fake = api_key_fake(embed=echo)
    pacer = RecordingPacer()

    make_embedder(fake, pacer=pacer, concurrency=1).embed(["x" * 25, "y" * 5])

    assert pacer.reserved == [10, 2]
    assert pacer.settled == []


def test_with_an_api_key_a_vector_with_another_dimension_is_an_error():
    fake = api_key_fake(embed=lambda text, config: embedding_response(vector_of(text, 3072)))

    with pytest.raises(LLMResponseError, match="3072"):
        make_embedder(fake).embed(["a"])


def test_with_an_api_key_a_429_is_retried_and_the_text_stays_out_of_the_error():
    attempts = []

    def flaky(text, config):
        attempts.append(text)
        if len(attempts) < 3:
            raise api_error(429)
        return embedding_response(vector_of(text))

    fake = api_key_fake(embed=flaky)
    sleeper = Sleeper()

    vector = make_embedder(fake, sleeper, backoff_s=0.5).embed_query("texto-sigiloso")

    assert vector == vector_of("texto-sigiloso")
    assert sleeper.delays == [0.5, 1.0]


def test_from_settings_with_an_api_key_builds_an_api_key_client(monkeypatch):
    from app.config import Settings
    from app.llm import _vertex_common

    seen: dict = {}
    monkeypatch.setattr(_vertex_common.genai, "Client", lambda **kwargs: seen.update(kwargs))
    settings = Settings(_env_file=None, gemini_api_key="chave-de-teste", embedding_dim=DIM)

    VertexEmbedder.from_settings(settings)

    assert seen["api_key"] == "chave-de-teste"
    assert seen["vertexai"] is False
    assert "project" not in seen


def test_from_settings_with_only_a_project_still_builds_the_vertex_client(monkeypatch):
    from app.config import Settings
    from app.llm import _vertex_common

    seen: dict = {}
    monkeypatch.setattr(_vertex_common.genai, "Client", lambda **kwargs: seen.update(kwargs))

    VertexEmbedder.from_settings(Settings(_env_file=None, gcp_project_id="meu-projeto"))

    assert seen["vertexai"] is True
    assert seen["project"] == "meu-projeto"
    assert seen["location"] == "us-central1"  # the embedding location, not the LLM one


def test_from_settings_without_a_key_or_a_project_is_refused():
    from app.config import Settings

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        VertexEmbedder.from_settings(Settings(_env_file=None))
