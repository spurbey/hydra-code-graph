# Code-Level Architecture

## Package Structure

```
hydra-code-graph/
├── README.md
├── pyproject.toml
├── docker-compose.yml
├── .mcp.json
├── .hcgignore
│
├── docs/
│   ├── 01_HIGH_LEVEL_ARCHITECTURE.md
│   ├── 02_HYDRADB_SCHEMA.md
│   ├── 03_SYSTEM_SPECS.md
│   ├── 04_CONNECTORS.md
│   ├── 05_MCP_TOOLS.md
│   └── 06_CODE_ARCHITECTURE.md
│
├── src/
│   └── hcg/
│       ├── __init__.py
│       │
│       ├── graph/
│       │   ├── __init__.py
│       │   ├── client.py       ← HydraClient: HTTP connection to HydraDB
│       │   ├── schema.py       ← Node/edge constants, ID generation, edge_id generation
│       │   ├── writer.py       ← HydraWriter: batched UNWIND MERGE writes
│       │   └── queries.py      ← GraphQueries: all read query methods
│       │
│       ├── ingestion/
│       │   ├── __init__.py
│       │   ├── pipeline.py     ← IngestionPipeline orchestrator
│       │   ├── walker.py       ← FileWalker
│       │   ├── parser.py       ← ASTParser (language-agnostic)
│       │   ├── resolver.py     ← CallResolver (3-tier confidence)
│       │   └── manifest.py     ← IndexManifest read/write
│       │
│       ├── languages/
│       │   ├── __init__.py
│       │   ├── python.py       ← Python tree-sitter queries
│       │   └── typescript.py   ← TypeScript/JS tree-sitter queries
│       │
│       ├── connectors/
│       │   ├── __init__.py     ← connector registry, SourceRecord, EdgeSpec
│       │   ├── base.py         ← ConnectorBase ABC
│       │   ├── github.py       ← GitHubConnector
│       │   ├── local_git.py    ← LocalGitConnector (runs after GitHub/Mock)
│       │   └── mock.py         ← MockConnector (demo/testing)
│       │
│       ├── vectors/
│       │   ├── __init__.py
│       │   ├── embedder.py     ← Embedder: sentence-transformers wrapper
│       │   ├── sidecar.py      ← SidecarStore: read/write .npy + ids.json files
│       │   ├── index.py        ← VectorIndex: TurboVec + numpy fallback
│       │   └── registry.py     ← code_index, issue_index, commit_index singletons
│       │                         load_sidecar_indexes() called at MCP startup
│       │
│       ├── analysis/
│       │   ├── __init__.py
│       │   ├── community.py    ← CommunityDetector: Leiden/Louvain/directory
│       │   ├── cochange.py     ← CoChangeAnalyzer: git history coupling
│       │   └── betweenness.py  ← BetweennessAnalyzer: optional centrality
│       │
│       ├── mcp/
│       │   ├── __init__.py
│       │   ├── server.py       ← MCPServer: stdio transport, tool registration
│       │   ├── context.py      ← RequestContext: shared state per server session
│       │   └── tools/
│       │       ├── __init__.py
│       │       ├── search_codebase.py
│       │       ├── get_context.py
│       │       ├── get_blast_radius.py
│       │       ├── analyze_diff.py
│       │       └── get_history.py
│       │
│       └── cli/
│           ├── __init__.py
│           ├── main.py         ← Click group
│           ├── ingest.py       ← `hcg ingest`
│           ├── serve.py        ← `hcg serve`
│           ├── query.py        ← `hcg query` (debug)
│           ├── analyze.py      ← `hcg analyze {community,cochange,betweenness}`
│           └── export.py       ← `hcg export`
│
├── tests/
│   ├── unit/
│   │   ├── test_parser.py
│   │   ├── test_resolver.py
│   │   ├── test_writer.py
│   │   ├── test_community.py
│   │   ├── test_cochange.py
│   │   └── test_connectors.py
│   └── integration/
│       └── test_pipeline.py
│
└── fixtures/
    └── dograh_sample/
        ├── auth/service.py
        ├── auth/validators.py
        ├── tests/test_auth.py
        └── mock_connector_data.json
```

---

## Module: `graph/`

### `graph/client.py` — HydraClient

