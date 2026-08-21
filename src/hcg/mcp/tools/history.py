import asyncio
from hcg.mcp.deps import get_queries, get_repo_id

async def get_history(symbol: str, repo_id: str | None = None) -> dict:
    """Recent commits modifying this function and open issues linked to those commits."""
    queries = get_queries()
    repo_id = repo_id or get_repo_id()
    
    if ":func:" in symbol:
        symbol = symbol.split(":func:")[1]
        
    node = await queries.resolve_by_qualified_name(symbol, repo_id)
    if not node:
        nodes = await queries.resolve_by_name_prefix(symbol)
        if nodes:
            node = await queries.resolve_by_qualified_name(nodes[0]["qualified_name"], repo_id)
    if not node:
        return {"error": f"Symbol not found: {symbol}. Try using search_codebase first."}
        
    vid = node["vid"]
    commits, issues = await asyncio.gather(
        queries.get_recent_commits(vid, limit=10),
        queries.get_open_issues(vid),
    )
    return {
        "recent_commits": commits,
        "open_issues": issues,
    }
