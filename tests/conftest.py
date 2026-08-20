import pytest
from hcg.graph.client import HydraClient


def pytest_collection_modifyitems(config, items):
    client = HydraClient()
    if client.health_check():
        return
    skip = pytest.mark.skip(reason="HydraDB not running")
    for item in items:
        if "integration" in str(item.fspath):
            item.add_marker(skip)
