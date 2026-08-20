"""Integration tests for HydraClient — requires running HydraDB."""

import pytest
from hcg.graph.client import HydraClient
from hcg.graph.schema import node_id, edge_id


@pytest.fixture
def client():
    c = HydraClient()
    yield c
    nid1 = node_id("test:func:hello")
    nid2 = node_id("test:func:world")
    c.run(f"MATCH (n:Function {{id: {nid1}}}) DETACH DELETE n")
    c.run(f"MATCH (n:Function {{id: {nid2}}}) DETACH DELETE n")


def test_health(client):
    assert client.health_check()


def test_write_and_read_node(client):
    nid = node_id("test:func:hello")
    client.run_batch(
        "UNWIND $rows AS row MERGE (n {id: row.vertex}) SET n:Function, n.name = row.name",
        rows=[{"vertex": nid, "name": "hello"}],
    )
    rows = client.run(f"MATCH (f:Function {{id: {nid}}}) RETURN f.name AS name")
    assert rows[0]["name"] == "hello"


def test_write_and_read_edge(client):
    nid1 = node_id("test:func:hello")
    nid2 = node_id("test:func:world")
    eid = edge_id("test:func:hello", "CALLS", "test:func:world")

    client.run_batch(
        "UNWIND $rows AS row MERGE (n {id: row.vertex}) SET n:Function, n.name = row.name",
        rows=[{"vertex": nid1, "name": "hello"}, {"vertex": nid2, "name": "world"}],
    )
    client.run_batch(
        "UNWIND $rows AS row "
        "MATCH (a:Function {id: row.src}), (b:Function {id: row.tgt}) "
        "MERGE (a)-[r:CALLS {id: row.eid}]->(b) "
        "SET r.confidence = row.confidence",
        rows=[{"src": nid1, "tgt": nid2, "eid": eid, "confidence": "exact"}],
    )
    rows = client.run(
        f"MATCH (a:Function {{id: {nid1}}})-[:CALLS]->(b:Function) RETURN b.name AS name"
    )
    assert rows[0]["name"] == "world"
