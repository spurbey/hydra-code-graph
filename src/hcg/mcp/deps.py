import os
from pathlib import Path

from hcg.graph.client import HydraClient
from hcg.graph.queries import GraphQueries
from hcg.vectors.embedder import CodeEmbedder, DIMENSION
from hcg.vectors.index import CodeVectorIndex

_client = None
_queries = None
_embedder = None
_vector_index = None


def get_repo_path() -> Path:
    return Path(os.environ.get("HCG_REPO_PATH", ".")).resolve()


def get_repo_id() -> str:
    return os.environ.get("HCG_REPO_ID") or get_repo_path().name

def get_queries() -> GraphQueries:
    global _client, _queries
    if _queries is None:
        _client = HydraClient(os.environ.get("HYDRADB_URL", "http://localhost:7474"))
        _queries = GraphQueries(_client)
    return _queries

def get_vectors() -> tuple[CodeEmbedder, CodeVectorIndex]:
    global _embedder, _vector_index
    if _embedder is None:
        _embedder = CodeEmbedder()
    if _vector_index is None:
        _vector_index = CodeVectorIndex(get_repo_path() / ".hcg" / "vectors", dimension=DIMENSION)
        try:
            _vector_index.load()
        except FileNotFoundError:
            pass
    return _embedder, _vector_index
