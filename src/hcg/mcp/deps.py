from pathlib import Path

from hcg.graph.client import HydraClient
from hcg.graph.queries import GraphQueries
from hcg.vectors.embedder import CodeEmbedder
from hcg.vectors.index import CodeVectorIndex

_client = None
_queries = None
_embedder = None
_vector_index = None

def get_queries() -> GraphQueries:
    global _client, _queries
    if _queries is None:
        _client = HydraClient("http://localhost:7474")
        _queries = GraphQueries(_client)
    return _queries

def get_vectors() -> tuple[CodeEmbedder, CodeVectorIndex]:
    global _embedder, _vector_index
    if _embedder is None:
        _embedder = CodeEmbedder()
    if _vector_index is None:
        _vector_index = CodeVectorIndex(Path(".hcg/vectors"), dimension=384)
        try:
            _vector_index.load()
        except FileNotFoundError:
            # For environments that haven't ingested vectors yet, gracefully ignore
            pass
    return _embedder, _vector_index
