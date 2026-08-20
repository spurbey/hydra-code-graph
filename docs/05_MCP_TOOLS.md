# MCP Tools Specification

## Overview

`hydra-code-graph` exposes five MCP tools over stdio transport.
The MCP server starts with `hcg serve` and connects via `.mcp.json` in the project root.

All tool inputs accept natural-language names and file paths.
Raw HydraDB node IDs are never required from the agent.

Every response includes a `_meta` envelope:
```json
{
  "_meta": {
    "repo_id": "dograh",
    "ingested_at": "2026-08-19T22:00:00Z",
    "community_algorithm": "leiden",
    "index_version": "1"
  }
}
```

---

## Tool 1: `search_codebase`

**When to use:** Natural-language description, unknown symbol name.

**MCP description for agent:**
```
Search the code graph by natural language. Returns functions, issues, and commits
semantically related to your query, with graph-derived context for each hit.
Use this when you don't know the exact function name.
```

### Input

```python
{
  "query": str,
  "search_in": list[str] = ["functions", "issues", "commits"],
  "k": int = 5
}
```

### Processing

1. Embed `query` → 384-dim vector
2. Search sidecar vector indexes loaded in RAM at startup:
   - `code_index` → top-k Function IDs
   - `issue_index` → top-k Issue IDs
   - `commit_index` → top-k Commit IDs
3. HydraDB enrichment queries for each hit
4. Assemble response

### Output

```json
{
  "query": "WebSocket reconnect session handling",
  "functions": [
    {
      "qualified_name": "auth.service.AuthService.handle_reconnect",
      "file_path": "auth/service.py",
      "signature": "async def handle_reconnect(self, session_id: str) -> bool",
      "similarity_score": 0.87,
      "callers_count": 3,
      "community_label": "auth",
      "open_issues_count": 1
    }
  ],
  "issues": [
    {
      "external_id": "GH-892",
      "title": "Users logged out randomly after WebSocket reconnect",
      "state": "closed",
      "similarity_score": 0.82,
      "linked_functions": ["auth.service.AuthService.handle_reconnect"]
    }
  ],
  "commits": [
    {
      "sha": "abc123",
      "message": "Fix session timeout in reconnect handler",
      "timestamp": "2026-07-15T14:30:00Z",
      "similarity_score": 0.78
    }
  ],
  "_meta": {...}
}
```

---

## Tool 2: `get_context`

**When to use:** Known symbol — need complete context before reading or editing.

**MCP description for agent:**
```
Get complete context for a function, class, or file. Returns callers, callees,
tests, historical co-changes, community membership, open issues, and recent
commit history. Use this before editing any symbol you haven't fully read.
Pass qualified name (auth.service.AuthService.handle_reconnect),
file path (auth/service.py), or bare name (handle_reconnect).
```

### Input

```python
{
  "symbol": str,
  "include": list[str] = ["callers", "callees", "tests", "coupling", "community", "history"],
  "depth": int = 1
}
```

### Processing

Symbol resolution: exact qualified_name → exact file_path → name prefix via vector index.

All HydraDB queries run in parallel (asyncio.gather):

```
Q1: callers
    MATCH (caller:Function)-[:CALLS]->(f:Function {id:$id})
    RETURN caller.id, caller.qualified_name, caller.file_path LIMIT 20

Q2: callees
    MATCH (f:Function {id:$id})-[:CALLS]->(callee:Function)
    RETURN callee.id, callee.qualified_name, callee.file_path LIMIT 20

Q3: tests  (is_test=true source → TESTS edge → production target)
    MATCH (t:Function)-[:TESTS]->(f:Function {id:$id})
    WHERE t.is_test = true
    RETURN t.id, t.qualified_name, t.file_path

Q4: coupling
    MATCH (f:Function {id:$id})-[c:CO_CHANGES]->(g:Function)
    WHERE c.count >= 3 AND c.jaccard >= 0.2
    RETURN g.id, g.qualified_name, c.count, c.jaccard
    ORDER BY c.jaccard DESC LIMIT 10

Q5: community
    MATCH (f:Function {id:$id})
    RETURN f.community_id, f.community_label,
           f.cross_community_edge_count, f.bridges_to

Q6: history
    MATCH (f:Function {id:$id})<-[:MODIFIES]-(c:Commit)
    OPTIONAL MATCH (c)-[:FIXES]->(i:Issue)
    RETURN c.sha, c.message, c.timestamp,
           i.external_id, i.title, i.state
    ORDER BY c.timestamp DESC LIMIT 5

Q7: has_dependents (1-hop only — NOT via MSpaths which cannot return count(*))
    MATCH (caller:Function)-[:CALLS]->(f:Function {id:$id})
    RETURN count(caller) AS n
    LIMIT 1
```

