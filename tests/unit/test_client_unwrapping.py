"""Unit tests for Neo4j type unwrapping logic in the graph client."""

from neo4j.graph import Node, Relationship
from hcg.graph.client import unwrap_neo4j_type


def test_unwrap_primitives():
    """Verify that primitive types pass through untouched."""
    assert unwrap_neo4j_type("hello") == "hello"
    assert unwrap_neo4j_type(42) == 42
    assert unwrap_neo4j_type(3.14) == 3.14
    assert unwrap_neo4j_type(True) is True
    assert unwrap_neo4j_type(None) is None


def test_unwrap_neo4j_node_and_relationship():
    """Verify that Neo4j Node and Relationship objects are flattened into dicts."""
    
    # In the Neo4j driver, a Node is created with (graph, element_id, id, labels, properties)
    # We pass None for graph, and mock the properties
    mock_node = Node(None, "node:1", 1, {"Function"}, {"name": "validate", "id": 123})
    
    # A Relationship is created with (graph, element_id, id, start_node, end_node, type, properties)
    mock_rel = Relationship(None, "rel:1", 1, {"confidence": "exact"})

    # 1. Test Node unwrapping
    unwrapped_node = unwrap_neo4j_type(mock_node)
    assert isinstance(unwrapped_node, dict)
    assert unwrapped_node["name"] == "validate"
    assert unwrapped_node["id"] == 123

    # 2. Test Relationship unwrapping
    unwrapped_rel = unwrap_neo4j_type(mock_rel)
    assert isinstance(unwrapped_rel, dict)
    assert unwrapped_rel["confidence"] == "exact"


def test_unwrap_nested_structures():
    """Verify that the unwrapper recurses through lists and dicts."""
    
    mock_node = Node(None, "node:1", 1, {"Function"}, {"name": "test_func"})
    
    complex_data = {
        "status": "success",
        "nodes": [mock_node, "primitive_string"],
        "metadata": {
            "root": mock_node
        }
    }
    
    result = unwrap_neo4j_type(complex_data)
    
    # Assert nothing is a Node anymore
    assert isinstance(result["nodes"][0], dict)
    assert result["nodes"][0]["name"] == "test_func"
    assert result["nodes"][1] == "primitive_string"
    assert isinstance(result["metadata"]["root"], dict)
    assert result["metadata"]["root"]["name"] == "test_func"
