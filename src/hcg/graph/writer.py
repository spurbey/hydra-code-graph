"""Writes parsed nodes and edges to HydraDB in batched UNWIND statements."""

from dataclasses import dataclass

from .client import HydraClient
from .schema import (
    node_id, edge_id,
    make_function_key, make_file_key, make_class_key, make_module_key,
    make_commit_key, make_issue_key, make_author_key, make_pr_key,
    REL_CONTAINS, REL_CALLS, REL_IMPORTS, REL_INHERITS, REL_TESTS,
    REL_AUTHORED, REL_MODIFIES, REL_CO_CHANGES, REL_FIXES, REL_REFERENCES,
    REL_CLOSES, REL_OPENED,
)

BATCH_SIZE = 100


def _batched(items: list, size: int = BATCH_SIZE):
    for i in range(0, len(items), size):
        yield items[i : i + size]


# ---------------------------------------------------------------------------
# Node types — plain dataclasses, no logic
# ---------------------------------------------------------------------------

@dataclass
class FunctionRow:
    repo_id: str
    qualified_name: str
    name: str
    file_path: str
    start_line: int
    end_line: int
    signature: str
    is_async: bool
    is_test: bool
    embed_text_hash: str = ""
    visibility: str = "public"


@dataclass
class FileRow:
    repo_id: str
    file_path: str
    language: str
    size_lines: int


@dataclass
class ClassRow:
    repo_id: str
    qualified_name: str
    name: str
    file_path: str
    start_line: int
    end_line: int


@dataclass
class ModuleRow:
    repo_id: str
    module_path: str
    is_external: bool


@dataclass
class CommitRow:
    repo_id: str
    sha: str
    message: str
    author_name: str
    author_email: str
    timestamp: str
    embed_text_hash: str = ""


@dataclass
class IssueRow:
    repo_id: str
    source: str
    external_id: str
    title: str
    body: str
    state: str
    labels: str
    url: str
    created_at: str
    closed_at: str
    embed_text_hash: str = ""


@dataclass
class AuthorRow:
    repo_id: str
    email: str
    name: str
    username: str = ""


@dataclass
class PullRequestRow:
    repo_id: str
    source: str
    number: str
    title: str
    body: str
    state: str
    base_branch: str
    head_branch: str
    url: str
    merged_at: str


# ---------------------------------------------------------------------------
# Phase 1: node writes
# ---------------------------------------------------------------------------

def write_functions(client: HydraClient, rows: list[FunctionRow]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:Function, n.entity_key = row.entity_key, "
        "n.qualified_name = row.qualified_name, "
        "n.name = row.name, n.file_path = row.file_path, "
        "n.start_line = row.start_line, n.end_line = row.end_line, "
        "n.signature = row.signature, n.is_async = row.is_async, "
        "n.is_test = row.is_test, n.embed_text_hash = row.embed_text_hash, "
        "n.visibility = row.visibility"
    )
    for batch in _batched(rows):
        client.run_batch(q, [
            {
                "vid": node_id(make_function_key(r.repo_id, r.qualified_name)),
                "entity_key": make_function_key(r.repo_id, r.qualified_name),
                "qualified_name": r.qualified_name,
                "name": r.name,
                "file_path": r.file_path,
                "start_line": r.start_line,
                "end_line": r.end_line,
                "signature": r.signature,
                "is_async": r.is_async,
                "is_test": r.is_test,
                "embed_text_hash": r.embed_text_hash,
                "visibility": r.visibility,
            }
            for r in batch
        ])


def write_files(client: HydraClient, rows: list[FileRow]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:File, n.entity_key = row.entity_key, "
        "n.file_path = row.file_path, "
        "n.language = row.language, n.size_lines = row.size_lines"
    )
    for batch in _batched(rows):
        client.run_batch(q, [
            {
                "vid": node_id(make_file_key(r.repo_id, r.file_path)),
                "entity_key": make_file_key(r.repo_id, r.file_path),
                "file_path": r.file_path,
                "language": r.language,
                "size_lines": r.size_lines,
            }
            for r in batch
        ])


