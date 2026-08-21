import numpy as np
import pytest
import httpx

from hcg.vectors.embedder import CodeEmbedder, DIMENSION, MAX_TEXT_CHARS
from hcg.vectors.index import CodeVectorIndex
from hcg.vectors.sidecar import VectorSidecar
from hcg.ingestion.pipeline import IngestionPipeline, _hash_text


class FakeModel:
    def encode(self, texts, **kwargs):
        rows = []
        for text in texts:
            row = np.zeros(DIMENSION, dtype=np.float32)
            row[0 if "first" in text else 1] = 1.0
            rows.append(row)
        return np.asarray(rows)


class FakeEmbedder:
    def __init__(self):
        self.texts = []

    def embed(self, texts):
        self.texts = list(texts)
        rows = np.zeros((len(texts), DIMENSION), dtype=np.float32)
        for index, text in enumerate(texts):
            rows[index, index % DIMENSION] = 1.0
        return rows

    def prepare_text(self, text):
        return text[:MAX_TEXT_CHARS]


class FakeResponse:
    def __init__(self, status_code, data=None):
        self.status_code = status_code
        self._data = data

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("POST", "https://example.test")
            raise httpx.HTTPStatusError("error", request=request, response=self)

    def json(self):
        return self._data


class FakeHttpClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.auth = []

    def post(self, _url, headers, json):
        self.auth.append(headers["Authorization"])
        return self.responses.pop(0)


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
    assert vectors.shape == (1, DIMENSION)
    function_rows = [
        row for query, rows in client.batches
        if "n:Function" in query
        for row in rows
    ]
    assert function_rows[0]["entity_key"] == keys[0]
    assert function_rows[0]["embed_text_hash"] == _hash_text(embedder.texts[0])


def test_embedder_batches_and_validates_output():
    vectors = CodeEmbedder(model=FakeModel()).embed(["first", "second"])
    assert vectors.shape == (2, DIMENSION)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1.0)


def test_cloud_embedder_rotates_on_rate_limit_and_preserves_order():
    first = np.zeros(DIMENSION, dtype=np.float32)
    second = np.zeros(DIMENSION, dtype=np.float32)
    first[0] = 2.0
    second[1] = 3.0
    client = FakeHttpClient([
        FakeResponse(429),
        FakeResponse(200, {"data": [
            {"index": 1, "embedding": second.tolist()},
            {"index": 0, "embedding": first.tolist()},
        ]}),
    ])
    embedder = CodeEmbedder(api_keys=["one", "two"], client=client)

    vectors = embedder.embed(["first", "second"])

    assert client.auth == ["Bearer one", "Bearer two"]
    assert vectors[0, 0] == 1.0
    assert vectors[1, 1] == 1.0


def test_embedder_caps_text_before_encoding():
    embedder = CodeEmbedder(model=FakeModel())
    text = "x" * (MAX_TEXT_CHARS + 10)

    assert len(embedder.prepare_text(text)) == MAX_TEXT_CHARS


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