```python
class HydraClient:
    """
    HTTP client for HydraDB.

    Verified route (client/http.rs:196):
      POST /v1/graphs/{graph_id}/query
    Note: {graph_id} is the graph ID in the URL path, NOT the namespace.
    Namespace is a separate header: X-Graph-Namespace: {namespace}.
    In default local config both are "default", so the URL is:
      POST http://localhost:7474/v1/graphs/default/query

    Port note: 7474 is the Docker dev path (docker-compose maps 7474:8443).
    For a non-Docker `cargo run` of HydraDB, its own docs bind the HTTP server
    on 127.0.0.1:18443 (GRAPH_HTTP_ADDR) — override HYDRADB_URL for that path.

    Request body:
      {"cell_id": "cell-0", "query": "...", "parameters": {...}}

    Response shape (verified: client/http.rs:304-323):
      {"columns": [...], "rows": [[value, ...], ...], "read_epoch": ...}
    Each cell value is a typed-tagged enum — NOT a raw JSON scalar:
      {"type": "string", "value": "auth.service.AuthService.handle_reconnect"}
      {"type": "integer", "value": 42}
      {"type": "vertex_id", "value": 7}  ← numeric node id
      {"type": "null"}
    The run() / run_async() methods MUST unwrap these typed values
    into Python scalars before returning. vertex_id → int.
    """

    def __init__(
        self,
        base_url: str = "http://localhost:7474",
        auth_token: str = "local-development-token-32-bytes",
        graph_id: str = "default",      # used in URL path
        namespace: str = "default",     # sent as X-Graph-Namespace header
        cell_id: str = "cell-0",
        timeout: float = 30.0
    ): ...

    def run(self, query: str, **params) -> list[dict]:
        """Execute Cypher query synchronously. Unwraps typed-tagged values."""
        ...
    async def run_async(self, query: str, **params) -> list[dict]: ...
    def run_batch(self, query: str, rows: list[dict]) -> None:
        """Execute UNWIND batch write. query must use $rows parameter."""
        ...
    def health_check(self) -> bool: ...
```

### `graph/schema.py` — Constants and ID generation

```python
# Node labels
LABEL_FUNCTION = "Function"
LABEL_FILE     = "File"
LABEL_CLASS    = "Class"
LABEL_MODULE   = "Module"
LABEL_COMMIT   = "Commit"
LABEL_ISSUE    = "Issue"
LABEL_PR       = "PullRequest"
LABEL_AUTHOR   = "Author"
# Note: no LABEL_TEST — test functions use LABEL_FUNCTION with is_test=True

# Edge relationship types
REL_CONTAINS   = "CONTAINS"
REL_CALLS      = "CALLS"
REL_IMPORTS    = "IMPORTS"
REL_INHERITS   = "INHERITS"
REL_TESTS      = "TESTS"      # (test Function)-[:TESTS]->(production Function)
REL_AUTHORED   = "AUTHORED"
REL_MODIFIES   = "MODIFIES"
REL_CO_CHANGES = "CO_CHANGES"
REL_FIXES      = "FIXES"
REL_REFERENCES = "REFERENCES"
REL_CLOSES     = "CLOSES"
REL_OPENED     = "OPENED"

CONFIDENCE_EXACT    = "exact"
CONFIDENCE_INFERRED = "inferred"

def make_id(repo_id: str, node_type: str, natural_key: str) -> str:
    return f"{repo_id}:{node_type}:{natural_key}"

def make_function_id(repo_id: str, qualified_name: str) -> str: ...
def make_file_id(repo_id: str, file_path: str) -> str: ...
def make_commit_id(repo_id: str, sha: str) -> str: ...
def make_issue_id(repo_id: str, source: str, external_id: str) -> str: ...
def make_author_id(repo_id: str, email: str) -> str: ...

def make_edge_id(source_id: str, rel_type: str, target_id: str) -> str:
    """Generate a stable edge id for MERGE idempotency."""
    return f"{source_id}:{rel_type}:{target_id}"
```

### `graph/writer.py` — HydraWriter

