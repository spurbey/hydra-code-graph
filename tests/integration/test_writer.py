"""Integration tests for writer.py — requires running HydraDB."""

import pytest
from hcg.graph.client import HydraClient
from hcg.graph.schema import node_id, make_function_key, make_file_key
from hcg.graph.writer import (
    FunctionRow, FileRow, CallEdge,
    write_functions, write_files, write_calls,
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
        "RETURN f.name AS name, f.is_async AS is_async, f.start_line AS start_line"
    )
    assert rows[0]["name"] == "handle_reconnect"
    assert rows[0]["is_async"] is True
    assert rows[0]["start_line"] == 10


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
