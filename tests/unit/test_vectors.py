import numpy as np
import pytest

from hcg.vectors.embedder import CodeEmbedder
from hcg.vectors.index import CodeVectorIndex
from hcg.vectors.sidecar import VectorSidecar
from hcg.ingestion.pipeline import IngestionPipeline, _hash_text


class FakeModel:
    def encode(self, texts, **kwargs):
        rows = []
        for text in texts:
            row = np.zeros(384, dtype=np.float32)
            row[0 if "first" in text else 1] = 1.0
            rows.append(row)
        return np.asarray(rows)


class FakeEmbedder:
    def __init__(self):
        self.texts = []

    def embed(self, texts):
        self.texts = list(texts)
        rows = np.zeros((len(texts), 384), dtype=np.float32)
        for index, text in enumerate(texts):
            rows[index, index % 384] = 1.0
        return rows


class FakeClient:
    def __init__(self, *_args, **_kwargs):
        self.batches = []

    def run_batch(self, query, rows):
        self.batches.append((query, rows))


def test_ingestion_writes_code_sidecar_and_exact_hash(tmp_path, monkeypatch):
    (tmp_path / "sample.py").write_text(
        "def greet(name):\n    return 'hello ' + name\n",
        encoding="utf-8",
    )
    client = FakeClient()
    monkeypatch.setattr("hcg.ingestion.pipeline.HydraClient", lambda *_args: client)

    embedder = FakeEmbedder()
    pipeline = IngestionPipeline(tmp_path, "demo", embedder=embedder)
    pipeline.run()

    keys, vectors = VectorSidecar(tmp_path / ".hcg" / "vectors").load()
    assert keys == ["demo:func:sample.greet"]
    assert vectors.shape == (1, 384)
    function_rows = [
        row for query, rows in client.batches
        if "n:Function" in query
        for row in rows
    ]
    assert function_rows[0]["entity_key"] == keys[0]
    assert function_rows[0]["embed_text_hash"] == _hash_text(embedder.texts[0])


def test_embedder_batches_and_validates_output():
    vectors = CodeEmbedder(model=FakeModel()).embed(["first", "second"])
    assert vectors.shape == (2, 384)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)


def test_sidecar_round_trip_and_validation(tmp_path):
    sidecar = VectorSidecar(tmp_path, dimension=2)
    vectors = np.eye(2, dtype=np.float32)
    sidecar.write(["repo:func:a", "repo:func:b"], vectors)
    keys, loaded = sidecar.load()
    assert keys == ["repo:func:a", "repo:func:b"]
    assert np.array_equal(loaded, vectors)

    sidecar.ids_path.write_text('["only-one"]', encoding="utf-8")
    with pytest.raises(ValueError, match="count"):
        sidecar.load()


def test_vector_index_returns_entity_keys_in_similarity_order(tmp_path):
    index = CodeVectorIndex(tmp_path, dimension=2)
    index.build(["repo:func:a", "repo:func:b"], np.eye(2, dtype=np.float32))
    result = index.search(np.asarray([0.9, 0.1], dtype=np.float32), k=2)
    assert [item["entity_key"] for item in result] == ["repo:func:a", "repo:func:b"]
    assert result[0]["score"] > result[1]["score"]