**Important constraint on Q7:** `RETURN count(*)` after `YIELD path` from `algo.MSpaths`
is rejected — RETURN may only reference yielded path columns (verified: `path_procedure.rs:288-292`).
Q7 uses a simple 1-hop count instead. For full multi-hop blast radius use `get_blast_radius`.

### Output

```json
{
  "symbol": {
    "qualified_name": "auth.service.AuthService.handle_reconnect",
    "name": "handle_reconnect",
    "file_path": "auth/service.py",
    "signature": "async def handle_reconnect(self, session_id: str) -> bool",
    "start_line": 142,
    "end_line": 187,
    "is_async": true
  },
  "callers": [
    {"qualified_name": "api.websocket.on_reconnect", "file_path": "api/websocket.py", "line": 89}
  ],
  "callees": [
    {"qualified_name": "auth.validators.validate_session", "file_path": "auth/validators.py"}
  ],
  "tests": [
    {"qualified_name": "tests.test_auth.TestAuth.test_reconnect_preserves_session",
     "file_path": "tests/test_auth.py"}
  ],
  "coupling": [
    {"qualified_name": "auth.validators.validate_session", "co_change_count": 14, "jaccard": 0.73}
  ],
  "community": {
    "id": 7,
    "label": "auth",
    "cross_community_edges": 3,
    "bridges_to": ["websocket", "api"]
  },
  "blast_radius": {
    "has_dependents": true,
    "note": "Use get_blast_radius for the full multi-hop dependent list"
  },
  "history": {
    "commit_count": 8,
    "bug_fix_count": 2,
    "last_modified": "2026-08-01T09:00:00Z",
    "recent_commits": [
      {
        "sha": "abc123",
        "message": "Fix session timeout in reconnect handler",
        "timestamp": "2026-08-01",
        "fixes_issue": {"external_id": "GH-892", "title": "Users logged out randomly"}
      }
    ],
    "open_issues": [
      {"external_id": "GH-1024", "title": "Reconnect breaks on mobile", "url": "..."}
    ]
  },
  "_meta": {...}
}
```

---

## Tool 3: `get_blast_radius`

**When to use:** Known symbol — what will break if I change it?

**MCP description for agent:**
```
Find everything that depends on a function up to 3 hops deep.
Uses HydraDB native GraphBLAS traversal. Returns the exact set of functions
that call this one directly or transitively. Essential before any breaking change.
```

### Input

```python
{
  "symbol": str,
  "max_depth": int = 3,
  "max_results": int = 100
}
```

### Processing

Uses `algo.MSpaths` with `relDirection: 'incoming'` (not `'in'`):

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

Results counted and grouped client-side in Python — RETURN count(*) after YIELD path
is not supported.

### Output

```json
{
  "source": {
    "qualified_name": "auth.validators.validate_session",
    "file_path": "auth/validators.py"
  },
  "dependents": [
    {
      "qualified_name": "auth.service.AuthService.handle_reconnect",
      "file_path": "auth/service.py",
      "distance": 1
    },
    {
      "qualified_name": "api.websocket.on_reconnect",
      "file_path": "api/websocket.py",
      "distance": 2
    }
  ],
  "summary": {
    "total_dependents": 14,
    "by_community": {"auth": 8, "api": 4, "tests": 2},
    "cross_community": true
  },
  "_meta": {...}
}
```

