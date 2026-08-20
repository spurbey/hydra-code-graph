# System Specifications

## Overview

This document covers the complete operational specification of `hydra-code-graph`:
ingestion pipeline, incremental update, algorithm execution, vector sidecar lifecycle,
community detection, traversal semantics, and export.

All node labels, IDs, edge types, and property names in this document match exactly
what is defined in `02_HYDRADB_SCHEMA.md`. Any discrepancy between this doc and the
schema doc is an error — the schema doc is canonical.

---

## 1. Ingestion Pipeline

### Entry Point

```bash
hcg ingest /path/to/repo [--incremental] [--max-commits 500] [--mock-connectors]
```

### Pipeline Stages (Sequential)

```
Stage 1   FileWalker            Walk filesystem, detect languages, build file list
Stage 2   ASTParser             tree-sitter parse each file → list[ParsedFile]
Stage 3   CallResolver          Resolve raw call targets → list[ResolvedCall]
Stage 4   ConnectorFetch        GitHub first, then LocalGit (ordering is mandatory)
Stage 5   Embedder              Embed Function/Issue/Commit text → 384-dim vectors
                                Write to sidecar .npy files — NOT to HydraDB
                                Write only embed_text_hash (scalar) to HydraDB
Stage 6   HydraWriter.Phase1    Write all nodes to HydraDB (UNWIND MERGE, scalars only)
Stage 7   HydraWriter.Phase2    Write all edges to HydraDB (UNWIND MATCH MERGE with id)
Stage 8   CommunityDetection    Pull graph → Leiden → write community_id back
Stage 9   CrossEdgeCompute      Compute cross_community_edge_count in Python, write back
Stage 10  ManifestWriter        Write .hcg/manifest.json
```

**Critical ordering rules:**
- Stage 4 connector order: GitHub/Mock BEFORE LocalGit. LocalGit emits FIXES/REFERENCES
  edges to Issue nodes. If Issue nodes don't exist yet, the batch errors and writes nothing.
  GitHub creates Issue nodes first; LocalGit then emits edges only to issues that exist.
- Phase 1 (all nodes) strictly before Phase 2 (all edges). HydraDB requires both endpoint
  nodes to exist before an edge can be created.

### Stage 1 — FileWalker

- Walks the repo directory recursively
- Skips directories listed in `.gitignore` and `.hcgignore`
- Detects language by extension: `.py` → python, `.ts/.tsx/.js/.jsx` → typescript
- Returns list of `(file_path, language)` tuples
- Defaults: Python and TypeScript enabled.

### Stage 2 — ASTParser

Produces one `ParsedFile` per source file:

```python
@dataclass
class FunctionNode:
    id: str                          # {repo_id}:func:{qualified_name}
    qualified_name: str              # auth.service.AuthService.handle_reconnect
    name: str
    file_path: str                   # auth/service.py (repo-relative POSIX)
    start_line: int
    end_line: int
    signature: str
    is_async: bool
    is_test: bool                    # True if file_path matches test pattern
    docstring: str | None
    embed_text: str                  # signature + docstring — used for embedding
```

