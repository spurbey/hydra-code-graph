import pytest
import re

from hcg.mcp.server import mcp
from hcg.mcp.instructions import HCG_INSTRUCTIONS

def test_mcp_instructions_drift():
    # Extract all tool names from the "Tool Catalog" section
    catalog_match = re.search(r"## Tool Catalog\n(.*)", HCG_INSTRUCTIONS, re.DOTALL)
    assert catalog_match is not None, "Tool Catalog section missing in instructions"
    
    catalog_text = catalog_match.group(1)
    
    # Find all `- \`tool_name\`` items
    documented_tools = set(re.findall(r"- `([a-zA-Z0-9_]+)`:", catalog_text))
    
    # Get registered tools from the FastMCP server
    registered_tools = {tool.name for tool in mcp._tool_manager.list_tools()}
    
    assert documented_tools == registered_tools, (
        f"Instructions document {documented_tools} but server registers {registered_tools}"
    )

def test_mcp_server_initializes_with_instructions():
    assert mcp.name == "hydra-code-graph"
    assert mcp.instructions == HCG_INSTRUCTIONS
    assert len(mcp._tool_manager.list_tools()) == 5
