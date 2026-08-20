# High-Level Architecture

## Product Statement

`hydra-code-graph` is a code intelligence layer for IDE coding agents. It ingests a software
repository and external development artifacts (GitHub issues, PRs, commits), builds a structured
graph in HydraDB, and serves five MCP tools to coding agents. Agents get context that vector
search cannot provide: exact call chains, blast radius, historical coupling, subsystem boundaries,
and linked development history.

## The Core Thesis

Vector search finds *similar* code. Graphs find *related* code.

| Question | Vector search | hydra-code-graph |
|---|---|---|
| What calls this function? | Approximate | Exact CALLS traversal |
| What breaks if I change this? | Guess | Reverse CALLS blast radius via algo.MSpaths |
| What tests cover this? | Approximate | Graph: TESTS edges |
| What GitHub issues relate here? | Semantic similarity | Linked via FIXES/REFERENCES edges |
| What changed together historically? | Nothing | CO_CHANGES from git history |
| What subsystem does this belong to? | Nothing | Leiden community detection |

## System Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                     IDE Coding Agent                             │
│              (Claude Code / Codex / Cursor)                      │
└────────────────────────┬────────────────────────────────────────┘
                         │ MCP stdio
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                    MCP Server (hcg serve)                        │
│                                                                  │
│  Tools:                                                          │
│  • search_codebase(query)      — semantic anchor → graph expand  │
│  • get_context(symbol)         — full context pack               │
│  • get_blast_radius(symbol)    — reverse traversal               │
│  • analyze_diff(files)         — change impact analysis          │
│  • get_history(symbol)         — commits, issues, decisions      │
└────────────────────────┬────────────────────────────────────────┘
                         │ HTTP (Cypher queries)
                         ▼
┌─────────────────────────────────────────────────────────────────┐
│                   HydraDB (Docker)                               │
│                                                                  │
│  Graph (scalar properties only — no arrays):                    │
│  • Function, File, Class, Module nodes                           │
│  • CALLS, IMPORTS, INHERITS, TESTS, CO_CHANGES edges             │
│  • Commit, Issue, PullRequest, Author nodes                      │
│  • MODIFIES, FIXES, REFERENCES, AUTHORED edges                   │
│  • community_id, community_label on every node (from Leiden)     │
│  • embed_text_hash on Function/Issue/Commit (scalar, for change  │
│    detection only — actual vectors live in sidecar files)        │
└─────────────────────────────────────────────────────────────────┘
         ▲                              ▲
         │                              │
         │ ingest                       │ load sidecar vector files at startup
         │                              │
┌────────┴───────────┐        ┌─────────┴──────────────────────────┐
│  Ingestion CLI      │        │  Vector sidecar + TurboVec/numpy   │
│  (hcg ingest)       │        │  .hcg/vectors/code.npy + ids.json  │
│                     │        │  .hcg/vectors/issue.npy + ids.json │
│  • tree-sitter AST  │        │  .hcg/vectors/commit.npy + ids.json│
│  • call resolution  │        │  Loaded into RAM at startup (~1s)  │
│  • community detect │        └────────────────────────────────────┘
│  • vector embed     │
│  • connectors       │
│    (git, github,    │
│     mock for demo)  │
└─────────────────────┘
```

## Two Separate Processes

### Process 1 — Ingestion CLI (`hcg ingest /path/to/repo`)

Runs once at setup, then on incremental updates. Does all the expensive work:
- Parses source files with tree-sitter (Python and TypeScript)
- Resolves call targets with 3-tier confidence
- Fetches git history and GitHub issues/PRs (or mock data for demo)
- Runs Leiden community detection on the graph
- Computes embeddings for Function/Issue/Commit text
- Writes graph to HydraDB (scalar properties only)
- Writes vectors to sidecar `.npy` files on disk
- No HTTP server, no MCP, no streaming

### Process 2 — MCP Server (`hcg serve`)

Runs continuously while the agent works. Does only fast work:
- Loads sidecar vector files from disk at startup (~1 second)
- Builds TurboVec/numpy indexes in RAM from those files
- Serves MCP tools over stdio
- Every tool call: vector search (if needed) + bounded HydraDB Cypher query
- Never loads the full graph — all graph operations go through HydraDB

## Data Flow on First Ingest

```
repo/
  ├── auth/service.py
  ├── api/routes.py
  └── tests/test_auth.py

         │
         ▼ Stage 1-3: tree-sitter parse + call resolution

