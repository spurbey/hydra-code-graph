from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .embedder import DIMENSION


class VectorSidecar:
    def __init__(self, vector_dir: Path | str, dimension: int = DIMENSION) -> None:
        self.vector_dir = Path(vector_dir)
        self.dimension = dimension
        self.vectors_path = self.vector_dir / "code.npy"
        self.ids_path = self.vector_dir / "code_ids.json"

    def write(self, entity_keys: list[str], vectors: np.ndarray) -> None:
        vectors = np.asarray(vectors, dtype=np.float32)
        self._validate(entity_keys, vectors)
        self.vector_dir.mkdir(parents=True, exist_ok=True)
        vectors_tmp = self.vectors_path.with_suffix(".npy.tmp")
        ids_tmp = self.ids_path.with_suffix(".json.tmp")
        with vectors_tmp.open("wb") as handle:
            np.save(handle, vectors)
        ids_tmp.write_text(json.dumps(entity_keys), encoding="utf-8")
        vectors_tmp.replace(self.vectors_path)
        ids_tmp.replace(self.ids_path)

    def load(self) -> tuple[list[str], np.ndarray]:
        if not self.vectors_path.exists() or not self.ids_path.exists():
            raise FileNotFoundError("code vector sidecar is incomplete")
        entity_keys = json.loads(self.ids_path.read_text(encoding="utf-8"))
        vectors = np.load(self.vectors_path, allow_pickle=False)
        if not isinstance(entity_keys, list) or not all(isinstance(k, str) for k in entity_keys):
            raise ValueError("code_ids.json must contain a list of strings")
        vectors = np.asarray(vectors, dtype=np.float32)
        self._validate(entity_keys, vectors)
        return entity_keys, vectors

    def _validate(self, entity_keys: list[str], vectors: np.ndarray) -> None:
        if vectors.ndim != 2 or vectors.shape[1] != self.dimension:
            raise ValueError(
                f"vectors must have shape (n, {self.dimension}), got {vectors.shape}"
            )
        if len(entity_keys) != vectors.shape[0]:
            raise ValueError("vector count does not match entity key count")
