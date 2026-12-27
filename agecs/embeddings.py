"""Deterministic hashing embeddings in MCA-X's exact embedding spaces.

This reverses the original directive's "no embeddings" non-goal: the
vectors are a lexical baseline (hashing-tf), NOT a trained semantic
model, but they live in MCA-X's versioned spaces so AGECS rows sync
verbatim and are comparable with MCA-X rows for the same text.

Algorithm (MCA-X parity): tokenize to content tokens; for each token,
sha256(token) selects a primary bucket (little-endian u32 mod dim)
with sign from digest byte 4, plus a secondary projection bucket
(bytes 5..9) at half weight with opposite sign; L2-normalize.
Poincaré space additionally scales by a token-count depth factor and
projects into the open unit ball (radius 0.99, tanh squash).

Storage: int8-quantized BLOB (fixed scale 1/127) plus the float L2
norm — 4x smaller than float32, cosine error bounded well under 0.02
for dim=64 (asserted in tests).
"""
from __future__ import annotations

import hashlib
import math
import re
from operator import mul
from array import array

SPACES = {
    "euclidean-hash-v1": {"space_id": "euclidean-hash-v1", "geometry": "euclidean",
                          "model": "hashing-tf", "version": "1", "dim": 64},
    "poincare-hash-v1": {"space_id": "poincare-hash-v1", "geometry": "poincare",
                         "model": "hashing-tf-projected", "version": "1", "dim": 64,
                         "curvature": -1.0},
}

_TOKEN = re.compile(r"[a-z0-9][a-z0-9_\-\.]*")  # MCA-X mca_x/util.py tokenizer, verified
STOPWORDS = frozenset(
    "the a an and or of to in is are was were for on with as by at from this that it be".split())


class IncompatibleEmbeddingError(Exception):
    pass


def tokenize(text: str) -> list:
    return _TOKEN.findall((text or "").lower())


def content_tokens(text: str) -> list:
    """MCA-X tokenizer: lowercase regex tokens minus stopwords, len > 1."""
    return [t for t in tokenize(text) if t not in STOPWORDS and len(t) > 1]


def hashing_embedding(text: str, dim: int = 64) -> list:
    vec = [0.0] * dim
    for tok in content_tokens(text):
        h = hashlib.sha256(tok.encode()).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if h[4] % 2 == 0 else -1.0
        vec[idx] += sign
        idx2 = int.from_bytes(h[5:9], "little") % dim
        vec[idx2] += 0.5 * (-sign)
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm else vec


def project_to_ball(vec, radius: float = 0.99) -> list:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0:
        return list(vec)
    target = radius * math.tanh(norm)
    return [v / norm * target for v in vec]


def poincare_distance(a, b, curvature: float = -1.0) -> float:
    if len(a) != len(b):
        raise IncompatibleEmbeddingError("dimension mismatch")
    c = abs(curvature)
    if c:
        limit = 1.0 / math.sqrt(c) - 1e-7
        a = project_to_ball(a, limit)
        b = project_to_ball(b, limit)
    na = sum(x * x for x in a)
    nb = sum(x * x for x in b)
    diff = sum((x - y) ** 2 for x, y in zip(a, b))
    denom = max((1 - c * na) * (1 - c * nb), 1e-15)
    arg = 1 + 2 * c * diff / denom
    return math.acosh(max(arg, 1.0)) / math.sqrt(c)


def cosine(a, b) -> float:
    if len(a) != len(b):
        raise IncompatibleEmbeddingError("dimension mismatch")
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if not na or not nb:
        return 0.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def check_compatible(space_a: dict, space_b: dict) -> None:
    for k in ("geometry", "dim", "model", "version"):
        if space_a.get(k) != space_b.get(k):
            raise IncompatibleEmbeddingError(
                f"incompatible embedding spaces: {k} {space_a.get(k)!r} != "
                f"{space_b.get(k)!r}; explicit transformation required")


def embed(text: str, space_id: str = "euclidean-hash-v1") -> dict:
    space = SPACES.get(space_id)
    if not space:
        raise ValueError(f"unknown embedding space '{space_id}'")
    vec = hashing_embedding(text, space["dim"])
    if space["geometry"] == "poincare":
        depth_scale = min(1.0 + 0.15 * len(content_tokens(text)), 3.0)
        vec = project_to_ball([v * depth_scale for v in vec])
    return {"space": dict(space), "vector": vec}


def similarity(emb_a: dict, emb_b: dict) -> float:
    check_compatible(emb_a["space"], emb_b["space"])
    if emb_a["space"]["geometry"] == "poincare":
        return 1.0 / (1.0 + poincare_distance(emb_a["vector"], emb_b["vector"]))
    return cosine(emb_a["vector"], emb_b["vector"])


def route_embedding(task: str) -> str:
    t = (task or "").lower()
    if any(k in t for k in ("hierarch", "taxonom", "ontology", "ancestor",
                            "descendant", "tree", "classification")):
        return "poincare-hash-v1"
    return "euclidean-hash-v1"


# --- int8 quantization (storage) -------------------------------------------

def quantize_int8(vec) -> tuple:
    """Return (blob, l2_norm). Fixed scale 1/127; values clipped to [-1, 1]."""
    norm = math.sqrt(sum(v * v for v in vec))
    q = array("b", [max(-127, min(127, round(v * 127))) for v in vec])
    return q.tobytes(), norm


def dequantize_int8(blob: bytes) -> list:
    q = array("b")
    q.frombytes(blob)
    return [v / 127.0 for v in q]


def dot_int8(blob_a: bytes, vec_b) -> float:
    """Dot product of a stored int8 vector with a float vector."""
    q = array("b")
    q.frombytes(blob_a)
    if len(q) != len(vec_b):
        raise IncompatibleEmbeddingError("dimension mismatch")
    return sum(map(mul, q, vec_b))


def cosine_int8(blob_a: bytes, vec_b, vec_b_norm: float | None = None) -> float:
    """Cosine between a stored int8 vector and a float query vector.

    Scale-invariant, so the 1/127 factor cancels; computed directly on
    the int8 values via the array module for speed.
    """
    q = array("b")
    q.frombytes(blob_a)
    if len(q) != len(vec_b):
        raise IncompatibleEmbeddingError("dimension mismatch")
    dot = sum(map(mul, q, vec_b))
    nq = sum(map(mul, q, q))
    nb = vec_b_norm if vec_b_norm is not None else math.sqrt(sum(y * y for y in vec_b))
    if not nq or not nb:
        return 0.0
    return dot / (math.sqrt(nq) * nb)
