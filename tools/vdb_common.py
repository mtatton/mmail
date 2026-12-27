"""Shared, dependency-free token vectors for the MultiMail source index."""

from __future__ import annotations

import hashlib
import re
import struct
from collections import Counter

FORMAT = "multimail-local-vdb-v1"
EMBEDDING_MODEL = "deterministic-hashed-token-vector"
TOKENIZER = "cpp-identifiers-v1"
DEFAULT_DIMS = 384
DATABASE_NAME = "source_chunks.sqlite"
TOKEN_RE = re.compile(r"[^\W\d]\w*", re.UNICODE)
QUALIFIED_RE = re.compile(r"[^\W\d]\w*(?:\s*::\s*~?[^\W\d]\w*)+")


def split_identifier(value: str) -> list[str]:
    """Keep the full identifier as well as its snake/camel/acronym parts."""
    separated = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", value)
    separated = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", separated)
    parts = [part.lower() for part in separated.split("_") if part]
    full = value.lower()
    return parts if parts == [full] else [full, *parts]


def tokenize(text: str) -> list[str]:
    tokens = [
        token
        for match in TOKEN_RE.finditer(text)
        for token in split_identifier(match.group())
        if len(token) > 1
    ]
    tokens.extend(re.sub(r"\s*::\s*", "::", match.group()).lower()
                  for match in QUALIFIED_RE.finditer(text))
    return tokens


def embed_tokens(tokens: list[str], dims: int = DEFAULT_DIMS) -> list[float]:
    if dims <= 0:
        raise ValueError("Embedding dimensions must be positive")
    vector = [0.0] * dims
    for token, count in Counter(tokens).items():
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "little")
        sign = -1.0 if value & (1 << 63) else 1.0
        vector[value % dims] += sign * (1.0 + count.bit_length())
    norm = sum(item * item for item in vector) ** 0.5
    return [item / norm for item in vector] if norm else vector


def embed_text(text: str, dims: int = DEFAULT_DIMS) -> list[float]:
    return embed_tokens(tokenize(text), dims)


def pack_vector(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack_vector(blob: bytes, dims: int) -> tuple[float, ...]:
    if dims <= 0 or len(blob) != dims * 4:
        raise ValueError("Vector size does not match database dimensions")
    return struct.unpack(f"<{dims}f", blob)


def dot(left: list[float], right: tuple[float, ...]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))
