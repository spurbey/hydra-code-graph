# HydraDB Graph Schema

## HydraDB Constraints

From `cypher-compat.md` and verified against HydraDB source:

- MERGE matches **only on `id` property** — not on arbitrary properties
- Every node needs a stable, unique `id`
- Writes use UNWIND batch form for idempotency
- **One relationship type per MATCH pattern** — no alternation like `[:CALLS|IMPORTS]`
- Variable-length traversal: `*1..N` (bounded, N required, `*` rejected)
- **No built-in community detection** — write results back as scalar node properties
- **No `IS NULL` / `IS NOT NULL` in WHERE** — property comparisons only
- **No label predicates in WHERE** — use labeled MATCH pattern instead
- **VertexPropertyValue is scalar-only**: Int, SignedInt, Bool, Float, String — **no arrays**
- `ORDER BY` accepts projected aliases, `<binding>.id`, `<binding>.<property>`, or `count(*)` — the expression must be in scope as a binding or projected alias
- `collect(DISTINCT ...)` is not supported — plain `collect(...)` only
- UNWIND MATCH CREATE/MERGE requires **labeled endpoints**: `MATCH (a:Label {id:...}), (b:Label {id:...})`
- UNWIND MERGE for relationships requires an `id` field in the relationship pattern: `MERGE (a)-[r:TYPE {id: row.edge_id}]->(b)`

## Node Labels and Properties

### Function

Represents one function or method. TestFunction is **not** a separate label — use `is_test: true`.

| Property | Type | Description |
|---|---|---|
| `id` | string | Stable ID: `{repo}:func:{qualified_name}` |
| `qualified_name` | string | `auth.service.AuthService.handle_reconnect` |
| `name` | string | `handle_reconnect` |
| `file_path` | string | `auth/service.py` |
| `start_line` | int | Line where function starts |
| `end_line` | int | Line where function ends |
| `signature` | string | `async def handle_reconnect(self, session_id: str) -> bool` |
| `is_async` | bool | Whether async |
| `is_test` | bool | Whether in a test file — used instead of a separate TestFunction label |
| `visibility` | string | `public`, `private`, `protected` |
| `community_id` | int | Leiden community assignment (written back after detection) |
| `community_label` | string | Human-readable label: `"auth"` (written back after detection) |
| `cross_community_edge_count` | int | Edges going to other communities |
| `bridges_to` | string | Comma-separated community labels bridged |
| `embed_text_hash` | string | SHA256 of text used to embed — for change detection only |

**Note on embeddings:** HydraDB node properties are scalar-only (Int/Float/Bool/String).
Vectors **cannot** be stored as properties — no array type exists in `VertexPropertyValue`
(verified: `model.rs:141-147`). Vectors are stored in sidecar `.npy` files on disk.
HydraDB stores only `embed_text_hash` (a string scalar) to detect when re-embedding is
needed. See `03_SYSTEM_SPECS.md §4 Vector Index` for the sidecar architecture.

### File

| Property | Type | Description |
|---|---|---|
| `id` | string | `{repo}:file:{file_path}` |
| `file_path` | string | `auth/service.py` |
| `language` | string | `python`, `typescript` |
| `size_lines` | int | Total lines |
| `community_id` | int | Leiden community (from file-level detection) |
| `community_label` | string | Label derived from dominant directory segment |

### Class

| Property | Type | Description |
|---|---|---|
| `id` | string | `{repo}:class:{qualified_name}` |
| `qualified_name` | string | `auth.service.AuthService` |
| `name` | string | `AuthService` |
| `file_path` | string | `auth/service.py` |
| `start_line` | int | |
| `end_line` | int | |

### Module

| Property | Type | Description |
|---|---|---|
| `id` | string | `{repo}:module:{module_path}` |
| `module_path` | string | `auth.validators` |
| `is_external` | bool | Third-party package |

### Commit

| Property | Type | Description |
|---|---|---|
| `id` | string | `{repo}:commit:{sha}` |
| `sha` | string | Full git SHA |
| `message` | string | Commit message |
| `author_name` | string | |
| `author_email` | string | |
| `timestamp` | string | ISO 8601 |
| `embed_text_hash` | string | SHA256 of message used for embedding |

### Issue

| Property | Type | Description |
|---|---|---|
| `id` | string | `{repo}:issue:{source}:{external_id}` |
| `external_id` | string | `GH-892` |
| `source` | string | `github` (Jira/Linear out of scope for V1) |
| `title` | string | |
| `body` | string | Full description (truncated to 2000 chars) |
| `state` | string | `open`, `closed` |
| `labels` | string | Comma-separated: `"bug,auth"` |
| `url` | string | |
| `created_at` | string | ISO 8601 |
| `closed_at` | string | ISO 8601 — empty string if still open |
| `embed_text_hash` | string | SHA256 of title+body used for embedding |

