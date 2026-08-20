# Connectors

## Overview

Connectors fetch external development artifacts and translate them into `SourceRecord`
objects that the ingestion pipeline writes to HydraDB as nodes and edges.

All node IDs, edge types, and property names produced by connectors must match
`02_HYDRADB_SCHEMA.md` exactly. Connectors never write to HydraDB directly —
they return `SourceRecord` lists which `HydraWriter` batches and writes.

**V1 scope:** GitHubConnector, LocalGitConnector, MockConnector only.
Jira and Linear connectors are out of scope for V1.

---

## Base Contract

### SourceRecord

```python
@dataclass
class SourceRecord:
    node_type: str          # "Commit" | "Issue" | "PullRequest" | "Author"
    node_id: str            # {repo_id}:{type}:{natural_key}
    properties: dict        # node properties (see 02_HYDRADB_SCHEMA.md)
    edges: list[EdgeSpec]

@dataclass
class EdgeSpec:
    rel_type: str           # "FIXES" | "AUTHORED" | "MODIFIES" | etc.
    source_id: str
    target_id: str
    edge_id: str            # deterministic: {source_id}:{rel_type}:{target_id}
    properties: dict        # edge properties (can be empty dict)
```

### ConnectorBase

```python
class ConnectorBase(ABC):
    def __init__(self, repo_id: str, repo_path: str):
        self.repo_id = repo_id
        self.repo_path = repo_path

    @abstractmethod
    def fetch(
        self,
        since: datetime | None = None,
        max_items: int = 1000
    ) -> list[SourceRecord]: ...
    # Note: LocalGitConnector extends this signature with
    # ingested_issue_ids: set[str] = None — a connector-specific parameter
    # passed directly by the pipeline, not part of the base contract.

    @abstractmethod
    def is_available(self) -> bool: ...
```

### Connector Registry — Order Is Mandatory

The pipeline selects GitHubConnector OR MockConnector based on the `--mock-connectors`
flag — never both. LocalGitConnector always runs second.

```python
def build_connector_registry(mock: bool) -> list[ConnectorBase]:
    return [
        MockConnector(...)     if mock else GitHubConnector(...),  # runs first
        LocalGitConnector(...),                                     # always runs second
    ]
```

**Why this order matters:** LocalGitConnector parses commit messages and emits FIXES and
REFERENCES edges pointing at Issue nodes. If those Issue nodes don't exist in HydraDB yet,
the UNWIND MATCH batch errors and writes zero edges for the entire batch — verified in
HydraDB `bolt/tests.rs:931-955`. GitHub/Mock must run first to create Issue nodes. There
is no silent skip: a missing endpoint node is a batch error.

LocalGitConnector tracks which issue IDs were ingested this run (passed in by the
pipeline orchestrator) and only emits edges to that set. References to issues not
ingested this run are logged to `.hcg/unresolved_issue_refs.jsonl` for audit.

---

## 1. GitHubConnector

**Requires:** `GITHUB_TOKEN` environment variable (read-only scope sufficient).

### What it produces

- `Issue` nodes (all issues, open and closed)
- `PullRequest` nodes
- `Author` nodes (issue/PR openers)
- `OPENED` edges (Author → Issue, Author → PullRequest)
- `CLOSES` edges (PullRequest → Issue) — from PR body "closes #N" patterns
- `CONTAINS` edges (PullRequest → Commit) — from PR commit list

### API calls

```
GET /repos/{owner}/{repo}/issues?state=all&per_page=100&page=N
    → Issue and PullRequest nodes

GET /repos/{owner}/{repo}/pulls/{number}/commits
    → Commit IDs for CONTAINS edges (merged PRs only)
```

### Issue → Function linkage

GitHub does NOT create Issue → Function edges directly. Linkage is indirect via commits:

```
Issue (GH-892)
    ↑ FIXES
Commit (abc123)   ← "fixes #892" parsed by LocalGitConnector
    ↓ MODIFIES
Function (handle_reconnect)
```

`get_history` traverses this in reverse: `Function ← MODIFIES ← Commit → FIXES → Issue`

### Incremental fetch

`GET /issues?since={last_issue_fetched_at}&state=all` — fetches only updated items.

---

## 2. LocalGitConnector

**Always available.** Reads directly from the git repo on disk. No API keys needed.
**Must run after GitHub/Mock** so Issue nodes already exist when FIXES edges are written.

### What it produces

- `Commit` nodes
- `Author` nodes
- `AUTHORED` edges (Author → Commit)
- `MODIFIES` edges (Commit → File, Commit → Function)
- `CO_CHANGES` edges (Function → Function)
- `FIXES` edges (Commit → Issue) — **only for issues ingested this run**
- `REFERENCES` edges (Commit → Issue) — **only for issues ingested this run**

### Guarded edge emission

The pipeline passes the set of ingested issue IDs to LocalGitConnector. Only edges
pointing to issues in that set are emitted:

