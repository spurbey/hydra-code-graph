# Hydra Code Graph

Code search, call graphs, and Git history for Python repositories, served over MCP.

Hydra Code Graph indexes a local repository so a coding agent can look up a function, follow its callers and callees, and inspect the commits that changed it. Semantic search provides an entry point when the agent has a description of the code but no symbol name.

It is a local developer-tool prototype. Python ingestion, graph queries, function embeddings, community detection, and Git-backed function diffs are implemented. Some relationships and update behavior still need work; see [Limitations](#limitations).

## How it works

```mermaid
flowchart LR
    Source[Python source] --> Parser[Tree-sitter parser]
    Parser --> Resolver[Call resolution]
    Resolver --> Graph[(HydraDB)]
    Git[Local Git history] --> History[Changed functions and co-changes]
    History --> Graph
    Parser --> Embedder[MiniLM embeddings]
    Embedder --> Vectors[Local vector index]
    Graph --> MCP[MCP tools]
    Vectors --> MCP
```

HydraDB holds functions, files, commits, authors, and their relationships. Nodes have a repository-scoped `entity_key`, such as `my-repo:func:auth.service.validate_session`, with a deterministic 63-bit hash used as the database ID.

Function signatures, docstrings, and bodies are embedded with `all-MiniLM-L6-v2`. The 384-dimensional vectors live under the indexed repository's `.hcg/vectors/` directory. Search uses TurboVec when available, with a NumPy fallback. The entity keys connect search results to graph nodes.

Leiden community detection runs separately over the call graph and writes assignments back to HydraDB. Git co-change analysis records functions that repeatedly change in the same commits; this is historical coupling, not proof of a dependency.

## Run locally

You need Python 3.11 or newer, Git, and a Docker engine with Compose.

```sh
git clone https://github.com/spurbey/hydra-code-graph.git
cd hydra-code-graph
python -m venv .venv
```

Activate the environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

On Linux or macOS, use `source .venv/bin/activate`.

Install the package. The parser uses the Tree-sitter 0.21 API, so pin the bindings it expects:

```sh
python -m pip install -e . "tree-sitter==0.21.3" "tree-sitter-python==0.21.0"
```

Start HydraDB and check its HTTP endpoint:

```sh
docker compose up -d hydradb
python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:7474/healthz').status)"
```

The bundled Compose healthcheck has a known missing-`python3` issue. If Docker reports `unhealthy`, use the HTTP probe above to check whether HydraDB is responding. The image is currently unpinned, and the Compose setup uses a fixed development token.

Index this repository and compute its communities:

```sh
hcg ingest . --repo-id hydra-code-graph --max-commits 100
hcg analyze community . --repo-id hydra-code-graph
```

For another checkout, replace `.` with its path and choose a matching `--repo-id`. In Git repositories, ingestion reads tracked files through `git ls-files` and applies `.hcgignore`; untracked source files are not included.

The first embedding call downloads the model. Ingestion writes local vector files and a manifest under `.hcg/`, which is ignored by Git.

## Connect an MCP client

The server uses stdio:

```sh
python -m hcg.mcp.server
```

Configure your client to launch it with the Python interpreter from the environment where you installed the package. For example, on Windows:

```json
{
  "mcpServers": {
    "hydra-code-graph": {
      "command": "C:\\path\\to\\hydra-code-graph\\.venv\\Scripts\\python.exe",
      "args": ["-m", "hcg.mcp.server"],
      "env": {
        "HYDRADB_URL": "http://localhost:7474",
        "HCG_REPO_PATH": "C:\\path\\to\\hydra-code-graph",
        "HCG_REPO_ID": "hydra-code-graph"
      }
    }
  }
}
```

On Linux or macOS, point `command` at the environment's `.venv/bin/python` and use the corresponding repository path.

`HCG_REPO_PATH` must point to the indexed checkout: search loads its vector files, and historical diffs read its Git objects. `HCG_REPO_ID` must match the ID used during ingestion. The checked-in [.mcp.json](.mcp.json) assumes the client starts in this repository.

## Tools

| Tool | Input | Returns |
| --- | --- | --- |
| `search_codebase` | A description or search phrase | Up to 10 matching functions, with entity keys, similarity scores, and available location metadata. |
| `get_context` | A function symbol | Callers, callees, community information, co-changes, and recent commits. The response also has a tests field; ingestion does not populate those relationships yet. |
| `get_blast_radius` | A function symbol | Incoming call paths, bounded to three hops and at most 100 results. |
| `analyze_diff` | Repository-relative file paths | Direct dependents and historically coupled functions outside the changed files. |
| `get_history` | A function symbol | Recent commits and linked open issues, when issue metadata is present. |
| `get_code_time_travel_diff` | A function symbol and commit SHA | The function-level diff introduced by that commit, compared with its first parent. |

Start with `search_codebase` when the symbol is unknown, then pass a returned `entity_key` to `get_context`. Use `get_blast_radius` to follow callers and `analyze_diff` for a list of changed files. Traversal results describe the indexed graph, with the call-resolution limits below.

## Limitations

- **Call resolution is heuristic.** Imports and unique names help resolve calls, but external imports and attribute calls can produce incorrect edges, including edges labelled `exact`. Dynamic dispatch is not fully resolved.
- **Some relationships are incomplete.** Test functions are identified, but ingestion does not emit `TESTS` edges. PR-to-commit linking also has a known ordering bug.
- **Ingestion currently handles Python.** The walker recognizes JavaScript and TypeScript extensions, but the pipeline skips them.
- **GitHub metadata comes from fixtures.** `--mock-connectors` reads `mock_connector_data.json` from the indexed repository. A live GitHub connector is not implemented.
- **Re-ingestion does not remove stale graph data.** Writes upsert nodes and edges; deleted symbols and removed calls are not reconciled.
- **Use one repository per demo database.** Some query paths are not repository-scoped, despite the node identifiers being scoped.

## Development

Source is under [src/hcg](src/hcg): `ingestion/` handles parsing and Git history, `graph/` handles persistence and queries, `vectors/` handles retrieval, and `analysis/` handles communities and co-changes. The CLI and MCP server are in `cli/` and `mcp/`.

Install the test tools and run the unit suite:

```sh
python -m pip install pytest pytest-asyncio
python -m pytest tests/unit -q
```

Run the full suite with HydraDB available:

```sh
python -m pytest -q
```

Tests run serially because integration fixtures share deterministic node IDs. Integration tests skip when HydraDB is unavailable; the live MCP context test also expects pre-populated graph data. There are currently failing unit tests around deletion-history behavior and mock PR references to missing commits.