```python
class HydraWriter:
    """
    Batched UNWIND writer for HydraDB.
    
    All edge writes use MERGE with a stable edge_id.
    Phase 1 (all node writes) must complete before Phase 2 (any edge writes).
    No embedding arrays are written to HydraDB — vectors go to sidecar files.
    """

    BATCH_SIZE = 100

    # ── Phase 1: Node writes ──────────────────────────────────────────────────
    def write_functions(self, nodes: list[FunctionNode]) -> None: ...
    def write_files(self, nodes: list[FileNode]) -> None: ...
    def write_classes(self, nodes: list[ClassNode]) -> None: ...
    def write_modules(self, nodes: list[ModuleNode]) -> None: ...
    def write_connector_nodes(self, records: list[SourceRecord]) -> None:
        """Write Commit, Issue, PullRequest, Author nodes."""
        ...

    # ── Phase 2: Edge writes (all use MERGE {id: row.edge_id}) ───────────────
    def write_calls(self, calls: list[ResolvedCall]) -> None: ...
    def write_contains(self, pairs: list[tuple[str, str]]) -> None: ...
    def write_imports(self, imports: list[ImportEdge]) -> None: ...
    def write_inherits(self, pairs: list[tuple[str, str]]) -> None: ...
    def write_tests(self, pairs: list[tuple[str, str]]) -> None:
        """(test_func_id, production_func_id) pairs — TESTS edge direction."""
        ...
    def write_co_changes(self, pairs: list[CoChangePair]) -> None: ...
    def write_connector_edges(self, edges: list[EdgeSpec]) -> None: ...

    # ── Analysis write-back (scalar properties only) ─────────────────────────
    def write_community_ids(self, assignments: list[dict]) -> None:
        """Write community_id, community_label, cross_community_edge_count, bridges_to."""
        ...
    def write_betweenness(self, scores: list[tuple[str, float]]) -> None:
        """Write betweenness_percentile to Function nodes."""
        ...
    def write_embed_text_hashes(self, hashes: list[tuple[str, str]]) -> None:
        """Write embed_text_hash (string scalar) — NOT vectors."""
        ...
```

### `graph/queries.py` — GraphQueries

```python
class GraphQueries:
    def __init__(self, client: HydraClient): ...

    async def resolve_symbol(self, symbol: str) -> dict | None: ...
    async def get_callers(self, node_id: str, depth: int = 1) -> list[dict]: ...
    async def get_callees(self, node_id: str, depth: int = 1) -> list[dict]: ...
    async def get_tests(self, node_id: str) -> list[dict]:
        """MATCH (t:Function)-[:TESTS]->(f) WHERE t.is_test = true"""
        ...
    async def get_co_changes(self, node_id: str, min_jaccard: float = 0.2) -> list[dict]: ...
    async def get_community(self, node_id: str) -> dict | None: ...
    async def get_history(self, node_id: str, limit: int = 10) -> dict: ...
    async def get_blast_radius(self, node_id: str, max_depth: int = 3) -> dict:
        """Uses algo.MSpaths with relDirection:'incoming'. Counts paths client-side."""
        ...
    async def get_diff_impact(self, changed_func_ids: list[str], changed_files: list[str]) -> dict:
        """All ID resolution done in Python — no WITH chains."""
        ...
    async def get_functions_in_file(self, file_path: str) -> list[dict]:
        """MATCH (f:Function {file_path: $path}) — file_path is a direct property."""
        ...
    async def get_open_issues(self, node_id: str) -> list[dict]: ...
```

---

## Module: `ingestion/`

### `ingestion/pipeline.py` — IngestionPipeline

```python
class IngestionPipeline:
    def __init__(
        self,
        repo_path: str,
        client: HydraClient,
        repo_id: str | None = None,
        languages: list[str] | None = None,
        max_commits: int = 500,
        mock_connectors: bool = False
    ): ...

    def run(self, incremental: bool = False) -> IngestionResult:
        """
        Stage order:
        1. FileWalker
        2. ASTParser
        3. CallResolver
        4. ConnectorFetch (GitHub/Mock FIRST, then LocalGit)
        5. Embedder → writes sidecar .npy files, writes embed_text_hash to HydraDB
        6. HydraWriter.Phase1 (all nodes)
        7. HydraWriter.Phase2 (all edges, MERGE with edge_id)
        8. CommunityDetector
        9. CrossEdgeCompute (Python-side from partition dict)
        10. ManifestWriter
        """
        ...

@dataclass
class IngestionResult:
    repo_id: str
    duration_seconds: float
    function_count: int
    file_count: int
    call_count_exact: int
    call_count_inferred: int
    unresolved_count: int
    co_change_count: int
    community_count: int
    connector_names: list[str]
    errors: list[str]
```

