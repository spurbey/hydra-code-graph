"""Integration tests for GraphQueries — requires running HydraDB."""

import asyncio
import pytest
from hcg.graph.client import HydraClient
from hcg.graph.schema import node_id, make_function_key
from hcg.graph.writer import (
    FunctionRow, CallEdge, CoChangeEdge,
    write_functions, write_calls, write_co_changes,
)
from hcg.graph.queries import GraphQueries, decode_ms_paths

REPO = "test-queries"


@pytest.fixture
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


def test_get_direct_dependents_for_file(setup):
    client, q = setup
    # handle_reconnect (auth/service.py) calls validate_session (auth/validators.py)
    deps = asyncio.run(q.get_direct_dependents_for_file(
        "auth/validators.py", exclude_files=[]
    ))
    assert any(d["qualified_name"] == "auth.service.handle_reconnect" for d in deps)

    # callers that live in a changed file are excluded
    deps_excluded = asyncio.run(q.get_direct_dependents_for_file(
        "auth/validators.py", exclude_files=["auth/service.py"]
    ))
    assert all(d["file_path"] != "auth/service.py" for d in deps_excluded)


def test_get_coupled_for_file(setup):
    client, q = setup
    write_co_changes(client, [
        CoChangeEdge(REPO, "auth.service.handle_reconnect",
                     "auth.validators.validate_session", count=5, jaccard=0.5,
                     last_seen="2026-08-01T00:00:00Z"),
    ])
    coupled = asyncio.run(q.get_coupled_for_file("auth/service.py", exclude_files=[]))
    assert any(c["qualified_name"] == "auth.validators.validate_session" for c in coupled)
    assert coupled[0]["jaccard"] == max(c["jaccard"] for c in coupled)

    coupled_excluded = asyncio.run(q.get_coupled_for_file(
        "auth/service.py", exclude_files=["auth/validators.py"]
    ))
    assert all(c["file_path"] != "auth/validators.py" for c in coupled_excluded)

    # CO_CHANGES is symmetric: the reverse direction must be queryable too
    coupled_rev = asyncio.run(q.get_coupled_for_file("auth/validators.py", exclude_files=[]))
    assert any(c["qualified_name"] == "auth.service.handle_reconnect" for c in coupled_rev)


def test_get_blast_radius(setup):
    _, q = setup
    # handle_reconnect (auth/service.py) calls validate_session (auth/validators.py).
    # Select by entity_key so a stale node with the same qualified_name in
    # another repo cannot be matched.
    paths = asyncio.run(q.get_blast_radius(
        f"{REPO}:func:auth.validators.validate_session"
    ))
    assert len(paths) >= 1

    decoded = decode_ms_paths(paths)
    caller_names = set()
    for path in decoded:
        for n in path["nodes"]:
            caller_names.add(n["properties"].get("qualified_name"))
    assert "auth.service.handle_reconnect" in caller_names
    # repo-scoped: the stale dograh node with the same qualified_name is excluded
    assert "auth.service.AuthService.handle_reconnect" not in caller_names

    # each path terminates at the target function (path node ids are HydraDB's
    # internal vertex ids, so identify it via entity_key)
    target_key = f"{REPO}:func:auth.validators.validate_session"
    for path in decoded:
        assert any(
            n["properties"].get("entity_key") == target_key for n in path["nodes"]
        ), "path must include the target function"


def test_get_blast_radius_rejects_bad_entity_key(setup):
    _, q = setup
    with pytest.raises(ValueError):
        asyncio.run(q.get_blast_radius("auth' OR '1'='1"))