Parsed:
  Functions: [handle_reconnect (is_test=false), test_reconnect (is_test=true), ...]
  Calls: [handle_reconnect→validate_session (exact), ...]
  Imports: [auth/service.py→auth/validators.py, ...]

         │
         ▼ Stage 4: fetch connectors (GitHub first, then LocalGit)

GitHub:  87 issues, 23 PRs ingested → Issue/PR nodes exist in HydraDB
LocalGit: 500 commits → co-change pairs + FIXES edges (only to already-ingested issues)

         │
         ▼ Stage 5: embed text nodes

sentence-transformers → 384-dim vectors for Function, Issue, Commit
written to .hcg/vectors/*.npy sidecar files
HydraDB nodes get only embed_text_hash (string scalar)

         │
         ▼ Stage 6-7: write to HydraDB (Phase 1: nodes, Phase 2: edges)

HydraDB: 847 Function nodes, 2,341 CALLS edges, 87 Issue nodes...
All edges use MERGE with stable edge_id for idempotency.

         │
         ▼ Stage 8: Leiden community detection

Pull File + Function nodes + CALLS/IMPORTS edges → networkx
Leiden with hub exclusion + oversized split + cohesion split
Write community_id, community_label back to HydraDB

         │
         ▼ Stage 10: manifest saved

.hcg/manifest.json: {repo_hash, node_counts, timestamp, index_version}
```

## Data Flow on Agent Query

```
Agent: "what does handle_reconnect do and what will break if I change it?"

         │
         ▼ MCP tool: get_context("handle_reconnect")

Vector index: embed query → search code.npy → found node ID for handle_reconnect

         │
         ▼ HydraDB parallel queries

Q1: MATCH (caller:Function)-[:CALLS]->(f:Function {id:$id}) RETURN caller  → 3 callers
Q2: MATCH (f:Function {id:$id})-[:CALLS]->(callee:Function) RETURN callee  → 7 callees
Q3: MATCH (t:Function)-[:TESTS]->(f:Function {id:$id}) WHERE t.is_test=true → 2 tests
Q4: MATCH (f:Function {id:$id})-[c:CO_CHANGES]->(g:Function) RETURN g,c    → 4 coupled
Q5: MATCH (f:Function {id:$id}) RETURN f.community_id, f.community_label   → "auth"
Q6: MATCH (f:Function {id:$id})<-[:MODIFIES]-(c:Commit)-[:FIXES]->(i:Issue)
    RETURN i.external_id, i.title, c.sha, c.message                        → 2 bug fixes

         │
         ▼ algo.MSpaths for blast radius (correct syntax)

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

         │
         ▼ assembled response

{
  "symbol": "auth.service.AuthService.handle_reconnect",
  "callers": [...],
  "callees": [...],
  "tests": [...],
  "community": {"label": "auth", "cross_community_edges": 3},
  "blast_radius": {"has_dependents": true, "use_get_blast_radius_for_full_list": true},
  "history": {"bug_fixes": 2, "open_issues": 1},
  "coupling": [...]
}
```

## What Makes This Better Than Vector Search Alone

1. **Exact structural traversal** — CALLS, IMPORTS, INHERITS are facts from AST, not approximations
2. **Multi-hop blast radius** — HydraDB's `algo.MSpaths` with `relDirection: 'incoming'` finds all
   transitive dependents in one native GraphBLAS call
3. **Historical coupling** — CO_CHANGES from git history reveals hidden dependencies static analysis misses
4. **Development context** — GitHub Issues and PRs linked to functions via commits answer "why does
   this exist?" and "is there an open bug here?"
5. **Subsystem awareness** — Leiden communities give agents orientation before they read any code
6. **Semantic entry point** — vector search on `.npy` sidecar handles "find the rate limiter" when
   the agent doesn't know the function name