### PullRequest

| Property | Type | Description |
|---|---|---|
| `id` | string | `{repo}:pr:github:{number}` |
| `external_id` | string | `GH-PR-45` |
| `source` | string | `github` |
| `title` | string | |
| `body` | string | |
| `state` | string | `open`, `merged`, `closed` |
| `base_branch` | string | `main` |
| `head_branch` | string | `feature/reconnect-fix` |
| `url` | string | |
| `merged_at` | string | ISO 8601 — empty string if not merged |

### Author

| Property | Type | Description |
|---|---|---|
| `id` | string | `{repo}:author:{email}` |
| `name` | string | |
| `email` | string | |
| `username` | string | GitHub username |

## Edge Types

### Structural Edges (from AST)

```
(File:File)-[:CONTAINS]->(Function:Function)
(File:File)-[:CONTAINS]->(Class:Class)
(Class:Class)-[:CONTAINS]->(Function:Function)
(Function:Function)-[:CALLS]->(Function:Function)
(File:File)-[:IMPORTS]->(Module:Module)
(Class:Class)-[:INHERITS]->(Class:Class)
(Function:Function)-[:TESTS]->(Function:Function)
    ← source is a test function (is_test=true), target is production function
    ← "this test function tests that production function"
```

CALLS edge properties:
- `confidence`: `"exact"` | `"inferred"` — ambiguous calls not written

### Historical Edges (from git)

```
(Commit:Commit)-[:MODIFIES]->(Function:Function)
(Commit:Commit)-[:MODIFIES]->(File:File)
(Author:Author)-[:AUTHORED]->(Commit:Commit)
(Function:Function)-[:CO_CHANGES]->(Function:Function)
```

CO_CHANGES edge properties:
- `count`: int — number of commits where both changed
- `jaccard`: float — count / (touches_a + touches_b - count)
- `last_seen`: string — ISO 8601 of most recent co-change

### Connector Edges (from GitHub)

```
(Commit:Commit)-[:FIXES]->(Issue:Issue)
(Commit:Commit)-[:REFERENCES]->(Issue:Issue)
(PullRequest:PullRequest)-[:CONTAINS]->(Commit:Commit)
(PullRequest:PullRequest)-[:CLOSES]->(Issue:Issue)
(Author:Author)-[:OPENED]->(Issue:Issue)
(Author:Author)-[:OPENED]->(PullRequest:PullRequest)
```

## Edge ID Generation

Every edge requires a stable `edge_id` for idempotent MERGE. Generate deterministically:

```
CALLS:       {source_id}:CALLS:{target_id}
TESTS:       {source_id}:TESTS:{target_id}
CONTAINS:    {source_id}:CONTAINS:{target_id}
IMPORTS:     {source_id}:IMPORTS:{target_id}
INHERITS:    {source_id}:INHERITS:{target_id}
MODIFIES:    {commit_id}:MODIFIES:{target_id}
AUTHORED:    {author_id}:AUTHORED:{commit_id}
CO_CHANGES:  {source_id}:CO_CHANGES:{target_id}
FIXES:       {commit_id}:FIXES:{issue_id}
REFERENCES:  {commit_id}:REFERENCES:{issue_id}
CLOSES:      {pr_id}:CLOSES:{issue_id}
OPENED:      {author_id}:OPENED:{target_id}
```

## ID Generation Rules

Pattern: `{repo_id}:{node_type}:{natural_key}`

```
dograh:func:auth.service.AuthService.handle_reconnect
dograh:file:auth/service.py
dograh:class:auth.service.AuthService
dograh:commit:abc123def456
dograh:issue:github:892
dograh:pr:github:45
dograh:author:alice@example.com
dograh:module:auth.validators
```

No separate test function ID prefix — test functions use `dograh:func:{qualified_name}`
with `is_test=true` property.

## HydraDB Write Patterns

### Node Upsert (correct form)

```cypher
UNWIND $rows AS row
MERGE (n {id: row.vertex})
SET n:Function, n.qualified_name = row.qualified_name,
    n.name = row.name, n.file_path = row.file_path,
    n.start_line = row.start_line, n.end_line = row.end_line,
    n.signature = row.signature, n.is_async = row.is_async,
    n.is_test = row.is_test
```

Rules:
- MERGE pattern: `{id: row.vertex}` — the field in the row holding the integer ID
- Label and all properties on one `SET` statement, comma-separated
- Two separate SET statements are rejected: `"UNWIND vertex upsert requires MERGE by id followed by SET"` (verified against live HydraDB)
- No arrays in properties — scalars only

