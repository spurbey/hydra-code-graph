from __future__ import annotations

import numpy as np


MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
DIMENSION = 384


class CodeEmbedder:
    def __init__(
        self,
        model_name: str = MODEL_NAME,
        model=None,
        batch_size: int = 64,
    ) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self._model = model

    @property
    def model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, DIMENSION), dtype=np.float32)
        vectors = self.model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.shape != (len(texts), DIMENSION):
            raise ValueError(
                f"expected embeddings with shape ({len(texts)}, {DIMENSION}), got {vectors.shape}"
            )
        norms = np.linalg.norm(vectors, axis=1)
        if not np.allclose(norms, 1.0, atol=1e-4):
            raise ValueError("embedding model returned non-normalized vectors")
        return vectors
