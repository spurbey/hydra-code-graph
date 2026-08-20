"""Integration tests for GraphQueries — requires running HydraDB."""

import asyncio
import pytest
from hcg.graph.client import HydraClient
from hcg.graph.schema import node_id, make_function_key
from hcg.graph.writer import FunctionRow, CallEdge, write_functions, write_calls
from hcg.graph.queries import GraphQueries

REPO = "test-queries"


@pytest.fixture(scope="module")
def setup():
    client = HydraClient()
    q = GraphQueries(client)

    keys = [
        make_function_key(REPO, "auth.service.handle_reconnect"),
        make_function_key(REPO, "auth.validators.validate_session"),
        make_function_key(REPO, "tests.test_auth.test_reconnect"),
    ]
    for key in keys:
        nid = node_id(key)
        client.run(f"MATCH (n {{id: {nid}}}) DETACH DELETE n")

    functions = [
        FunctionRow(REPO, "auth.service.handle_reconnect", "handle_reconnect",
                    "auth/service.py", 10, 30,
                    "async def handle_reconnect(self) -> bool", True, False),
        FunctionRow(REPO, "auth.validators.validate_session", "validate_session",
                    "auth/validators.py", 5, 15,
                    "def validate_session(token: str) -> bool", False, False),
        FunctionRow(REPO, "tests.test_auth.test_reconnect", "test_reconnect",
                    "tests/test_auth.py", 1, 10,
                    "def test_reconnect()", False, True),
    ]
    write_functions(client, functions)
    write_calls(client, [
        CallEdge(REPO, "auth.service.handle_reconnect",
                 "auth.validators.validate_session", "exact"),
    ])

    yield client, q

    for qname in [f[1] for f in [
        (REPO, "auth.service.handle_reconnect"),
        (REPO, "auth.validators.validate_session"),
        (REPO, "tests.test_auth.test_reconnect"),
    ]]:
        nid = node_id(make_function_key(REPO, qname))
        client.run(f"MATCH (n {{id: {nid}}}) DETACH DELETE n")


def test_resolve_by_qualified_name(setup):
    client, q = setup
    nid = node_id(make_function_key(REPO, "auth.service.handle_reconnect"))
    direct = client.run(f"MATCH (f:Function {{id: {nid}}}) RETURN f.name AS name")
    assert direct, f"node not found directly, nid={nid}"
    result = asyncio.run(q.resolve_by_qualified_name(
        "auth.service.handle_reconnect", REPO
    ))
    assert result is not None
    assert result["name"] == "handle_reconnect"
    assert result["is_async"] is True


def test_resolve_returns_none_for_unknown(setup):
    _, q = setup
    result = asyncio.run(q.resolve_by_qualified_name("does.not.exist", REPO))
    assert result is None


def test_get_callers(setup):
    _, q = setup
    nid = node_id(make_function_key(REPO, "auth.validators.validate_session"))
    callers = asyncio.run(q.get_callers(nid))
    assert any(c["qualified_name"] == "auth.service.handle_reconnect" for c in callers)


def test_get_callees(setup):
    _, q = setup
    nid = node_id(make_function_key(REPO, "auth.service.handle_reconnect"))
    callees = asyncio.run(q.get_callees(nid))
    assert any(c["qualified_name"] == "auth.validators.validate_session" for c in callees)


def test_has_dependents(setup):
    _, q = setup
    nid = node_id(make_function_key(REPO, "auth.validators.validate_session"))
    assert asyncio.run(q.has_dependents(nid)) is True

    nid2 = node_id(make_function_key(REPO, "auth.service.handle_reconnect"))
    assert asyncio.run(q.has_dependents(nid2)) is False


def test_resolve_by_name_prefix(setup):
    _, q = setup
    results = asyncio.run(q.resolve_by_name_prefix("handle"))
    assert any(r["name"] == "handle_reconnect" for r in results)