### `ingestion/parser.py` — ASTParser

```python
@dataclass(frozen=True)
class FunctionNode:
    id: str
    qualified_name: str
    name: str
    file_path: str
    start_line: int
    end_line: int
    signature: str
    is_async: bool
    is_test: bool           # True if file matches test pattern
    docstring: str | None
    embed_text: str         # signature + docstring — for embedding

# No TestFunctionNode — test functions use FunctionNode with is_test=True
```

---

## Module: `vectors/`

### `vectors/sidecar.py` — SidecarStore

```python
class SidecarStore:
    """
    Manages .npy + _ids.json sidecar files for vector storage.
    HydraDB cannot store float arrays — this is the persistent vector store.
    """

    def __init__(self, sidecar_dir: Path): ...

    def write(self, name: str, ids: list[str], matrix: np.ndarray) -> None:
        """Write {name}.npy and {name}_ids.json to sidecar_dir."""
        ...

    def read(self, name: str) -> tuple[list[str], np.ndarray] | None:
        """Read (ids, matrix) from sidecar_dir. Returns None if files missing."""
        ...

    def exists(self, name: str) -> bool: ...
```

### `vectors/registry.py` — Index singletons

```python
# Module-level singletons
code_index   = VectorIndex("code",   dim=384)
issue_index  = VectorIndex("issue",  dim=384)
commit_index = VectorIndex("commit", dim=384)

def load_sidecar_indexes(sidecar_dir: Path) -> None:
    """
    Called once at MCP server startup. Loads .npy sidecar files into RAM.
    Never reads from HydraDB for vectors.
    Target: < 1 second for Dograh scale.
    """
    store = SidecarStore(sidecar_dir)
    for name, index in [("code", code_index), ("issue", issue_index), ("commit", commit_index)]:
        result = store.read(name)
        if result:
            ids, matrix = result
            for node_id, vec in zip(ids, matrix):
                index.insert(node_id, vec.tolist())
```

---

## Module: `analysis/`

### `analysis/community.py` — CommunityDetector

```python
@dataclass
class CommunityResult:
    partition: dict[str, int]    # node_id → community_id
    labels: dict[int, str]       # community_id → hub-name label
    algorithm: str               # "leiden" | "louvain" | "directory"
    community_count: int
    cross_edges: dict[str, int]  # node_id → cross_community_edge_count
    bridges_to: dict[str, str]   # node_id → comma-separated labels

class CommunityDetector:
    """
    Pulls File + Function + Module nodes + CALLS + IMPORTS + CONTAINS edges.
    Runs Leiden on the mixed graph (graphify v8 approach).
    Hub exclusion → oversized split → cohesion split → stable IDs → hub-name labels.
    Writes community_id, community_label back to HydraDB as scalar properties.
    Cross-edge counts computed in Python from partition dict — no IS NOT NULL queries.
    """

    def __init__(self, client: HydraClient): ...
    def run(self) -> CommunityResult: ...
    def _pull_graph(self) -> nx.Graph: ...
    def _partition(self, G: nx.Graph) -> tuple[dict, str]: ...
    def _split_oversized(self, G: nx.Graph, partition: dict) -> dict: ...
    def _split_low_cohesion(self, G: nx.Graph, partition: dict) -> dict: ...
    def _stable_ids(self, communities: list[list[str]]) -> dict[int, list[str]]:
        """Sort key: (-len(nodes), tuple(sorted(map(str, nodes)))) — total order."""
        ...
    def _hub_name_labels(self, G: nx.Graph, communities: dict) -> dict[int, str]:
        """Name each community after its highest-degree member. No LLM."""
        ...
    def _compute_cross_edges(self, G: nx.Graph, partition: dict) -> tuple[dict, dict]:
        """Compute cross_counts and bridges_to in Python — no IS NOT NULL in HydraDB."""
        ...
    def _write_back(self, result: CommunityResult) -> None: ...
```

---

## Module: `mcp/`

### `mcp/server.py` — MCPServer