```python
def fetch(self, since=None, max_items=1000, ingested_issue_ids: set[str] = None):
    ...
    # When parsing "fixes #892" in a commit message:
    issue_id = make_issue_id(self.repo_id, "github", "892")
    if ingested_issue_ids and issue_id in ingested_issue_ids:
        record.edges.append(EdgeSpec(rel_type="FIXES", target_id=issue_id, ...))
    else:
        # Log for audit — do not emit edge
        self._log_unresolved(commit_sha, "892")
```

### Commit message patterns

| Pattern | Edge type |
|---|---|
| `fixes #N`, `closes #N`, `resolves #N` | `FIXES` |
| `#N` (bare reference) | `REFERENCES` |

### CO_CHANGES computation

```
For each commit (up to max_commits, default 500):
  1. git diff --name-only {parent}..{commit}  → changed files
  2. git diff --unified=0                     → changed line ranges per file
  3. Map line ranges to function start/end lines from parsed AST
  4. Only mark function changed if ≥1 of its lines appear in the diff
     (whole-file attribution causes false coupling — known issue from graphdb project)

After all commits:
  For each pair (func_a, func_b) that co-appeared:
    count = commits where both changed
    jaccard = count / (touches_a + touches_b - count)
    if count >= 3 and jaccard >= 0.2: emit CO_CHANGES edge
```

---

## 3. MockConnector

**Requires:** `--mock-connectors` flag on `hcg ingest`.

Runs instead of GitHubConnector. Produces the same Issue/PR node types from fixture data.
No network calls, no credentials needed.

### Fixture file: `fixtures/dograh_sample/mock_connector_data.json`

```json
{
  "issues": [
    {
      "external_id": "GH-892",
      "source": "github",
      "title": "Users logged out randomly after WebSocket reconnect",
      "body": "Intermittent logout on mobile after reconnect...",
      "state": "closed",
      "labels": "bug,auth",
      "url": "https://github.com/example/dograh/issues/892",
      "created_at": "2026-07-01T10:00:00Z",
      "closed_at": "2026-07-15T14:30:00Z"
    },
    {
      "external_id": "GH-1024",
      "source": "github",
      "title": "Reconnect breaks on mobile",
      "body": "After the fix in #892 desktop reconnect works...",
      "state": "open",
      "labels": "bug,auth,mobile",
      "url": "https://github.com/example/dograh/issues/1024",
      "created_at": "2026-08-01T09:00:00Z",
      "closed_at": ""
    }
  ]
}
```

The mock data tells a coherent story for the demo video:
- `GH-892`: closed bug about session reconnect — linked to commits touching `handle_reconnect`
- `GH-1024`: open issue about mobile reconnect — demonstrates open-bug surfacing

---

## 4. Connector → HydraDB Mapping

### Commit (from LocalGitConnector)

```
HydraDB node: Commit
  id:              {repo_id}:commit:{sha}
  sha:             full SHA
  message:         subject + body
  author_name, author_email, timestamp: from git
  embed_text_hash: SHA256 of message text

HydraDB node: Author
  id:       {repo_id}:author:{email}
  name, email: from git

HydraDB edges (all MERGE with stable edge_id):
  (Author)-[:AUTHORED {id:...}]->(Commit)
  (Commit)-[:MODIFIES {id:...}]->(File)
  (Commit)-[:MODIFIES {id:...}]->(Function)   line-range matched only
  (Commit)-[:FIXES {id:...}]->(Issue)          guarded: only to ingested issues
  (Commit)-[:REFERENCES {id:...}]->(Issue)     guarded: only to ingested issues
```

### Issue (from GitHubConnector or MockConnector)

```
HydraDB node: Issue
  id:              {repo_id}:issue:github:{external_id}
  external_id:     GH-892
  source:          github
  title, body, state, labels, url: from API
  created_at, closed_at: ISO 8601 (closed_at is empty string if open)
  embed_text_hash: SHA256 of title + body

HydraDB edges:
  (Author)-[:OPENED {id:...}]->(Issue)
```

---

## 5. How Agents Use Connector Data

### "What tickets relate to what I'm editing?"

```
analyze_diff(changed_files=["auth/service.py"])

1. Resolve changed_files → Function IDs (one MATCH per file in Python)
2. For each function: MATCH (f)<-[:MODIFIES]-(c:Commit) RETURN c
3. For those commits: MATCH (c)-[:FIXES]->(i:Issue) RETURN i  (separate query)
4. Filter to open issues
5. Return issue titles and URLs
```

### "Why does this code exist this way?"

```
get_history("auth.service.AuthService.handle_reconnect")

1. MATCH (f)<-[:MODIFIES]-(c:Commit) RETURN c.sha, c.message, c.timestamp
2. OPTIONAL MATCH (c)-[:FIXES]->(i:Issue) RETURN i.external_id, i.title, i.state
3. Return timeline with linked tickets, ordered by ts
```

---

## 6. Demo Setup

```bash
# Full demo ingest — no credentials needed
hcg ingest /path/to/dograh --mock-connectors
```

Execution order inside this command:
1. MockConnector — creates GH-892 and GH-1024 Issue nodes in HydraDB
2. LocalGitConnector — processes real git history, emits FIXES edges only to GH-892/GH-1024
3. All remaining pipeline stages (community detection, vector sidecar, etc.)
