import json
import os
from typing import Optional

import faiss
import numpy as np
from sentence_transformers import SentenceTransformer

SEED_PATTERNS_PATH = os.path.join(os.path.dirname(__file__), "seed_patterns.json")
EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"


def _normalize(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1e-12
    return vectors / norms


class PatternIndex:
    """Lazily-built, in-memory FAISS index over the seed reply/reinitiation pattern bank."""

    def __init__(self, patterns_path: str = SEED_PATTERNS_PATH):
        self.model = SentenceTransformer(EMBEDDING_MODEL_NAME)
        with open(patterns_path, "r", encoding="utf-8") as f:
            all_patterns = json.load(f)

        self._buckets: dict[str, dict] = {}
        for applies_to in ("reply", "reinitiation"):
            bucket_patterns = [p for p in all_patterns if p["applies_to"] == applies_to]
            texts = [p["text"] for p in bucket_patterns]
            embeddings = _normalize(np.asarray(self.model.encode(texts), dtype="float32"))

            faiss_index = faiss.IndexFlatIP(embeddings.shape[1])
            faiss_index.add(embeddings)

            self._buckets[applies_to] = {
                "patterns": bucket_patterns,
                "embeddings": embeddings,
                "faiss_index": faiss_index,
            }

    def embed(self, text: str) -> np.ndarray:
        """Returns a single L2-normalized embedding for an arbitrary query string."""
        vector = np.asarray(self.model.encode([text]), dtype="float32")
        return _normalize(vector)[0]

    def search(self, query_embedding: np.ndarray, applies_to: str, k: int) -> list[tuple[dict, float, np.ndarray]]:
        """Returns up to k (pattern, cosine_similarity, pattern_embedding) tuples, best first."""
        bucket = self._buckets[applies_to]
        n = len(bucket["patterns"])
        if n == 0:
            return []
        k = min(k, n)

        scores, indices = bucket["faiss_index"].search(query_embedding.reshape(1, -1), k)
        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx == -1:
                continue
            results.append((bucket["patterns"][idx], float(score), bucket["embeddings"][idx]))
        return results


_index: Optional[PatternIndex] = None


def get_index() -> PatternIndex:
    """Returns the shared PatternIndex, building it (and loading the embedding model) on first use."""
    global _index
    if _index is None:
        _index = PatternIndex()
    return _index
