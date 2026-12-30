import importlib
import sys
import types

import pytest

from src.adapters import embedder


class FakeModel:
    def __init__(self, name, revision=None):
        self.name, self.revision, self.encoded = name, revision, []

    def encode(self, texts, **kwargs):
        self.encoded.append((list(texts), kwargs))
        return types.SimpleNamespace(tolist=lambda: [[float(len(t)), 1.0] for t in texts])


@pytest.fixture
def fake_library(monkeypatch):
    models = []

    def make(name, revision=None):
        models.append(FakeModel(name, revision))
        return models[-1]

    monkeypatch.setitem(sys.modules, "sentence_transformers", types.SimpleNamespace(SentenceTransformer=make))
    monkeypatch.setattr(embedder, "_model", None)
    return models


def test_importing_the_module_does_not_import_the_library(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)  # an import now would fail
    importlib.reload(embedder)


def test_an_empty_list_returns_an_empty_list_without_loading_the_model(monkeypatch):
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setattr(embedder, "_model", None)
    assert embedder.embed([]) == []


def test_the_model_is_pinned_loaded_once_and_given_the_texts_as_they_are(fake_library):
    assert embedder.embed(["a", "bb"]) == [[1.0, 1.0], [2.0, 1.0]]
    embedder.embed(["ccc"])
    (model,) = fake_library
    assert model.name == "BAAI/bge-large-en-v1.5"
    assert len(model.revision) == 40 and set(model.revision) <= set("0123456789abcdef")
    assert [texts for texts, _ in model.encoded] == [["a", "bb"], ["ccc"]]  # no query prefix
    # align_passages takes the dot product as the cosine, so the vectors must have unit length
    assert all(kwargs == {"normalize_embeddings": True} for _, kwargs in model.encoded)
