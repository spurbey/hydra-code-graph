from __future__ import annotations

import os
from pathlib import Path

import httpx
import numpy as np
from dotenv import dotenv_values


MODEL_NAME = "liquid/lfm-2.5-embedding-350m:free"
ENDPOINT = "https://openrouter.ai/api/v1/embeddings"
DIMENSION = 1024
MAX_TEXT_CHARS = 8000


def _api_keys(env_path: Path | str | None = None) -> list[str]:
    values = {}
    path = env_path or os.environ.get("HCG_EMBEDDING_ENV")
    if path:
        values.update({key: value for key, value in dotenv_values(path).items() if value})
    values.update(os.environ)

    names = ["OPENROUTER_API_KEY", "LLM_API_KEY", "llm_api_key"]
    for index in range(2, 6):
        names.extend((f"LLM_API_KEY{index}", f"llm_api_key{index}"))

    keys = []
    for name in names:
        value = values.get(name)
        if value and value not in keys:
            keys.append(value.strip())
    return keys


class CodeEmbedder:
    def __init__(
        self,
        model_name: str = MODEL_NAME,
        model=None,
        batch_size: int = 64,
        api_keys: list[str] | None = None,
        env_path: Path | str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.model_name = model_name
        self.batch_size = batch_size
        self._model = model
        self._keys = api_keys if api_keys is not None else _api_keys(env_path)
        self._key_index = 0
        self._client = client or httpx.Client(timeout=60)

    def prepare_text(self, text: str) -> str:
        return text[:MAX_TEXT_CHARS]

    def embed(self, texts: list[str]) -> np.ndarray:
        texts = [self.prepare_text(text) for text in texts]
        if not texts:
            return np.empty((0, DIMENSION), dtype=np.float32)
        if self._model is not None:
            return self._validate(self._model.encode(texts), len(texts))
        if not self._keys:
            raise RuntimeError(
                "No OpenRouter embedding key found. Set LLM_API_KEY or HCG_EMBEDDING_ENV."
            )

        batches = []
        for start in range(0, len(texts), self.batch_size):
            batches.append(self._embed_batch(texts[start : start + self.batch_size]))
        return self._validate(np.vstack(batches), len(texts))

    def _embed_batch(self, texts: list[str]) -> np.ndarray:
        attempts = 0
        while attempts < len(self._keys):
            response = self._client.post(
                ENDPOINT,
                headers={"Authorization": f"Bearer {self._keys[self._key_index]}"},
                json={"model": self.model_name, "input": texts},
            )
            if response.status_code != 429:
                response.raise_for_status()
                rows = sorted(response.json()["data"], key=lambda row: row["index"])
                return np.asarray([row["embedding"] for row in rows], dtype=np.float32)
            self._key_index = (self._key_index + 1) % len(self._keys)
            attempts += 1
        raise RuntimeError("All OpenRouter embedding keys are rate limited")

    @staticmethod
    def _validate(vectors, count: int) -> np.ndarray:
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.shape != (count, DIMENSION):
            raise ValueError(
                f"expected embeddings with shape ({count}, {DIMENSION}), got {vectors.shape}"
            )
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if np.any(norms == 0):
            raise ValueError("embedding provider returned a zero vector")
        return vectors / norms