def write_classes(client: HydraClient, rows: list[ClassRow]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:Class, n.entity_key = row.entity_key, "
        "n.qualified_name = row.qualified_name, "
        "n.name = row.name, n.file_path = row.file_path, "
        "n.start_line = row.start_line, n.end_line = row.end_line"
    )
    for batch in _batched(rows):
        client.run_batch(q, [
            {
                "vid": node_id(make_class_key(r.repo_id, r.qualified_name)),
                "entity_key": make_class_key(r.repo_id, r.qualified_name),
                "qualified_name": r.qualified_name,
                "name": r.name,
                "file_path": r.file_path,
                "start_line": r.start_line,
                "end_line": r.end_line,
            }
            for r in batch
        ])


def write_modules(client: HydraClient, rows: list[ModuleRow]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:Module, n.entity_key = row.entity_key, "
        "n.module_path = row.module_path, n.is_external = row.is_external"
    )
    for batch in _batched(rows):
        client.run_batch(q, [
            {
                "vid": node_id(make_module_key(r.repo_id, r.module_path)),
                "entity_key": make_module_key(r.repo_id, r.module_path),
                "module_path": r.module_path,
                "is_external": r.is_external,
            }
            for r in batch
        ])


def write_commits(client: HydraClient, rows: list[CommitRow]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:Commit, n.entity_key = row.entity_key, "
        "n.sha = row.sha, n.message = row.message, "
        "n.author_name = row.author_name, n.author_email = row.author_email, "
        "n.timestamp = row.timestamp, n.embed_text_hash = row.embed_text_hash"
    )
    for batch in _batched(rows):
        client.run_batch(q, [
            {
                "vid": node_id(make_commit_key(r.repo_id, r.sha)),
                "entity_key": make_commit_key(r.repo_id, r.sha),
                "sha": r.sha,
                "message": r.message,
                "author_name": r.author_name,
                "author_email": r.author_email,
                "timestamp": r.timestamp,
                "embed_text_hash": r.embed_text_hash,
            }
            for r in batch
        ])


def write_issues(client: HydraClient, rows: list[IssueRow]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:Issue, n.entity_key = row.entity_key, "
        "n.external_id = row.external_id, n.source = row.source, "
        "n.title = row.title, n.body = row.body, n.state = row.state, "
        "n.labels = row.labels, n.url = row.url, n.created_at = row.created_at, "
        "n.closed_at = row.closed_at, n.embed_text_hash = row.embed_text_hash"
    )
    for batch in _batched(rows):
        client.run_batch(q, [
            {
                "vid": node_id(make_issue_key(r.repo_id, r.source, r.external_id)),
                "entity_key": make_issue_key(r.repo_id, r.source, r.external_id),
                "external_id": r.external_id,
                "source": r.source,
                "title": r.title,
                "body": r.body,
                "state": r.state,
                "labels": r.labels,
                "url": r.url,
                "created_at": r.created_at,
                "closed_at": r.closed_at,
                "embed_text_hash": r.embed_text_hash,
            }
            for r in batch
        ])


def write_authors(client: HydraClient, rows: list[AuthorRow]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:Author, n.entity_key = row.entity_key, "
        "n.email = row.email, n.name = row.name, n.username = row.username"
    )
    for batch in _batched(rows):
        client.run_batch(q, [
            {
                "vid": node_id(make_author_key(r.repo_id, r.email)),
                "entity_key": make_author_key(r.repo_id, r.email),
                "email": r.email,
                "name": r.name,
                "username": r.username,
            }
            for r in batch
        ])


def write_pull_requests(client: HydraClient, rows: list[PullRequestRow]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:PullRequest, n.entity_key = row.entity_key, "
        "n.external_id = row.external_id, n.source = row.source, "
        "n.title = row.title, n.body = row.body, n.state = row.state, "
        "n.base_branch = row.base_branch, n.head_branch = row.head_branch, "
        "n.url = row.url, n.merged_at = row.merged_at"
    )
    for batch in _batched(rows):
        client.run_batch(q, [
            {
                "vid": node_id(make_pr_key(r.repo_id, r.source, r.number)),
                "entity_key": make_pr_key(r.repo_id, r.source, r.number),
                "external_id": f"GH-PR-{r.number}",
                "source": r.source,
                "title": r.title,
                "body": r.body,
                "state": r.state,
                "base_branch": r.base_branch,
                "head_branch": r.head_branch,
                "url": r.url,
                "merged_at": r.merged_at,
            }
            for r in batch
        ])


# ---------------------------------------------------------------------------
# Phase 2: edge writes — both endpoints must exist before calling these
# ---------------------------------------------------------------------------

