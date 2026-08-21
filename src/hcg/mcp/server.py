try:
    from mcp.server.fastmcp import FastMCP
except ImportError:
    from fastmcp import FastMCP

from hcg.mcp.instructions import HCG_INSTRUCTIONS
from hcg.mcp.tools.search import search_codebase
from hcg.mcp.tools.context import get_context
from hcg.mcp.tools.blast_radius import get_blast_radius
from hcg.mcp.tools.diff import analyze_diff
from hcg.mcp.tools.history import get_history
from hcg.mcp.tools.time_travel import get_code_time_travel_diff

mcp = FastMCP("hydra-code-graph", instructions=HCG_INSTRUCTIONS)

mcp.tool()(search_codebase)
mcp.tool()(get_context)
mcp.tool()(get_blast_radius)
mcp.tool()(analyze_diff)
mcp.tool()(get_history)
mcp.tool()(get_code_time_travel_diff)

if __name__ == "__main__":
    mcp.run()
