"""Unit tests for HydraDB graph schema constants and generators"""

from hcg.graph.schema import make_author_id
from hcg.graph.schema import str_to_int_id
from hcg.graph.schema import make_edge_id
from hcg.graph.schema import make_function_id

def test_make_id_functions():
    """Verify that ID generators produce correctly formatted deterministic strings."""
    
    # Test function ID
    func_id = make_function_id("dograh", "auth.service.handle_reconnect")
    assert func_id == "dograh:func:auth.service.handle_reconnect"
    
    # Test author ID
    author_id = make_author_id("dograh", "alice@example.com")
    assert author_id == "dograh:author:alice@example.com"
    
    # Test edge ID
    edge_id = make_edge_id(func_id, "CALLS", "dograh:func:auth.validators.validate_session")
    assert edge_id == "dograh:func:auth.service.handle_reconnect:CALLS:dograh:func:auth.validators.validate_session"


def test_str_to_int_id():
    """Verify deterministic conversion of strings to positive 64-bit integers."""
    
    key1 = "dograh:func:auth.service.handle_reconnect"
    key2 = "dograh:func:auth.validators.validate_session"
    
    # 1. Must be deterministic (same input -> same output)
    assert str_to_int_id(key1) == str_to_int_id(key1)
    
    # 2. Must produce different IDs for different inputs
    assert str_to_int_id(key1) != str_to_int_id(key2)
    
    # 3. Must be strictly positive
    assert str_to_int_id(key1) > 0
    assert str_to_int_id(key2) > 0
    
    # 4. Must fit within 63 bits (since we mask it with 0x7FFFFFFFFFFFFFFF)
    max_val = 0x7FFFFFFFFFFFFFFF
    assert str_to_int_id(key1) <= max_val
