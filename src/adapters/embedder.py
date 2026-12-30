"""The production Embedder (the port in src/engine/passage_alignment.py): bge-large through sentence-transformers.

The library and the model (about 1.3 GB) are loaded on first use, so importing this module costs nothing and CI,
which does not install the `embeddings` dependency group, never needs them.
"""

MODEL_ID = "BAAI/bge-large-en-v1.5"
REVISION = "d4aa6901d3a41ba39fb536a557fa166f842b0e09"  # pinned: a moved model would change every score

_model = None


def embed(sentences: list[str]) -> list[list[float]]:
    """One unit-length vector per sentence. No query prefix: both sides are the same kind of text."""
    if not sentences:
        return []
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(MODEL_ID, revision=REVISION)
    return _model.encode(sentences, normalize_embeddings=True).tolist()
