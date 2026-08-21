"""Integration tests for writer.py — requires running HydraDB."""

import pytest
from hcg.graph.client import HydraClient
from hcg.graph.schema import (
    node_id, edge_id,
    make_function_key, make_file_key, make_commit_key,
)
from hcg.graph.writer import (
    FunctionRow, FileRow, CommitRow, CallEdge, CoChangeEdge,
    write_functions, write_files, write_commits, write_calls,
    write_co_changes, write_community_ids, write_modifies_commit_file,
)

REPO = "test-repo"


@pytest.fixture
def client():
    c = HydraClient()
    yield c
    for key in [
        make_function_key(REPO, "auth.service.handle_reconnect"),
        make_function_key(REPO, "auth.validators.validate_session"),
        make_file_key(REPO, "auth/service.py"),
        make_file_key(REPO, "auth/validators.py"),
        make_commit_key(REPO, "abc123"),
    ]:
        nid = node_id(key)
        c.run(f"MATCH (n {{id: {nid}}}) DETACH DELETE n")


def test_write_function_node(client):
    fn = FunctionRow(
        repo_id=REPO,
        qualified_name="auth.service.handle_reconnect",
        name="handle_reconnect",
        file_path="auth/service.py",
        start_line=10,
        end_line=30,
        signature="async def handle_reconnect(self) -> bool",
        is_async=True,
        is_test=False,
    )
    write_functions(client, [fn])

    nid = node_id(make_function_key(REPO, fn.qualified_name))
    rows = client.run(
        f"MATCH (f:Function {{id: {nid}}}) "
        "RETURN f.name AS name, f.is_async AS is_async, f.start_line AS start_line, "
        "f.visibility AS visibility, f.entity_key AS entity_key"
    )
    assert rows[0]["name"] == "handle_reconnect"
    assert rows[0]["is_async"] is True
    assert rows[0]["start_line"] == 10
    assert rows[0]["visibility"] == "public"
    assert rows[0]["entity_key"] == "test-repo:func:auth.service.handle_reconnect"


def test_write_function_visibility(client):
    fn = FunctionRow(
        repo_id=REPO, qualified_name="auth.validators.validate_session",
        name="validate_session", file_path="auth/validators.py",
        start_line=5, end_line=15,
        signature="def validate_session(token: str) -> bool",
        is_async=False, is_test=False, visibility="private",
    )
    write_functions(client, [fn])

    nid = node_id(make_function_key(REPO, fn.qualified_name))
    rows = client.run(f"MATCH (f:Function {{id: {nid}}}) RETURN f.visibility AS v")
    assert rows[0]["v"] == "private"


def test_write_file_node(client):
    f = FileRow(repo_id=REPO, file_path="auth/service.py", language="python", size_lines=100)
    write_files(client, [f])

    nid = node_id(make_file_key(REPO, f.file_path))
    rows = client.run(f"MATCH (f:File {{id: {nid}}}) RETURN f.language AS lang")
    assert rows[0]["lang"] == "python"


def test_write_calls_edge(client):
    caller = FunctionRow(
        repo_id=REPO, qualified_name="auth.service.handle_reconnect",
        name="handle_reconnect", file_path="auth/service.py",
        start_line=10, end_line=30,
        signature="async def handle_reconnect(self) -> bool",
        is_async=True, is_test=False,
    )
    callee = FunctionRow(
        repo_id=REPO, qualified_name="auth.validators.validate_session",
        name="validate_session", file_path="auth/validators.py",
        start_line=5, end_line=15,
        signature="def validate_session(token: str) -> bool",
        is_async=False, is_test=False,
    )
    write_functions(client, [caller, callee])
    write_calls(client, [
        CallEdge(
            repo_id=REPO,
            caller_qname="auth.service.handle_reconnect",
            callee_qname="auth.validators.validate_session",
            confidence="exact",
        )
    ])

    nid = node_id(make_function_key(REPO, "auth.service.handle_reconnect"))
    rows = client.run(
        f"MATCH (a:Function {{id: {nid}}})-[:CALLS]->(b:Function) RETURN b.name AS name"
    )
    assert rows[0]["name"] == "validate_session"


def test_write_is_idempotent(client):
    fn = FunctionRow(
        repo_id=REPO, qualified_name="auth.service.handle_reconnect",
        name="handle_reconnect", file_path="auth/service.py",
        start_line=10, end_line=30,
        signature="async def handle_reconnect(self) -> bool",
        is_async=True, is_test=False,
    )
    write_functions(client, [fn])
    write_functions(client, [fn])

    nid = node_id(make_function_key(REPO, fn.qualified_name))
    rows = client.run(f"MATCH (f:Function {{id: {nid}}}) RETURN count(*) AS n")
    assert rows[0]["n"] == 1


