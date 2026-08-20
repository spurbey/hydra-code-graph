from hcg.graph.schema import node_id, edge_id, make_function_key, make_author_key


def test_node_id_is_deterministic():
    key = "dograh:func:auth.service.handle_reconnect"
    assert node_id(key) == node_id(key)


def test_node_id_is_positive():
    assert node_id("dograh:func:hello") > 0


def test_node_id_differs_for_different_keys():
    a = node_id("dograh:func:hello")
    b = node_id("dograh:func:world")
    assert a != b


def test_node_id_fits_in_63_bits():
    assert node_id("dograh:func:hello") <= 0x7FFFFFFFFFFFFFFF


def test_edge_id_differs_by_direction():
    fwd = edge_id("dograh:func:a", "CALLS", "dograh:func:b")
    rev = edge_id("dograh:func:b", "CALLS", "dograh:func:a")
    assert fwd != rev


def test_make_function_key():
    key = make_function_key("dograh", "auth.service.handle_reconnect")
    assert key == "dograh:func:auth.service.handle_reconnect"


def test_make_author_key():
    key = make_author_key("dograh", "alice@example.com")
    assert key == "dograh:author:alice@example.com"
