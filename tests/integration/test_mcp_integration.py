import pytest
import asyncio
from hcg.mcp.tools.context import get_context

@pytest.mark.asyncio
async def test_get_context_live_graph():
    # Test resolving by prefix against the live HydraDB
    result = await get_context("handle_reconnect", repo_id="hydra-code-graph")
    
    assert "error" not in result, f"Failed to get context: {result.get('error')}"
    
    # Verify we got the node
    assert "node" in result
    assert result["node"]["name"] == "handle_reconnect"
    
    # Verify parallel queries ran and returned structure
    assert "callers" in result
    assert "callees" in result
    assert "tests" in result
    assert "recent_commits" in result
    
    # We expect our mock data tests to have generated at least 1 test covering it
    assert len(result["tests"]) > 0
    assert result["tests"][0]["name"] == "test_reconnect"