Test functions use `is_test=true` on the Function label. There is no separate TestFunction
label — HydraDB allows only one label per node (UNWIND vertex upsert: "requires exactly one
SET label", `opencypher.rs:1487-1488`; UNWIND MATCH CREATE endpoints: "require exactly one
label", `opencypher.rs:1923-1924`).

### Stage 3 — CallResolver

Resolves `raw_calls` into `ResolvedCall` objects.

**3-Tier Resolution:**
- **exact**: same-file call OR explicit import (`from x import y` then `y()`)
- **inferred**: globally unique function name across the entire repo
- **ambiguous**: multiple candidates or attribute call → dropped, logged to `.hcg/unresolved_calls.jsonl`

```python
@dataclass
class ResolvedCall:
    source_id: str
    target_id: str
    call_site_line: int
    confidence: str   # "exact" | "inferred"
```

### Stage 4 — ConnectorFetch

**Connector order is mandatory** — see critical ordering note above.

Connector registry (runs in this order):
1. `GitHubConnector` — if `GITHUB_TOKEN` set in env. Creates Issue and PR nodes.
2. `MockConnector` — if `--mock-connectors` flag set. Creates Issue and PR nodes.
3. `LocalGitConnector` — always runs. Creates Commit/Author nodes and CO_CHANGES pairs.
   Emits FIXES/REFERENCES edges only to issues already ingested in steps 1 or 2.

Jira and Linear connectors are out of scope for V1.

See `04_CONNECTORS.md` for full connector specifications.

### Stage 5 — Embedder

Embeds text to 384-dim vectors using `sentence-transformers/all-MiniLM-L6-v2`.

**HydraDB node properties are scalar-only — no arrays.** Vectors are stored in sidecar
files on disk, not in HydraDB.

| Node label | Text embedded | Sidecar file | HydraDB property |
|---|---|---|---|
| `Function` | `{signature}\n{docstring or ""}` | `.hcg/vectors/code.npy` | `embed_text_hash` (string) |
| `Issue` | `{title}\n{body[:500]}` | `.hcg/vectors/issue.npy` | `embed_text_hash` (string) |
| `Commit` | `{message}\n{body[:200] or ""}` | `.hcg/vectors/commit.npy` | `embed_text_hash` (string) |
| `File` | NOT embedded | — | — |
| `Class` | NOT embedded | — | — |
| `PullRequest` | NOT embedded | found via graph edges | — |

Each sidecar file is a `.npy` float32 matrix paired with a `.json` list of node IDs in
the same row order.

`embed_text_hash` is SHA256 of the text used for embedding. The ingestor skips re-embedding
if the hash matches the stored value — avoiding unnecessary model calls on incremental ingest.

Batch size: 64 texts per model call. Progress logged to stdout.

### Stage 6 — HydraWriter Phase 1 (Nodes)

All node types written in this order:

1. `File` nodes
2. `Module` nodes
3. `Class` nodes
4. `Function` nodes (`is_test=True` for test functions — same label as production functions)
5. `Author` nodes (from connectors)
6. `Commit` nodes (from connectors)
7. `Issue` nodes (from connectors)
8. `PullRequest` nodes (from connectors)

Each type is written as batched UNWIND MERGE (batch size: 100 nodes per HTTP request):

```cypher
UNWIND $rows AS row
MERGE (n {id: row.vertex})
SET n:Function, n.qualified_name = row.qualified_name,
    n.name = row.name, n.file_path = row.file_path,
    n.start_line = row.start_line, n.end_line = row.end_line,
    n.signature = row.signature, n.is_async = row.is_async,
    n.is_test = row.is_test, n.embed_text_hash = row.embed_text_hash
```

`row.vertex` is the integer node ID. Label and all properties go on one `SET` statement —
two separate `SET` statements are rejected by HydraDB (verified against live instance).
Note: `embed_text_hash` is a string scalar. No embedding array is written to HydraDB.

### Stage 7 — HydraWriter Phase 2 (Edges)

**Idempotency policy:** MERGE-with-id for all edge types. Every edge must carry a stable
`edge_id`. See `02_HYDRADB_SCHEMA.md §Edge ID Generation` for the ID formula.

Written in this order:

1. `CONTAINS` edges (File → Function, File → Class, Class → Function)
2. `CALLS` edges (Function → Function)
3. `IMPORTS` edges (File → Module)
4. `INHERITS` edges (Class → Class)
5. `TESTS` edges (test Function → production Function)
6. `AUTHORED` edges (Author → Commit)
7. `MODIFIES` edges (Commit → Function, Commit → File)
8. `CO_CHANGES` edges (Function → Function)
9. `FIXES` edges (Commit → Issue) — only for issues ingested in Stage 4
10. `REFERENCES` edges (Commit → Issue) — only for issues ingested in Stage 4
11. `CONTAINS` edges for PRs (PullRequest → Commit)
12. `CLOSES` edges (PullRequest → Issue)
13. `OPENED` edges (Author → Issue, Author → PullRequest)

Example edge write (all edges follow this same MERGE-with-id pattern):

```cypher
-- Edge with properties:
UNWIND $rows AS row
MATCH (a:Function {id: row.source_id}), (b:Function {id: row.target_id})
MERGE (a)-[r:CALLS {id: row.edge_id}]->(b)
SET r.confidence = row.confidence

-- Property-less edge:
UNWIND $rows AS row
MATCH (a:Commit {id: row.source_id}), (b:Function {id: row.target_id})
MERGE (a)-[r:MODIFIES {id: row.edge_id}]->(b)
```

### Stage 8 — Community Detection

After all nodes and edges are in HydraDB, runs Leiden on the graph pulled into Python memory.

**Algorithm (graphify v8 approach):**

```python
# 1. Pull File + Function + Module nodes from HydraDB
# (three separate queries — no label alternation in WHERE)
funcs_q   = "MATCH (n:Function) RETURN n.id AS id, n.file_path AS path"
files_q   = "MATCH (n:File) RETURN n.id AS id, n.file_path AS path"
modules_q = "MATCH (n:Module) RETURN n.id AS id, n.module_path AS path"

# 2. Pull CALLS + IMPORTS + CONTAINS edges (three separate queries — no alternation)
# CALLS:    Function → Function
# IMPORTS:  File → Module  (target is Module, not File — see 02_HYDRADB_SCHEMA.md)
# CONTAINS: File → Function (joins file and function layers into one connected graph,
#           mirroring graphify v8 build.py:137-187 — without CONTAINS, File nodes and
#           Function nodes are disconnected components and community labels become
#           meaningless: files collapse into trivial isolated communities)
calls_q    = "MATCH (a:Function)-[:CALLS]->(b:Function) RETURN a.id AS src, b.id AS tgt"
imports_q  = "MATCH (a:File)-[:IMPORTS]->(b:Module) RETURN a.id AS src, b.id AS tgt"
contains_q = "MATCH (a:File)-[:CONTAINS]->(b:Function) RETURN a.id AS src, b.id AS tgt"

# 3. Build undirected networkx graph
G = nx.Graph()
G.add_nodes_from(...)
G.add_edges_from(...)

# 4. Hub exclusion (optional, configurable)
#    Nodes above exclude_hubs_percentile degree are excluded from partitioning
#    and reattached afterwards by majority vote of neighbors

# 5. Run Leiden → Louvain fallback → directory fallback
partition = _partition(G, random_seed=42)

# 6. Split oversized communities (>25% of graph nodes, min 10)
#    Run second Leiden pass on the subgraph

# 7. Split low-cohesion communities (cohesion < 0.05, min 50 nodes)
#    Run second Leiden pass on the subgraph

# 8. Stable community IDs: sort by (-len(nodes), tuple(sorted(map(str, nodes))))
#    This is a total order — same grouping always produces same IDs across runs

# 9. Label each community after its highest-degree member (hub-name, no LLM)
#    Ties broken by node ID (ascending) for determinism

# 10. Write community_id, community_label back to HydraDB
#     TWO separate UNWIND batches — one for Function, one for File
#     (labeled endpoints required; mixing labels in one batch errors)
#     See Stage 9 for the exact Python + Cypher implementation.
```

Result: every `Function` and `File` node has `community_id` (int) and `community_label` (string).

### Stage 9 — Cross-Community Edge Count

Computed in Python from the networkx partition already in memory — no separate HydraDB query
needed (avoids IS NOT NULL which is unsupported in HydraDB WHERE clauses).

Cross-edge counts apply to **Function nodes only** (schema doc 02 lists
`cross_community_edge_count` and `bridges_to` only on the Function table).

Community write-back requires **separate batches per label** because UNWIND MATCH batches
require labeled endpoints and cannot mix labels. A File row passed to
`MATCH (n:Function {id: row.id})` will not match and errors the entire batch
(verified: HydraDB `bolt/tests.rs:931-955`).

```python
# partition dict is already available from Stage 8
# {node_id: community_id} — contains File, Function, Module node IDs
node_to_community = partition
function_ids = set(func_node_ids)    # tracked during Stage 8 node pull
file_ids = set(file_node_ids)        # tracked during Stage 8 node pull

# ── Cross-edge count: Function nodes only ─────────────────────────────────────
cross_counts: dict[str, int] = {}
bridges_to: dict[str, set[str]] = {}

for src, tgt in G.edges():
    if src not in function_ids:
        continue
    src_cid = node_to_community.get(src)
    tgt_cid = node_to_community.get(tgt)
    if src_cid is not None and tgt_cid is not None and src_cid != tgt_cid:
        cross_counts[src] = cross_counts.get(src, 0) + 1
        tgt_label = community_labels.get(tgt_cid, str(tgt_cid))
        bridges_to.setdefault(src, set()).add(tgt_label)

# ── Write-back batch 1: Function nodes ────────────────────────────────────────
func_rows = [
    {
        "id": node_id,
        "community_id": node_to_community[node_id],
        "community_label": community_labels.get(node_to_community[node_id], "unknown"),
        "cross_community_edge_count": cross_counts.get(node_id, 0),
        "bridges_to": ",".join(sorted(bridges_to.get(node_id, set())))
    }
    for node_id in function_ids
    if node_id in node_to_community
]
client.run_batch("""
    UNWIND $rows AS row
    MATCH (n:Function {id: row.id})
    SET n.community_id = row.community_id,
        n.community_label = row.community_label,
        n.cross_community_edge_count = row.cross_community_edge_count,
        n.bridges_to = row.bridges_to
""", rows=func_rows)

# ── Write-back batch 2: File nodes (community_id only — no cross-edge props) ──
file_rows = [
    {
        "id": node_id,
        "community_id": node_to_community[node_id],
        "community_label": community_labels.get(node_to_community[node_id], "unknown"),
    }
    for node_id in file_ids
    if node_id in node_to_community
]
client.run_batch("""
    UNWIND $rows AS row
    MATCH (n:File {id: row.id})
    SET n.community_id = row.community_id,
        n.community_label = row.community_label
""", rows=file_rows)

# Module nodes receive no community properties.
```

### Stage 10 — Manifest

`.hcg/manifest.json` is written after every successful ingest:

```json
{
  "repo_id": "dograh",
  "repo_path": "/path/to/dograh",
  "repo_hash": "sha256 of all source file hashes",
  "ingested_at": "2026-08-19T22:00:00Z",
  "index_version": "1",
  "counts": {
    "functions": 847,
    "files": 92,
    "classes": 34,
    "calls_exact": 1842,
    "calls_inferred": 499,
    "co_changes": 156,
    "issues": 87,
    "commits": 500
  },
  "unresolved_calls": 341,
  "connectors_used": ["github", "local_git"],
  "last_commit_fetched": "abc123",
  "last_issue_fetched_at": "2026-08-18T10:00:00Z",
  "community_algorithm": "leiden",
  "community_count": 12,
  "vector_sidecar_hash": "sha256 of code.npy + issue.npy + commit.npy"
}
```

---

## 2. Incremental Update

### Trigger Conditions

| Trigger | How |
|---|---|
| Manual | `hcg ingest /repo --incremental` |
| On MCP server start | If manifest is stale (repo_hash changed), auto-triggers incremental |

### Incremental Process

1. Load `.hcg/manifest.json`
2. Compute current `repo_hash`
3. If `repo_hash` unchanged: skip ingestion entirely
4. Identify changed files: `git diff --name-only {last_commit}..HEAD`
5. Re-parse only changed files (Stages 2-3 on subset)
6. For changed functions: delete their outgoing edges, re-create
7. For deleted functions: DETACH DELETE their nodes
8. Fetch connector deltas since last fetch
9. Write new/updated nodes and edges (Phases 1 + 2)
10. Re-run community detection
11. Re-run cross-edge computation (Python-side, from fresh partition)
12. Re-embed changed nodes only, update sidecar files
13. Update manifest

---

## 3. Algorithm Execution

### Community Detection (Leiden)

```bash
hcg analyze community   # re-run on demand
```

See Stage 8 above for the full algorithm including hub exclusion, oversized split,
cohesion split, stable IDs, and hub-name labels.

### CO_CHANGES (Historical Coupling)

```bash
hcg analyze cochange --max-commits 500
```

- Walks last N commits via `gitpython`
- For each commit: gets changed lines via `git diff {parent}..{commit} --unified=0`
- Maps changed line ranges to function `start_line..end_line` ranges
- **Only marks a function as changed if its lines appear in the diff** — not all functions
  in a touched file (whole-file attribution was the 489k bogus edges problem in graphdb)
- Accumulates `(func_a_id, func_b_id)` counts across commits
- Filters: `count >= 3` AND `jaccard >= 0.2`
- Writes `CO_CHANGES` edges with `count`, `jaccard`, `last_seen`, `edge_id`

### Betweenness Centrality (Optional)

```bash
hcg analyze betweenness
```

- Pulls CALLS graph from HydraDB
- Builds directed `networkx.DiGraph`
- Computes `nx.betweenness_centrality(G, normalized=True)`
- Writes `betweenness_percentile` (0.0–1.0) back to each Function node
- Used as one component of `risk_score` in `analyze_diff`

---

## 4. Vector Index

### Architecture

HydraDB node properties are scalar-only — vectors cannot be stored as HydraDB properties.
The vector layer uses sidecar files on disk as the persistent store.

```
.hcg/vectors/
  code.npy          float32 matrix, shape (N_functions, 384)
  code_ids.json     list of function IDs in row order
  issue.npy         float32 matrix, shape (N_issues, 384)
  issue_ids.json    list of issue IDs in row order
  commit.npy        float32 matrix, shape (N_commits, 384)
  commit_ids.json   list of commit IDs in row order
```

Written during Stage 5 (Embedder). Loaded at MCP server startup.
HydraDB holds only `embed_text_hash` per node — a string scalar used to detect
when re-embedding is needed on incremental ingest.

### Embedding Model

`sentence-transformers/all-MiniLM-L6-v2`
- Output: 384-dimensional float32 vectors
- ~80MB, downloads on first use, runs on CPU

### Loading at Startup

When `hcg serve` starts, sidecar files are loaded into RAM:

```python
def load_sidecar_indexes(sidecar_dir: Path) -> None:
    """Load .npy sidecar files into TurboVec/numpy indexes. ~1 second for Dograh scale."""
    import numpy as np, json

    for name, index in [("code", code_index), ("issue", issue_index), ("commit", commit_index)]:
        npy_path = sidecar_dir / f"{name}.npy"
        ids_path = sidecar_dir / f"{name}_ids.json"
        if not npy_path.exists() or not ids_path.exists():
            continue
        matrix = np.load(npy_path)                       # shape (N, 384)
        ids = json.loads(ids_path.read_text())            # list of node IDs
        for node_id, vec in zip(ids, matrix):
            index.insert(node_id, vec.tolist())
```

No HydraDB queries during startup for vectors. Fast and stateless.

### Update Triggers

| Event | Action |
|---|---|
| Full ingest completes | Rewrite all sidecar files, reload indexes |
| Incremental ingest | Append new vectors, suppress stale ones for changed nodes |
| MCP server startup | Load from sidecar files (never rebuild from HydraDB) |

### TurboVec / Numpy Fallback

Primary: TurboVec (4-bit quantized SIMD, ~0.5ms at 5000 vectors)

Fallback if `turbovec` not installed:

```python
import numpy as np

class NumpyIndex:
    def insert(self, node_id: str, vector: list[float]) -> None: ...
    def search(self, query_vec: list[float], k: int = 10) -> list[dict]:
        q = np.array(query_vec, dtype=np.float32)
        scores = self._matrix @ q          # brute-force cosine
        top_k = np.argsort(scores)[::-1][:k]
        return [{"id": self._ids[i], "score": float(scores[i])} for i in top_k]
```

At Dograh scale (~5k vectors), numpy brute-force is ~2ms — acceptable.

---

## 5. Traversal

### Principles

1. **HydraDB is the traversal engine** — Python never loads the full graph for queries
2. **Bounded depth** — all variable-length traversals use `*1..3` maximum
3. **Parallel queries** — multiple Cypher queries run concurrently per tool call
4. **Vector sidecar is the semantic entry point** — finds candidate node IDs, HydraDB traverses from them

### Standard Context Traversal

For `get_context(symbol)`, these queries run in parallel (asyncio.gather):

```cypher
-- Callers (direct)
MATCH (caller:Function)-[:CALLS]->(f:Function {id: $id})
RETURN caller.id AS id, caller.qualified_name AS qname, caller.file_path AS path
LIMIT 20

-- Callees (direct)
MATCH (f:Function {id: $id})-[:CALLS]->(callee:Function)
RETURN callee.id AS id, callee.qualified_name AS qname, callee.file_path AS path
LIMIT 20

-- Tests covering this function (is_test=true source, any Function target)
MATCH (t:Function)-[:TESTS]->(f:Function {id: $id})
WHERE t.is_test = true
RETURN t.id AS id, t.qualified_name AS qname, t.file_path AS path

-- Historical coupling
MATCH (f:Function {id: $id})-[c:CO_CHANGES]->(g:Function)
WHERE c.count >= 3 AND c.jaccard >= 0.2
RETURN g.id AS id, g.qualified_name AS qname, c.count AS cnt, c.jaccard AS j
ORDER BY j DESC
LIMIT 10

-- Community and risk metadata
MATCH (f:Function {id: $id})
RETURN f.community_id AS cid, f.community_label AS label,
       f.cross_community_edge_count AS cross_count, f.bridges_to AS bridges

-- Linked issues (via commits that modified this function)
MATCH (f:Function {id: $id})<-[:MODIFIES]-(c:Commit)
OPTIONAL MATCH (c)-[:FIXES]->(i:Issue)
RETURN c.sha AS sha, c.message AS msg, c.timestamp AS ts,
       i.external_id AS issue_id, i.title AS issue_title, i.state AS issue_state
ORDER BY ts
LIMIT 5
```

### Blast Radius Traversal

Uses HydraDB's native `algo.MSpaths`:

```cypher
CALL algo.MSpaths({
  sourceLabel: 'Function',
  sourceProperty: 'id',
  sourceValues: [$id],
  relTypes: ['CALLS'],
  relDirection: 'incoming',
  maxLen: 3,
  pathCount: 5,
  resultLimit: 100
})
YIELD path
RETURN path
```

**Important:** RETURN may only reference yielded columns (path, pathWeight, pathCost).
`RETURN count(*)` after YIELD path is rejected. Count results client-side in Python:
```python
rows = client.run(blast_radius_query, id=node_id)
dependent_count = len(rows)
```

### analyze_diff Traversal

Changed files → function IDs resolved in Python (not via WITH chain):

```python
# Step 1: resolve each changed file to function IDs in Python.
#         Feeds the output's changed_functions list (and risk analysis).
#         Steps 2-3 do NOT consume these IDs — they query per file_path below,
#         because HydraDB has no `IN` operator.
changed_func_ids = []
for file_path in changed_files:
    rows = await client.run_async(
        "MATCH (f:Function {file_path: $path}) RETURN f.id AS id, f.qualified_name AS qname",
        parameters={"path": file_path}
    )
    changed_func_ids.extend(row["id"] for row in rows)

# Step 2: find direct dependents NOT in changed files
# (HydraDB has no `IN` operator — one query per changed file keyed on file_path)
dependents = []
for path in changed_files:
    rows = await client.run_async(
        "MATCH (caller:Function)-[:CALLS]->(f:Function {file_path: $path}) "
        "RETURN DISTINCT caller.id AS id, caller.qualified_name AS qname, caller.file_path AS path",
        parameters={"path": path}
    )
    dependents.extend(r for r in rows if r["path"] not in changed_files)
dependents = list({d["id"]: d for d in dependents}.values())

# Step 3: find historically coupled functions NOT in changed files (per changed file)
coupled = []
for path in changed_files:
    rows = await client.run_async(
        "MATCH (f:Function {file_path: $path})-[c:CO_CHANGES]->(g:Function) "
        "RETURN g.id AS id, g.qualified_name AS qname, g.file_path AS path, c.count AS cnt, c.jaccard AS j "
        "ORDER BY j DESC LIMIT 20",
        parameters={"path": path}
    )
    coupled.extend(r for r in rows if r["path"] not in changed_files)
best = {}
for c in coupled:
    if c["id"] not in best or c["j"] > best[c["id"]]["j"]:
        best[c["id"]] = c
coupled = sorted(best.values(), key=lambda c: c["j"], reverse=True)[:20]
```

Note: `MATCH (f:Function {file_path: $path})` — use `file_path` property, not a
`CONTAINS` edge traversal. The `DEFINED_IN` relationship type does not exist in the schema.

---

## 6. Export

```bash
hcg export --format json --output graph.json
```

JSON export structure:
```json
{
  "meta": { "repo_id": "dograh", "exported_at": "..." },
  "nodes": [ {"id": "...", "labels": ["Function"], "properties": {...}} ],
  "edges": [ {"source": "...", "target": "...", "type": "CALLS", "properties": {...}} ]
}
```

Export is debug-only. It is never used as a serving source.