---

## Tool 4: `analyze_diff`

**When to use:** Have a list of changed files — what did I miss?

**MCP description for agent:**
```
Analyze the impact of changed files. Returns direct dependents not in your diff,
historically co-changing functions not in your diff, tests covering your changes,
and open issues related to the changed area. Pass changed_files as relative paths.
```

### Input

```python
{
  "changed_files": list[str],
  "include_history": bool = True
}
```

### Processing

Function IDs resolved per-file in Python — no WITH chain
(HydraDB WITH is pass-through only, no aliases or aggregation):

```python
# Step 1: resolve files → function IDs in Python
changed_func_ids = []
for path in changed_files:
    rows = await client.run_async(
        "MATCH (f:Function {file_path: $path}) RETURN f.id AS id",
        parameters={"path": path}
    )
    changed_func_ids.extend(r["id"] for r in rows)

# Step 2: dependent / coupled / test queries run once per changed file, keyed on
# `file_path` — HydraDB has no `IN` operator, so there are no "resolved ID list"
# queries (exact queries in 03_SYSTEM_SPECS.md "analyze_diff Traversal").
# Q1: direct dependents not in diff      → MATCH (caller:Function)-[:CALLS]->(f:Function {file_path: $path})
# Q2: co-change partners not in diff     → MATCH (f:Function {file_path: $path})-[c:CO_CHANGES]->(g)  ORDER BY j DESC
# Q3: tests covering changed functions   → MATCH (t:Function)-[:TESTS]->(f:Function {file_path: $path})
# Q4: open issues linked via commits
```

Note: `file_path` is a direct property on Function nodes. Do not use a
`CONTAINS` edge traversal or `DEFINED_IN` relationship (which does not exist
in the schema).

`risk_score` is computed from `betweenness_percentile` (written by
`hcg analyze betweenness`) and `cross_community_edge_count`. If
`betweenness_percentile` is absent (fresh ingest where betweenness has not
run), `risk_score` falls back to `cross_community_edge_count` alone and
`risk_note` reflects that.

### Output

```json
{
  "changed_files": ["auth/service.py", "auth/validators.py"],
  "changed_functions": [
    "auth.service.AuthService.handle_reconnect",
    "auth.validators.validate_session"
  ],
  "direct_dependents": [
    {
      "qualified_name": "api.websocket.on_reconnect",
      "file_path": "api/websocket.py",
      "reason": "Calls auth.service.AuthService.handle_reconnect"
    }
  ],
  "missing_co_changes": [
    {
      "qualified_name": "auth.session.SessionManager.restore",
      "file_path": "auth/session.py",
      "co_change_count": 8,
      "jaccard": 0.61,
      "warning": "Changed together with validate_session in 8 of 13 commits"
    }
  ],
  "suggested_tests": [
    {"qualified_name": "tests.test_auth.TestAuth.test_reconnect_preserves_session",
     "file_path": "tests/test_auth.py"}
  ],
  "related_issues": [
    {"external_id": "GH-1024", "title": "Reconnect breaks on mobile", "state": "open", "url": "..."}
  ],
  "risk_score": 0.73,
  "risk_note": "High — cross-community function with betweenness > 90th percentile",
  "_meta": {...}
}
```

---

## Tool 5: `get_history`

**When to use:** Why does this code exist this way? What bugs has it had?

**MCP description for agent:**
```
Get development history of a function or file. Returns commits, linked issues,
and key authors. Use this before changes that might violate prior decisions.
```

### Input

```python
{
  "symbol": str,
  "include": list[str] = ["commits", "issues", "authors"]
}
```

### Processing

Default plan — separate queries joined in Python (no unverified grouped aggregates):