def test_write_modifies_commit_file(client):
    commit = CommitRow(
        repo_id=REPO, sha="abc123", message="refactor auth",
        author_name="alice", author_email="alice@example.com",
        timestamp="2026-08-01T00:00:00Z",
    )
    file = FileRow(repo_id=REPO, file_path="auth/service.py", language="python", size_lines=100)
    write_commits(client, [commit])
    write_files(client, [file])
    write_modifies_commit_file(client, [
        (REPO, "abc123", REPO, "auth/service.py"),
    ])

    nid = node_id(make_commit_key(REPO, "abc123"))
    rows = client.run(
        f"MATCH (c:Commit {{id: {nid}}})-[:MODIFIES]->(f:File) RETURN f.file_path AS fp"
    )
    assert rows[0]["fp"] == "auth/service.py"


def _count_co_change_edges(client, a_qname, b_qname) -> int:
    a = node_id(make_function_key(REPO, a_qname))
    b = node_id(make_function_key(REPO, b_qname))
    fwd = client.run(
        f"MATCH (a:Function {{id: {a}}})-[r:CO_CHANGES]->(b:Function {{id: {b}}}) "
        "RETURN count(*) AS n"
    )[0]["n"]
    rev = client.run(
        f"MATCH (a:Function {{id: {b}}})-[r:CO_CHANGES]->(b:Function {{id: {a}}}) "
        "RETURN count(*) AS n"
    )[0]["n"]
    return fwd + rev


def _co_change_edges(client, a_qname, b_qname) -> list[dict]:
    a = node_id(make_function_key(REPO, a_qname))
    b = node_id(make_function_key(REPO, b_qname))
    return client.run(
        f"MATCH (a:Function {{id: {a}}})-[r:CO_CHANGES]->(b:Function {{id: {b}}}) "
        "RETURN r.count AS count"
    )


def test_write_co_changes_symmetric_idempotent(client):
    fn_a = FunctionRow(
        repo_id=REPO, qualified_name="auth.service.handle_reconnect",
        name="handle_reconnect", file_path="auth/service.py",
        start_line=10, end_line=30,
        signature="async def handle_reconnect(self) -> bool",
        is_async=True, is_test=False,
    )
    fn_b = FunctionRow(
        repo_id=REPO, qualified_name="auth.validators.validate_session",
        name="validate_session", file_path="auth/validators.py",
        start_line=5, end_line=15,
        signature="def validate_session(token: str) -> bool",
        is_async=False, is_test=False,
    )
    write_functions(client, [fn_a, fn_b])

    pair = [
        CoChangeEdge(REPO, "auth.service.handle_reconnect",
                     "auth.validators.validate_session",
                     count=5, jaccard=0.5, last_seen="2026-08-01T00:00:00Z"),
    ]
    write_co_changes(client, pair)
    assert _count_co_change_edges(
        client, "auth.service.handle_reconnect", "auth.validators.validate_session") == 2

    # re-write identical pair -> no duplicate edges
    write_co_changes(client, pair)
    assert _count_co_change_edges(
        client, "auth.service.handle_reconnect", "auth.validators.validate_session") == 2

    # updated properties land on the same two edges
    write_co_changes(client, [
        CoChangeEdge(REPO, "auth.service.handle_reconnect",
                     "auth.validators.validate_session",
                     count=8, jaccard=0.6, last_seen="2026-08-02T00:00:00Z"),
    ])
    assert _count_co_change_edges(
        client, "auth.service.handle_reconnect", "auth.validators.validate_session") == 2
    edges = _co_change_edges(client, "auth.service.handle_reconnect",
                             "auth.validators.validate_session")
    assert [e["count"] for e in edges] == [8]


def test_write_community_ids(client):
    fn = FunctionRow(
        repo_id=REPO, qualified_name="auth.service.handle_reconnect",
        name="handle_reconnect", file_path="auth/service.py",
        start_line=10, end_line=30,
        signature="async def handle_reconnect(self) -> bool",
        is_async=True, is_test=False,
    )
    write_functions(client, [fn])
    vid = node_id(make_function_key(REPO, fn.qualified_name))

    write_community_ids(client, [{
        "vid": vid,
        "community_id": 2,
        "community_label": "auth",
        "cross_community_edge_count": 1,
        "bridges_to": "validation",
    }])

    rows = client.run(
        f"MATCH (f:Function {{id: {vid}}}) "
        "RETURN f.community_id AS community_id, f.community_label AS community_label"
    )
    assert rows == [{"community_id": 2, "community_label": "auth"}]
