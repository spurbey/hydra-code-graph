from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

from .sidecar import VectorSidecar
from .embedder import DIMENSION

try:
    import turbovec
except ImportError:
    turbovec = None


def _vector_id(entity_key: str) -> int:
    value = int.from_bytes(
        hashlib.blake2b(entity_key.encode("utf-8"), digest_size=8).digest(),
        "little",
    )
    return value or 1


class CodeVectorIndex:
    def __init__(self, vector_dir: Path | str, dimension: int = DIMENSION) -> None:
        self.sidecar = VectorSidecar(vector_dir, dimension)
        self.index_path = self.sidecar.vector_dir / "code.turbovec"
        self._keys: list[str] = []
        self._vectors = np.empty((0, dimension), dtype=np.float32)
        self._index = None
        self._id_to_key: dict[int, str] = {}

    def build(self, entity_keys: list[str], vectors: np.ndarray) -> None:
        vectors = np.asarray(vectors, dtype=np.float32)
        self.sidecar.write(entity_keys, vectors)
        self._keys = list(entity_keys)
        self._vectors = vectors
        self._id_to_key = {_vector_id(key): key for key in self._keys}
        if len(self._id_to_key) != len(self._keys):
            raise ValueError("entity keys produced a duplicate vector id")
        self._index = None
        if turbovec is not None and len(self._keys) and vectors.shape[1] % 8 == 0:
            ids = np.asarray(list(self._id_to_key), dtype=np.uint64)
            self._index = turbovec.IdMapIndex(dim=vectors.shape[1], bit_width=4)
            self._index.add_with_ids(vectors, ids)
            self._index.prepare()
            self.sidecar.vector_dir.mkdir(parents=True, exist_ok=True)
            self._index.write(str(self.index_path))

    def load(self) -> None:
        self._keys, self._vectors = self.sidecar.load()
        self._id_to_key = {_vector_id(key): key for key in self._keys}
        if len(self._id_to_key) != len(self._keys):
            raise ValueError("entity keys produced a duplicate vector id")
        if (
            turbovec is not None
            and self.index_path.exists()
            and self._keys
            and self._vectors.shape[1] % 8 == 0
        ):
            self._index = turbovec.IdMapIndex.load(str(self.index_path))
        else:
            self._index = None

    def search(self, query: np.ndarray, k: int = 10) -> list[dict[str, float | str]]:
        query = np.asarray(query, dtype=np.float32)
        if query.shape != (self._vectors.shape[1],):
            raise ValueError(f"query vector must have shape ({self._vectors.shape[1]},)")
        if not len(self._keys):
            return []
        k = min(k, len(self._keys))
        norm = np.linalg.norm(query)
        if norm:
            query = query / norm
        if self._index is not None:
            scores, ids = self._index.search(query.reshape(1, -1), k)
            return [
                {"entity_key": self._id_to_key[int(item_id)], "score": float(score)}
                for score, item_id in zip(scores[0], ids[0])
                if int(item_id) in self._id_to_key
            ]
        scores = self._vectors @ query
        order = np.argsort(-scores)[:k]
        return [
            {"entity_key": self._keys[int(i)], "score": float(scores[i])}
            for i in order
        ]