1. Commits for the symbol:
```cypher
MATCH (f:Function {id: $id})<-[:MODIFIES]-(c:Commit)
RETURN c.sha AS sha, c.message AS msg, c.timestamp AS ts
ORDER BY ts DESC
LIMIT 20
```
2. Per returned commit (≤20 queries), issues + author, no aggregation:
```cypher
MATCH (c:Commit {sha: $sha})
OPTIONAL MATCH (c)-[:FIXES]->(fixed:Issue)
OPTIONAL MATCH (c)-[:REFERENCES]->(ref:Issue)
OPTIONAL MATCH (a:Author)-[:AUTHORED]->(c)
RETURN fixed.external_id AS fix_id, ref.external_id AS ref_id,
       a.name AS author_name, a.email AS author_email
```
Join onto the commit rows in Python; dedupe `fix_id`/`ref_id` into sets per commit
(`collect(DISTINCT ...)` is unsupported — dedupe in Python). OPTIONAL MATCH appears
only in pure reads here; this query has no UNWIND batch.

A single-query form with `collect()` across multiple OPTIONAL MATCHes is possible but
UNVERIFIED against HydraDB — do not use it until it passes at runtime:
```cypher
MATCH (f:Function {id: $id})<-[:MODIFIES]-(c:Commit)
OPTIONAL MATCH (c)-[:FIXES]->(fixed:Issue)
OPTIONAL MATCH (c)-[:REFERENCES]->(ref:Issue)
OPTIONAL MATCH (a:Author)-[:AUTHORED]->(c)
RETURN c.sha AS sha, c.message AS msg, c.timestamp AS ts,
       a.name AS author_name, a.email AS author_email,
       collect(fixed.external_id) AS fixes,
       collect(ref.external_id) AS refs
ORDER BY ts DESC
LIMIT 20
```

### Output

```json
{
  "symbol": {
    "qualified_name": "auth.service.AuthService.handle_reconnect",
    "file_path": "auth/service.py"
  },
  "stats": {
    "commit_count": 8,
    "bug_fix_count": 2,
    "last_modified": "2026-08-01T09:00:00Z"
  },
  "top_authors": [
    {"name": "Alice Chen", "commit_count": 5},
    {"name": "Bob Smith", "commit_count": 3}
  ],
  "commits": [
    {
      "sha": "abc123",
      "message": "Fix session timeout in reconnect handler",
      "timestamp": "2026-08-01",
      "author": "Alice Chen",
      "fixes": ["GH-892"],
      "references": []
    }
  ],
  "open_issues": [
    {"external_id": "GH-1024", "title": "Reconnect breaks on mobile", "url": "..."}
  ],
  "closed_issues": [
    {"external_id": "GH-892", "title": "Users logged out randomly", "state": "closed"}
  ],
  "_meta": {...}
}
```

---

## MCP Server Configuration

### `.mcp.json`

```json
{
  "mcpServers": {
    "hydra-code-graph": {
      "command": "hcg",
      "args": ["serve"],
      "env": {
        "GITHUB_TOKEN": "${GITHUB_TOKEN}",
        "HYDRADB_URL": "http://localhost:7474",
        "HYDRADB_TOKEN": "local-development-token-32-bytes",
        "HCG_REPO_PATH": "${workspaceFolder}"
      }
    }
  }
}
```

### Environment Variables

| Variable | Required | Default | Description |
|---|---|---|---|
| `HCG_REPO_PATH` | Yes | cwd | Path to the indexed repository |
| `HYDRADB_URL` | No | `http://localhost:7474` | HydraDB HTTP endpoint |
| `HYDRADB_TOKEN` | No | see docker-compose | Auth token |
| `HYDRADB_NAMESPACE` | No | `default` | Graph namespace |
| `GITHUB_TOKEN` | No | — | GitHub connector |
| `HCG_MOCK_CONNECTORS` | No | false | Use mock connector data |

### Tool Selection Guide

```
Unknown problem → search_codebase(query)
                      ↓ found candidates
Known symbol   → get_context(symbol)
                      ↓ need full impact
Making a change → get_blast_radius(symbol)
                      ↓ have a diff
Reviewing PR   → analyze_diff(changed_files)
                      ↓ need historical context
Debugging bug  → get_history(symbol)
```