def _write_edges(client: HydraClient, rel: str, src_label: str, tgt_label: str,
                 rows: list[dict]) -> None:
    q = (
        f"UNWIND $rows AS row "
        f"MATCH (a:{src_label} {{id: row.src}}), (b:{tgt_label} {{id: row.tgt}}) "
        f"MERGE (a)-[r:{rel} {{id: row.eid}}]->(b)"
    )
    for batch in _batched(rows):
        client.run_batch(q, batch)


def _edge_row(src: int, tgt: int, eid: int, **props) -> dict:
    return {"src": src, "tgt": tgt, "eid": eid, **props}


def write_contains_file_function(client: HydraClient, pairs: list[tuple[str, str, str, str]]) -> None:
    """pairs: (repo_id, file_path, repo_id, qualified_name)"""
    rows = [
        _edge_row(
            node_id(make_file_key(r, fp)),
            node_id(make_function_key(r, qn)),
            edge_id(make_file_key(r, fp), REL_CONTAINS, make_function_key(r, qn)),
        )
        for r, fp, _, qn in pairs
    ]
    _write_edges(client, REL_CONTAINS, "File", "Function", rows)


def write_contains_file_class(client: HydraClient, pairs: list[tuple[str, str, str, str]]) -> None:
    rows = [
        _edge_row(
            node_id(make_file_key(r, fp)),
            node_id(make_class_key(r, qn)),
            edge_id(make_file_key(r, fp), REL_CONTAINS, make_class_key(r, qn)),
        )
        for r, fp, _, qn in pairs
    ]
    _write_edges(client, REL_CONTAINS, "File", "Class", rows)


def write_contains_class_function(client: HydraClient, pairs: list[tuple[str, str, str, str]]) -> None:
    rows = [
        _edge_row(
            node_id(make_class_key(r, cls)),
            node_id(make_function_key(r, fn)),
            edge_id(make_class_key(r, cls), REL_CONTAINS, make_function_key(r, fn)),
        )
        for r, cls, _, fn in pairs
    ]
    _write_edges(client, REL_CONTAINS, "Class", "Function", rows)


@dataclass
class CallEdge:
    repo_id: str
    caller_qname: str
    callee_qname: str
    confidence: str


def write_calls(client: HydraClient, edges: list[CallEdge]) -> None:
    q = (
        "UNWIND $rows AS row "
        "MATCH (a:Function {id: row.src}), (b:Function {id: row.tgt}) "
        "MERGE (a)-[r:CALLS {id: row.eid}]->(b) "
        "SET r.confidence = row.confidence"
    )
    rows = [
        {
            "src": node_id(make_function_key(e.repo_id, e.caller_qname)),
            "tgt": node_id(make_function_key(e.repo_id, e.callee_qname)),
            "eid": edge_id(make_function_key(e.repo_id, e.caller_qname), REL_CALLS,
                           make_function_key(e.repo_id, e.callee_qname)),
            "confidence": e.confidence,
        }
        for e in edges
    ]
    for batch in _batched(rows):
        client.run_batch(q, batch)


def write_imports(client: HydraClient, pairs: list[tuple[str, str, str, str]]) -> None:
    """pairs: (repo_id, file_path, repo_id, module_path)"""
    rows = [
        _edge_row(
            node_id(make_file_key(r, fp)),
            node_id(make_module_key(r, mp)),
            edge_id(make_file_key(r, fp), REL_IMPORTS, make_module_key(r, mp)),
        )
        for r, fp, _, mp in pairs
    ]
    _write_edges(client, REL_IMPORTS, "File", "Module", rows)


def write_tests(client: HydraClient, pairs: list[tuple[str, str, str, str]]) -> None:
    """pairs: (repo_id, test_qname, repo_id, production_qname)"""
    rows = [
        _edge_row(
            node_id(make_function_key(r, tqn)),
            node_id(make_function_key(r, pqn)),
            edge_id(make_function_key(r, tqn), REL_TESTS, make_function_key(r, pqn)),
        )
        for r, tqn, _, pqn in pairs
    ]
    _write_edges(client, REL_TESTS, "Function", "Function", rows)


@dataclass
class CoChangeEdge:
    repo_id: str
    func_a_qname: str
    func_b_qname: str
    count: int
    jaccard: float
    last_seen: str


