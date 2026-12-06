import math

import pytest

from app.ingest.embeddings import Embedder, FakeEmbedder


def test_same_text_gives_same_vector_across_instances():
    first = FakeEmbedder(dim=768).embed(["decreto de nomeação"])
    second = FakeEmbedder(dim=768).embed(["decreto de nomeação"])

    assert first == second


def test_different_texts_give_different_vectors():
    vectors = FakeEmbedder(dim=32).embed(["pregão eletrônico", "tomada de preços"])

    assert vectors[0] != vectors[1]


def test_vector_has_requested_dimension_and_unit_norm():
    (vector,) = FakeEmbedder(dim=768).embed(["qualquer texto"])

    assert len(vector) == 768
    assert math.isclose(math.sqrt(sum(x * x for x in vector)), 1.0, rel_tol=1e-9)


def test_batch_keeps_order_and_empty_batch_is_empty():
    embedder = FakeEmbedder(dim=16)

    batch = embedder.embed(["a", "b", "a"])

    assert batch[0] == batch[2] != batch[1]
    assert batch[1] == embedder.embed(["b"])[0]
    assert embedder.embed([]) == []


def test_invalid_dimension_raises():
    with pytest.raises(ValueError):
        FakeEmbedder(dim=0)


def test_fake_embedder_satisfies_the_protocol():
    embedder: Embedder = FakeEmbedder(dim=4)  # a type checker would reject a mismatch here

    assert len(embedder.embed(["x"])[0]) == 4


def test_embed_query_is_deterministic_and_has_the_requested_dimension():
    embedder = FakeEmbedder(dim=64)

    vector = embedder.embed_query("merenda escolar")

    assert len(vector) == 64
    assert vector == FakeEmbedder(dim=64).embed_query("merenda escolar")


def test_embed_query_of_a_text_equals_its_document_vector():
    # Same text, same vector: a test can search for the exact text of a stored chunk and find it.
    embedder = FakeEmbedder(dim=32)

    assert embedder.embed_query("pregão eletrônico") == embedder.embed(["pregão eletrônico"])[0]


def test_embed_query_returns_one_flat_vector_not_a_batch():
    vector = FakeEmbedder(dim=8).embed_query("x")

    assert all(isinstance(x, float) for x in vector)