### Edge Write — uniform MERGE-with-id for all edge types

**Idempotency policy:** Use MERGE with a stable edge id for every edge type including
property-less edges. This guarantees re-ingest never creates duplicates regardless of
edge type.

Verified form against `opencypher.rs` `MergeRelationshipsBetweenLabeledVertices`:

```cypher
-- Edges with properties (CALLS, CO_CHANGES):
UNWIND $rows AS row
MATCH (a:Function {id: row.source_id}), (b:Function {id: row.target_id})
MERGE (a)-[r:CALLS {id: row.edge_id}]->(b)
SET r.confidence = row.confidence

-- Property-less edges (MODIFIES, AUTHORED, FIXES, CONTAINS, etc.):
UNWIND $rows AS row
MATCH (a:Commit {id: row.source_id}), (b:Function {id: row.target_id})
MERGE (a)-[r:MODIFIES {id: row.edge_id}]->(b)
```

Rules:
- Both endpoints MUST have a label: `(a:Function {id: ...})` not `(a {id: ...})`
- Relationship pattern MUST include `{id: row.edge_id}` — omitting it causes a parse error
  (verified: `opencypher.rs:1088-1090`, `MergeRelationshipsBetweenLabeledVertices` requires
  `relationship_id_field`)
- MERGE not CREATE — idempotent on re-ingest for all edge types
- Edge properties set via `SET r.prop = row.prop` after MERGE

### Community ID Write-Back (scalar properties only)

```cypher
UNWIND $rows AS row
MATCH (n:Function {id: row.id})
SET n.community_id = row.community_id,
    n.community_label = row.community_label,
    n.cross_community_edge_count = row.cross_count,
    n.bridges_to = row.bridges_to
```

## Read Query Patterns

### Symbol lookup by name prefix

```cypher
MATCH (f:Function)
WHERE f.name STARTS WITH $prefix
RETURN f.id AS id, f.qualified_name AS qname, f.file_path AS path, f.signature AS sig
LIMIT 10
```

### Direct callers (one hop)

```cypher
MATCH (caller:Function)-[:CALLS]->(f:Function {id: $id})
RETURN caller.id AS id, caller.qualified_name AS qname,
       caller.file_path AS path, caller.start_line AS line
LIMIT 20
```

### Multi-hop blast radius — correct MSpaths syntax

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

Key verified facts:
- `relDirection: 'incoming'` not `'in'` — verified `path_procedure.rs:148`
- `sourceLabel`, `sourceProperty`, `sourceValues` all required — `path_procedure.rs:120-127`
- RETURN may only reference yielded columns (path, pathWeight, pathCost) — `path_procedure.rs:288-292`
  Do not attempt `RETURN count(*)` after YIELD path — count client-side in Python

### Issues linked to a function

```cypher
MATCH (f:Function {id: $id})<-[:MODIFIES]-(c:Commit)-[:FIXES]->(i:Issue)
RETURN i.external_id AS ext_id, i.title AS title, i.state AS state,
       i.url AS url, c.sha AS sha, c.message AS msg, c.timestamp AS ts
ORDER BY ts
LIMIT 10
```

Note: `ORDER BY ts` is valid — `ts` is a projected alias in scope.
`ORDER BY c.timestamp` without projecting first is also valid since `c` is a bound variable
and `c.timestamp` is its property. Either form works.

### Community lookup for a function

```cypher
MATCH (f:Function {id: $id})
RETURN f.community_id AS cid, f.community_label AS label,
       f.cross_community_edge_count AS cross_count,
       f.bridges_to AS bridges
```

### Tests covering a function

```cypher
MATCH (t:Function)-[:TESTS]->(f:Function {id: $id})
WHERE t.is_test = true
RETURN t.id AS id, t.qualified_name AS qname, t.file_path AS path
```

### Find functions in a file (for analyze_diff — run per file, no alternation)

```cypher
MATCH (f:Function {file_path: $path})
RETURN f.id AS id, f.qualified_name AS qname
```

### CO_CHANGES partners not in changed files (run per changed file)

HydraDB does not support the `IN` operator (`cypher-compat.md`: "`IN`, `ENDS WITH`,
`CONTAINS` and `IS NULL` are not supported"). Key on `file_path` instead and run once
per changed file, then merge/dedupe in Python (see `analyze_diff` in 03_SYSTEM_SPECS):

```cypher
MATCH (f:Function {file_path: $path})-[c:CO_CHANGES]->(g:Function)
RETURN g.id AS id, g.qualified_name AS qname,
       g.file_path AS path, c.count AS cnt, c.jaccard AS j
ORDER BY j DESC
LIMIT 20
```