```python
class MCPServer:
    """
    MCP stdio server. Registers all 5 tools.
    Loads sidecar vector files at startup before accepting connections.
    Uses FastMCP from the official `mcp` package
    (mcp.server.fastmcp.FastMCP) — no separate dependency; pyproject already
    has mcp>=1.0. Tools are declared with @mcp.tool() and type-hint schemas
    (same style as dograh). Tool handlers live in mcp/tools/*.py.
    """

    def start(self) -> None:
        """
        1. load_sidecar_indexes(sidecar_dir)  ← from .hcg/vectors/
        2. Initialize RequestContext
        3. Register 5 MCP tools
        4. Start stdio transport loop
        """
        ...
```

---

## Inter-Module Communication

```
CLI (cli/)
    │ calls
    ▼
IngestionPipeline (ingestion/pipeline.py)
    │ uses
    ├──► ASTParser (ingestion/parser.py)
    ├──► CallResolver (ingestion/resolver.py)
    ├──► ConnectorRegistry (connectors/__init__.py)
    │        └──► GitHubConnector / MockConnector (first)
    │        └──► LocalGitConnector (second — after Issues exist)
    ├──► Embedder (vectors/embedder.py)
    │        └──► SidecarStore (vectors/sidecar.py)  ← writes .npy files
    │        └──► HydraWriter.write_embed_text_hashes() ← scalar only
    ├──► HydraWriter (graph/writer.py)
    │        └──► HydraClient (graph/client.py)
    ├──► CommunityDetector (analysis/community.py)
    │        └──► HydraClient
    └──► IndexManifest (ingestion/manifest.py)

MCPServer (mcp/server.py)
    │ at startup
    ├──► load_sidecar_indexes (vectors/registry.py)  ← loads .npy from disk
    │                                                   NO HydraDB reads for vectors
    │ creates
    └──► RequestContext (mcp/context.py)
              ├──► GraphQueries (graph/queries.py) → HydraClient
              ├──► VectorIndex singletons (vectors/registry.py)
              └──► tool handlers (mcp/tools/*.py)
```

---

## Docker Compose

```yaml
version: "3.9"
services:
  hydradb:
    image: ghcr.io/hydra-db/hydradb:latest
    ports:
      - "7474:8443"   # HTTP API (matches HYDRADB_URL default)
      - "7687:7687"   # Bolt
      - "9090:9090"   # admin/health
    volumes:
      - hydradb-data:/data
    environment:
      CLOUD_PROVIDER: local
      LOCAL_PATH: /data/store
      GRAPH_NAMESPACE: default
      GRAPH_ID: default
      GRAPH_CELL_ID: cell-0
      GRAPH_CELLS: cell-0
      GRAPH_NODE_ID: node-0
      GRAPH_BOLT_NODE_ADDRESSES: node-0=127.0.0.1:7687
      GRAPH_ADVERTISED_BOLT_ADDR: 127.0.0.1:7687
      GRAPH_DATA_CACHE_DIR: /data/cache
      GRAPH_AUTH_TOKEN_FILE: /data/auth-token
      GRAPH_ALLOW_PLAINTEXT: "true"
      RUST_MIN_STACK: "33554432"
    healthcheck:
      # Use wget or python — curl may not be in the image
      test: ["CMD", "python3", "-c",
             "import urllib.request; urllib.request.urlopen('http://localhost:9090/readyz')"]
      interval: 5s
      retries: 10
    entrypoint:
      - /bin/sh
      - -c
      - |
        echo 'local-development-token-32-bytes' > /data/auth-token
        mkdir -p /data/store /data/cache
        exec graph-node

volumes:
  hydradb-data:
```

Note: healthcheck uses Python not curl — curl may not be present in the HydraDB image.
The auth token in the container must match `HYDRADB_TOKEN` in the client config
(`local-development-token-32-bytes` is the default in both).

---

## pyproject.toml

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "hydra-code-graph"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "httpx>=0.27",
    "httpx[asyncio]>=0.27",
    "click>=8.1",
    "gitpython>=3.1",
    "tree-sitter>=0.21",
    "tree-sitter-python>=0.21",
    "tree-sitter-javascript>=0.21",
    "sentence-transformers>=3.0",
    "networkx>=3.3",
    "numpy>=1.26",
    "mcp>=1.0",
    "graspologic>=3.4",
    "turbovec>=0.8.0",
    "anyio>=4.0",
    "python-dotenv>=1.0",
]

[project.optional-dependencies]
connectors = [
    "PyGithub>=2.0",
]

[project.scripts]
hcg = "hcg.cli.main:cli"

[tool.hatch.build.targets.wheel]
packages = ["src/hcg"]
```
