"""Text embedders for RAG.

- "minilm": sentence-transformers multilingual MiniLM (384-d). Understands Hindi + English.
- "hash":   dependency-free hashed bag of words + character trigrams (384-d). Deterministic,
            used for tests/offline mode. Lower quality but zero download.
"""
import hashlib
import math
import re
from functools import lru_cache

from app.config import get_settings
from app.models import EMBED_DIM


def _hash_embed(text: str) -> list[float]:
    vec = [0.0] * EMBED_DIM
    t = text.lower()
    tokens = re.findall(r"\w+", t)
    feats = tokens + [t[i:i + 3] for i in range(max(0, len(t) - 2))]
    for f in feats:
        h = int.from_bytes(hashlib.md5(f.encode()).digest()[:4], "little")
        vec[h % EMBED_DIM] += 1.0 if f in tokens else 0.3
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


@lru_cache
def _minilm():
    from sentence_transformers import SentenceTransformer  # optional dependency

    return SentenceTransformer(get_settings().minilm_model)


def embedder_name() -> str:
    return get_settings().embedder


def embed(texts: list[str]) -> list[list[float]]:
    if embedder_name() == "minilm":
        return [list(map(float, v)) for v in _minilm().encode(texts, normalize_embeddings=True)]
    return [_hash_embed(t) for t in texts]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))