def write_co_changes(client: HydraClient, edges: list[CoChangeEdge]) -> None:
    """Co-change is symmetric — pass each unordered pair ONCE, this writes both directions.

    Queries (get_co_changes, get_coupled_for_file) match outgoing edges only, so a
    one-directional edge would be invisible to half of the pairs.
    """
    q = (
        "UNWIND $rows AS row "
        "MATCH (a:Function {id: row.src}), (b:Function {id: row.tgt}) "
        "MERGE (a)-[r:CO_CHANGES {id: row.eid}]->(b) "
        "SET r.count = row.count, r.jaccard = row.jaccard, r.last_seen = row.last_seen"
    )
    rows = []
    for e in edges:
        ka = make_function_key(e.repo_id, e.func_a_qname)
        kb = make_function_key(e.repo_id, e.func_b_qname)
        props = {"count": e.count, "jaccard": e.jaccard, "last_seen": e.last_seen}
        rows.append({"src": node_id(ka), "tgt": node_id(kb),
                     "eid": edge_id(ka, REL_CO_CHANGES, kb), **props})
        rows.append({"src": node_id(kb), "tgt": node_id(ka),
                     "eid": edge_id(kb, REL_CO_CHANGES, ka), **props})
    for batch in _batched(rows):
        client.run_batch(q, batch)


def write_modifies_commit_function(client: HydraClient,
                                   pairs: list[tuple[str, str, str, str]]) -> None:
    """pairs: (repo_id, commit_sha, repo_id, function_qname)"""
    rows = [
        _edge_row(
            node_id(make_commit_key(r, sha)),
            node_id(make_function_key(r, qn)),
            edge_id(make_commit_key(r, sha), REL_MODIFIES, make_function_key(r, qn)),
        )
        for r, sha, _, qn in pairs
    ]
    _write_edges(client, REL_MODIFIES, "Commit", "Function", rows)


def write_modifies_commit_file(client: HydraClient,
                               pairs: list[tuple[str, str, str, str]]) -> None:
    """pairs: (repo_id, commit_sha, repo_id, file_path)"""
    rows = [
        _edge_row(
            node_id(make_commit_key(r, sha)),
            node_id(make_file_key(r, fp)),
            edge_id(make_commit_key(r, sha), REL_MODIFIES, make_file_key(r, fp)),
        )
        for r, sha, _, fp in pairs
    ]
    _write_edges(client, REL_MODIFIES, "Commit", "File", rows)


def write_authored(client: HydraClient, pairs: list[tuple[str, str, str, str]]) -> None:
    """pairs: (repo_id, author_email, repo_id, commit_sha)"""
    rows = [
        _edge_row(
            node_id(make_author_key(r, email)),
            node_id(make_commit_key(r, sha)),
            edge_id(make_author_key(r, email), REL_AUTHORED, make_commit_key(r, sha)),
        )
        for r, email, _, sha in pairs
    ]
    _write_edges(client, REL_AUTHORED, "Author", "Commit", rows)


def write_fixes(client: HydraClient, pairs: list[tuple[str, str, str, str, str]]) -> None:
    """pairs: (repo_id, commit_sha, repo_id, issue_source, issue_external_id)"""
    rows = [
        _edge_row(
            node_id(make_commit_key(r, sha)),
            node_id(make_issue_key(r, src, eid)),
            edge_id(make_commit_key(r, sha), REL_FIXES, make_issue_key(r, src, eid)),
        )
        for r, sha, _, src, eid in pairs
    ]
    _write_edges(client, REL_FIXES, "Commit", "Issue", rows)


def write_community_ids(client: HydraClient, assignments: list[dict]) -> None:
    """Write community_id and community_label back to Function nodes.

    assignments: list of dicts with keys: vid, community_id, community_label,
                 cross_community_edge_count, bridges_to
    """
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:Function, "
        "n.community_id = row.community_id, "
        "n.community_label = row.community_label, "
        "n.cross_community_edge_count = row.cross_community_edge_count, "
        "n.bridges_to = row.bridges_to"
    )
    for batch in _batched(assignments):
        client.run_batch(q, batch)


def write_community_ids_files(client: HydraClient, assignments: list[dict]) -> None:
    """Same as above but for File nodes — separate batch required."""
    q = (
        "UNWIND $rows AS row "
        "MERGE (n {id: row.vid}) "
        "SET n:File, n.community_id = row.community_id, n.community_label = row.community_label"
    )
    for batch in _batched(assignments):
        client.run_batch(q, batch)
