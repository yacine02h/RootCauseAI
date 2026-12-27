"""Dependency-free embeddings for incident memory.

A hashed bag-of-features embedder: word tokens + character trigrams + token
bigrams, hashed into a fixed-size vector with signed accumulation and L2
normalisation. It is deterministic (same text -> same vector, across processes)
and good enough for "have I seen this failure before?" retrieval, which is what
incident memory actually needs. Swap in a real embedding model by implementing
``embed`` — the store only depends on that one method.
"""

from __future__ import annotations

import hashlib
import math
import re

_TOKEN_RE = re.compile(r"[a-z0-9_]+")

# Weighting: whole tokens dominate, bigrams capture short phrases such as
# "connection refused", trigrams absorb typos/inflections.
_WORD_WEIGHT = 1.0
_BIGRAM_WEIGHT = 0.7
_TRIGRAM_WEIGHT = 0.35


def _hash_feature(feature: str) -> tuple[int, int]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    sign = 1.0 if value & 1 else -1.0
    return value >> 1, sign  # type: ignore[return-value]


class HashingEmbedder:
    def __init__(self, dims: int = 384) -> None:
        self.dims = dims

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dims
        tokens = _TOKEN_RE.findall((text or "").lower())[:400]
        if not tokens:
            return vector

        features: list[tuple[str, float]] = []
        for token in tokens:
            features.append((token, _WORD_WEIGHT))
            if len(token) >= 4:
                for index in range(len(token) - 2):
                    features.append((f"~{token[index : index + 3]}", _TRIGRAM_WEIGHT))
        for index in range(len(tokens) - 1):
            features.append((f"{tokens[index]}_{tokens[index + 1]}", _BIGRAM_WEIGHT))

        for feature, weight in features:
            bucket, sign = _hash_feature(feature)
            vector[bucket % self.dims] += sign * weight

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            return vector
        return [value / norm for value in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    """Cosine similarity for two equal-length vectors (already normalised here)."""

    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)
